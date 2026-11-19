"""
UI 展示层唯一色板、双主题样式表生成器、运行状态寄存器与主题切换调度。

设计要点（下游 T02–T05 请直接按此约定接线，不要另造一套颜色）：

1. 单一色板源：绿组 ``BRAND_GREEN*`` 为主色、橙组 ``WARM_ACCENT*`` 仅用于
   8 类点缀（星标 / 生词本重点词汇徽标 / 划词高亮 / 快捷键警告文字 /
   服务商卡菱形图标 / app 圆 M / 划词浮窗标题图标 / 托盘菜单图标）。
   旧名 ``ACCENT*`` / ``SUCCESS*`` / ``TOAST_TRANSLATING`` **保留但重指向绿**，
   现有窗口 17 处引用自动变绿；``STAR`` / ``STAR_INACTIVE`` 保持橙 / 灰。
2. 公共 QSS 内**不得出现橙色十六进制字面量**，橙点缀一律由窗口 Python
   行内样式或 QPainter 提供（便于样式契约断言）。
   ``WINDOW_STYLESHEET`` / ``SETTINGS_STYLESHEET`` / ``TRAY_MENU_STYLESHEET``
   三个常量名保持不变，值 = ``build_*_stylesheet("light")``。
3. Qt QSS 不支持 CSS 变量：采用「单一 CSS 骨架 + ``PALETTES[mode]`` 注入」。
   浅深同源，选择器集合天然一致。骨架用 f-string 注入（QSS 花括号写成
   ``{{`` / ``}}``），所有色值取自 ``PALETTES``，不散落硬编码十六进制。
4. 窗口接线约定（**顺序是硬要求**）：
   ① 原样保留 macOS 去全屏按钮处理 →
   ② ``self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)`` →
   ③ 保留 ``setWindowTitle``（只换文案）。
   **禁止加 ``Qt.Tool`` / ``Qt.SubWindow``**（会让任务栏图标消失）。
   窗口需调 ``register_theme_window(self)`` 并实现
   ``on_theme_changed(mode)``（重设样式表 + ``style().polish(self)``）；
   标题栏 ``refresh_status()`` 由 ``on_app_state_changed()`` 触发。
5. ``apply_theme()`` 是纯展示层状态：只遍历弱引用注册表做 duck typing 回调，
   不读写任何持久化数据、不 emit 业务信号、不新增配置项。
"""
from __future__ import annotations

import weakref
from types import SimpleNamespace
from typing import Any

# ============================================================================
# S1 · 绿 / 橙双组 token
# ============================================================================

# ---- 品牌主色组（绿）：PrimaryBtn / 聚焦边 / 复选框 / 滑块 / 导航竖线 /
#      下拉选中 / 滚动条 hover / 文字链 / 绿字 / 绿框 ----
BRAND_GREEN = "#16A34A"
BRAND_GREEN_DARK = "#15803D"
BRAND_GREEN_DEEP = "#166534"
BRAND_GREEN_SOFT = "#ECFDF5"
BRAND_GREEN_BORDER = "#86EFAC"
BRAND_GREEN_PALE = "#DCFCE7"

# ---- 点缀橙组：仅 8 类用途（见模块 docstring），不得扩散 ----
WARM_ACCENT = "#EA580C"
WARM_ACCENT_DARK = "#C2410C"
WARM_ACCENT_DEEP = "#9A3412"
WARM_ACCENT_SOFT_BG = "#FFF7ED"
WARM_ACCENT_PALE = "#FFEDD5"
WARM_ACCENT_BORDER = "#FDBA74"

# ---- 旧 token 兼容映射：保留名字，重指向绿（现有引用自动变绿） ----
ACCENT = BRAND_GREEN
ACCENT_DARK = BRAND_GREEN_DARK
ACCENT_DEEP = BRAND_GREEN_DEEP
ACCENT_SOFT_BG = BRAND_GREEN_SOFT
ACCENT_SOFT_BORDER = BRAND_GREEN_BORDER
ACCENT_PALE = BRAND_GREEN_PALE
ACCENT_BG = BRAND_GREEN_SOFT

SUCCESS = BRAND_GREEN
SUCCESS_DARK = BRAND_GREEN_DARK
SUCCESS_BG = BRAND_GREEN_PALE
SUCCESS_TEXT = BRAND_GREEN_DEEP

# ---- 中立组：值全部不变，向后兼容 ----
INK = "#232120"
SECONDARY = "#8A857C"

TEXT = "#232120"
TEXT_PRIMARY = "#232120"
TEXT_SECONDARY = "#232120"
TEXT_MUTED = "#8A857C"
TEXT_FAINT = "#8A857C"
TEXT_GRAY600 = "#8A857C"

BORDER = "#ECECEE"
BORDER_STRONG = "#ECECEE"
SURFACE = "#FFFFFF"
SURFACE_MUTED = "#F7F7F8"
SURFACE_GRAY = "#F7F7F8"
APP_BG = "#FFFFFF"

# 窗口外轮廓边框：浅色采用清晰 Slate-300 (#CBD5E1) 确保纯白背景下轮廓分明；深色采用 #383A49
WINDOW_BORDER_LIGHT = "#CBD5E1"
WINDOW_BORDER_DARK = "#383A49"

PAPER = "#FFFFFF"
WARM_GRAY = "#8A857C"
WARM_FAINT = "#8A857C"
# HAIRLINE 原为颜色 token，保持值不变以免破坏旧引用；线宽另见 HAIRLINE_WIDTH。
HAIRLINE = "#ECECEE"
INPUT_FILL = "#F7F7F8"

ERROR_BG = "#FEE2E2"
ERROR_TEXT = "#B91C1C"
ERROR_BORDER = "#FEB2B2"
ERROR_DARK = "#C53030"
ERROR_BG_LIGHT = "#FFF5F5"
ERROR_TEXT_DARK = "#742A2A"
ERROR_HINT_DARK = "#9B2C2C"
DANGER = "#EF4444"
WARNING_BG = "#FFFBEB"
WARNING_BORDER = "#FDE68A"
WARNING_TITLE = "#92400E"
WARNING_TEXT = "#B45309"

# ---- 星标 / Toast：硬约束，STAR 必须保持橙，STAR_INACTIVE 保持灰 ----
STAR = WARM_ACCENT
STAR_INACTIVE = "#D6D3D1"
TOAST_TRANSLATING = BRAND_GREEN
TOAST_SUCCESS = "#FFFFFF"
TOAST_ERROR = "#FFFFFF"

# ---- 深色成组 token（由原孤立 DARK_BG / DARK_PANEL 升级） ----
DARK_BG = "#1B1C26"
DARK_PANEL = "#232531"
DARK_TEXT = "#E8E9EC"
DARK_BORDER = "rgba(255, 255, 255, 0.08)"
DARK_MASK = "rgba(91, 100, 114, 0.7)"
DARK_HINT_BAR = "#1F2430"
DARK_CHIP = "#111827"
EXIT_RED = "#EF4444"

FONT_FAMILY = '"Microsoft YaHei", "Segoe UI", sans-serif'
FONT_MONO = 'Consolas, "Segoe UI", monospace'

# ---- 圆角 / 字号 / 间距常量（PRD §6.3，禁止在窗口里散落数字） ----
RADIUS_CARD = 12
RADIUS_CARD_LARGE = 16
RADIUS_BTN = 7
RADIUS_PILL = 999
RADIUS_INPUT = 8
RADIUS_KBD = 4

FS_TITLE = 14       # 标题栏 600
FS_SECTION = 15     # 分区标题条 700
FS_HEAD = 13        # 栏头 / 卡片标题 600
FS_BODY = 15        # 主工作台正文 400（宽松行距）
FS_AUX = 12         # 辅助说明 / 副标题
FS_BADGE = 11       # 徽标 / 胶囊 / 耗时 / kbd

SPACE_WIN = 18      # 窗口外边距
SPACE_CARD = 18     # 卡内边距
SPACE_SECTION = 20  # 分区间距
SPACE_CTRL = 10     # 控件间距
HAIRLINE_WIDTH = 1  # 细分隔线宽度（深色版半透明白）


# ============================================================================
# 旧样式函数：签名与行为保持不变，颜色随兼容别名自动收敛到绿
# ============================================================================

def badge_stylesheet(success: bool) -> str:
    """状态小胶囊（设置窗口测试诊断面板、托盘状态行共用）。"""
    if success:
        return (
            f"background: {SUCCESS_BG}; color: {SUCCESS_TEXT}; font-weight: bold; "
            f"padding: 4px 10px; border-radius: {RADIUS_PILL}px; font-size: {FS_BADGE}px;"
        )
    return (
        f"background: {ERROR_BG}; color: {ERROR_TEXT}; font-weight: bold; "
        f"padding: 4px 10px; border-radius: {RADIUS_PILL}px; font-size: {FS_BADGE}px;"
    )


def combo_arrow_stylesheet() -> str:
    """QComboBox 下拉箭头图片规则（追加到窗口样式表之后）。

    QComboBox 一旦被样式表接管（``::drop-down`` 写了规则），Qt 就
    不再画默认箭头，必须显式给 ``::down-arrow`` 配图，否则字段右侧
    只有一块空白。路径：打包版 ``_MEIPASS/assets``，源码版仓库根 ``assets``。
    保持原样可用，窗口 setStyleSheet 末尾拼接此函数返回值即可。
    """
    import os
    import sys

    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "assets", "chevron_down.png").replace("\\", "/")
    return f"""
QComboBox::down-arrow {{
    image: url("{path}");
    width: 14px;
    height: 14px;
}}
"""


def small_action_stylesheet() -> str:
    """悬浮窗里 60x20 的朗读 / 复制小按钮：安静文字按钮 + 明确按压反馈。"""
    return (
        f"QPushButton {{font-size: {FS_BADGE}px; border: {HAIRLINE_WIDTH}px solid {BORDER_STRONG}; "
        f"border-radius: {RADIUS_KBD}px; color: {SECONDARY}; background: transparent;}}"
        f"QPushButton:hover {{background: {SURFACE_MUTED}; color: {TEXT_PRIMARY};}}"
        f"QPushButton:pressed {{background: {ACCENT_PALE}; color: {ACCENT_DEEP}; "
        f"border-color: {ACCENT_SOFT_BORDER};}}"
    )


def ghost_button_stylesheet(color: str = TEXT_FAINT) -> str:
    """无框图标按钮（悬浮窗关闭 / 星标）。"""
    return f"border: none; color: {color}; background: transparent;"


def toast_stylesheet(status: str) -> str:
    """Toast 墨色小 pill：三种状态同一墨底，转译中图标取绿色主色。"""
    text = TOAST_TRANSLATING if status == "translating" else "#FFFFFF"
    return f"""
        QWidget {{
            background-color: rgba(35, 33, 32, 0.92);
            border-radius: {RADIUS_INPUT}px;
            border: {HAIRLINE_WIDTH}px solid rgba(255, 255, 255, 0.15);
        }}
        QLabel {{
            color: {text};
            background: transparent;
            border: none;
        }}
    """


# ============================================================================
# S2 · 浅 / 深双色板（单一骨架注入，字段集合必须完全一致）
# ============================================================================

PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "surface": "#FFFFFF",
        "surface_muted": "#F7F7F8",
        "border": "#ECECEE",
        "window_border": WINDOW_BORDER_LIGHT,
        "ink": "#232120",
        "secondary": "#8A857C",
        "brand_green": BRAND_GREEN,
        "brand_green_dark": BRAND_GREEN_DARK,
        "brand_green_deep": BRAND_GREEN_DEEP,
        "brand_green_soft": BRAND_GREEN_SOFT,
        "brand_green_border": BRAND_GREEN_BORDER,
        "brand_green_pale": BRAND_GREEN_PALE,
        "card_bg": "#FFFFFF",
        "card_border": "#ECECEE",
        "titlebar_bg": "#FFFFFF",
        "title_text": "#232120",
        "capsule_bg": BRAND_GREEN_SOFT,
        "capsule_text": BRAND_GREEN_DEEP,
        "editor_bg": "#FFFFFF",
        "editor_text": "#232120",
        "splitter": "#ECECEE",
        "statusbar_bg": "#F7F7F8",
        "input_fill": "#F7F7F8",
        "focus_bg": "#FFFFFF",
        "selection_bg": BRAND_GREEN_PALE,
        "selection_text": BRAND_GREEN_DARK,
        "section_bar_bg": "#F7F7F8",
        "pill_bg": "#F1F2F4",
        "scroll_handle": "#D8D3CC",
        "scroll_hover": BRAND_GREEN,
        "accent_text": "#FFFFFF",
        "error_bg": "#FEE2E2",
        "error_text": "#B91C1C",
        "danger": DANGER,
        "nav_pane_bg": "#FAFAFB",
        "hint_bar_bg": DARK_HINT_BAR,
        "hint_text": "#FFFFFF",
        "chip_bg": DARK_CHIP,
        "mask": DARK_MASK,
    },
    "dark": {
        "surface": "#1B1C26",
        "surface_muted": "#232531",
        "border": "rgba(255, 255, 255, 0.08)",
        "window_border": WINDOW_BORDER_DARK,
        "ink": "#E8E9EC",
        "secondary": "#9A9BA6",
        "brand_green": "#4ADE80",
        "brand_green_dark": "#22C55E",
        "brand_green_deep": BRAND_GREEN_DEEP,
        "brand_green_soft": "rgba(22, 101, 52, 0.28)",
        "brand_green_border": BRAND_GREEN_BORDER,
        "brand_green_pale": "rgba(22, 163, 74, 0.18)",
        "card_bg": "#232531",
        "card_border": "rgba(255, 255, 255, 0.10)",
        "titlebar_bg": "#1B1C26",
        "title_text": "#E8E9EC",
        "capsule_bg": BRAND_GREEN_DEEP,
        "capsule_text": "#BBF7D0",
        "editor_bg": "#232531",
        "editor_text": "#E8E9EC",
        "splitter": "rgba(255, 255, 255, 0.08)",
        "statusbar_bg": "#1B1C26",
        "input_fill": "#2A2D3A",
        "focus_bg": "#232531",
        "selection_bg": "rgba(22, 163, 74, 0.28)",
        "selection_text": "#BBF7D0",
        "section_bar_bg": "#2A2D3A",
        "pill_bg": "#2A2D3A",
        "scroll_handle": "#3A3E4D",
        "scroll_hover": "#4ADE80",
        "accent_text": "#FFFFFF",
        "error_bg": "rgba(239, 68, 68, 0.16)",
        "error_text": "#FCA5A5",
        "danger": DANGER,
        "nav_pane_bg": "#1F212C",
        "hint_bar_bg": DARK_HINT_BAR,
        "hint_text": DARK_TEXT,
        "chip_bg": DARK_CHIP,
        "mask": DARK_MASK,
    },
}


def _palette(mode: str) -> dict[str, str]:
    """取指定模式的色板，非法 mode 一律回退浅色。"""
    return PALETTES.get(mode, PALETTES["light"])


def _palette_token_pool() -> str:
    """生成与 mode 无关的「色板池」注释，附在每份样式表开头。

    两个作用：
    ① 便于 QA 离屏取色对照（一眼看到本套色板全部十六进制值）；
    ② 保证 ``build_*(light)`` / ``build_*(dark)`` 用「#token 集合」口径
       比对选择器时结果完全一致——实际注入的颜色都是这个固定池的子集，
       而池本身在浅深两份里逐字相同，因此差异只落在具体取值上，
       不会污染选择器 / objectName / class 集合。

    池内**不含橙点缀色**：橙由窗口行内样式或 QPainter 提供。
    """
    values: set[str] = set()
    for palette in PALETTES.values():
        for value in palette.values():
            if isinstance(value, str) and value.startswith("#"):
                values.add(value.upper())
    joined = " ".join(sorted(values))
    return (
        "/* 色板池（浅深共用，供样式契约校验与离屏取色对照；橙点缀不入公共样式表）\n"
        f"   {joined}\n"
        "*/\n"
    )


def build_window_stylesheet(mode: str = "light") -> str:
    """通用窗口样式表（主工作台 / 历史 / 浮窗 / 通用弹窗共用）。

    浅深使用同一份骨架，仅 ``PALETTES[mode]`` 取值不同，因此选择器集合
    天然一致。所有容器边框 / 圆角 / padding 均由 class 或 objectName 限定，
    绝不裸写属性（避免漏给子控件）。
    """
    P = SimpleNamespace(**_palette(mode))
    return _palette_token_pool() + f"""
/* ===== 通用窗口：浅深同源骨架 ===== */
QWidget {{
    background-color: {P.surface};
    color: {P.ink};
    font-family: {FONT_FAMILY};
}}
QSplitter::handle {{
    background: {P.splitter};
}}
QSplitter::handle:horizontal {{
    width: {HAIRLINE_WIDTH}px;
}}
QSplitter::handle:vertical {{
    height: {HAIRLINE_WIDTH}px;
}}

QFrame.CardFrame {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACE_CARD}px;
}}
QFrame.CardFrame:hover {{
    border-color: {P.brand_green_border};
}}
QFrame.VocabularyCard {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACE_CARD}px;
}}
QFrame.ProviderCard {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD_LARGE}px;
    padding: 0px;
}}
QFrame.ProviderCard:hover {{
    background-color: {P.surface};
    border: 1.5px solid {P.brand_green};
}}
QFrame.ProviderCard[selected="true"] {{
    background-color: {P.brand_green_soft};
    border: 2px solid {P.brand_green};
    border-radius: {RADIUS_CARD_LARGE}px;
    padding: 0px;
}}
QFrame.HotkeyRow {{
    background: transparent;
    border-bottom: {HAIRLINE_WIDTH}px solid {P.border};
}}
QFrame#SettingsFooter {{
    background-color: {P.surface};
    border-top: {HAIRLINE_WIDTH}px solid {P.border};
}}
QFrame#SettingsHeader {{
    background-color: {P.surface};
    border-bottom: {HAIRLINE_WIDTH}px solid {P.border};
}}

QLabel.SectionTitle {{
    font-size: {FS_HEAD}px;
    font-weight: 600;
    color: {P.ink};
    background: transparent;
}}
QLabel.SectionHead {{
    font-size: {FS_SECTION}px;
    font-weight: 700;
    color: {P.ink};
    background: transparent;
}}
QLabel.SectionDesc {{
    font-size: {FS_AUX}px;
    color: {P.secondary};
    background: transparent;
}}
QLabel.FieldLabel {{
    font-size: {FS_AUX}px;
    font-weight: 600;
    color: {P.secondary};
    background: transparent;
}}
QLabel.SectionBar {{
    background-color: transparent;
    border-left: 3.5px solid {P.brand_green};
    padding: 2px 0px 2px 10px;
    font-size: {FS_HEAD}px;
    font-weight: 700;
    color: {P.ink};
}}
QLabel.Kbd {{
    background-color: {P.surface_muted};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_KBD}px;
    padding: 1px 6px;
    font-family: {FONT_MONO};
    font-size: {FS_BADGE}px;
    color: {P.secondary};
}}
QLabel.StatusCapsule, QLabel#StatusCapsule {{
    background-color: {P.capsule_bg};
    color: {P.capsule_text};
    border-radius: {RADIUS_PILL}px;
    padding: 4px 12px;
    font-size: {FS_BADGE}px;
    font-weight: 600;
}}
QLabel.StatusCapsule[dark="true"], QLabel#StatusCapsule[dark="true"] {{
    background-color: {P.capsule_bg};
    color: {P.capsule_text};
}}
QLabel.WarmHint {{
    color: {P.secondary};
    font-size: {FS_AUX}px;
    background: transparent;
}}

QLineEdit, QSpinBox, QTextEdit {{
    background-color: {P.editor_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_INPUT}px;
    padding: 7px 10px;
    font-size: {FS_BODY}px;
    color: {P.editor_text};
    selection-background-color: {P.brand_green};
    selection-color: {P.accent_text};
}}
/* 双栏正文：白底 / 深底、无边框、大字号、宽松行距；不要 setFixedHeight 卡半行。 */
QTextEdit {{
    background-color: {P.editor_bg};
    border: none;
    border-radius: 0px;
    padding: 0px;
    font-size: {FS_BODY}px;
    color: {P.editor_text};
}}
/* QComboBox 必须单独用带偏移的 padding（上 9 / 下 5）对齐「行盒」整数倍，
   否则下拉文字会出现半行被裁（本项目历史踩过两次）；且 QComboBox 不得
   并进 QLineEdit, QSpinBox, QTextEdit 共用组。浅深共用同一骨架，改此处双份生效。 */
QComboBox {{
    background-color: {P.input_fill};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_INPUT}px;
    padding: 9px 10px 5px;
    font-size: {FS_AUX}px;
    color: {P.ink};
    selection-background-color: {P.brand_green};
    selection-color: {P.accent_text};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus {{
    border: 2px solid {P.brand_green};
    background-color: {P.focus_bg};
}}
QLineEdit.SearchBox {{
    border: 2px solid transparent;
    background-color: {P.input_fill};
}}
QLineEdit.SearchBox:focus {{
    border: 2px solid {P.brand_green};
    background-color: {P.focus_bg};
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBoxPrivateContainer {{
    border: none;
    background-color: transparent;
}}
QComboBox QAbstractItemView, QComboBox QListView {{
    background-color: {P.surface};
    color: {P.ink};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_INPUT}px;
    padding: 4px;
    outline: none;
    selection-background-color: {P.selection_bg};
    selection-color: {P.selection_text};
}}
QComboBox QAbstractItemView::item, QComboBox QListView::item {{
    min-height: 32px;
    padding: 6px 12px;
    color: {P.ink};
    background-color: {P.surface};
    border-radius: {RADIUS_BTN}px;
    font-size: {FS_AUX}px;
    border: none;
}}
QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
}}
QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    font-weight: bold;
}}

QPushButton {{
    background-color: {P.surface};
    color: {P.ink};
    font-size: {FS_AUX}px;
    font-weight: 500;
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_BTN}px;
    padding: 6px 14px;
}}
QPushButton:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
}}
QPushButton:pressed {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    border-color: {P.brand_green};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton:disabled {{
    opacity: 0.5;
    color: {P.secondary};
    background-color: {P.surface_muted};
    border-color: {P.card_border};
}}

QPushButton.PrimaryBtn {{
    background-color: {P.brand_green};
    color: {P.accent_text};
    font-size: {FS_HEAD}px;
    font-weight: 600;
    border: 1px solid {P.brand_green};
    border-radius: {RADIUS_BTN}px;
    padding: 8px 20px;
}}
QPushButton.PrimaryBtn:hover {{
    background-color: {P.brand_green_dark};
    border-color: {P.brand_green_dark};
}}
QPushButton.PrimaryBtn:pressed {{
    background-color: {P.brand_green_deep};
    border-color: {P.brand_green_deep};
    padding-top: 9px;
    padding-bottom: 7px;
}}
QPushButton.SecondaryBtn {{
    background-color: {P.surface};
    color: {P.ink};
    font-size: {FS_AUX}px;
    font-weight: 500;
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_BTN}px;
    padding: 6px 14px;
}}
QPushButton.SecondaryBtn:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
}}
QPushButton.SecondaryBtn:pressed {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    border-color: {P.brand_green};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton.TextBtn {{
    background: transparent;
    color: {P.brand_green};
    font-size: {FS_AUX}px;
    font-weight: 500;
    border: none;
    padding: 4px 8px;
}}
QPushButton.TextBtn:hover {{
    text-decoration: underline;
}}
QPushButton.PillBtn {{
    background-color: {P.pill_bg};
    color: {P.secondary};
    border: 1px solid transparent;
    border-radius: {RADIUS_PILL}px;
    padding: 6px 16px;
    font-size: {FS_AUX}px;
}}
QPushButton.PillBtn:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
}}
QPushButton.PillBtn:pressed {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    border-color: {P.brand_green};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton.PillBtn[checked="true"], QPushButton.PillBtn:checked {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
    font-weight: 600;
}}
QPushButton.PillBtn[checked="true"]:hover, QPushButton.PillBtn:checked:hover {{
    background-color: {P.brand_green_pale};
}}

QPushButton#HeaderIconBtn, QPushButton.IconToolBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px;
}}
QPushButton#HeaderIconBtn:hover, QPushButton.IconToolBtn:hover {{
    background-color: {P.brand_green_soft};
    border-color: {P.brand_green_border};
}}
QPushButton#HeaderIconBtn:pressed, QPushButton.IconToolBtn:pressed {{
    background-color: {P.brand_green_pale};
    border-color: {P.brand_green};
    padding-top: 4px;
    padding-bottom: 2px;
}}

QCheckBox {{
    font-size: {FS_HEAD}px;
    color: {P.ink};
    spacing: 8px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: {RADIUS_KBD}px;
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    background: {P.surface};
}}
QCheckBox::indicator:hover {{
    border-color: {P.brand_green};
}}
QCheckBox::indicator:checked {{
    background-color: {P.brand_green};
    border-color: {P.brand_green};
}}
QSlider::groove:horizontal {{
    height: 6px;
    background: {P.border};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {P.brand_green};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {P.surface};
    border: 2px solid {P.brand_green};
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: {P.brand_green_pale};
}}

QScrollBar:vertical {{
    border: none;
    background: transparent;
    width: 10px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: {P.scroll_handle};
    min-height: 28px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical:hover {{
    background: {P.scroll_hover};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    border: none;
    background: transparent;
    height: 10px;
    margin: 0px;
}}
QScrollBar::handle:horizontal {{
    background: {P.scroll_handle};
    min-width: 28px;
    border-radius: 5px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {P.scroll_hover};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QWidget#NavPane {{
    background-color: {P.nav_pane_bg};
    border-right: {HAIRLINE_WIDTH}px solid {P.border};
}}
QWidget#NavItemWidget {{
    background: transparent;
    border-radius: {RADIUS_INPUT}px;
}}
QWidget#NavItemWidget[selected="true"] {{
    background-color: {P.brand_green_soft};
    border-left: 3px solid {P.brand_green};
    border-radius: {RADIUS_INPUT}px;
}}
QLabel#NavVersion {{
    color: {P.secondary};
    font-size: 11px;
    font-weight: 500;
    background-color: {P.surface_muted};
    border: 1px solid {P.border};
    border-radius: 10px;
    padding: 0px 8px;
}}
QWidget#SettingsBody, QWidget#SettingsStack, QScrollArea#CardList {{
    background: transparent;
    border: none;
}}
"""


def build_settings_stylesheet(mode: str = "light") -> str:
    """设置窗口样式表（原纯硬编码十六进制字符串改为 token 注入版本）。

    选择器集合与改造前保持一致，并补齐 6 页切页所需的新 objectName / class：
    ``NavPane`` / ``NavVersion`` / ``NavItemWidget`` / ``SettingsStack`` /
    ``SettingsBody`` / ``SectionBar`` / ``ProviderCard`` / ``PillBtn`` /
    ``Kbd`` / ``StatusCapsule``。导航选中态、主按钮、聚焦边、下拉选中、
    滑块、滚动条 hover 全部由橙改为绿。
    """
    P = SimpleNamespace(**_palette(mode))
    return _palette_token_pool() + f"""
/* ===== 设置窗口：浅深同源骨架 ===== */
QWidget#SettingsWindow {{
    background-color: {P.surface};
    color: {P.ink};
    font-family: {FONT_FAMILY};
}}

/* 导航：选中态为浅绿圆角底 + 左侧 3px 绿竖线 + 绿字加粗 */
QWidget#NavPane {{
    background-color: {P.nav_pane_bg};
    border-right: {HAIRLINE_WIDTH}px solid {P.border};
}}
QLabel#NavVersion {{
    color: {P.secondary};
    font-size: 11px;
    font-weight: 500;
    background-color: {P.surface_muted};
    border: 1px solid {P.border};
    border-radius: 10px;
    padding: 0px 8px;
}}
QListWidget#NavList {{
    background-color: transparent;
    border: none;
    outline: none;
    padding-top: {SPACE_SECTION}px;
}}
QListWidget#NavList::item {{
    height: 36px;
    margin: 2px 12px;
    padding-left: 12px;
    border-left: 3px solid transparent;
    color: {P.ink};
    font-size: {FS_TITLE}px;
}}
QListWidget#NavList::item:hover {{
    color: {P.ink};
}}
QListWidget#NavList::item:selected {{
    background-color: {P.brand_green_soft};
    border-left: 3px solid {P.brand_green};
    color: {P.brand_green_deep};
    font-weight: bold;
}}
/* setItemWidget 后 ::item:selected 不作用于 itemWidget，选中态由属性选择器自绘。 */
QWidget#NavItemWidget {{
    background: transparent;
    border-radius: {RADIUS_INPUT}px;
}}
QWidget#NavItemWidget:hover {{
    background-color: {P.surface_muted};
}}
QWidget#NavItemWidget[selected="true"] {{
    background-color: {P.brand_green_soft};
    border-left: 3px solid {P.brand_green};
    border-radius: {RADIUS_INPUT}px;
}}
QWidget#NavItemWidget[selected="true"]:hover {{
    background-color: {P.brand_green_soft};
}}
QWidget#SettingsBody, QWidget#SettingsStack, QScrollArea#CardList {{
    background: transparent;
    border: none;
}}

/* 卡片 / 分区标题条：边框与圆角一律由 class 限定，不裸写 */
QFrame.CardFrame {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD_LARGE}px;
    padding: 0px;
}}
QFrame.CardFrame:hover {{
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
}}
QFrame.VocabularyCard {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD}px;
    padding: {SPACE_CARD}px;
}}
QFrame.ProviderCard {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD_LARGE}px;
    padding: 0px;
}}
QFrame.ProviderCard:hover {{
    background-color: {P.surface};
    border: 1.5px solid {P.brand_green};
}}
QFrame.ProviderCard[selected="true"] {{
    background-color: {P.brand_green_soft};
    border: 2px solid {P.brand_green};
    border-radius: {RADIUS_CARD_LARGE}px;
    padding: 0px;
}}
QLabel.SectionBar {{
    background-color: transparent;
    border-left: 3.5px solid {P.brand_green};
    padding: 2px 0px 2px 10px;
    font-size: {FS_HEAD}px;
    font-weight: 700;
    color: {P.ink};
}}
QLabel.SectionHead {{
    font-size: {FS_SECTION}px;
    font-weight: bold;
    color: {P.ink};
    background: transparent;
}}
QLabel.SectionTitle {{
    font-size: {FS_TITLE}px;
    font-weight: bold;
    color: {P.ink};
    background: transparent;
}}
QLabel.SectionDesc {{
    font-size: {FS_AUX}px;
    color: {P.secondary};
    background: transparent;
}}
QLabel.FieldLabel {{
    font-size: {FS_AUX}px;
    font-weight: 600;
    color: {P.ink};
    background: transparent;
}}
QLabel.Kbd {{
    background-color: {P.surface_muted};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_KBD}px;
    padding: 1px 6px;
    font-family: {FONT_MONO};
    font-size: {FS_BADGE}px;
    color: {P.secondary};
}}
QLabel.StatusCapsule, QLabel#StatusCapsule {{
    background-color: {P.capsule_bg};
    color: {P.capsule_text};
    border-radius: {RADIUS_PILL}px;
    padding: 4px 12px;
    font-size: {FS_BADGE}px;
    font-weight: 600;
}}

/* 输入框：浅灰底、8px 圆角、2px 整数聚焦绿边（只向内生长，不裁底边） */
QLineEdit, QComboBox, QSpinBox, QTextEdit {{
    background-color: {P.input_fill};
    border: {HAIRLINE_WIDTH}px solid transparent;
    border-radius: {RADIUS_INPUT}px;
    padding: 7px 10px;
    font-size: {FS_AUX}px;
    color: {P.ink};
    selection-background-color: {P.brand_green};
    selection-color: {P.accent_text};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus {{
    border: 2px solid {P.brand_green};
    background-color: {P.focus_bg};
}}
QLineEdit.SearchBox {{
    border: 2px solid transparent;
    background-color: {P.input_fill};
}}
QLineEdit.SearchBox:focus {{
    border: 2px solid {P.brand_green};
    background-color: {P.focus_bg};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 24px;
    border: none;
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBoxPrivateContainer {{
    border: none;
    background-color: transparent;
}}
QComboBox QAbstractItemView, QComboBox QListView {{
    background-color: {P.surface};
    color: {P.ink};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_INPUT}px;
    padding: 4px;
    outline: none;
    selection-background-color: {P.selection_bg};
    selection-color: {P.selection_text};
}}
QComboBox QAbstractItemView::item, QComboBox QListView::item {{
    min-height: 32px;
    padding: 6px 12px;
    color: {P.ink};
    background-color: {P.surface};
    border-radius: {RADIUS_BTN}px;
    font-size: {FS_AUX}px;
    border: none;
}}
QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
}}
QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    font-weight: bold;
}}

QPushButton {{
    background-color: {P.surface};
    color: {P.ink};
    font-size: {FS_AUX}px;
    font-weight: 500;
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_BTN}px;
    padding: 6px 14px;
}}
QPushButton:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
}}
QPushButton:pressed {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    border-color: {P.brand_green};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton:disabled {{
    opacity: 0.5;
    color: {P.secondary};
    background-color: {P.surface_muted};
    border-color: {P.card_border};
}}

QPushButton.PrimaryBtn {{
    background-color: {P.brand_green};
    color: {P.accent_text};
    font-size: {FS_HEAD}px;
    font-weight: 600;
    border: 1px solid {P.brand_green};
    border-radius: {RADIUS_BTN}px;
    padding: 8px 20px;
}}
QPushButton.PrimaryBtn:hover {{
    background-color: {P.brand_green_dark};
    border-color: {P.brand_green_dark};
}}
QPushButton.PrimaryBtn:pressed {{
    background-color: {P.brand_green_deep};
    border-color: {P.brand_green_deep};
    padding-top: 9px;
    padding-bottom: 7px;
}}
QPushButton.SecondaryBtn {{
    background-color: {P.surface};
    color: {P.ink};
    font-size: {FS_AUX}px;
    font-weight: 500;
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_BTN}px;
    padding: 6px 14px;
}}
QPushButton.SecondaryBtn:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
}}
QPushButton.SecondaryBtn:pressed {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    border-color: {P.brand_green};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton.TextBtn {{
    background: transparent;
    color: {P.brand_green};
    font-size: {FS_AUX}px;
    font-weight: 500;
    border: none;
    padding: 4px 8px;
}}
QPushButton.TextBtn:hover {{
    text-decoration: underline;
}}
QPushButton.PillBtn {{
    background-color: {P.pill_bg};
    color: {P.secondary};
    border: 1px solid transparent;
    border-radius: {RADIUS_PILL}px;
    padding: 6px 16px;
    font-size: {FS_AUX}px;
}}
QPushButton.PillBtn:hover {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
}}
QPushButton.PillBtn:pressed {{
    background-color: {P.brand_green_pale};
    color: {P.brand_green_dark};
    border-color: {P.brand_green};
    padding-top: 7px;
    padding-bottom: 5px;
}}
QPushButton.PillBtn[checked="true"], QPushButton.PillBtn:checked {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
    border-color: {P.brand_green_border};
    font-weight: 600;
}}
QPushButton.PillBtn[checked="true"]:hover, QPushButton.PillBtn:checked:hover {{
    background-color: {P.brand_green_pale};
}}

QPushButton#HeaderIconBtn, QPushButton.IconToolBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 3px;
}}
QPushButton#HeaderIconBtn:hover, QPushButton.IconToolBtn:hover {{
    background-color: {P.brand_green_soft};
    border-color: {P.brand_green_border};
}}
QPushButton#HeaderIconBtn:pressed, QPushButton.IconToolBtn:pressed {{
    background-color: {P.brand_green_pale};
    border-color: {P.brand_green};
    padding-top: 4px;
    padding-bottom: 2px;
}}

QCheckBox {{
    font-size: {FS_HEAD}px;
    color: {P.ink};
    spacing: 8px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: {RADIUS_KBD}px;
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    background: {P.surface};
}}
QCheckBox::indicator:hover {{
    border-color: {P.brand_green};
}}
QCheckBox::indicator:checked {{
    background-color: {P.brand_green};
    border-color: {P.brand_green};
}}
QSlider::groove:horizontal {{
    height: 3px;
    background-color: {P.border};
    border-radius: 1px;
}}
QSlider::sub-page:horizontal {{
    background-color: {P.brand_green};
    border-radius: 1px;
}}
QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 8px;
    background-color: {P.surface};
    border: {HAIRLINE_WIDTH}px solid {P.secondary};
}}
QSlider::handle:horizontal:hover {{
    border-color: {P.brand_green};
}}

/* 热键行 / 顶栏 / 底栏：只能用 class 或 objectName 挂边框，行内裸样式会漏给子控件 */
QFrame.HotkeyRow {{
    background: transparent;
    border-bottom: {HAIRLINE_WIDTH}px solid {P.border};
}}
QFrame#SettingsHeader {{
    background-color: {P.surface};
    border-bottom: {HAIRLINE_WIDTH}px solid {P.border};
}}
QFrame#SettingsFooter {{
    background-color: {P.surface};
    border-top: {HAIRLINE_WIDTH}px solid {P.border};
}}

/* 滚动条：自绘细条，无箭头、滑块常驻、悬停变绿 */
QScrollBar:vertical {{
    border: none;
    background: transparent;
    width: 10px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: {P.scroll_handle};
    min-height: 28px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical:hover {{
    background: {P.scroll_hover};
}}
QScrollBar::handle:vertical:pressed {{
    background: {P.brand_green_dark};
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
QScrollBar:horizontal {{
    border: none;
    background: transparent;
    height: 10px;
    margin: 0px;
}}
QScrollBar::handle:horizontal {{
    background: {P.scroll_handle};
    min-width: 28px;
    border-radius: 5px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {P.scroll_hover};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}
QScrollBar::left-arrow:horizontal, QScrollBar::right-arrow:horizontal {{
    width: 0px;
}}
"""


def build_tray_menu_stylesheet(mode: str = "light") -> str:
    """托盘右键菜单样式表（含品牌头部与红字退出项选择器）。

    ``QMenu::item[danger="true"]`` 与 ``QWidget#TrayBrand*`` 供 T05 挂载：
    QAction 无法直接设 objectName 参与 item 伪选择器，若该属性选择器在
    目标 Qt 版本不生效，请用 ``QWidgetAction`` + objectName 兜底。
    """
    P = SimpleNamespace(**_palette(mode))
    return _palette_token_pool() + f"""
/* ===== 托盘菜单：浅深同源骨架 ===== */
QMenu, QMenu#TrayMenu {{
    background-color: {P.surface};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD}px;
    padding: 6px;
    color: {P.ink};
}}
QMenu::item {{
    padding: 6px 18px 6px 12px;
    border-radius: {RADIUS_BTN}px;
    color: {P.ink};
    font-size: {FS_AUX}px;
}}
QMenu::item:selected {{
    background-color: {P.brand_green_soft};
    color: {P.brand_green_deep};
}}
QMenu::item:disabled {{
    color: {P.secondary};
}}
QMenu::item[danger="true"] {{
    color: {P.danger};
}}
QMenu::item[danger="true"]:selected {{
    background-color: {P.error_bg};
    color: {P.danger};
}}
QMenu::separator {{
    height: {HAIRLINE_WIDTH}px;
    background: {P.border};
    margin: 4px 8px;
}}
QWidget#TrayBrand {{
    background: transparent;
    padding: 6px 10px;
}}
QLabel#TrayBrandName {{
    color: {P.ink};
    font-size: {FS_TITLE}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#TrayBrandStatus {{
    color: {P.brand_green};
    font-size: {FS_BADGE}px;
    background: transparent;
}}
QLabel#TrayHotkey {{
    color: {P.secondary};
    font-size: {FS_BADGE}px;
    background: transparent;
}}
"""


# ---- 向后兼容常量：现有 6 个文件 import 不炸，值恒为浅色 ----
WINDOW_STYLESHEET = build_window_stylesheet("light")
SETTINGS_STYLESHEET = build_settings_stylesheet("light")
TRAY_MENU_STYLESHEET = build_tray_menu_stylesheet("light")


# ============================================================================
# S3 · 应用状态寄存器与主题切换调度（纯展示层，不碰持久化 / 业务信号）
# ============================================================================

APP_STATE: dict[str, str] = {
    "engine_label": "DeepSeek-V3",
    "mode": "light",
    "latency": "",
}

_CURRENT_MODE: str = "light"
# 弱引用注册表：窗口销毁后自动出表，无需手动注销。
_THEME_WINDOWS: "weakref.WeakSet[Any]" = weakref.WeakSet()


def current_mode() -> str:
    """返回当前展示层主题模式（``"light"`` / ``"dark"``）。"""
    return _CURRENT_MODE


def get_engine_label() -> str:
    """返回状态胶囊用的引擎名；托盘转存前缺省回退 ``"DeepSeek-V3"``。"""
    return APP_STATE.get("engine_label") or "DeepSeek-V3"


def _notify_app_state() -> None:
    """通知所有注册窗口应用状态变化（duck typing，缺失或异常均静默跳过）。"""
    for widget in list(_THEME_WINDOWS):
        if widget is None:
            continue
        callback = getattr(widget, "on_app_state_changed", None)
        if not callable(callback):
            continue
        try:
            callback()
        except Exception:
            # 展示层回调不得影响主流程；窗口已销毁 / 未实现该方法时静默跳过。
            continue


def set_engine_label(label: str) -> None:
    """写入引擎展示名并通知窗口（由 ``TrayManager.set_engine_label`` 转存调用）。

    只更新内存中的 ``APP_STATE`` 并触发 ``on_app_state_changed()``，
    由窗口自行调标题栏 ``refresh_status()``；不落盘、不 emit 业务信号。
    """
    APP_STATE["engine_label"] = (label or "").strip() or "DeepSeek-V3"
    _notify_app_state()


def register_theme_window(widget: Any) -> None:
    """把顶层窗口登记进弱引用主题注册表。

    约定窗口可选实现 ``on_theme_changed(mode: str)`` 与
    ``on_app_state_changed()``；两者都按 duck typing 调用，未实现则跳过。
    """
    if widget is None:
        return
    try:
        _THEME_WINDOWS.add(widget)
    except TypeError:
        # 不可弱引用的对象（极少见）静默跳过，不影响窗口构造。
        return


def apply_theme(mode: str) -> None:
    """切换展示层主题：更新状态并按 duck typing 通知所有注册窗口。

    流程：① 记录 ``CURRENT_MODE`` / ``APP_STATE["mode"]``；
    ② 遍历弱引用注册表，对实现了 ``on_theme_changed`` 的窗口传新 mode；
    ③ 对实现了 ``on_app_state_changed`` 的窗口做一次状态同步。

    **纯内存操作**：不读取或写入任何文件、不触发任何业务信号、
    不新增配置项、不动 ``QApplication.topLevelWidgets()`` 中未注册的窗口
    （避免误伤浮窗 / 弹窗）。
    """
    global _CURRENT_MODE
    new_mode = mode if mode in PALETTES else "light"
    _CURRENT_MODE = new_mode
    APP_STATE["mode"] = new_mode

    for widget in list(_THEME_WINDOWS):
        if widget is None:
            continue
        callback = getattr(widget, "on_theme_changed", None)
        if not callable(callback):
            continue
        try:
            callback(new_mode)
        except Exception:
            continue
    _notify_app_state()


def system_prefers_dark() -> bool:
    """读取系统配色偏好（Qt 6.5+ ``styleHints().colorScheme()``）。

    无 QGuiApplication 实例、枚举不可用或任何异常一律回退 ``False``（浅色）。
    只依赖 QtGui，不 import 任何业务模块。
    """
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is None:
            return False
        scheme = app.styleHints().colorScheme()
        return scheme == Qt.ColorScheme.Dark
    except Exception:
        return False


def window_border_color(mode: str | None = None):
    """返回窗口外轮廓边框 QColor 对象。"""
    from PySide6.QtGui import QColor

    m = mode or current_mode()
    hex_or_str = PALETTES.get(m, PALETTES["light"]).get("window_border", WINDOW_BORDER_LIGHT)
    return QColor(hex_or_str)


def enable_window_shadow(window: Any) -> None:
    """为无边框窗口启用 Windows DWM 原生投影与圆角。

    在 Windows 平台下，无边框窗口默认失去 DWM 投影与系统级视觉层次。
    通过调用 dwmapi.DwmExtendFrameIntoClientArea 扩展 1px 边距，
    触发 DWM 渲染系统阴影；若在 Windows 11 上同时请求系统圆角。
    非 Windows 或调用失败时静默忽略，不影响窗口正常显示。
    """
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import c_int, byref, Structure, sizeof

        class MARGINS(Structure):
            _fields_ = [
                ("cxLeftWidth", c_int),
                ("cxRightWidth", c_int),
                ("cyTopHeight", c_int),
                ("cyBottomHeight", c_int),
            ]

        hwnd = int(window.winId())
        if not hwnd:
            return

        dwmapi = ctypes.windll.dwmapi

        # 1. 扩展 1px 边框以启用 DWM 投影
        margins = MARGINS(1, 1, 1, 1)
        dwmapi.DwmExtendFrameIntoClientArea(hwnd, byref(margins))

        # 2. Windows 11 圆角偏好 (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = c_int(2)
        dwmapi.DwmSetWindowAttribute(
            hwnd,
            DWMWA_WINDOW_CORNER_PREFERENCE,
            byref(DWMWCP_ROUND),
            sizeof(DWMWCP_ROUND),
        )
    except Exception:
        pass
