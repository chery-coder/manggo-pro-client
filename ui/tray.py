"""
系统托盘展示层：只负责图标、菜单、提示与信号转发，不碰翻译与钩子逻辑。

T05 品牌化改版（PRD §4.8 / 施工图 T05-S1）：
- 菜单改白圆角卡 + 投影（``theme.build_tray_menu_stylesheet(mode)``）；
- 头部橙圆 M（QPainter 现画，色取 ``theme.WARM_ACCENT``）+「Manggo Pro」
  粗体 + 绿点「● 运行中」（随 ``set_enabled`` 刷新「运行中 / 已暂停」）；
- 9 项动作各带彩色线性图标 + 右对齐快捷键（沿用 ``Action.setText()``
  的 ``\\t`` 写法，``set_hotkeys()`` 仍能刷新文案，数据结构零改动）；
- 「✕ 退出应用」红字。

行为与信号：**9 个 Signal 全部零变更**（PRD 所称 8 个既有 +
``open_console_requested``）；``_on_tray_activated`` / macOS 双击合成 /
``_show_tray_menu`` / 非 Mac 挂原生上下文菜单，全部逐字保留。

Qt 坑（本机 PySide6 实测）：``QMenu::item[danger="true"]`` 作用在 QAction
动态属性上**不生效**，「QAction#objectName」同样不生效（见 theme.py
``build_tray_menu_stylesheet`` docstring 的预警）。故退出行改用
``QWidgetAction`` + QLabel 行内红字（``theme.DANGER``）兜底，公共 QSS
内仍不含橙色字面量。

S2：``__init__`` / ``set_engine_label()`` 各加一行
``theme.set_engine_label(label)``，把引擎展示名转存进 ``theme.APP_STATE``，
由 ``apply_theme`` / ``_notify_app_state`` 回调各窗口
``on_app_state_changed() → title_bar.refresh_status()``；MainWindow 构造
早于 tray 时 ``theme.get_engine_label()`` 缺省回退 ``"DeepSeek-V3"``。
"""
import os

from PySide6.QtCore import Signal, QObject, QTimer, Qt, QSize
from PySide6.QtGui import QCursor, QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from ui import icons, theme
from ui.icons import get_app_icon
from core.hotkeys import format_hotkey, normalize_hotkeys
from core.platform import IS_WINDOWS, IS_MAC, IS_LINUX

# 兼容旧导入：main.py 之前从这里取图标，现图标住在 ui/icons.py。
__all__ = ["TrayManager", "get_app_icon"]

# macOS 手动双击合成的判定间隔（毫秒）：第一次单击后这段时间内再
# 单击一次算双击；到点没等到就弹菜单。与系统双击间隔同量级。
_MAC_CLICK_MENU_DELAY_MS = 400

# 托盘稿面文案（含品牌头部共 10 行）；与 tools/fixtures/ui_fixtures.json
# 的 tray.brand.name + tray.items[*].text 逐字比对（check_style_contract.py）。
TRAY_BRAND_NAME = "Manggo Pro"
def _display_hotkey(combo: str) -> str:
    """K05：托盘组合键展示；macOS 用 Apple 符号（``Cmd+Shift+E`` -> ``⇧⌘E``），
    其他平台按稿面用空格排版（``Alt+M`` -> ``Alt M``）。

    ``core.hotkeys.DEFAULT_HOTKEYS`` / ``parse_hotkey`` / ``normalize_hotkeys``
    的数据仍是带加号的原值，这里只改菜单项的显示文本。
    """
    if IS_MAC:
        return format_hotkey(combo, mac_style=True)
    return combo.replace("+", " ")


TRAY_ITEM_TEXTS = (
    "桌面翻译工作台",
    "划选文本翻译",
    "截图 OCR 识别",
    "语音输入与听写",
    "历史记录 & 生词本",
    "暂停三次空格转译",
    "软件偏好设置…",
    "诊断控制台…",
    "退出应用",
)

# 图标色按稿：常规灰、划选绿、截图蓝、语音紫、退出红。
_ICON_TRANSLATE = theme.SECONDARY
_ICON_SPEAKER = theme.BRAND_GREEN
_ICON_FRAME = "#3B82F6"
_ICON_SPARKLE = "#8B5CF6"
_ICON_NEUTRAL = theme.SECONDARY
_ICON_EXIT = theme.DANGER


def _make_brand_mark(size: int = 28) -> QPixmap:
    """QPainter 现画橙圆 M（+ 绿叶片），色取 ``theme.WARM_ACCENT``。

    不用字体图标 / emoji：微软雅黑缺部分字形，实机会变方块。颜色来自
    theme 常量而非 QSS，故公共样式表内不含橙色字面量。
    """
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(theme.WARM_ACCENT))
    painter.drawEllipse(1, 2, size - 2, size - 4)
    leaf = max(5, int(size * 0.28))
    painter.setBrush(QColor(theme.BRAND_GREEN))
    painter.drawEllipse(size - leaf - 1, 0, leaf, int(leaf * 0.72))
    font = QFont("Arial", max(10, int(size * 0.50)))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "M")
    painter.end()
    return pixmap


class _TrayExitRow(QFrame):
    """红字退出行（QWidgetAction 默认控件）。

    ``QMenu::item[danger]`` / QAction objectName 选择器在本 Qt 版本不生效，
    故用 QLabel 行内红字；点击时发 ``activated``，由 TrayManager 触发既有
    ``exit_requested``。
    """

    activated = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TrayExitRow")
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 7, 18, 7)
        root.setSpacing(10)
        icon_label = QLabel(self)
        icon_label.setPixmap(icons.create_line_icon("exit", _ICON_EXIT, 16).pixmap(QSize(16, 16)))
        icon_label.setFixedSize(16, 16)
        root.addWidget(icon_label)
        text = QLabel(TRAY_ITEM_TEXTS[8], self)
        text.setObjectName("TrayExitText")
        text.setStyleSheet(
            f"color: {theme.DANGER}; font-size: {theme.FS_AUX}px; "
            "background: transparent; border: none;"
        )
        root.addWidget(text)
        root.addStretch(1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.activated.emit()
        super().mousePressEvent(event)


class TrayManager(QObject):
    open_main_requested = Signal()
    open_selection_requested = Signal()
    open_snipping_requested = Signal()
    open_voice_requested = Signal()
    open_history_requested = Signal()
    open_settings_requested = Signal()
    open_console_requested = Signal()
    toggle_triple_space_requested = Signal(bool)
    exit_requested = Signal()

    def __init__(self, initial_enabled: bool = True, engine_label: str = "内置极速通道", hotkeys=None, parent=None):
        super().__init__(parent)
        self.icon = get_app_icon()
        self.tray_icon = QSystemTrayIcon(self.icon, self)
        self.enabled = initial_enabled
        self.engine_label = engine_label
        # S2：把引擎展示名转存进 theme.APP_STATE（供状态胶囊读取）。
        theme.set_engine_label(engine_label)
        # 菜单里的热键文案以前写死（Alt+M/Q/W/Space），用户改了热键后
        # 菜单还显示旧的；现在跟配置走，配置变了就刷新（2026-10-28 review 小问题）。
        self._hotkeys = normalize_hotkeys(hotkeys)
        # macOS 双击合成用的计时器（见 _on_tray_activated）；其他平台不用。
        self._click_timer = None
        # macOS 托盘弹窗前记住的上一个外部前台应用 PID：点击「划选文本翻译」
        # 时用来把焦点还给原应用（如 Telegram），避免 Cmd+C 打在本进程上。
        self._last_external_pid = 0
        if IS_MAC:
            self._click_timer = QTimer(self)
            self._click_timer.setSingleShot(True)
            self._click_timer.timeout.connect(self._show_tray_menu)
        self._build_menu()
        self._refresh_status()
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()
        self.tray_icon.showMessage(
            "Manggo Pro 助手已就绪",
            "服务已在系统托盘运行中，双击图标打开设置。",
            QSystemTrayIcon.Information,
            3500,
        )
        # 主题切换后重刷托盘菜单样式（托盘是 QObject，也走弱引用注册表）。
        theme.register_theme_window(self)

    def _build_menu(self):
        menu = QMenu()
        menu.setObjectName("TrayMenu")
        menu.setStyleSheet(theme.build_tray_menu_stylesheet(theme.current_mode()))

        # ---- 品牌头部：橙圆 M +「Manggo Pro」+ 绿点状态 ----
        brand = QWidget(menu)
        brand.setObjectName("TrayBrand")
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(10, 8, 10, 6)
        brand_layout.setSpacing(10)
        mark = QLabel(brand)
        mark.setObjectName("TrayBrandMark")
        mark.setPixmap(_make_brand_mark(28))
        mark.setFixedSize(28, 28)
        brand_layout.addWidget(mark)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(2)
        name = QLabel(TRAY_BRAND_NAME, brand)
        name.setObjectName("TrayBrandName")
        brand_text.addWidget(name)
        self._brand_status = QLabel("● 运行中", brand)
        self._brand_status.setObjectName("TrayBrandStatus")
        brand_text.addWidget(self._brand_status)
        brand_layout.addLayout(brand_text, 1)
        brand_action = QWidgetAction(menu)
        brand_action.setDefaultWidget(brand)
        menu.addAction(brand_action)
        menu.addSeparator()

        # ---- 4 项热键动作：图标 + 彩色，文案仍用 \t 由 set_hotkeys 刷新 ----
        self.act_main = menu.addAction("")
        self.act_main.setIcon(icons.create_line_icon("translate", _ICON_TRANSLATE, 16))
        self.act_main.triggered.connect(self.open_main_requested.emit)

        self.act_sel = menu.addAction("")
        self.act_sel.setIcon(icons.create_line_icon("speaker", _ICON_SPEAKER, 16))
        self.act_sel.triggered.connect(self.open_selection_requested.emit)

        self.act_snip = menu.addAction("")
        self.act_snip.setIcon(icons.create_line_icon("frame", _ICON_FRAME, 16))
        self.act_snip.triggered.connect(self.open_snipping_requested.emit)

        self.act_voice = menu.addAction("")
        self.act_voice.setIcon(icons.create_line_icon("sparkle", _ICON_SPARKLE, 16))
        self.act_voice.triggered.connect(self.open_voice_requested.emit)
        self._apply_hotkey_texts()

        # Qt 把 QAction 文本里的 ``&`` 当助记符（会吞掉 & 并给下一字加下划线），
        # 显示层转义为 ``&&``；TRAY_ITEM_TEXTS 仍存稿面原文供夹具逐字比对。
        self.act_history = menu.addAction(TRAY_ITEM_TEXTS[4].replace("&", "&&"))
        self.act_history.setIcon(icons.create_line_icon("clock", _ICON_NEUTRAL, 16))
        self.act_history.triggered.connect(self.open_history_requested.emit)

        menu.addSeparator()

        # 旧状态行：实例与 _refresh_status() 的 setText 保持可用，
        # 但不在稿面重复显示（状态已在品牌头部）；隐藏不掉信号语义。
        self.act_status = menu.addAction("")
        self.act_status.setEnabled(False)
        self.act_status.setVisible(False)

        self.act_toggle = menu.addAction("")
        self.act_toggle.setIcon(icons.create_line_icon("pause", _ICON_NEUTRAL, 16))
        self.act_toggle.triggered.connect(self._on_toggle)

        act_settings = menu.addAction(TRAY_ITEM_TEXTS[6])
        act_settings.setIcon(icons.create_line_icon("settings", _ICON_NEUTRAL, 16))
        act_settings.triggered.connect(self.open_settings_requested.emit)

        act_console = menu.addAction(TRAY_ITEM_TEXTS[7])
        act_console.setIcon(icons.create_line_icon("terminal", _ICON_NEUTRAL, 16))
        act_console.triggered.connect(self.open_console_requested.emit)

        menu.addSeparator()

        # 退出：QWidgetAction + 行内红字（QMenu::item[danger] 属性选择器不生效）
        exit_row = _TrayExitRow(menu)
        self.act_exit = QWidgetAction(menu)
        self.act_exit.setDefaultWidget(exit_row)
        self.act_exit.setProperty("danger", "true")
        exit_row.activated.connect(self._on_exit_row_activated)
        self.act_exit.triggered.connect(self.exit_requested.emit)
        menu.addAction(self.act_exit)

        self._menu = menu
        if not IS_MAC:
            self.tray_icon.setContextMenu(menu)
        # macOS 不挂原生上下文菜单：挂上后单击被系统直接拿去弹菜单，
        # activated 信号根本不投递，双击更无从谈起（用户实测“双击
        # 打开设置”在 Mac 上无效）。Mac 上改由 _on_tray_activated
        # 手动弹菜单 + 合成双击。

    def _on_exit_row_activated(self):
        """退出行点击：先收菜单再触发既有 QAction.triggered 链路。"""
        self._menu.close()
        self.act_exit.trigger()

    def set_hotkeys(self, hotkeys):
        """配置里的热键变了，刷新菜单文案（不重建菜单）。"""
        self._hotkeys = normalize_hotkeys(hotkeys)
        self._apply_hotkey_texts()

    def _apply_hotkey_texts(self):
        hk = self._hotkeys
        # 文案与 TRAY_ITEM_TEXTS 同源：set_hotkeys() 只刷新 \t 后的快捷键，
        # 前半段文案不会与稿面/离屏夹具分叉（单一数据源，不改数据结构）。
        self.act_main.setText(f"{TRAY_ITEM_TEXTS[0]}\t{_display_hotkey(hk['workbench'])}")
        self.act_sel.setText(f"{TRAY_ITEM_TEXTS[1]}\t{_display_hotkey(hk['selection'])}")
        self.act_snip.setText(f"{TRAY_ITEM_TEXTS[2]}\t{_display_hotkey(hk['screenshot'])}")
        self.act_voice.setText(f"{TRAY_ITEM_TEXTS[3]}\t{_display_hotkey(hk['voice'])}")

    def _refresh_status(self):
        if not IS_WINDOWS and not IS_MAC and not IS_LINUX:
            # 非 Windows：钩子根本不存在，“已暂停”会误导（用户没暂停过，
            # 只是平台还没实现）；托盘只陈述平台状态，不给死开关。
            # 设置页的勾选是偏好，热键上线后即按此生效（见设置页附注）。
            self.act_status.setText("Manggo Pro · 热键暂不可用")
            self.act_toggle.setText("全局热键（Mac/Linux 开发中）")
            self.act_toggle.setEnabled(False)
            self._brand_status.setText("● 未启用")
            self.tray_icon.setToolTip(
                f"Manggo Pro Client\n快捷转译：当前平台暂不支持\n翻译通道：{self.engine_label}\n双击打开设置"
            )
            return
        state = "运行中" if self.enabled else "已暂停"
        self.act_status.setText(f"Manggo Pro · {state}")
        self.act_toggle.setText(
            TRAY_ITEM_TEXTS[5] if self.enabled else "启用三次空格转译"
        )
        self._brand_status.setText(f"● {state}")
        self.tray_icon.setToolTip(
            f"Manggo Pro Client\n快捷转译：{state}\n翻译通道：{self.engine_label}\n双击打开设置"
        )

    def set_enabled(self, enabled: bool):
        """仅刷新展示状态，不发 toggle 信号（供非 Windows 平台回拨用）。"""
        self.enabled = enabled
        self._refresh_status()

    def set_engine_label(self, engine_label: str):
        """配置变更时由 AppCoordinator 调用，只刷新展示，不改任何逻辑。"""
        self.engine_label = engine_label
        # S2：转存到 theme.APP_STATE，回调各窗口 on_app_state_changed()。
        theme.set_engine_label(engine_label)
        self._refresh_status()

    def on_theme_changed(self, mode: str) -> None:
        """主题切换后重刷托盘菜单样式表（浅深同源）。"""
        resolved = mode if mode in theme.PALETTES else "light"
        self._menu.setStyleSheet(theme.build_tray_menu_stylesheet(resolved))

    def _on_toggle(self):
        self.enabled = not self.enabled
        self._refresh_status()
        self.toggle_triple_space_requested.emit(self.enabled)

    def _remember_external_app(self):
        """macOS：在菜单抢走焦点前记下当前外部前台应用的 PID。"""
        if not IS_MAC:
            return
        try:
            from core.hook_macos import frontmost_app_info, top_external_window_pid

            my_pid = os.getpid()
            pid, _ = frontmost_app_info()
            if pid and pid != my_pid:
                self._last_external_pid = pid
            elif not self._last_external_pid:
                top_pid = top_external_window_pid(exclude_pid=my_pid)
                if top_pid:
                    self._last_external_pid = top_pid
        except Exception:
            pass

    def consume_last_external_pid(self) -> int:
        """取出并清空最近一次托盘点击前记录的外部应用 PID。"""
        pid = self._last_external_pid
        self._last_external_pid = 0
        return pid

    def _show_tray_menu(self):
        self._remember_external_app()
        geo = self.tray_icon.geometry()
        if geo.isValid() and not geo.isEmpty():
            self._menu.popup(geo.bottomLeft())
        else:
            self._menu.popup(QCursor.pos())

    def _on_tray_activated(self, reason):
        # 双击托盘图标打开设置：Windows/Linux 由系统直接投递
        # DoubleClick。macOS 不投递 DoubleClick（菜单栏图标的单击
        # 只弹菜单），在 Mac 上手动合成：第一次单击只起计时，间隔
        # 内再来一次算双击开设置，到点没等到就弹菜单——单击菜单
        # 因此慢一个双击间隔，这是同类托盘应用的通行取舍。
        if IS_MAC:
            self._remember_external_app()
        if reason == QSystemTrayIcon.DoubleClick:
            if self._click_timer is not None:
                self._click_timer.stop()
            self.open_settings_requested.emit()
            return
        if not IS_MAC:
            return
        if reason == QSystemTrayIcon.Context:
            self._show_tray_menu()
            return
        if reason != QSystemTrayIcon.Trigger:
            return
        if self._menu.isVisible():
            # 菜单开着时再点图标 = 关菜单（贴近原生切换行为），
            # 这次点击不算进双击合成。
            self._menu.close()
            if self._click_timer is not None:
                self._click_timer.stop()
            return
        if self._click_timer is not None and self._click_timer.isActive():
            self._click_timer.stop()
            self.open_settings_requested.emit()
            return
        if self._click_timer is not None:
            self._click_timer.start(_MAC_CLICK_MENU_DELAY_MS)
