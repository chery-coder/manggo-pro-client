"""
现代化划词/截图翻译悬浮结果卡片（设计稿页 6：紧凑单行译文卡）。

展示层改造约定：
- 默认宽 520、高度按译文排版自适应（下限 200 / 上限 460）、16px 圆角、投影、
  **无原文区**（``txt_source`` 实例保留但不加入布局，``display()`` 里的
  ``setPlainText`` / ``db.add_record`` 一行不动）。
  旧的固定 380×160 实测偏小，长译文两行就被挤到滚动条，故改为自适应。
- 三枚浅灰全圆角胶囊分别接**现有** ``_on_speak`` / ``_on_copy`` /
  ``_toggle_star``；``_flash_button`` 按压与完成态反馈不丢。
- 四个旧小按钮实例（``btn_speak_src`` / ``btn_copy_src`` /
  ``btn_speak_tgt`` / ``btn_copy_tgt``）与 ``tests/test_float_feedback.py``
  的源码级守卫字符串全部保留，仅隐藏不加入布局的两个。
- ``windowFlags`` / ``mousePressEvent`` / ``mouseMoveEvent`` /
  ``mouseReleaseEvent`` 拖拽逻辑零改动。
"""
from PySide6.QtCore import Qt, QSize, QTimer, QEvent, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QPushButton, QFrame, QGraphicsDropShadowEffect, QComboBox,
    QApplication,
)
from PySide6.QtGui import QFont, QColor, QCursor, QGuiApplication, QTextDocument, QFontMetrics, QPixmap
import tempfile
from pathlib import Path
import pyperclip

from ui import theme
from ui.icons import create_line_icon
from core.logging import debug as _log_debug, error as _log_error

from core.tts import tts_player
from core.database import db

# 悬浮卡片文本框的纵向滚动条：自绘，不用原生样式。
# 原因（2026-10-28，用户截图）：无边框半透明 Tool 窗口里，原生滚动条
# 渲染出来是一条带上下小箭头的细条，滑块看不清、看着像坏了；
# 自绘后滑块常驻可见、悬停变绿（随 theme.ACCENT 别名转绿），各平台一致。
def _float_scrollbar_qss(mode: str = "light") -> str:
    P = theme.PALETTES.get(mode, theme.PALETTES["light"])
    return f"""
    QScrollBar:vertical {{
        border: none;
        background: transparent;
        width: 8px;
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {P['scroll_handle']};
        min-height: 24px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {P['scroll_hover']};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
    }}
    QScrollBar::up-arrow:vertical, QScrollBar::down-arrow:vertical {{
        height: 0px;
    }}
"""


FLOAT_TEXTEDIT_SCROLLBAR = _float_scrollbar_qss("light")


def _pill_qss(mode: str = "light") -> str:
    P = theme.PALETTES.get(mode, theme.PALETTES["light"])
    return f"""
QPushButton {{
    background-color: {P['surface_muted']};
    color: {P['secondary']};
    border: 1px solid {P['card_border']};
    border-radius: {theme.RADIUS_BTN}px;
    padding: 4px 10px;
    font-size: {theme.FS_BADGE}px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {P['surface_hover']};
    color: {P['ink']};
    border-color: {P['card_border']};
}}
QPushButton:pressed {{
    background-color: {P['surface_hover']};
    color: {P['ink']};
    border-color: {P['card_border']};
    padding-top: 5px;
    padding-bottom: 3px;
}}
"""


_PILL_QSS = _pill_qss("light")

# 语速下拉框：与 _PILL_QSS 同一套胶囊语言。QComboBox 不吃 QPushButton 的
# 行内样式，必须给独立规则，否则 Windows 原生 3D 边框会和胶囊按钮同框
# 打架（用户实测反馈「这个样式不对」）。弹出列表一并覆盖：白底圆角、
# 绿系选中。箭头用 _combo_arrow_url() 现画的 chevron PNG——QSS 的
# ::down-arrow 只认 image: url(路径)，且 border 三角技巧在 Qt 里画不出
# 三角形（边框按矩形渲染，实测变实心方块）。


def _combo_arrow_url() -> str:
    """把 chevron-down 图标渲染成一次性 PNG，返回 QSS ``url()`` 可用路径。

    QPixmap 依赖已存在的 QGuiApplication，只能在 ``__init__`` 里调用，
    不能放在模块级（单测 / preview 脚本 import 顺序不可控）。文件放
    系统临时目录，已存在则直接复用（多实例 / 多次 display 不重画）。
    """
    cache_dir = Path(tempfile.gettempdir()) / "manggo-pro-client"
    cache_dir.mkdir(parents=True, exist_ok=True)
    png = cache_dir / "combo-chevron-down.png"
    if not png.exists():
        icon = create_line_icon("chevron-down", theme.SECONDARY, 10)
        pixmap = icon.pixmap(QSize(30, 30))  # create_line_icon 内部画布 10*3
        pixmap.save(str(png))
    return png.as_posix()


def _combo_qss(arrow_url: str, mode: str = "light") -> str:
    P = theme.PALETTES.get(mode, theme.PALETTES["light"])
    return f"""
QComboBox {{
    background-color: {P['surface_muted']};
    color: {P['secondary']};
    border: 1px solid {P['card_border']};
    border-radius: {theme.RADIUS_BTN}px;
    padding: 4px 8px 4px 10px;
    font-size: {theme.FS_BADGE}px;
}}
QComboBox:hover {{
    background-color: {P['surface_hover']};
    color: {P['ink']};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox::down-arrow {{
    image: url({arrow_url});
    width: 10px;
    height: 10px;
}}
QComboBox QAbstractItemView {{
    background-color: {P['card_bg']};
    color: {P['ink']};
    border: 1px solid {P['card_border']};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: {P['surface_muted']};
    selection-color: {P['ink']};
}}
QComboBox QAbstractItemView::item {{
    min-height: 24px;
    padding: 0px 8px;
    border-radius: 6px;
}}
"""

# 结果卡片尺寸：宽度固定，高度由 ``_fit_height()`` 按译文排版自适应。
# 旧的 380×160 实测偏小（用户反馈「截图翻译窗口太小了」），放大到 520 宽，
# 并给短译文留舒适下限、给长译文设上限（超出部分交给正文滚动条）。
FLOAT_W = 520
FLOAT_MIN_W = 420
FLOAT_MIN_H = 200
FLOAT_MAX_H = 460


class FloatResultWindow(QWidget):
    _speak_done = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        # 无边框窗口不再放 QSizeGrip；每次 display() 会按译文量重设高度。
        self.resize(FLOAT_W, FLOAT_MIN_H)
        self.setMinimumSize(FLOAT_MIN_W, FLOAT_MIN_H)
        self._drag_pos = None

        self.current_source_text = ""
        self.current_target_text = ""
        self.current_record_id = -1
        self.is_starred = False
        # 按钮反馈状态：复制闪字计时器与当前朗读按钮（见 _on_copy /
        # _on_speak）。按钮的常态文字不变，恢复时按 _orig_text 还原。
        self._flash_timers = {}
        self._speaking_btn = None
        self._speak_done.connect(self._on_speak_done)
        # 失焦自动隐藏开关（2026-11-13 用户反馈，与主工作台 7720d70 同款）：
        # display() 弹出完整译文后置 True，窗口失活即隐藏并复位。
        # 每次划词都走一遍 display()，天然满足「一次结果只自动隐藏一次」。
        self._auto_hide_after_result = False

        self._mode = theme.current_mode()
        self._init_ui()
        self.on_theme_changed(self._mode)
        theme.register_theme_window(self)

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)

        self.card = QFrame(self)
        self.card.setObjectName("FloatCard")
        self.card.setStyleSheet(f"""
            QFrame#FloatCard {{
                background-color: {theme.SURFACE};
                border-radius: {theme.RADIUS_CARD_LARGE}px;
                border: 1px solid {theme.WINDOW_BORDER_LIGHT};
            }}
        """)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(16)
        shadow.setColor(QColor(0, 0, 0, 45))
        shadow.setOffset(0, 3)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(8)

        # 1. 标题行：克制品牌色圆点 + 标题 + 来源说明 + 置顶固定 + 关闭
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)
        self._lbl_title_dot = QLabel(self.card)
        self._lbl_title_dot.setFixedSize(7, 7)
        top_bar.addWidget(self._lbl_title_dot)

        self.lbl_title = QLabel("划词翻译", self.card)
        self.lbl_title.setStyleSheet(
            f"color: {theme.INK}; font-size: {theme.FS_HEAD}px; "
            "font-weight: 600; background: transparent; border: none;"
        )
        top_bar.addWidget(self.lbl_title)

        self.lbl_lang = QLabel("划选来源", self.card)
        self.lbl_lang.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: {theme.FS_BADGE}px; "
            "background: transparent; border: none;"
        )
        top_bar.addWidget(self.lbl_lang)
        top_bar.addStretch(1)

        self._pinned = False
        self.btn_pin = QPushButton(self.card)
        self.btn_pin.setIcon(create_line_icon("pin", theme.SECONDARY, 12))
        self.btn_pin.setIconSize(QSize(12, 12))
        self.btn_pin.setFixedSize(24, 24)
        self.btn_pin.setToolTip("固定窗口（不自动隐藏）")
        self.btn_pin.setCursor(Qt.PointingHandCursor)
        self.btn_pin.clicked.connect(self._toggle_pin)
        top_bar.addWidget(self.btn_pin)

        self._btn_close = QPushButton(self.card)
        self._btn_close.setIcon(create_line_icon("close", theme.SECONDARY, 12))
        self._btn_close.setIconSize(QSize(12, 12))
        self._btn_close.setFixedSize(24, 24)
        self._btn_close.setFlat(True)
        self._btn_close.setToolTip("关闭 (Esc)")
        self._btn_close.setCursor(Qt.PointingHandCursor)
        self._btn_close.clicked.connect(self.hide)
        top_bar.addWidget(self._btn_close)
        card_layout.addLayout(top_bar)

        # 无原文区：txt_source 实例保留（display() 仍会 setPlainText），
        # 但不加入布局且隐藏；四个旧小按钮实例同样保留接线后隐藏。
        self.txt_source = QTextEdit(self.card)
        self.txt_source.setReadOnly(True)
        self.txt_source.setVisible(False)

        self.btn_speak_src = QPushButton("朗读", self.card)
        self.btn_speak_src.setVisible(False)
        self.btn_speak_src.clicked.connect(
            lambda: self._on_speak(self.btn_speak_src, self.current_source_text)
        )
        self.btn_copy_src = QPushButton("复制", self.card)
        self.btn_copy_src.setVisible(False)
        self.btn_copy_src.clicked.connect(
            lambda: self._on_copy(self.btn_copy_src, self.current_source_text)
        )

        # 2. 译文正文：15px 清晰阅读字号，纯白/石墨底无边框。
        self.txt_target = QTextEdit(self.card)
        self.txt_target.setReadOnly(True)
        self.txt_target.setFont(QFont(theme.UI_FONT_NAME, theme.FS_BODY))
        self.txt_target.document().setDocumentMargin(0)
        self.txt_target.setStyleSheet(
            f"QTextEdit {{ border: none; background: transparent; "
            f"color: {theme.INK}; font-size: {theme.FS_BODY}px; padding: 0px; }}"
            + FLOAT_TEXTEDIT_SCROLLBAR
        )
        card_layout.addWidget(self.txt_target, 1)

        # 3. 操作区：单行 8 个控件挤在 ~468px 里，Qt 会把中文压到 sizeHint
        #    以下被裁；改为主操作 / 次级+状态两行。变量名 actions 保留供
        #    card_layout.addLayout 使用，两行之间 spacing 与行内一致取 6。
        actions = QVBoxLayout()
        actions.setSpacing(6)
        row_primary = QHBoxLayout()
        row_primary.setSpacing(6)
        row_secondary = QHBoxLayout()
        row_secondary.setSpacing(6)

        self.btn_speak_tgt = QPushButton("朗读", self.card)
        self.btn_speak_tgt.setIcon(create_line_icon("speaker", theme.SECONDARY, 12))
        self.btn_speak_tgt.setIconSize(QSize(12, 12))
        self.btn_speak_tgt.setStyleSheet(_PILL_QSS)
        self.btn_speak_tgt.setCursor(Qt.PointingHandCursor)
        self.btn_speak_tgt.setToolTip("朗读译文")
        self.btn_speak_tgt.clicked.connect(
            lambda: self._on_speak(self.btn_speak_tgt, self.current_target_text)
        )
        row_primary.addWidget(self.btn_speak_tgt)

        self.btn_copy_tgt = QPushButton("复制", self.card)
        self.btn_copy_tgt.setIcon(create_line_icon("copy", theme.SECONDARY, 12))
        self.btn_copy_tgt.setIconSize(QSize(12, 12))
        self.btn_copy_tgt.setStyleSheet(_PILL_QSS)
        self.btn_copy_tgt.setCursor(Qt.PointingHandCursor)
        self.btn_copy_tgt.setToolTip("复制译文")
        self.btn_copy_tgt.clicked.connect(
            lambda: self._on_copy(self.btn_copy_tgt, self.current_target_text)
        )
        row_primary.addWidget(self.btn_copy_tgt)

        self.btn_star = QPushButton("收藏", self.card)
        self.btn_star.setIconSize(QSize(12, 12))
        self.btn_star.setStyleSheet(_PILL_QSS)
        self.btn_star.setCursor(Qt.PointingHandCursor)
        self.btn_star.setToolTip("收藏到生词本")
        self.btn_star.clicked.connect(self._toggle_star)
        row_primary.addWidget(self.btn_star)
        self._refresh_star()

        # ---- T04：语速 / 重播 / 词卡 / 润色对比（旧四按钮与精确签名全部保留）----
        self.cmb_rate = QComboBox(self.card)
        # 样式必须在 adjustSize 之前挂上：QSS 的 padding 会改变 sizeHint，
        # 先量后挂会把最小宽度锁在原生样式的旧尺寸上。箭头 PNG 依赖
        # QApplication，只能在 __init__ 时机生成。
        self.cmb_rate.setStyleSheet(_combo_qss(_combo_arrow_url()))
        self.cmb_rate.setCursor(Qt.PointingHandCursor)
        self.cmb_rate.addItem("正常语速", "normal")
        self.cmb_rate.addItem("慢速", "slow")
        self.cmb_rate.addItem("快速", "fast")
        # 不再 setFixedWidth(96)：按内容自适应并锁定下限，保证「正常语速」完整。
        self.cmb_rate.adjustSize()
        self.cmb_rate.setMinimumWidth(self.cmb_rate.sizeHint().width())
        self.cmb_rate.setToolTip("朗读语速")
        row_primary.addWidget(self.cmb_rate)

        self.btn_replay = QPushButton("重播本句", self.card)
        self.btn_replay.setStyleSheet(_PILL_QSS)
        self.btn_replay.clicked.connect(self._on_replay)
        row_primary.addWidget(self.btn_replay)

        self.btn_word_card = QPushButton("词卡", self.card)
        self.btn_word_card.setStyleSheet(_PILL_QSS)
        self.btn_word_card.clicked.connect(self._on_word_card)
        row_secondary.addWidget(self.btn_word_card)

        self.btn_polish_diff = QPushButton("润色对比", self.card)
        self.btn_polish_diff.setStyleSheet(_PILL_QSS)
        self.btn_polish_diff.setCheckable(True)
        self.btn_polish_diff.clicked.connect(self._on_polish_diff_clicked)
        row_secondary.addWidget(self.btn_polish_diff)

        row_secondary.addStretch(1)
        self.lbl_engine = QLabel("DeepSeek-V3", self.card)
        self.lbl_engine.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-family: {theme.FONT_MONO}; "
            f"font-size: {theme.FS_BADGE}px; background: transparent;"
        )
        self.lbl_engine.setMinimumWidth(self.lbl_engine.sizeHint().width())
        row_secondary.addWidget(self.lbl_engine)

        self._lbl_esc = QLabel("Esc", self.card)
        self._lbl_esc.setAlignment(Qt.AlignCenter)
        row_secondary.addWidget(self._lbl_esc)

        actions.addLayout(row_primary)
        actions.addLayout(row_secondary)

        for _pill in (self.btn_speak_tgt, self.btn_copy_tgt, self.btn_star,
                      self.btn_replay, self.btn_word_card, self.btn_polish_diff):
            _pill.setMinimumWidth(_pill.sizeHint().width())

        self._actions_wrap = actions
        card_layout.addLayout(actions)

        self.lbl_meta = QLabel("", self.card)
        self.lbl_meta.setStyleSheet(
            f"color: {theme.TEXT_MUTED}; font-size: {theme.FS_BADGE}px; "
            "background: transparent;"
        )
        self.lbl_meta.setVisible(False)
        card_layout.addWidget(self.lbl_meta)

        root_layout.addWidget(self.card)

    def on_theme_changed(self, mode: str) -> None:
        """浅/深双主题同步：纯白卡片与石墨深色卡片同源切换。"""
        resolved = mode if mode in theme.PALETTES else "light"
        self._mode = resolved
        P = theme.PALETTES[resolved]
        self.card.setStyleSheet(f"""
            QFrame#FloatCard {{
                background-color: {P['card_bg']};
                border-radius: {theme.RADIUS_CARD}px;
                border: 1px solid {P['window_border']};
            }}
        """)
        self._lbl_title_dot.setStyleSheet(
            f"background-color: {P['brand_green']}; border-radius: 3px; border: none;"
        )
        self.lbl_title.setStyleSheet(
            f"color: {P['ink']}; font-size: {theme.FS_HEAD}px; "
            "font-weight: 600; background: transparent; border: none;"
        )
        self.lbl_lang.setStyleSheet(
            f"color: {P['muted']}; font-size: {theme.FS_BADGE}px; "
            "background: transparent; border: none;"
        )
        icon_btn_qss = (
            f"QPushButton {{ border: 1px solid transparent; background: transparent; border-radius: 6px; }}"
            f"QPushButton:hover {{ background-color: {P['surface_muted']}; }}"
            f"QPushButton:pressed {{ background-color: {P['surface_hover']}; }}"
        )
        self.btn_pin.setStyleSheet(icon_btn_qss)
        self._btn_close.setStyleSheet(icon_btn_qss)
        self._btn_close.setIcon(create_line_icon("close", P["secondary"], 12))
        self.btn_pin.setIcon(
            create_line_icon("pin", P["brand_green"] if self._pinned else P["secondary"], 12)
        )
        self.txt_target.setStyleSheet(
            f"QTextEdit {{ border: none; background: transparent; "
            f"color: {P['ink']}; font-size: {theme.FS_BODY}px; padding: 0px; }}"
            + _float_scrollbar_qss(resolved)
        )
        pill = _pill_qss(resolved)
        for btn in (self.btn_speak_tgt, self.btn_copy_tgt, self.btn_star,
                    self.btn_replay, self.btn_word_card, self.btn_polish_diff):
            btn.setStyleSheet(pill)
        self.btn_speak_tgt.setIcon(create_line_icon("speaker", P["secondary"], 12))
        self.btn_copy_tgt.setIcon(create_line_icon("copy", P["secondary"], 12))
        self.cmb_rate.setStyleSheet(_combo_qss(_combo_arrow_url(), resolved))
        self.lbl_engine.setStyleSheet(
            f"color: {P['muted']}; font-family: {theme.FONT_MONO}; "
            f"font-size: {theme.FS_BADGE}px; background: transparent;"
        )
        self._lbl_esc.setStyleSheet(
            f"background-color: {P['kbd_bg']}; color: {P['secondary']}; "
            f"border: 1px solid {P['kbd_border']}; border-radius: {theme.RADIUS_KBD}px; "
            f"padding: 1px 6px; font-family: {theme.FONT_MONO}; font-size: 10.5px;"
        )
        self.lbl_meta.setStyleSheet(
            f"color: {P['muted']}; font-size: {theme.FS_BADGE}px; background: transparent;"
        )
        self._refresh_star()

    def _fit_height(self, text: str, extra_chrome: int = 0) -> int:
        """按译文在当前卡片宽度下的排版高度推算窗口高度。

        用独立 ``QTextDocument`` 做布局，不依赖尚未显示的 ``QTextEdit`` 几何；
        短译文不低于 ``FLOAT_MIN_H``，长译文封顶 ``FLOAT_MAX_H``，超出部分
        由正文自带的自绘滚动条接管，避免把窗口撑到屏幕外。
        ``extra_chrome`` 供状态条显隐时按实际量测叠加（见 ``_reflow_height``）。
        """
        # 可用正文宽 = 卡片宽 - root 边距(10*2) - card 边距(16*2) - 滚动条(12)
        avail_w = FLOAT_W - 10 * 2 - 16 * 2 - 12
        doc = QTextDocument()
        doc.setDefaultFont(self.txt_target.font())
        doc.setTextWidth(max(80, avail_w))
        doc.setPlainText(text or "")
        body_h = doc.size().height()
        # 正文按行盒整数倍向上对齐：QTextDocument 的高度可能停在末行中间，
        # 直接拿来 resize 会让译文最后一行只露半行被裁（本项目历史老坑）。
        # 只对齐正文部分，框架高度保持原样，不把框架也卷进取整。
        line = QFontMetrics(self.txt_target.font()).lineSpacing()
        if line > 0:
            body_h = ((int(body_h) + line - 1) // line) * line
        # 两行工具栏按实际布局量测；尚未布局（sizeHint<=0）时回退到
        # 「两行各 ~26 + 行间 6」的安全常量，避免高度为 0。
        actions_h = self._actions_wrap.sizeHint().height()
        if actions_h <= 0:
            actions_h = 26 * 2 + 6
        # 框架：root 20 + card 24 + 两处 spacing 16 + 标题行 20 + 工具栏实测高
        chrome_h = 20 + 24 + 16 + 20 + actions_h + extra_chrome
        wanted = int(body_h + chrome_h + 12)
        return max(FLOAT_MIN_H, min(FLOAT_MAX_H, wanted))

    def _reflow_height(self) -> None:
        """状态条显隐后按当前译文重算窗口高度。

        ``lbl_meta`` 默认隐藏，``_fit_height()`` 只在 ``display()`` 里调用一次；
        而 ``set_meta`` / ``show_word_card`` / ``show_polish_diff`` 都在其后由
        T04 回调触发，窗口高度已固定。状态条由隐藏变可见会多占一行，故在这
        三个入口统一调用本 helper，按当前可见性重算并 resize，避免底部被裁。
        """
        extra = 0
        if self.lbl_meta.isVisible():
            # 多出的一处 spacing + label 实际高度，按控件量测，不写死一行常量。
            extra = self.card.layout().spacing() + self.lbl_meta.sizeHint().height()
        self.resize(FLOAT_W, self._fit_height(self.current_target_text, extra))

    # ---- 按钮反馈：复制要有“已复制”，朗读要有进行态 ----
    # 此前四个小按钮点了之后界面毫无变化（样式无 :hover/:pressed、
    # 复制静默执行、朗读无任何状态），用户看不出触发没有（实测
    # 反馈“按钮都没触发反馈”）。按压态在 theme 里补齐，这里补
    # 动作完成型反馈。
    def _flash_button(self, btn, text, ms=1200):
        """按钮临时换字（如“已复制 ✓”），到点恢复常态文字。"""
        timer = self._flash_timers.get(btn)
        if timer is not None:
            timer.stop()
        else:
            btn.setProperty("_orig_text", btn.text())
        btn.setText(text)
        if "已复制" in text:
            btn.setIcon(create_line_icon("check", theme.BRAND_GREEN, 12))
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {theme.BRAND_GREEN_SOFT};
                    color: {theme.BRAND_GREEN_DEEP};
                    border: 1px solid {theme.BRAND_GREEN_BORDER};
                    border-radius: {theme.RADIUS_PILL}px;
                    padding: 4px 12px;
                    font-size: {theme.FS_BADGE}px;
                    font-weight: 600;
                }}
            """)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._unflash(btn))
        self._flash_timers[btn] = timer
        timer.start(ms)

    def _unflash(self, btn):
        self._flash_timers.pop(btn, None)
        orig = btn.property("_orig_text")
        if orig:
            btn.setText(orig)
        if btn is getattr(self, "btn_copy_tgt", None):
            btn.setIcon(create_line_icon("copy", theme.SECONDARY, 12))
            btn.setStyleSheet(_PILL_QSS)

    def _on_copy(self, btn, text):
        try:
            pyperclip.copy(text or "")
            self._flash_button(btn, "已复制 ✓")
        except Exception as e:
            _log_error("FLOAT", f"copy failed: {e}")
            self._flash_button(btn, "复制失败")

    def _on_speak(self, btn, text):
        # 已有朗读在进行时忽略新的朗读点击（SAPI/say 都是串行
        # 播放，排队只会让状态更乱）；进行中的按钮自带状态字。
        if self._speaking_btn is not None or not (text or "").strip():
            return
        self._speaking_btn = btn
        btn.setProperty("_orig_text", btn.text())
        btn.setText("朗读中…")
        btn.setIcon(create_line_icon("speaker", theme.BRAND_GREEN, 12))
        btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {theme.BRAND_GREEN_SOFT};
                color: {theme.BRAND_GREEN_DEEP};
                border: 1px solid {theme.BRAND_GREEN_BORDER};
                border-radius: {theme.RADIUS_PILL}px;
                padding: 4px 12px;
                font-size: {theme.FS_BADGE}px;
                font-weight: 600;
            }}
        """)
        tts_player.speak(text, on_done=lambda: self._speak_done.emit())

    def _on_speak_done(self):
        btn, self._speaking_btn = self._speaking_btn, None
        if btn is not None:
            orig = btn.property("_orig_text")
            if orig:
                btn.setText(orig)
            btn.setIcon(create_line_icon("speaker", theme.SECONDARY, 12))
            btn.setStyleSheet(_PILL_QSS)

    # 无边框窗口的拖动：按住标题行或卡片空白处拖动；点在文本框
    # （要选文字）和按钮上不触发拖动，避免跟选词、复制抢鼠标。
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            inner = self.card.mapFrom(self, event.pos())
            child = self.card.childAt(inner)
            if not isinstance(child, (QTextEdit, QPushButton)):
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._auto_hide_after_result = False
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            if not getattr(self, "_pinned", False) and getattr(self, "_auto_hide_after_result", False) and QApplication.activePopupWidget() is None:
                self._auto_hide_after_result = False
                self.hide()
        return super().event(event)

    def changeEvent(self, event) -> None:
        # 划词卡片弹出完整译文后，用户点到别处（窗口失活）自动收起。
        # hide() 而非 close()：与右上角关闭按钮同一语义，卡片实例常驻。
        # 组合框/菜单等 Qt 弹出层打开时不隐藏——弹出层抢焦点不算「点到别处」。
        # 同时兼容 WindowDeactivate 与 ActivationChange（Qt 在不同平台派发的失焦事件不同）。
        is_deactivated = (
            event.type() == QEvent.Type.WindowDeactivate or
            (event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow())
        )
        if is_deactivated \
                and not getattr(self, "_pinned", False) \
                and getattr(self, "_auto_hide_after_result", False) \
                and QApplication.activePopupWidget() is None:
            self._auto_hide_after_result = False
            self.hide()
        super().changeEvent(event)

    def display(self, title: str, source_text: str, target_text: str, source_type: str = "selection"):
        self.lbl_title.setText("划词翻译")
        self.current_source_text = source_text
        self.current_target_text = target_text
        self.is_starred = False
        self._refresh_star()

        self.txt_source.setPlainText(source_text)
        self.txt_target.setPlainText(target_text)

        # 记录到 SQLite 数据库
        self.current_record_id = db.add_record(source_text, target_text, source_type=source_type)

        # 按译文量长高/收短，必须在下面的边界钳制与 move() 之前完成，
        # 否则定位仍按旧尺寸算，会贴着屏幕右下角被裁。
        self.resize(FLOAT_W, self._fit_height(target_text))

        # 智能跟随鼠标光标位置弹出
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        screen_rect = screen.geometry()

        x = cursor_pos.x() + 15
        y = cursor_pos.y() + 15

        # 避免超出屏幕边界
        if x + self.width() > screen_rect.right():
            x = cursor_pos.x() - self.width() - 10
        if y + self.height() > screen_rect.bottom():
            y = cursor_pos.y() - self.height() - 10

        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        try:
            import ctypes
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            fore_hwnd = user32.GetForegroundWindow()
            fore_thread = user32.GetWindowThreadProcessId(fore_hwnd, None)
            cur_thread = kernel32.GetCurrentThreadId()
            if fore_thread and fore_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, fore_thread, True)
                user32.SetForegroundWindow(hwnd)
                user32.AttachThreadInput(cur_thread, fore_thread, False)
            else:
                user32.SetForegroundWindow(hwnd)
        except Exception as e:
            _log_debug("FLOAT", f"SetWindowPos/SetForegroundWindow failed: {e}")
        # 译文已完整弹出：本轮结果允许失焦自动隐藏（见 changeEvent）。
        self._auto_hide_after_result = True

    def _refresh_star(self):
        """星标：已收藏取品牌强调橙，未收藏取中性次级色（浅/深双主题一致）。"""
        mode = getattr(self, "_mode", theme.current_mode())
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        color = P["brand_green"] if self.is_starred else P["muted"]
        self.btn_star.setText("已收藏" if self.is_starred else "收藏")
        self.btn_star.setIcon(create_line_icon(
            "star_filled" if self.is_starred else "star_outline", color, 12
        ))
        if self.is_starred:
            self.btn_star.setStyleSheet(f"""
                QPushButton {{
                    background-color: {P['brand_green_soft']};
                    color: {P['brand_green']};
                    border: 1px solid {P['brand_green_border']};
                    border-radius: {theme.RADIUS_BTN}px;
                    padding: 4px 10px;
                    font-size: {theme.FS_BADGE}px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {P['brand_green_pale']};
                    border-color: {P['brand_green']};
                }}
                QPushButton:pressed {{
                    background-color: {P['brand_green_pale']};
                    padding-top: 5px;
                    padding-bottom: 3px;
                }}
            """)
        else:
            self.btn_star.setStyleSheet(_pill_qss(mode))

    def _toggle_star(self):
        if self.current_record_id > 0:
            self.is_starred = db.toggle_star(self.current_record_id)
            self._refresh_star()

    def _toggle_pin(self):
        self._pinned = not getattr(self, "_pinned", False)
        if self._pinned:
            self.btn_pin.setIcon(create_line_icon("pin", theme.BRAND_GREEN, 12))
            self.btn_pin.setToolTip("取消固定")
            self.btn_pin.setStyleSheet(
                f"QPushButton {{ border: 1px solid {theme.BRAND_GREEN_BORDER}; background-color: {theme.BRAND_GREEN_SOFT}; border-radius: 11px; }}"
            )
        else:
            self.btn_pin.setIcon(create_line_icon("pin", theme.SECONDARY, 12))
            self.btn_pin.setToolTip("固定窗口（不自动隐藏）")
            self.btn_pin.setStyleSheet(
                f"QPushButton {{ border: 1px solid transparent; background: transparent; border-radius: 11px; }}"
                f"QPushButton:hover {{ background-color: {theme.SURFACE_MUTED}; border-color: {theme.BORDER}; }}"
                f"QPushButton:pressed {{ background-color: {theme.BORDER}; }}"
            )

    # ---- T04：语速 / 重播 / 词卡 / 润色对比 / 流式 / 元信息 ----
    def _current_rate(self) -> str:
        """语速下拉的当前内部值；控件未就绪时回退 normal（老行为）。"""
        combo = getattr(self, "cmb_rate", None)
        return str(combo.currentData() or "normal") if combo is not None else "normal"

    def _on_replay(self):
        """重播本句：带语速朗读，复用 _speak_done 完成态。"""
        text = self.current_target_text or self.current_source_text
        if not (text or "").strip() or self._speaking_btn is not None:
            return
        self._speaking_btn = self.btn_replay
        self.btn_replay.setProperty("_orig_text", self.btn_replay.text())
        self.btn_replay.setText("朗读中…")
        try:
            tts_player.speak(
                text,
                on_done=lambda: self._speak_done.emit(),
                rate=self._current_rate(),
                lang=None,
            )
        except TypeError:
            # 兼容未升级的 TTS：降级为老双参数调用，完成态仍会收掉。
            tts_player.speak(text, on_done=lambda: self._speak_done.emit())

    def set_meta(self, from_cache: bool = False, glossary_missed=None) -> None:
        """固定文案「来自缓存」/「术语未命中」（架构 §6.4，逐字一致）。"""
        parts: list[str] = []
        if from_cache:
            parts.append("来自缓存")
        if glossary_missed:
            parts.append("术语未命中")
        label = getattr(self, "lbl_meta", None)
        if label is None:
            return
        label.setText(" · ".join(parts))
        label.setVisible(bool(parts))
        self._reflow_height()

    def append_delta(self, chunk: str) -> None:
        """P5 流式增量渲染：只追加片段，不重建文档、不写历史。"""
        if not chunk:
            return
        from PySide6.QtGui import QTextCursor

        cursor = self.txt_target.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(chunk)
        self.txt_target.setTextCursor(cursor)
        self.current_target_text = self.txt_target.toPlainText()

    def start_stream(self, title: str, source_text: str) -> None:
        """开始一次流式展示；历史仍由结束时的 display() 统一写入。"""
        self.current_source_text = source_text or ""
        self.current_target_text = ""
        self.txt_source.setPlainText(self.current_source_text)
        self.txt_target.setPlainText("")
        self.lbl_title.setText(title)
        self.set_meta(False, None)
        self.show()

    def set_word_card_provider(self, provider) -> None:
        """注入词卡数据源；未注入时按钮只展示本地占位（不发请求）。"""
        self._word_card_provider = provider

    def show_word_card(self, card: dict) -> None:
        """B 词卡：JSON 解析失败退化为纯文本显示，绝不抛错（§6.3）。"""
        text = ""
        if isinstance(card, dict):
            text = "\n".join(f"{key}：{value}" for key, value in card.items() if value)
        elif card:
            text = str(card)
        label = getattr(self, "lbl_meta", None)
        if label is None:
            return
        label.setText(text or "暂无词卡信息")
        label.setVisible(True)
        self._reflow_height()

    def _on_word_card(self):
        """取当前选中的词（或原文首词），经 provider 生成词卡。"""
        word = (self.txt_target.textCursor().selectedText() or "").strip()
        if not word:
            tokens = (self.current_source_text or "").split()
            word = tokens[0] if tokens else ""
        if not word:
            self._flash_button(self.btn_word_card, "请先选中词")
            return
        provider = getattr(self, "_word_card_provider", None)
        card = None
        if callable(provider):
            try:
                card = provider(word)
            except Exception as e:
                _log_error("FLOAT", f"词卡生成失败：{e}")
        self.show_word_card(card or {"词语": word, "说明": "仅大模型通道可用"})

    def show_polish_diff(self, before: str, after: str, edits=None) -> None:
        """C 润色对比：词级 diff 高亮，修改理由挂在按钮 tooltip 上。"""
        from html import escape
        from core.writing_coach import explain_note, word_diff

        parts: list[str] = []
        for opcode, fragment in word_diff(before or "", after or ""):
            safe = escape(fragment)
            if opcode == "insert":
                parts.append(f'<span style="background:#DCFCE7;color:#166534;">{safe}</span>')
            elif opcode == "replace":
                parts.append(f'<span style="background:#FEF3C7;color:#92400E;">{safe}</span>')
            elif opcode == "delete":
                parts.append(f'<span style="text-decoration:line-through;color:#991B1B;">{safe}</span>')
            else:
                parts.append(safe)
        self.txt_target.setHtml("".join(parts))
        note = explain_note(edits or [])
        self.btn_polish_diff.setToolTip(note or "悬停查看词级修改点说明")
        self.lbl_meta.setText("词级修改点已高亮（悬停「润色对比」看理由）")
        self.lbl_meta.setVisible(True)
        self._reflow_height()

    def _on_polish_diff_clicked(self):
        """点一下在「润色对比 / 纯译文」之间切换。"""
        if not self.current_source_text or not self.current_target_text:
            return
        if self.btn_polish_diff.isChecked():
            self.txt_target.setPlainText(self.current_target_text)
            self.btn_polish_diff.setChecked(False)
            self.lbl_meta.setVisible(False)
            return
        self.btn_polish_diff.setChecked(True)
        self.show_polish_diff(self.current_source_text, self.current_target_text)
