"""
无边框窗口的自绘标题栏 ``CustomTitleBar``。

下游 T02–T04 接线约定（**务必照做，否则任务栏图标 / 主题切换会失效**）：

1. 三个窗口 ``__init__`` 的顺序是硬要求：
   ① 原样保留 macOS 去全屏按钮处理 →
   ② ``self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)`` →
   ③ 保留 ``setWindowTitle``（只换文案）。
   **禁止加 ``Qt.Tool`` / ``Qt.SubWindow`` / ``Qt.WindowDoesNotAcceptFocus``**
   （会让窗口从任务栏消失或丢焦点，``force_activate_window()`` 拿不到句柄）。
2. 窗口需调 ``theme.register_theme_window(self)`` 并实现
   ``on_theme_changed(mode)``：重设样式表 + ``self.title_bar.set_dark(mode == "dark")``
   + ``style().polish(self)``；标题栏 ``refresh_status()`` 由
   ``on_app_state_changed()`` 触发（引擎名由 ``TrayManager.set_engine_label``
   转存到 ``theme.APP_STATE``，``main_window`` 构造早于 tray，故缺省回退
   ``"DeepSeek-V3"``）。
3. 红点只调 ``window.close()`` **隐藏窗口**，绝不调 ``QApplication.quit()``
   （退出应用是托盘 ``exit_requested`` 的职责，且
   ``app.setQuitOnLastWindowClosed(False)`` 已在 main.py 设置）。
4. 公共 QSS 内禁止橙色主色字面量；橙点缀清单仅 8 类：星标 / 生词本重点
   词汇徽标 / 划词高亮 / 快捷键警告文字 / 服务商卡菱形图标 / app 圆 M /
   划词浮窗标题图标 / 托盘图标。本文件的 app 圆 M 由 QPainter 现画，
   颜色取 ``theme.WARM_ACCENT`` 常量，不写进样式表。
5. 本组件 QSS 全部用 objectName 限定（``#CustomTitleBar`` / ``#TitleDot*`` /
   ``#WinBtn*`` / ``#StatusCapsule`` / ``#TitleText`` / ``#TitleAction``），
   避免裸 border / padding 漏给子控件。
6. 平台自适应：Windows 按系统标准把「最小化 / 最大化 / 关闭」放在标题栏
   **右侧**（46×32 扁平按钮 + 线性符号，关闭 hover 转红，最大化后换 restore
   图标）；macOS / Linux 保持左侧三圆点。由 ``core.platform.IS_WINDOWS`` 在
   组件内部判定，三个调用点零改动；三个槽与三个 Signal 的语义完全不变。
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QPushButton

from core.platform import IS_WINDOWS
from ui import icons, theme
from ui.components import make_status_capsule

# macOS 风格三圆点（装饰色，非品牌橙）
_DOT_CLOSE = "#FF5F57"
_DOT_CLOSE_HOVER = "#E0443E"
_DOT_MIN = "#FEBC2E"
_DOT_MIN_HOVER = "#E0A41F"
_DOT_MAX = "#28C840"
_DOT_MAX_HOVER = "#1FA233"

_TITLEBAR_HEIGHT = 44

# Windows 标准标题栏控制按钮：右侧三枚（─ / □ / ×），贴窗口右缘、直角无圆角。
# macOS / Linux 分支继续用上面的三圆点常量。
_WIN_BTN_W = 46
_WIN_BTN_H = 32
_WIN_BTN_ICON = 12
_WIN_BTN_HOVER_BG = "#ECECEE"
_WIN_BTN_HOVER_BG_DARK = "#2A2A2F"
_WIN_BTN_CLOSE_HOVER_BG = "#E81123"  # Windows 11 关闭按钮 hover 红
_WIN_BTN_GLYPH_HOVER = "#FFFFFF"


class _WinControlButton(QPushButton):
    """Windows 标题栏控制按钮：hover 时按系统语义换符号颜色。

    关闭键 hover 转红底白 X；最小/最大键只换底色，符号保持 ``title_text`` 色。
    图标由 ``icons.create_line_icon`` 现画，不依赖字体字形（避免缺字形方块）。
    """

    def __init__(self, kind: str, normal_color: str, parent: Any = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._normal_color = normal_color
        self._hover_color = (
            _WIN_BTN_GLYPH_HOVER if kind == "close" else normal_color
        )
        self.setIcon(icons.create_line_icon(kind, normal_color, _WIN_BTN_ICON))

    def set_kind(self, kind: str) -> None:
        """最大化 ↔ 还原时切换符号（□ ↔ 双层矩形）。"""
        self._kind = kind
        self.setIcon(icons.create_line_icon(kind, self._normal_color, _WIN_BTN_ICON))

    def set_normal_color(self, color: str) -> None:
        """主题切换：更新常态符号色；关闭键的 hover 白字恒定。"""
        self._normal_color = color
        if self._kind != "close":
            self._hover_color = color
        self.setIcon(icons.create_line_icon(self._kind, color, _WIN_BTN_ICON))

    def enterEvent(self, event: Any) -> None:
        self.setIcon(icons.create_line_icon(
            self._kind, self._hover_color, _WIN_BTN_ICON
        ))
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self.setIcon(icons.create_line_icon(
            self._kind, self._normal_color, _WIN_BTN_ICON
        ))
        super().leaveEvent(event)


class CustomTitleBar(QFrame):
    """无边框窗口的等价标题栏：居中标题 + 右侧状态胶囊 + 平台化窗口控制，整条可拖拽。

    Windows → 右侧「最小化 / 最大化 / 关闭」；macOS / Linux → 左侧三圆点。

    三个 Signal 均为**通知型**（组件已自行处理窗口动作），默认不接也可用：

    - ``minimized``：点黄点后发出；
    - ``closed``：点红点后发出；
    - ``maximizeToggled(bool)``：双击标题栏或点绿点后发出，True 表示已最大化。
    """

    minimized = Signal()
    closed = Signal()
    maximizeToggled = Signal(bool)

    def __init__(
        self,
        parent: Any,
        title: str,
        *,
        status_text: str = "",
        dark: bool = False,
        show_app_icon: bool = False,
        window: Any = None,
        win_style: bool | None = None,
    ) -> None:
        """构造标题栏。

        Args:
            parent: 父控件（通常为窗口根 QWidget；单独构造时可传 ``None``）。
            title: 居中标题文案。
            status_text: 右侧状态胶囊文字，空则不显示胶囊。
            dark: 深色版（白标题 + 深绿胶囊底 + 浅色图标）。
            show_app_icon: 左侧橙圆 M 应用图标；深色版默认显示。
            window: 关联顶层窗口；缺省取 ``parent.window()``。
            win_style: 强制 Windows 风格（右侧控制按钮）；缺省由
                ``core.platform.IS_WINDOWS`` 自动判定，仅供离屏验证 / 测试覆盖。
        """
        super().__init__(parent)
        self.setObjectName("CustomTitleBar")

        self._title: str = title or ""
        self._status_text: str = status_text or ""
        self._dark: bool = bool(dark)
        self._show_app_icon: bool = bool(show_app_icon)
        self._window: Any = window
        self._win_style: bool = IS_WINDOWS if win_style is None else bool(win_style)

        self._drag_origin: Any = None
        self._drag_start_pos: Any = None
        self._action_buttons: list[QPushButton] = []
        self._last_engine: str = theme.get_engine_label()

        self.setFixedHeight(_TITLEBAR_HEIGHT)
        # 单独构造（parent=None）时也保证有可用尺寸，grab() 不会得到空图。
        self.resize(760, _TITLEBAR_HEIGHT)

        self._build_ui()
        self.set_dark(self._dark)

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------

    @staticmethod
    def _make_app_mark(dark: bool = False) -> QPixmap:
        """QPainter 现画 20px 扁平单色芒果轮廓与叶片（零渐变、零发光）。"""
        pixmap = QPixmap(20, 20)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        accent = "#E86B25" if dark else theme.WARM_ACCENT
        leaf_color = theme.PALETTES["dark" if dark else "light"]["title_text"]

        painter.setBrush(QColor(accent))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(3.5, 4.5, 13.0, 13.5))

        leaf = QPainterPath()
        leaf.moveTo(QPointF(10.8, 4.0))
        leaf.quadTo(QPointF(12.2, 1.8), QPointF(15.2, 2.0))
        leaf.quadTo(QPointF(14.5, 4.2), QPointF(11.4, 4.5))
        pen = QPen(QColor(leaf_color))
        pen.setWidthF(1.3)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(leaf)
        painter.end()
        return pixmap

    def _build_ui(self) -> None:
        """创建平台化窗口控制、可选 app 图标、居中标题与状态胶囊（绝对定位）。"""
        if self._win_style:
            # Windows 顺序（左→右）：最小化 / 最大化 / 关闭，整组贴标题栏右缘。
            self._btn_min = self._make_win_btn(
                "WinBtnMin", "minimize", "最小化", self._on_minimize)
            self._btn_max = self._make_win_btn(
                "WinBtnMax", "maximize", "最大化", self._toggle_maximize)
            self._btn_close = self._make_win_btn(
                "WinBtnClose", "close", "关闭", self._on_close)
            self._ctrl_buttons = [self._btn_min, self._btn_max, self._btn_close]
        else:
            # macOS / Linux 顺序（左→右）：关闭 / 最小化 / 最大化（红黄绿）。
            self._btn_close = self._make_dot("TitleDotClose", "关闭", self._on_close)
            self._btn_min = self._make_dot("TitleDotMin", "最小化", self._on_minimize)
            self._btn_max = self._make_dot("TitleDotMax", "最大化 / 还原", self._toggle_maximize)
            self._ctrl_buttons = [self._btn_close, self._btn_min, self._btn_max]

        self._app_mark = QLabel(self)
        self._app_mark.setObjectName("AppMark")
        self._app_mark.setPixmap(self._make_app_mark(self._dark))
        self._app_mark.setFixedSize(20, 20)
        self._app_mark.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._app_mark.setVisible(True)

        self._lbl_title = QLabel(self._title, self)
        self._lbl_title.setObjectName("TitleText")
        self._lbl_title.setAlignment(Qt.AlignCenter)
        self._lbl_title.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self._capsule = make_status_capsule(self._status_text, dark=self._dark, parent=self)
        self._capsule.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._capsule.setVisible(bool(self._status_text))

        # 标题铺满整条，必须压到最底层，否则会盖住控制按钮与胶囊。
        self._lbl_title.lower()
        for button in self._ctrl_buttons:
            button.raise_()
        self._app_mark.raise_()
        self._capsule.raise_()
        self._relayout()

    def _make_dot(self, object_name: str, tooltip: str, callback: Any) -> QPushButton:
        """创建一枚 12px 圆点按钮。"""
        button = QPushButton(self)
        button.setObjectName(object_name)
        button.setFixedSize(12, 12)
        button.setToolTip(tooltip)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    def _glyph_color(self) -> str:
        """控制按钮符号色：跟随浅深主题的标题文字色。"""
        return theme.PALETTES["dark" if self._dark else "light"]["title_text"]

    def _make_win_btn(self, object_name: str, kind: str, tooltip: str,
                      callback: Any) -> QPushButton:
        """创建一枚 Windows 风格控制按钮（46×32 扁平、线性符号）。"""
        button = _WinControlButton(kind, self._glyph_color(), self)
        button.setObjectName(object_name)
        button.setFixedSize(_WIN_BTN_W, _WIN_BTN_H)
        button.setIconSize(QSize(_WIN_BTN_ICON, _WIN_BTN_ICON))
        button.setFlat(True)
        button.setToolTip(tooltip)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    def _stylesheet(self) -> str:
        """组件自带 QSS：全部 objectName 限定，浅深由 palette 注入。"""
        palette = theme.PALETTES["dark" if self._dark else "light"]
        bg = palette["titlebar_bg"]
        border = palette["border"]
        text = palette["title_text"]
        capsule_bg = palette["capsule_bg"]
        capsule_text = palette["capsule_text"]
        capsule_border = palette["capsule_border"]
        hover = palette["surface_muted"]
        win_hover = _WIN_BTN_HOVER_BG_DARK if self._dark else _WIN_BTN_HOVER_BG
        return f"""
QFrame#CustomTitleBar {{
    background-color: {bg};
    border-bottom: {theme.HAIRLINE_WIDTH}px solid {border};
}}
QLabel#TitleText {{
    color: {text};
    font-size: {theme.FS_TITLE}px;
    font-weight: 600;
    background: transparent;
    border: none;
}}
QLabel#AppMark {{
    background: transparent;
    border: none;
}}
QPushButton#TitleDotClose {{
    background-color: {_DOT_CLOSE};
    border: none;
    border-radius: 6px;
}}
QPushButton#TitleDotClose:hover {{
    background-color: {_DOT_CLOSE_HOVER};
}}
QPushButton#TitleDotMin {{
    background-color: {_DOT_MIN};
    border: none;
    border-radius: 6px;
}}
QPushButton#TitleDotMin:hover {{
    background-color: {_DOT_MIN_HOVER};
}}
QPushButton#TitleDotMax {{
    background-color: {_DOT_MAX};
    border: none;
    border-radius: 6px;
}}
QPushButton#TitleDotMax:hover {{
    background-color: {_DOT_MAX_HOVER};
}}
QLabel#StatusCapsule {{
    background-color: {capsule_bg};
    color: {capsule_text};
    border: {theme.HAIRLINE_WIDTH}px solid {capsule_border};
    border-radius: {theme.RADIUS_BTN}px;
    padding: 3px 10px;
    font-size: {theme.FS_BADGE}px;
    font-weight: 500;
}}
QPushButton#TitleAction {{
    border: none;
    background: transparent;
    border-radius: {theme.RADIUS_KBD}px;
}}
QPushButton#TitleAction:hover {{
    background-color: {hover};
}}
/* Windows 标准控制按钮：直角无边框、贴右缘；关闭键 hover 转系统红 */
QPushButton#WinBtnMin, QPushButton#WinBtnMax, QPushButton#WinBtnClose {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
}}
QPushButton#WinBtnMin:hover, QPushButton#WinBtnMax:hover {{
    background-color: {win_hover};
}}
QPushButton#WinBtnClose:hover {{
    background-color: {_WIN_BTN_CLOSE_HOVER_BG};
}}
"""

    def _relayout(self) -> None:
        """按当前尺寸绝对定位：标题居中，窗口控制按平台分侧，胶囊在其内侧靠右。"""
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        dot = 12
        gap = 8
        left = theme.SPACE_WIN

        if self._win_style:
            # Windows：从右缘往左依次放 关闭 / 最大化 / 最小化，
            # 于是从左到右是「最小化 → 最大化 → 关闭」，符合系统标准。
            ctrl_right = width
            for button in reversed(self._ctrl_buttons):
                ctrl_right -= _WIN_BTN_W
                button.setGeometry(ctrl_right, (height - _WIN_BTN_H) // 2,
                                   _WIN_BTN_W, _WIN_BTN_H)
            app_x = left
            # 状态胶囊 / action 按钮从控制按钮组左侧再留 8px 起排。
            right = ctrl_right - 8
        else:
            for index, button in enumerate(self._ctrl_buttons):
                button.setGeometry(left + index * (dot + gap),
                                   (height - dot) // 2, dot, dot)
            app_x = left + 3 * (dot + gap) + 4
            right = width - theme.SPACE_WIN

        if self._app_mark is not None:
            self._app_mark.setGeometry(app_x, (height - 20) // 2, 20, 20)

        self._lbl_title.setGeometry(0, 0, width, height)

        for button in reversed(self._action_buttons):
            right -= 24
            button.setGeometry(right, (height - 24) // 2, 24, 24)
            right -= 4

        # 按「有无文案」而非 isVisible() 判定：父窗口未 show 时 isVisible()
        # 恒为 False，会让胶囊保持默认几何跑到左上角（离屏预览踩过）。
        if self._status_text:
            hint = self._capsule.sizeHint()
            capsule_width = max(40, hint.width())
            capsule_height = max(20, hint.height())
            right -= capsule_width
            self._capsule.setGeometry(right, (height - capsule_height) // 2,
                                      capsule_width, capsule_height)

    # ------------------------------------------------------------------
    # 展示层 API
    # ------------------------------------------------------------------

    def set_title(self, text: str) -> None:
        """更新居中标题文案。"""
        self._title = text or ""
        self._lbl_title.setText(self._title)
        self._relayout()

    def set_status_text(self, text: str) -> None:
        """更新右侧状态胶囊文案；空字符串隐藏胶囊。"""
        self._status_text = text or ""
        self._capsule.setText(self._status_text)
        self._capsule.setVisible(bool(self._status_text))
        self._relayout()

    def set_dark(self, dark: bool) -> None:
        """切换浅 / 深外观：重设 QSS、胶囊属性、app 图标与 action 图标色。"""
        self._dark = bool(dark)
        self.setProperty("dark", "true" if self._dark else "false")
        self._capsule.setProperty("dark", "true" if self._dark else "false")
        self._app_mark.setPixmap(self._make_app_mark(self._dark))
        self._app_mark.setVisible(True)
        self.setStyleSheet(self._stylesheet())
        self.style().polish(self)
        self.style().polish(self._capsule)
        action_color = theme.DARK_TEXT if self._dark else theme.SECONDARY
        for button in self._action_buttons:
            kind = str(button.property("icon_kind") or "settings")
            button.setIcon(icons.create_line_icon(kind, action_color, 16))
        if self._win_style:
            glyph = self._glyph_color()
            for button in self._ctrl_buttons:
                button.set_normal_color(glyph)
        self._relayout()

    def refresh_status(self) -> None:
        """从 ``theme.get_engine_label()`` 同步状态胶囊文案（P1）。

        由窗口 ``on_app_state_changed()`` 触发。构造时传入的稿值
        （如 ``"● DeepSeek-V3 · 210ms 极速"``）会被保留，只把其中旧的
        引擎名替换为托盘后续转存的最新引擎名，不丢耗时 / 极速等后缀。
        """
        engine = theme.get_engine_label()
        text = self._status_text
        if not text:
            text = f"● {engine} · 就绪"
        elif self._last_engine and self._last_engine != engine and self._last_engine in text:
            text = text.replace(self._last_engine, engine, 1)
        self._last_engine = engine
        self.set_status_text(text)

    def set_actions(self, actions: list[tuple[str, object]]) -> None:
        """Q11 P1 预留：右侧最多补三枚小图标按钮，**不新增 Signal**。

        Args:
            actions: ``[(icon_kind, callable), ...]``；``callable`` 直接复用
                窗口既有的 ``request_snipping`` / ``request_history`` /
                ``request_settings`` 等 emit 方法，本组件不引入新信号。
                图标由 ``icons.create_line_icon`` 现画，避免字体缺字形。
        """
        for button in self._action_buttons:
            button.setParent(None)
            button.deleteLater()
        self._action_buttons.clear()

        action_color = theme.DARK_TEXT if self._dark else theme.SECONDARY
        for item in list(actions or [])[:3]:
            try:
                kind, callback = item
            except (TypeError, ValueError):
                continue
            button = QPushButton(self)
            button.setObjectName("TitleAction")
            kind_text = str(kind)
            button.setProperty("icon_kind", kind_text)
            button.setIcon(icons.create_line_icon(kind_text, action_color, 16))
            button.setIconSize(QSize(16, 16))
            button.setFixedSize(24, 24)
            button.setFlat(True)
            button.setCursor(Qt.PointingHandCursor)
            if callable(callback):
                # clicked 带 bool checked 参数；用无参包装，保证下游传入的
                # request_*.emit / 既有槽（无参）不会被误塞一个 bool。
                button.clicked.connect(lambda _checked=False, cb=callback: cb())
            button.show()
            self._action_buttons.append(button)
        self._relayout()

    # ------------------------------------------------------------------
    # 窗口动作（组件内部，不依赖 main.py）
    # ------------------------------------------------------------------

    def _resolve_window(self) -> Any:
        """取关联顶层窗口；对象已销毁时返回 ``None``。"""
        win = self._window if self._window is not None else self.window()
        if win is None:
            return None
        try:
            _ = win.isVisible()
        except Exception:
            # 窗口已被 C++ 侧销毁，或传入了非 QWidget 占位对象：静默跳过。
            return None
        return win

    def _on_close(self, _checked: bool = False) -> None:
        """红点：只 close() 隐藏窗口，绝不 QApplication.quit()。"""
        win = self._resolve_window()
        if win is not None and win is not self:
            win.close()
        self.closed.emit()

    def _on_minimize(self, _checked: bool = False) -> None:
        """黄点：最小化。"""
        win = self._resolve_window()
        if win is not None and win is not self:
            win.showMinimized()
        self.minimized.emit()

    def _refresh_max_glyph(self, maximized: bool | None = None) -> None:
        """Windows 风格：窗口已最大化时把 □ 换成还原符号（双层矩形）。"""
        if not self._win_style:
            return
        if maximized is None:
            win = self._resolve_window()
            maximized = bool(
                win is not None and win is not self and win.isMaximized()
            )
        self._btn_max.set_kind("restore" if maximized else "maximize")

    def _toggle_maximize(self, _checked: bool = False) -> None:
        """控制按钮 / 双击：最大化 ↔ 还原。"""
        win = self._resolve_window()
        maximized = False
        if win is not None and win is not self:
            if win.isMaximized():
                win.showNormal()
                maximized = False
            else:
                win.showMaximized()
                maximized = True
        self._refresh_max_glyph(maximized)
        self.maximizeToggled.emit(maximized)

    # ------------------------------------------------------------------
    # Qt 事件：拖拽与双击切最大化
    # ------------------------------------------------------------------

    def mousePressEvent(self, event: Any) -> None:
        """记录拖拽起点；点在控制按钮 / 胶囊 / action 上不启动拖拽。"""
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position().toPoint()
        if self._status_text and self._capsule.geometry().contains(pos):
            super().mousePressEvent(event)
            return
        for button in self._action_buttons:
            if button.geometry().contains(pos):
                super().mousePressEvent(event)
                return
        for button in self._ctrl_buttons:
            if button.geometry().contains(pos):
                super().mousePressEvent(event)
                return
        win = self._resolve_window()
        self._drag_origin = event.globalPosition().toPoint()
        self._drag_start_pos = win.pos() if (win is not None and win is not self) else None
        event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        """按住左键移动时整体移动关联窗口。"""
        if self._drag_origin is not None and (event.buttons() & Qt.LeftButton):
            win = self._resolve_window()
            if win is not None and win is not self and self._drag_start_pos is not None:
                delta = event.globalPosition().toPoint() - self._drag_origin
                win.move(self._drag_start_pos + delta)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        """松开左键清零拖拽状态。"""
        self._drag_origin = None
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:
        """双击空白处切最大化 / 还原。"""
        if event.button() != Qt.LeftButton:
            super().mouseDoubleClickEvent(event)
            return
        pos = event.position().toPoint()
        if self._status_text and self._capsule.geometry().contains(pos):
            super().mouseDoubleClickEvent(event)
            return
        for button in self._ctrl_buttons:
            if button.geometry().contains(pos):
                super().mouseDoubleClickEvent(event)
                return
        self._drag_origin = None
        self._drag_start_pos = None
        self._toggle_maximize()
        event.accept()

    def resizeEvent(self, event: Any) -> None:
        """尺寸变化后重排（标题居中、胶囊靠右）。"""
        super().resizeEvent(event)
        self._relayout()

    def showEvent(self, event: Any) -> None:
        """首次显示时再排一次，确保 sizeHint 已就绪并同步最大化符号。"""
        super().showEvent(event)
        self._refresh_max_glyph()
        self._relayout()
