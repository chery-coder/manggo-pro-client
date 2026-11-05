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
   ``#StatusCapsule`` / ``#TitleText`` / ``#TitleAction``），避免裸 border /
   padding 漏给子控件；右上角不再加 Windows 风格按钮。
"""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QPushButton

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


class CustomTitleBar(QFrame):
    """无边框窗口的等价标题栏：左三圆点 + 居中标题 + 右侧状态胶囊，整条可拖拽。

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
    ) -> None:
        """构造标题栏。

        Args:
            parent: 父控件（通常为窗口根 QWidget；单独构造时可传 ``None``）。
            title: 居中标题文案。
            status_text: 右侧状态胶囊文字，空则不显示胶囊。
            dark: 深色版（白标题 + 深绿胶囊底 + 浅色图标）。
            show_app_icon: 左侧橙圆 M 应用图标；深色版默认显示。
            window: 关联顶层窗口；缺省取 ``parent.window()``。
        """
        super().__init__(parent)
        self.setObjectName("CustomTitleBar")

        self._title: str = title or ""
        self._status_text: str = status_text or ""
        self._dark: bool = bool(dark)
        self._show_app_icon: bool = bool(show_app_icon)
        self._window: Any = window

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
    def _make_app_mark() -> QPixmap:
        """QPainter 现画 20px 橙圆 M（不用字体图标，避免缺字形）。"""
        pixmap = QPixmap(20, 20)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setBrush(QColor(theme.WARM_ACCENT))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(0, 0, 20, 20)
        font = QFont("Arial", 11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(pixmap.rect(), Qt.AlignCenter, "M")
        painter.end()
        return pixmap

    def _build_ui(self) -> None:
        """创建三圆点、可选 app 图标、居中标题与右侧状态胶囊（绝对定位）。"""
        self._btn_close = self._make_dot("TitleDotClose", "关闭", self._on_close)
        self._btn_min = self._make_dot("TitleDotMin", "最小化", self._on_minimize)
        self._btn_max = self._make_dot("TitleDotMax", "最大化 / 还原", self._toggle_maximize)

        self._app_mark = QLabel(self)
        self._app_mark.setObjectName("AppMark")
        self._app_mark.setPixmap(self._make_app_mark())
        self._app_mark.setFixedSize(20, 20)
        self._app_mark.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._app_mark.setVisible(self._show_app_icon or self._dark)

        self._lbl_title = QLabel(self._title, self)
        self._lbl_title.setObjectName("TitleText")
        self._lbl_title.setAlignment(Qt.AlignCenter)
        self._lbl_title.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        self._capsule = make_status_capsule(self._status_text, dark=self._dark, parent=self)
        self._capsule.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._capsule.setVisible(bool(self._status_text))

        # 标题铺满整条，必须压到最底层，否则会盖住圆点与胶囊。
        self._lbl_title.lower()
        for button in (self._btn_close, self._btn_min, self._btn_max):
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

    def _stylesheet(self) -> str:
        """组件自带 QSS：全部 objectName 限定，浅深由 palette 注入。"""
        palette = theme.PALETTES["dark" if self._dark else "light"]
        bg = palette["titlebar_bg"]
        border = palette["border"]
        text = palette["title_text"]
        capsule_bg = palette["capsule_bg"]
        capsule_text = palette["capsule_text"]
        hover = palette["surface_muted"]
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
    border-radius: {theme.RADIUS_PILL}px;
    padding: 4px 12px;
    font-size: {theme.FS_BADGE}px;
    font-weight: 600;
}}
QPushButton#TitleAction {{
    border: none;
    background: transparent;
    border-radius: {theme.RADIUS_KBD}px;
}}
QPushButton#TitleAction:hover {{
    background-color: {hover};
}}
"""

    def _relayout(self) -> None:
        """按当前尺寸绝对定位各元素：标题恒定居中，胶囊靠右。"""
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        dot = 12
        gap = 8
        left = theme.SPACE_WIN
        for index, button in enumerate((self._btn_close, self._btn_min, self._btn_max)):
            button.setGeometry(left + index * (dot + gap), (height - dot) // 2, dot, dot)

        app_x = left + 3 * (dot + gap) + 4
        if self._app_mark is not None:
            self._app_mark.setGeometry(app_x, (height - 20) // 2, 20, 20)

        self._lbl_title.setGeometry(0, 0, width, height)

        right = width - theme.SPACE_WIN
        for button in reversed(self._action_buttons):
            right -= 24
            button.setGeometry(right, (height - 24) // 2, 24, 24)
            right -= 4

        if self._capsule.isVisible():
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
        self._app_mark.setVisible(self._show_app_icon or self._dark)
        self.setStyleSheet(self._stylesheet())
        self.style().polish(self)
        self.style().polish(self._capsule)
        action_color = theme.DARK_TEXT if self._dark else theme.SECONDARY
        for button in self._action_buttons:
            kind = str(button.property("icon_kind") or "settings")
            button.setIcon(icons.create_line_icon(kind, action_color, 16))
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

    def _toggle_maximize(self, _checked: bool = False) -> None:
        """绿点 / 双击：最大化 ↔ 还原。"""
        win = self._resolve_window()
        maximized = False
        if win is not None and win is not self:
            if win.isMaximized():
                win.showNormal()
                maximized = False
            else:
                win.showMaximized()
                maximized = True
        self.maximizeToggled.emit(maximized)

    # ------------------------------------------------------------------
    # Qt 事件：拖拽与双击切最大化
    # ------------------------------------------------------------------

    def mousePressEvent(self, event: Any) -> None:
        """记录拖拽起点；点在圆点 / 胶囊 / action 上不启动拖拽。"""
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position().toPoint()
        if self._capsule.isVisible() and self._capsule.geometry().contains(pos):
            super().mousePressEvent(event)
            return
        for button in self._action_buttons:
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
        if self._capsule.isVisible() and self._capsule.geometry().contains(pos):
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
        """首次显示时再排一次，确保 sizeHint 已就绪。"""
        super().showEvent(event)
        self._relayout()
