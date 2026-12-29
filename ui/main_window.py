"""
Manggo Pro 独立桌面主翻译窗口（设计稿页 1 浅色 / 页 2 深色）。

展示层增量改造约定（下游 T03 / T05 请照此接线）：
- 业务方法 ``do_translate`` / ``_on_translate_done`` / ``keyPressEvent`` /
  ``_swap_lang`` / ``set_hotkeys`` / ``_SRC_MAP`` / ``_TGT_MAP`` 一字未改；
  四个旧按钮实例与全部 ``clicked`` 接线保留，仅 ``setVisible(False)``
  （``set_hotkeys()`` 里的 ``btn_snip.setText`` 因此仍安全）。
- 三窗口 flags 顺序硬要求：① macOS 去全屏按钮 → ② ``FramelessWindowHint``
  → ③ 保留 ``setWindowTitle``；**禁止加 ``Qt.Tool`` / ``Qt.SubWindow``**。
- 主题切换由 ``theme.register_theme_window(self)`` + ``on_theme_changed(mode)``
  驱动，入口在 T03 的「常规偏好」页；本文件不自建切换控件、不写任何配置、
  不 emit 业务信号。
- ``cmb_src`` / ``cmb_tgt`` 的 addItems 数量 / 顺序 / index 与
  ``currentIndex`` 默认值一字未动；``setItemText`` 只换展示层文案，
  ``_SRC_MAP`` / ``_TGT_MAP`` 语义零变化。
"""
from PySide6.QtCore import Qt, Signal, QSize, QEvent, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QPushButton, QComboBox, QFrame, QSplitter,
)
from PySide6.QtGui import QFont, QTextCursor, QPainter
import pyperclip

from core.platform import IS_MAC

from ui import theme
from ui.icons import create_swap_icon, create_line_icon
from ui.components import make_kbd, make_status_capsule, make_vocabulary_card
from ui.title_bar import CustomTitleBar

from core.tts import tts_player
from core.database import db

_WINDOW_TITLE = "Manggo Pro · 桌面翻译工作台"

# 语言条 / 栏头 / 胶囊的展示层文案：按稿面浅深两套。
# 只用于 setItemText / setText / setCurrentIndex，绝不触碰 addItems
# 与 _SRC_MAP / _TGT_MAP（索引 -> 语言码的业务映射一字未改）。
# tgt_index 是稿面默认的目标语言项：浅色「中文 (简体)」= index 2，
# 深色「English」= index 1；两者在 _TGT_MAP 里本来就是 zh-CN / en，
# 因此「显示」与「实际翻译目标」始终一致，不存在只改文案的假对齐。
_LANG_LABELS = {
    "light": {
        "src": ["自动检测", "中文 (简体)", "英语 (English)"],
        "tgt": ["自动检测 (目标)", "英语 (English)", "中文 (简体)"],
        "src_index": 0,
        "tgt_index": 0,
        "tgt_lang": "自动",
        "src_counter": "原文 · 准备输入",
        "capsule": "● DeepSeek-V3 · 就绪",
    },
    "dark": {
        "src": ["自动检测", "中文 (简体)", "英语 (English)"],
        "tgt": ["自动检测 (目标)", "英语 (English)", "中文 (简体)"],
        "src_index": 0,
        "tgt_index": 0,
        "tgt_lang": "自动",
        "src_counter": "原文 · 准备输入",
        "capsule": "● DeepSeek-V3 · 就绪",
    },
}

# 词汇卡静态稿面示例（P0 占位，不做词典 / AI 解析）。
_VOCAB_DATA = {
    "light": ("modularity", "/ˌmɒdʒ.ʊˈlær.ə.ti/", "n.", "模块化；组件化特性。"),
    "dark": ("reschedule", "/ˌriːˈʃedʒ.uːl/", "v.", "重新安排时间；改期。"),
}


def _aux_label(text: str, parent: QWidget, object_name: str) -> QLabel:
    """创建挂在 objectName 选择器上的辅助标签（避免裸样式漏给子控件）。"""
    label = QLabel(text, parent)
    label.setObjectName(object_name)
    return label


class MainWindow(QWidget):
    request_snipping = Signal()
    request_history = Signal()
    request_settings = Signal()

    def __init__(self, translator_mgr, hotkeys=None, parent=None):
        super().__init__(parent)
        if IS_MAC:
            # macOS：工具窗不需要全屏；全屏后原生标题栏隐藏，用户会觉得
            # “关不掉”（须悬停顶部或 Ctrl+Cmd+F 退出），故直接去掉全屏按钮。
            self.setWindowFlags(self.windowFlags() & ~Qt.WindowFullscreenButtonHint)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setWindowTitle(_WINDOW_TITLE)

        self.translator_mgr = translator_mgr
        self._translate_workers = []
        # 2026-11-12 用户反馈：完成一次翻译后失去焦点应自动隐藏工作台。
        # 标志位只在「最近一次翻译成功完成、且用户尚未开始新一轮编辑」时
        # 为真；翻译中 / 编辑原文都会复位，见 do_translate / _on_source_edited。
        self._auto_hide_after_result = False
        self.resize(1120, 760)
        self.setMinimumWidth(900)

        # 热键先在 __init__ 里归一化好存在 self._hotkeys，_init_ui 只读它：
        # _init_ui 没有 hotkeys 参数，直接引用会 NameError。
        from core.hotkeys import format_hotkey as _format_hotkey
        from core.hotkeys import normalize_hotkeys as _normalize_hotkeys
        self._hotkeys = _normalize_hotkeys(hotkeys)
        self._display_hotkey = lambda combo: _format_hotkey(combo, mac_style=IS_MAC)

        self._mode = theme.current_mode()
        self.title_bar = CustomTitleBar(
            self, _WINDOW_TITLE,
            status_text=_LANG_LABELS[self._mode]["capsule"],
            dark=(self._mode == "dark"),
            window=self,
        )
        self._apply_window_stylesheet(self._mode)
        self._init_ui()
        self._apply_dark_readability(self._mode)
        self._apply_language_labels(self._mode)
        self._apply_vocabulary(self._mode)
        self._apply_icon_colors(self._mode)
        self._setup_default_language()
        theme.register_theme_window(self)
        theme.enable_window_shadow(self)

    # ------------------------------------------------------------------
    # 样式：公共骨架 + 本窗口独有的 objectName 规则（浅深同源）
    # ------------------------------------------------------------------

    @staticmethod
    def _extra_stylesheet(mode: str) -> str:
        """本窗口独有的 objectName 限定规则。

        所有容器边框 / 圆角都由 objectName 选择器限定，绝不裸写属性，
        避免漏给子控件（见施工图 §6.6）。
        """
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        return f"""
QWidget#MainWindowBody {{
    background: transparent;
    border: none;
}}
QFrame#MainWindowStatusBar {{
    background-color: {P['statusbar_bg']};
    border-top: {theme.HAIRLINE_WIDTH}px solid {P['border']};
}}
QFrame#VocabularyHost {{
    background: transparent;
    border: none;
}}
QSplitter#EditorSplitter::handle:horizontal {{
    background-color: {P['splitter']};
    width: {theme.HAIRLINE_WIDTH}px;
    border: none;
}}
QPushButton#HeaderIconBtn {{
    border: none;
    background: transparent;
    border-radius: {theme.RADIUS_BTN}px;
}}
QPushButton#HeaderIconBtn:hover {{
    background-color: {P['surface_muted']};
}}
QLabel#WorkspaceTag {{
    color: {P['muted']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QLabel#TgtLangGreen {{
    color: {P['ink']};
    font-size: {theme.FS_HEAD}px;
    font-weight: 600;
    background: transparent;
}}
QLabel#PolishBadge {{
    color: {P['secondary']};
    background-color: {P['surface_muted']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['border']};
    border-radius: {theme.RADIUS_BTN}px;
    padding: 2px 8px;
    font-size: {theme.FS_BADGE}px;
}}
QLabel#StatusBarText {{
    color: {P['muted']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
"""

    def _apply_window_stylesheet(self, mode: str) -> None:
        """重设窗口样式表；QComboBox 被接管后必须拼下拉箭头规则。"""
        self.setStyleSheet(
            theme.build_window_stylesheet(mode)
            + self._extra_stylesheet(mode)
            + theme.combo_arrow_stylesheet()
        )

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(1, 1, 1, 1)
        main_layout.setSpacing(0)
        # 根布局第 0 行：自绘标题栏（无边框窗口的等价拖拽/最小化/关闭）。
        main_layout.addWidget(self.title_bar, 0)

        # 旧顶部按钮行：实例与 clicked 接线全部保留，仅隐藏（Q11 默认
        # 入口由托盘承担）；set_hotkeys() 的 btn_snip.setText 仍安全。
        self.btn_snip = QPushButton(
            f"截图翻译 · {self._display_hotkey(self._hotkeys['screenshot'])}", self
        )
        self.btn_snip.setProperty("class", "SecondaryBtn")
        self.btn_snip.clicked.connect(self.request_snipping.emit)
        self.btn_history = QPushButton("历史 & 生词本", self)
        self.btn_history.setProperty("class", "SecondaryBtn")
        self.btn_history.clicked.connect(self.request_history.emit)
        self.btn_cfg = QPushButton("设置", self)
        self.btn_cfg.setProperty("class", "SecondaryBtn")
        self.btn_cfg.clicked.connect(self.request_settings.emit)
        for button in (self.btn_snip, self.btn_history, self.btn_cfg):
            button.setVisible(False)

        body = QWidget(self)
        body.setObjectName("MainWindowBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(
            theme.SPACE_WIN, theme.SPACE_CTRL, theme.SPACE_WIN, theme.SPACE_CTRL
        )
        body_layout.setSpacing(theme.SPACE_CTRL)

        # 1. 语言条：前置 QPainter 图标 + 下拉（3 项数量/顺序/index 不变）
        lang_bar = QHBoxLayout()
        lang_bar.setSpacing(theme.SPACE_CTRL)

        self._lbl_src_icon = QLabel(body)
        self._lbl_src_icon.setPixmap(
            create_line_icon("globe", theme.SECONDARY, 16).pixmap(QSize(16, 16))
        )
        self._lbl_src_icon.setFixedSize(16, 16)
        lang_bar.addWidget(self._lbl_src_icon)

        self.cmb_src = QComboBox(body)
        self.cmb_src.addItems(["自动检测", "中文 (简体)", "英语 (English)"])
        # T04：前 3 项文案 / index / _SRC_MAP 前 3 项逐字不变，只追加 6 种语言。
        self.cmb_src.addItems(["日本語", "한국어", "Français", "Deutsch", "Español", "Русский"])
        lang_bar.addWidget(self.cmb_src)

        btn_swap = QPushButton(body)
        btn_swap.setProperty("class", "SecondaryBtn")
        btn_swap.setToolTip("交换语言")
        btn_swap.setIcon(create_swap_icon(theme.SECONDARY))
        btn_swap.setIconSize(QSize(16, 16))
        btn_swap.setFixedSize(36, 32)
        btn_swap.clicked.connect(self._swap_lang)
        lang_bar.addWidget(btn_swap)

        self._lbl_tgt_icon = QLabel(body)
        self._lbl_tgt_icon.setPixmap(
            create_line_icon("translate", theme.SECONDARY, 16).pixmap(QSize(16, 16))
        )
        self._lbl_tgt_icon.setFixedSize(16, 16)
        lang_bar.addWidget(self._lbl_tgt_icon)

        self.cmb_tgt = QComboBox(body)
        self.cmb_tgt.addItems(["自动检测 (目标)", "英语 (English)", "中文 (简体)"])
        # T04：同样只追加，原 3 项与 _TGT_MAP 前 3 项保持逐字一致。
        self.cmb_tgt.addItems(["日本語", "한국어", "Français", "Deutsch", "Español", "Русский"])
        lang_bar.addWidget(self.cmb_tgt)

        # T04：润色模式开关（checkable），不改动 do_translate 的业务语义。
        self.btn_polish_mode = QPushButton("润色模式", body)
        self.btn_polish_mode.setCheckable(True)
        self.btn_polish_mode.setToolTip("仅大模型通道可用；展示词级修改点")
        self.btn_polish_mode.setFixedHeight(28)
        lang_bar.addWidget(self.btn_polish_mode)

        lang_bar.addStretch(1)
        self._lbl_flow = make_status_capsule("通用流畅", parent=body)
        lang_bar.addWidget(self._lbl_flow)

        self.btn_bar_snip = QPushButton(body)
        self.btn_bar_snip.setObjectName("HeaderIconBtn")
        self.btn_bar_snip.setIcon(create_line_icon("frame", theme.SECONDARY, 14))
        self.btn_bar_snip.setIconSize(QSize(14, 14))
        self.btn_bar_snip.setFixedSize(28, 28)
        self.btn_bar_snip.setToolTip(
            f"截图翻译 ({self._display_hotkey(self._hotkeys.get('screenshot', 'Alt+W'))})"
        )
        self.btn_bar_snip.setCursor(Qt.PointingHandCursor)
        self.btn_bar_snip.clicked.connect(self.request_snipping.emit)
        lang_bar.addWidget(self.btn_bar_snip)

        self.btn_bar_history = QPushButton(body)
        self.btn_bar_history.setObjectName("HeaderIconBtn")
        self.btn_bar_history.setIcon(create_line_icon("book", theme.SECONDARY, 14))
        self.btn_bar_history.setIconSize(QSize(14, 14))
        self.btn_bar_history.setFixedSize(28, 28)
        self.btn_bar_history.setToolTip("历史记录与生词本")
        self.btn_bar_history.setCursor(Qt.PointingHandCursor)
        self.btn_bar_history.clicked.connect(self.request_history.emit)
        lang_bar.addWidget(self.btn_bar_history)

        self.btn_bar_settings = QPushButton(body)
        self.btn_bar_settings.setObjectName("HeaderIconBtn")
        self.btn_bar_settings.setIcon(create_line_icon("settings", theme.SECONDARY, 14))
        self.btn_bar_settings.setIconSize(QSize(14, 14))
        self.btn_bar_settings.setFixedSize(28, 28)
        self.btn_bar_settings.setToolTip("偏好设置")
        self.btn_bar_settings.setCursor(Qt.PointingHandCursor)
        self.btn_bar_settings.clicked.connect(self.request_settings.emit)
        lang_bar.addWidget(self.btn_bar_settings)

        # 主操作「立即翻译」按钮置于底栏右侧（macOS 显示 ⌘ ↵，Windows 显示 Ctrl + Enter）
        _submit_hint = "⌘ ↵" if IS_MAC else "Ctrl+Enter"
        self.btn_translate = QPushButton(f"立即翻译  {_submit_hint}", body)
        self.btn_translate.setProperty("class", "PrimaryBtn")
        self.btn_translate.setFixedHeight(30)
        self.btn_translate.setCursor(Qt.PointingHandCursor)
        self.btn_translate.clicked.connect(self.do_translate)
        body_layout.addLayout(lang_bar)

        # 2. 双栏编辑区：QSplitter 的 handle 由公共 QSS 画 1px 竖线
        #    （QSplitter::handle:horizontal，选择器限定、非容器裸样式）。
        splitter = QSplitter(Qt.Horizontal, body)
        # K13：公共 QSS 的 QSplitter::handle 用 hairline 色，白底上几乎看不见；
        # 这里用 objectName 限定，把中缝换成略深的次级文字色，仍是 1px 细线。
        splitter.setObjectName("EditorSplitter")
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)

        left_panel = QFrame(body)
        left_panel.setObjectName("SourcePane")
        l_layout = QVBoxLayout(left_panel)
        l_layout.setContentsMargins(0, 0, theme.SPACE_CTRL, 0)
        l_layout.setSpacing(theme.SPACE_CTRL)

        h_left_tools = QHBoxLayout()
        self.lbl_src_tag = _aux_label("原文 · 准备输入", left_panel, "WorkspaceTag")
        h_left_tools.addWidget(self.lbl_src_tag)
        h_left_tools.addStretch(1)

        self.btn_speak_src = QPushButton(left_panel)
        self.btn_speak_src.setObjectName("HeaderIconBtn")
        self.btn_speak_src.setIcon(create_line_icon("speaker", theme.SECONDARY, 16))
        self.btn_speak_src.setIconSize(QSize(16, 16))
        self.btn_speak_src.setFixedSize(26, 26)
        self.btn_speak_src.setToolTip("朗读原文")
        self.btn_speak_src.clicked.connect(
            lambda: tts_player.speak(self.txt_source.toPlainText())
        )
        h_left_tools.addWidget(self.btn_speak_src)

        self.btn_clear = QPushButton(left_panel)
        self.btn_clear.setObjectName("HeaderIconBtn")
        self.btn_clear.setIcon(create_line_icon("trash", theme.SECONDARY, 16))
        self.btn_clear.setIconSize(QSize(16, 16))
        self.btn_clear.setFixedSize(26, 26)
        self.btn_clear.setToolTip("清空原文")
        self.btn_clear.clicked.connect(lambda: self.txt_source.clear())
        h_left_tools.addWidget(self.btn_clear)
        l_layout.addLayout(h_left_tools)

        self.txt_source = _WordPickTextEdit(left_panel)
        self.txt_source.setFont(QFont(theme.UI_FONT_NAME, theme.FS_BODY))
        self.txt_source.setPlaceholderText("在此输入要翻译的文字")
        self.txt_source.document().setDocumentMargin(8)
        # T04：双击取词（B 取词入口），不改 do_translate / keyPressEvent 语义。
        self.txt_source.word_picked.connect(self._on_word_picked)
        # 用户开始改写原文即视为新一轮工作：失去焦点不再自动隐藏，
        # 直到下一次翻译成功完成（见 changeEvent / _on_translate_done）。
        self.txt_source.textChanged.connect(self._on_source_edited)
        l_layout.addWidget(self.txt_source, 1)
        splitter.addWidget(left_panel)

        # 右侧译文面板
        right_panel = QFrame(body)
        right_panel.setObjectName("TargetPane")
        r_layout = QVBoxLayout(right_panel)
        # 1.0.49 实机修复：左缘固定留 4px gutter，避免「译文结果」标签
        # 紧贴分隔缝看起来像被裁掉一块（tests/test_main_window_style.py 守卫）。
        r_layout.setContentsMargins(4, 0, 0, 0)
        r_layout.setSpacing(theme.SPACE_CTRL)

        h_right_tools = QHBoxLayout()
        self.lbl_target_tag = _aux_label("译文结果 · ", right_panel, "WorkspaceTag")
        h_right_tools.addWidget(self.lbl_target_tag)
        self.lbl_tgt_lang = _aux_label("自动", right_panel, "TgtLangGreen")
        h_right_tools.addWidget(self.lbl_tgt_lang)
        h_right_tools.addStretch(1)
        # 右栏朗读/复制按钮：实例与接线保留，使用精密矢量图标与反馈
        self.btn_speak_tgt = QPushButton(right_panel)
        self.btn_speak_tgt.setObjectName("HeaderIconBtn")
        self.btn_speak_tgt.setIcon(create_line_icon("speaker", theme.SECONDARY, 14))
        self.btn_speak_tgt.setIconSize(QSize(14, 14))
        self.btn_speak_tgt.setFixedSize(26, 26)
        self.btn_speak_tgt.setToolTip("朗读译文")
        self.btn_speak_tgt.setCursor(Qt.PointingHandCursor)
        self.btn_speak_tgt.clicked.connect(self._on_speak_target)
        h_right_tools.addWidget(self.btn_speak_tgt)

        self.btn_copy_tgt = QPushButton(right_panel)
        self.btn_copy_tgt.setObjectName("HeaderIconBtn")
        self.btn_copy_tgt.setIcon(create_line_icon("copy", theme.SECONDARY, 14))
        self.btn_copy_tgt.setIconSize(QSize(14, 14))
        self.btn_copy_tgt.setFixedSize(26, 26)
        self.btn_copy_tgt.setToolTip("复制译文")
        self.btn_copy_tgt.setCursor(Qt.PointingHandCursor)
        self.btn_copy_tgt.clicked.connect(self._on_copy_target)
        h_right_tools.addWidget(self.btn_copy_tgt)
        r_layout.addLayout(h_right_tools)

        self.txt_target = QTextEdit(right_panel)
        self.txt_target.setFont(QFont(theme.UI_FONT_NAME, theme.FS_BODY))
        self.txt_target.setReadOnly(True)
        self.txt_target.document().setDocumentMargin(8)
        # 不再写 background: SURFACE_MUTED 灰底；白底由公共 QSS 按 mode 注入。
        r_layout.addWidget(self.txt_target, 1)

        # 译文风格标注（去 AI 闪星装饰，保留实例属性兼容旧引用）
        polish_bar = QHBoxLayout()
        self._lbl_polish_icon = QLabel(right_panel)
        self._lbl_polish_icon.setFixedSize(0, 0)
        self._lbl_polish_icon.setVisible(False)
        self.lbl_polish = _aux_label("流畅润色", right_panel, "PolishBadge")
        polish_bar.addWidget(self.lbl_polish)
        polish_bar.addStretch(1)
        r_layout.addLayout(polish_bar)

        # 词汇卡宿主：独立 QWidget，切换主题时只重建这里，不干扰
        # txt_target.setPlainText() 与 _on_translate_done() 业务链路。
        self._vocab_host = QFrame(right_panel)
        self._vocab_host.setObjectName("VocabularyHost")
        self._vocab_layout = QVBoxLayout(self._vocab_host)
        self._vocab_layout.setContentsMargins(0, 0, 0, 0)
        self._vocab_layout.setSpacing(0)
        self._vocab_host.setVisible(False)
        r_layout.addWidget(self._vocab_host, 0)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        body_layout.addWidget(splitter, 1)
        main_layout.addWidget(body, 1)

        # 3. 底部状态栏：实体键帽快捷键（按平台展示 ⌘ ↵ / Ctrl Enter）+ 主操作按钮
        status_bar = QFrame(self)
        status_bar.setObjectName("MainWindowStatusBar")
        status_bar.setFixedHeight(44)
        sb_layout = QHBoxLayout(status_bar)
        sb_layout.setContentsMargins(theme.SPACE_WIN, 0, theme.SPACE_WIN, 0)
        sb_layout.setSpacing(6)
        sb_layout.addWidget(_aux_label("任意输入框连按", status_bar, "StatusBarText"))
        sb_layout.addWidget(make_kbd("Space ×3", parent=status_bar))
        sb_layout.addWidget(_aux_label("就地转译", status_bar, "StatusBarText"))
        sb_layout.addSpacing(theme.SPACE_SECTION)
        sb_layout.addWidget(_aux_label("提交翻译", status_bar, "StatusBarText"))
        if IS_MAC:
            sb_layout.addWidget(make_kbd("⌘", parent=status_bar))
            sb_layout.addWidget(make_kbd("↵", parent=status_bar))
        else:
            sb_layout.addWidget(make_kbd("Ctrl", parent=status_bar))
            sb_layout.addWidget(make_kbd("Enter", parent=status_bar))
        sb_layout.addStretch(1)
        self.btn_translate.setParent(status_bar)
        sb_layout.addWidget(self.btn_translate)
        main_layout.addWidget(status_bar, 0)

    # ------------------------------------------------------------------
    # 展示层状态切换（浅深完全同构，只换配色与稿面文案）
    # ------------------------------------------------------------------

    def _apply_language_labels(self, mode: str) -> None:
        """只改显示文案：addItems 数量/顺序/index 与业务映射全部不动。"""
        labels = _LANG_LABELS.get(mode, _LANG_LABELS["light"])
        for index, text in enumerate(labels["src"]):
            self.cmb_src.setItemText(index, text)
        for index, text in enumerate(labels["tgt"]):
            self.cmb_tgt.setItemText(index, text)
        self._update_src_counter()
        self._update_tgt_lang_label()

    def _update_src_counter(self) -> None:
        text = self.txt_source.toPlainText().strip() if hasattr(self, "txt_source") else ""
        if text:
            self.lbl_src_tag.setText(f"原文 · {len(text)} 字符")
        else:
            self.lbl_src_tag.setText("原文 · 准备输入")

    def _update_tgt_lang_label(self) -> None:
        if not hasattr(self, "cmb_tgt") or not hasattr(self, "lbl_tgt_lang"):
            return
        idx = self.cmb_tgt.currentIndex()
        if idx == 0:
            self.lbl_tgt_lang.setText("自动")
        else:
            self.lbl_tgt_lang.setText(self.cmb_tgt.currentText().split(" (")[0])

    def _setup_default_language(self) -> None:
        """将源/目标语言默认对齐为自动检测，并记住用户是否手动选过语言。"""
        self._lang_touched = False
        self._setting_default_lang = False
        self.cmb_src.currentIndexChanged.connect(self._on_lang_index_changed)
        self.cmb_tgt.currentIndexChanged.connect(self._on_lang_index_changed)
        self._apply_default_language(self._mode)

    def _on_lang_index_changed(self, *_args) -> None:
        """用户真的动了语言下拉才记标记；程序设置默认值时不记。"""
        if not getattr(self, "_setting_default_lang", False):
            self._lang_touched = True
        self._update_tgt_lang_label()

    def _apply_default_language(self, mode: str) -> None:
        """浅色默认「中文 (简体)」(index 2 / zh-CN)，深色默认「English」(index 1 / en)。

        稿面页 1 / 页 2 的默认方向本来就不同；用户手动选过语言后，主题切换
        不再覆盖其选择。索引与 _TGT_MAP 语义天然一致，不是只改文案的假对齐。
        """
        if getattr(self, "_lang_touched", False):
            return
        labels = _LANG_LABELS.get(mode, _LANG_LABELS["light"])
        self._setting_default_lang = True
        try:
            self.cmb_src.setCurrentIndex(labels["src_index"])
            self.cmb_tgt.setCurrentIndex(labels["tgt_index"])
        finally:
            self._setting_default_lang = False

    def _apply_icon_colors(self, mode: str) -> None:
        """按当前 palette 重设 QPainter 图标颜色（图标不受样式表控制）。"""
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        color = P["secondary"]
        self.btn_speak_src.setIcon(create_line_icon("speaker", color, 16))
        self.btn_clear.setIcon(create_line_icon("trash", color, 16))
        self._lbl_src_icon.setPixmap(
            create_line_icon("globe", color, 16).pixmap(QSize(16, 16))
        )
        self._lbl_tgt_icon.setPixmap(
            create_line_icon("translate", color, 16).pixmap(QSize(16, 16))
        )
        self._lbl_polish_icon.setPixmap(
            create_line_icon("sparkle", P["brand_green"], 14).pixmap(QSize(14, 14))
        )

    def _apply_vocabulary(self, mode: str) -> None:
        """不在生产窗口塞静态示例词卡；仅在取词或润色 diff 有内容时显示宿主。"""
        has_real_content = bool(
            getattr(self, "lbl_word_diff", None) and self.lbl_word_diff.isVisible()
        )
        self._vocab_host.setVisible(has_real_content)

    def on_theme_changed(self, mode: str) -> None:
        """主题切换回调：重设样式表 + 标题栏 + 稿面文案/图标 + 词汇卡 + polish。"""
        resolved = mode if mode in theme.PALETTES else "light"
        self._mode = resolved
        self._apply_window_stylesheet(resolved)
        self.title_bar.set_dark(resolved == "dark")
        self.title_bar.set_status_text(_LANG_LABELS[resolved]["capsule"])
        self._apply_language_labels(resolved)
        self._apply_default_language(resolved)
        self._apply_icon_colors(resolved)
        self._apply_vocabulary(resolved)
        self._apply_dark_readability(resolved)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isMaximized():
            painter = QPainter(self)
            border_color = theme.window_border_color(getattr(self, "_mode", "light"))
            painter.setPen(border_color)
            painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

    def _apply_dark_readability(self, mode: str) -> None:
        """K03/K04 深色专用可读性覆写；浅色清空行内样式交还公共 QSS。

        K03 ``_extra_stylesheet`` 的 ``QLabel#PolishBadge`` 用
        ``brand_green_deep`` 字 + ``brand_green_soft`` 底；深色下两者都是
        暗绿（实测文字 #174D2F / 底 #193029，WCAG 约 1.4:1），文字几乎
        不可读。这里仅在 dark 下把字色换成 ``brand_green_border`` 浅绿，
        底色仍是稿面的深绿胶囊，浅色分支完全不介入。

        K04 公共 QSS 的 ``QTextEdit`` 用 ``editor_bg``（深色 #232531），而
        窗口底是 ``surface``（#1B1C26），整块内容区形成硬边矩形。深色下把
        左右两栏编辑区底色统一为 ``surface``；浅色下 ``editor_bg`` 与
        ``surface`` 同为 #FFFFFF，清空行内样式即保持原样不动。

        ``txt_target`` 的 objectName / setReadOnly(True) / setPlainText()
        与 ``db.add_record`` 链路一行未改。
        """
        if mode != "dark":
            self.lbl_polish.setStyleSheet("")
            self.txt_source.setStyleSheet("")
            self.txt_target.setStyleSheet("")
            return
        P = theme.PALETTES["dark"]
        self.lbl_polish.setStyleSheet(
            f"color: {P['secondary']}; "
            f"background-color: {P['surface_muted']}; "
            f"border: 1px solid {P['border']}; "
            f"border-radius: {theme.RADIUS_BTN}px; "
            f"padding: 2px 8px; font-size: {theme.FS_BADGE}px;"
        )
        editor_sheet = (
            f"background-color: {P['surface']}; border: none; "
            f"color: {P['editor_text']}; font-size: {theme.FS_BODY}px;"
        )
        self.txt_source.setStyleSheet(editor_sheet)
        self.txt_target.setStyleSheet(editor_sheet)

    def on_app_state_changed(self) -> None:
        """应用状态变化回调：引擎名由托盘转存后刷新标题栏状态胶囊。"""
        self.title_bar.refresh_status()

    # ------------------------------------------------------------------
    # 以下业务方法除 2026-11-12 的两处一行标志位（见 do_translate /
    # _on_translate_done）外一字未改（T02 硬约束）
    # ------------------------------------------------------------------

    def _swap_lang(self):
        curr_src = self.cmb_src.currentIndex()
        curr_tgt = self.cmb_tgt.currentIndex()
        src_code = self._SRC_MAP.get(curr_src, "auto")
        tgt_code = self._TGT_MAP.get(curr_tgt, "auto")
        if src_code == "auto" or tgt_code == "auto":
            return
        src_by_code = {code: idx for idx, code in self._SRC_MAP.items()}
        tgt_by_code = {code: idx for idx, code in self._TGT_MAP.items()}
        new_src = src_by_code.get(tgt_code)
        new_tgt = tgt_by_code.get(src_code)
        if new_src is not None and new_tgt is not None:
            self.cmb_src.setCurrentIndex(new_src)
            self.cmb_tgt.setCurrentIndex(new_tgt)

    # 下拉框索引 -> 翻译器语言码（2026-10-28 review：以前 do_translate
    # 根本不读这两个框，选了等于没选）。
    # T04：原 3 项逐字不变，只追加 index 3..8 的 6 种语言（§6.2）。
    _SRC_MAP = {0: "auto", 1: "zh-CN", 2: "en", 3: "ja", 4: "ko", 5: "fr", 6: "de", 7: "es", 8: "ru"}
    _TGT_MAP = {0: "auto", 1: "en", 2: "zh-CN", 3: "ja", 4: "ko", 5: "fr", 6: "de", 7: "es", 8: "ru"}

    def set_hotkeys(self, hotkeys):
        """配置里的热键变了，刷新截图按钮文案。"""
        from core.hotkeys import format_hotkey as _format_hotkey
        from core.hotkeys import normalize_hotkeys as _normalize_hotkeys
        self._hotkeys = _normalize_hotkeys(hotkeys)
        self._display_hotkey = lambda combo: _format_hotkey(combo, mac_style=IS_MAC)
        self.btn_snip.setText(
            f"截图翻译 · {self._display_hotkey(self._hotkeys['screenshot'])}"
        )
        if hasattr(self, "btn_bar_snip"):
            self.btn_bar_snip.setToolTip(
                f"截图翻译 ({self._display_hotkey(self._hotkeys['screenshot'])})"
            )

    def _on_copy_target(self):
        text = self.txt_target.toPlainText().strip()
        if text:
            pyperclip.copy(text)
            self.btn_copy_tgt.setIcon(create_line_icon("check", theme.BRAND_GREEN, 14))
            QTimer.singleShot(1200, lambda: self.btn_copy_tgt.setIcon(
                create_line_icon("copy", theme.SECONDARY, 14)
            ))

    def _on_speak_target(self):
        text = self.txt_target.toPlainText().strip()
        if text:
            self.btn_speak_tgt.setIcon(create_line_icon("speaker", theme.BRAND_GREEN, 14))
            tts_player.speak(text, on_done=lambda: self.btn_speak_tgt.setIcon(
                create_line_icon("speaker", theme.SECONDARY, 14)
            ))

    def do_translate(self):
        src_text = self.txt_source.toPlainText().strip()
        if not src_text:
            return

        src_lang = self._SRC_MAP.get(self.cmb_src.currentIndex(), "auto")
        tgt_lang = self._TGT_MAP.get(self.cmb_tgt.currentIndex(), "auto")
        if src_lang != "auto" and src_lang == tgt_lang:
            self.txt_target.setPlainText("源语言与目标语言相同，无需翻译。")
            return
        if src_lang == "auto" and tgt_lang in ("zh-CN", "zh"):
            from core.translator import is_predominantly_chinese
            if is_predominantly_chinese(src_text):
                self.txt_target.setPlainText(
                    "原文为中文且目标语言也是中文；请将目标语言切换为「自动检测 (目标)」或「英语 (English)」。"
                )
                return

        # 翻译放后台线程：离线回退时主窗口不再冻住。
        from ui.translate_worker import start_translate

        self.btn_translate.setEnabled(False)
        self.txt_target.setPlainText("翻译中…")
        self._pending_langs = (src_lang, tgt_lang)
        self._stream_chunks = []
        # 翻译进行中不启用「失焦自动隐藏」，完成后才置位。
        self._auto_hide_after_result = False
        cfg = getattr(self.translator_mgr, "config", None) or {}
        use_stream = (
            cfg.get("engine") == "llm"
            and bool(cfg.get("llm_stream_enabled", True))
            and hasattr(self.translator_mgr, "translate_with_meta")
        )
        if use_stream:
            start_translate(
                self, self._translate_workers,
                lambda t, cb: self.translator_mgr.translate_with_meta(
                    t, src_lang, tgt_lang, on_delta=cb
                ).text,
                src_text, self._on_translate_done,
                on_delta_slot=self._on_translate_delta,
            )
        else:
            start_translate(
                self, self._translate_workers,
                lambda t: self.translator_mgr.translate(t, src_lang, tgt_lang),
                src_text, self._on_translate_done,
            )

    def _on_translate_delta(self, piece: str):
        if not piece:
            return
        self._stream_chunks.append(piece)
        self.txt_target.setPlainText("".join(self._stream_chunks))

    def _on_translate_done(self, payload):
        self.btn_translate.setEnabled(True)
        if not payload.get("ok") or not payload.get("result"):
            # 失败不进历史、不冒充成功，直接把原因显示出来。
            self.txt_target.setPlainText(
                f"翻译失败：{payload.get('error', '未知错误')}"
            )
            return
        src_text = payload["text"]
        tgt_text = payload["result"]
        self.txt_target.setPlainText(tgt_text)

        # 保存到数据库（带上用户选的语言方向，不再一律写 auto/en）。
        src_lang, tgt_lang = getattr(self, "_pending_langs", ("auto", "auto"))
        if tgt_lang == "auto":
            from core.translator import is_predominantly_chinese
            self.lbl_tgt_lang.setText("英语" if is_predominantly_chinese(src_text) else "中文")
        db.add_record(
            src_text, tgt_text, source_type="main_win",
            source_lang=src_lang, target_lang=tgt_lang,
        )
        # T04：词级 diff 只在开启润色模式时展示，避免普通翻译下底部冒出冗余 diff。
        polish_on = bool(getattr(self, "btn_polish_mode", None) and self.btn_polish_mode.isChecked())
        if polish_on:
            self._show_word_diff(src_text, tgt_text)
        elif hasattr(self, "lbl_word_diff"):
            self.lbl_word_diff.setVisible(False)
            self._vocab_host.setVisible(False)
        # 2026-11-12 用户反馈：翻译成功完成后，窗口失去焦点即自动隐藏。
        self._auto_hide_after_result = True

    def _on_source_edited(self) -> None:
        """用户改写原文 = 新一轮工作开始，停用失焦自动隐藏并刷新字数。"""
        self._auto_hide_after_result = False
        self._update_src_counter()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            if getattr(self, "_auto_hide_after_result", False):
                self._auto_hide_after_result = False
                self.hide()
        return super().event(event)

    def changeEvent(self, event) -> None:
        # 工作台完成一次翻译后，用户点到别处（窗口失活）自动收起；
        # 托盘仍在，Alt+M / 托盘可随时再呼出。hide() 而非 close()：
        # 业务与历史都在托盘应用里，关窗口语义保持不变。
        is_deactivated = (
            event.type() == QEvent.Type.WindowDeactivate or
            (event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow())
        )
        if is_deactivated \
                and getattr(self, "_auto_hide_after_result", False):
            self._auto_hide_after_result = False
            self.hide()
        super().changeEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and (event.modifiers() & Qt.ControlModifier):
            self.do_translate()
        else:
            super().keyPressEvent(event)

    # ---- T04：双击取词（B）与词级 diff（C），不改上面的业务方法 ----
    def _on_word_picked(self, word: str) -> None:
        """双击取词：记住词并在右栏给出反馈，供词卡 / 取词链路使用。"""
        self._last_picked_word = (word or "").strip()
        if not self._last_picked_word:
            return
        if not hasattr(self, "lbl_word_diff"):
            self.lbl_word_diff = QLabel("", self._vocab_host)
            self.lbl_word_diff.setWordWrap(True)
            self.lbl_word_diff.setObjectName("FieldDesc")
            self._vocab_layout.addWidget(self.lbl_word_diff)
        self.lbl_word_diff.setText(
            f"双击取词：{self._last_picked_word}"
            "（仅大模型通道可查看词性和例句）"
        )
        self.lbl_word_diff.setVisible(True)
        self._vocab_host.setVisible(True)

    def _show_word_diff(self, before: str, after: str) -> None:
        """词级 diff 展示：调用 core.writing_coach.word_diff，不改译文正文。"""
        from html import escape
        from core.writing_coach import word_diff

        if not hasattr(self, "lbl_word_diff"):
            self.lbl_word_diff = QLabel("", self._vocab_host)
            self.lbl_word_diff.setWordWrap(True)
            self.lbl_word_diff.setObjectName("FieldDesc")
            self._vocab_layout.addWidget(self.lbl_word_diff)
        diff = word_diff(before or "", after or "")
        parts: list[str] = []
        for opcode, fragment in diff:
            safe = escape(fragment)
            if opcode in ("insert", "replace"):
                parts.append(f'<span style="background:#DCFCE7;color:#166534;">{safe}</span>')
            elif opcode == "delete":
                parts.append(f'<span style="text-decoration:line-through;color:#991B1B;">{safe}</span>')
            else:
                parts.append(safe)
        self.lbl_word_diff.setText("词级 diff：" + "".join(parts) if parts else "词级 diff：无改动")
        polish_on = bool(getattr(self, "btn_polish_mode", None) and self.btn_polish_mode.isChecked())
        show = bool(diff) or polish_on
        self.lbl_word_diff.setVisible(show)
        self._vocab_host.setVisible(show)


class _WordPickTextEdit(QTextEdit):
    """双击取词文本框：选中光标下的词并用信号抛出（B 取词入口）。"""

    word_picked = Signal(str)

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        cursor = self.textCursor()
        cursor.select(QTextCursor.WordUnderCursor)
        word = cursor.selectedText().strip()
        if word:
            self.word_picked.emit(word)
