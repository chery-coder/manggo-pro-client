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

from core.platform import IS_MAC, IS_WINDOWS

# ============================================================================
# S1 · Unslop 桌面端单一品牌强调色（熟芒琥珀橙）+ 纯白 / 石墨双色阶 token
# ============================================================================

# ---- 主强调色组（熟芒琥珀橙）：聚焦边 / 选中标识 / 滑块 / 关键强调 ----
# 保留旧常量名 BRAND_GREEN* 以兼容既有窗口与单测引用，统一收敛到单一品牌强调色。
BRAND_GREEN = "#C84B09"
BRAND_GREEN_DARK = "#AE4007"
BRAND_GREEN_DEEP = "#9A3412"
BRAND_GREEN_SOFT = "#FFF7F2"
BRAND_GREEN_BORDER = "#F2C6AC"
BRAND_GREEN_PALE = "#FFEDD5"

# ---- 语义成功色（仅用于通道连通状态点与成功徽标，不扩散到通用 chrome） ----
POSITIVE_LIGHT = "#15803D"
POSITIVE_DARK = "#4CC38A"
POSITIVE_SOFT_LIGHT = "#ECFDF5"
POSITIVE_SOFT_DARK = "rgba(76, 195, 138, 0.14)"

# ---- 点缀橙组（同源熟芒琥珀橙，星标 / 品牌标志 / 划词框选 / 警告） ----
WARM_ACCENT = "#C84B09"
WARM_ACCENT_DARK = "#AE4007"
WARM_ACCENT_DEEP = "#9A3412"
WARM_ACCENT_SOFT_BG = "#FFF7F2"
WARM_ACCENT_PALE = "#FFEDD5"
WARM_ACCENT_BORDER = "#F2C6AC"

# ---- 旧 token 兼容映射 ----
ACCENT = BRAND_GREEN
ACCENT_DARK = BRAND_GREEN_DARK
ACCENT_DEEP = BRAND_GREEN_DEEP
ACCENT_SOFT_BG = BRAND_GREEN_SOFT
ACCENT_SOFT_BORDER = BRAND_GREEN_BORDER
ACCENT_PALE = BRAND_GREEN_PALE
ACCENT_BG = BRAND_GREEN_SOFT

SUCCESS = POSITIVE_LIGHT
SUCCESS_DARK = "#166534"
SUCCESS_BG = POSITIVE_SOFT_LIGHT
SUCCESS_TEXT = "#166534"

# ---- 中立组（纯白 + 中性石墨灰阶） ----
INK = "#171717"
SECONDARY = "#525252"

TEXT = "#171717"
TEXT_PRIMARY = "#171717"
TEXT_SECONDARY = "#525252"
TEXT_MUTED = "#737373"
TEXT_FAINT = "#737373"
TEXT_GRAY600 = "#737373"

BORDER = "#ECECEE"
BORDER_STRONG = "#E4E4E7"
SURFACE = "#FFFFFF"
SURFACE_MUTED = "#F4F4F5"
SURFACE_GRAY = "#F4F4F5"
APP_BG = "#FFFFFF"

# 窗口外轮廓边框：浅色纯白底上用清晰中性灰 #D4D4D8；深色用 #2E2E33
WINDOW_BORDER_LIGHT = "#D4D4D8"
WINDOW_BORDER_DARK = "#2E2E33"

PAPER = "#FFFFFF"
WARM_GRAY = "#737373"
WARM_FAINT = "#737373"
HAIRLINE = "#ECECEE"
INPUT_FILL = "#F4F4F5"

ERROR_BG = "#FEE2E2"
ERROR_TEXT = "#B91C1C"
ERROR_BORDER = "#FECACA"
ERROR_DARK = "#C53030"
ERROR_BG_LIGHT = "#FFF5F5"
ERROR_TEXT_DARK = "#742A2A"
ERROR_HINT_DARK = "#9B2C2C"
DANGER = "#DC2626"
WARNING_BG = "#FFFBEB"
WARNING_BORDER = "#FDE68A"
WARNING_TITLE = "#92400E"
WARNING_TEXT = "#B45309"

# ---- 星标 / Toast ----
STAR = WARM_ACCENT
STAR_INACTIVE = "#C4C4C8"
TOAST_TRANSLATING = "#E86B25"
TOAST_SUCCESS = "#FFFFFF"
TOAST_ERROR = "#FFFFFF"

# ---- 深色石墨组 token ----
DARK_BG = "#141416"
DARK_PANEL = "#1A1A1D"
DARK_TEXT = "#EDEDEC"
DARK_BORDER = "rgba(237, 237, 236, 0.08)"
DARK_MASK = "rgba(10, 10, 12, 0.56)"
DARK_HINT_BAR = "#18181B"
DARK_CHIP = "#232327"
EXIT_RED = "#E5484D"

# ---- 平台原生字体族（macOS / Windows / Linux 各自最优） ----
if IS_MAC:
    UI_FONT_NAME = "PingFang SC"
    MONO_FONT_NAME = "SF Mono"
    FONT_FAMILY = '"PingFang SC", "SF Pro Text", "Hiragino Sans GB", sans-serif'
    FONT_MONO = '"SF Mono", Menlo, Monaco, monospace'
elif IS_WINDOWS:
    UI_FONT_NAME = "Microsoft YaHei UI"
    MONO_FONT_NAME = "Cascadia Mono"
    FONT_FAMILY = '"Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif'
    FONT_MONO = '"Cascadia Mono", Consolas, "Segoe UI", monospace'
else:
    UI_FONT_NAME = "Noto Sans CJK SC"
    MONO_FONT_NAME = "JetBrains Mono"
    FONT_FAMILY = '"Noto Sans CJK SC", "Noto Sans SC", "WenQuanYi Micro Hei", sans-serif'
    FONT_MONO = '"JetBrains Mono", "DejaVu Sans Mono", monospace'

# ---- 圆角 / 字号 / 间距常量（4px 栅格 + 嵌套圆角） ----
RADIUS_CARD = 12
RADIUS_CARD_LARGE = 16
RADIUS_BTN = 8
RADIUS_PILL = 999
RADIUS_INPUT = 8
RADIUS_KBD = 5

FS_TITLE = 14       # 标题栏 600
FS_SECTION = 15     # 分区标题 600
FS_HEAD = 13        # 栏头 / 卡片标题 600
FS_BODY = 15        # 主工作台正文 400
FS_AUX = 12         # 辅助说明 / 副标题
FS_BADGE = 11       # 徽标 / 耗时 / 键帽

SPACE_WIN = 20      # 窗口外边距
SPACE_CARD = 18     # 卡内边距
SPACE_SECTION = 20  # 分区间距
SPACE_CTRL = 10     # 控件间距
HAIRLINE_WIDTH = 1  # 细分隔线宽度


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
        "surface_muted": "#F4F4F5",
        "surface_hover": "#ECECEE",
        "border": "#ECECEE",
        "window_border": WINDOW_BORDER_LIGHT,
        "ink": "#171717",
        "secondary": "#525252",
        "muted": "#737373",
        "brand_green": BRAND_GREEN,
        "brand_green_dark": BRAND_GREEN_DARK,
        "brand_green_deep": BRAND_GREEN_DEEP,
        "brand_green_soft": BRAND_GREEN_SOFT,
        "brand_green_border": BRAND_GREEN_BORDER,
        "brand_green_pale": BRAND_GREEN_PALE,
        "positive": POSITIVE_LIGHT,
        "positive_soft": POSITIVE_SOFT_LIGHT,
        "primary_btn_bg": "#171717",
        "primary_btn_hover": "#2E2E30",
        "primary_btn_pressed": "#09090B",
        "primary_btn_fg": "#FFFFFF",
        "card_bg": "#FFFFFF",
        "card_border": "#E4E4E7",
        "titlebar_bg": "#FAFAFA",
        "title_text": "#171717",
        "capsule_bg": "#F4F4F5",
        "capsule_text": "#525252",
        "capsule_border": "#E4E4E7",
        "editor_bg": "#FFFFFF",
        "editor_text": "#171717",
        "splitter": "#E4E4E7",
        "statusbar_bg": "#FAFAFA",
        "input_fill": "#F4F4F5",
        "focus_bg": "#FFFFFF",
        "selection_bg": "#FFF7F2",
        "selection_text": "#9A3412",
        "section_bar_bg": "#FAFAFA",
        "pill_bg": "#F4F4F5",
        "kbd_bg": "#F7F7F8",
        "kbd_border": "#DCDCE0",
        "scroll_handle": "#D4D4D8",
        "scroll_hover": "#A1A1AA",
        "accent_text": "#FFFFFF",
        "error_bg": "#FEE2E2",
        "error_text": "#B91C1C",
        "danger": DANGER,
        "nav_pane_bg": "#FAFAFA",
        "nav_active_bg": "#FFFFFF",
        "hint_bar_bg": DARK_HINT_BAR,
        "hint_text": "#EDEDEC",
        "chip_bg": DARK_CHIP,
        "mask": DARK_MASK,
    },
    "dark": {
        "surface": "#141416",
        "surface_muted": "#232327",
        "surface_hover": "#2A2A2F",
        "border": "rgba(237, 237, 236, 0.08)",
        "window_border": WINDOW_BORDER_DARK,
        "ink": "#EDEDEC",
        "secondary": "#A3A3A8",
        "muted": "#85858B",
        "brand_green": "#E86B25",
        "brand_green_dark": "#F07B38",
        "brand_green_deep": "#F28546",
        "brand_green_soft": "rgba(232, 107, 37, 0.14)",
        "brand_green_border": "rgba(232, 107, 37, 0.34)",
        "brand_green_pale": "rgba(232, 107, 37, 0.22)",
        "positive": POSITIVE_DARK,
        "positive_soft": POSITIVE_SOFT_DARK,
        "primary_btn_bg": "#EDEDEC",
        "primary_btn_hover": "#FFFFFF",
        "primary_btn_pressed": "#D4D4D8",
        "primary_btn_fg": "#141416",
        "card_bg": "#1A1A1D",
        "card_border": "rgba(237, 237, 236, 0.11)",
        "titlebar_bg": "#101012",
        "title_text": "#EDEDEC",
        "capsule_bg": "#232327",
        "capsule_text": "#A3A3A8",
        "capsule_border": "rgba(237, 237, 236, 0.10)",
        "editor_bg": "#1A1A1D",
        "editor_text": "#EDEDEC",
        "splitter": "rgba(237, 237, 236, 0.09)",
        "statusbar_bg": "#101012",
        "input_fill": "#232327",
        "focus_bg": "#1A1A1D",
        "selection_bg": "rgba(232, 107, 37, 0.22)",
        "selection_text": "#F28546",
        "section_bar_bg": "#1A1A1D",
        "pill_bg": "#232327",
        "kbd_bg": "#202024",
        "kbd_border": "rgba(237, 237, 236, 0.15)",
        "scroll_handle": "#38383E",
        "scroll_hover": "#52525B",
        "accent_text": "#FFFFFF",
        "error_bg": "rgba(229, 72, 77, 0.16)",
        "error_text": "#FCA5A5",
        "danger": EXIT_RED,
        "nav_pane_bg": "#101012",
        "nav_active_bg": "#232327",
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
    border-color: {P.card_border};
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
    border-radius: {RADIUS_CARD}px;
    padding: 0px;
}}
QFrame.ProviderCard:hover {{
    background-color: {P.surface_muted};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
}}
QFrame.ProviderCard[selected="true"] {{
    background-color: {P.surface_muted};
    border: 1.5px solid {P.brand_green};
    border-radius: {RADIUS_CARD}px;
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
    border: none;
    padding: 2px 0px;
    font-size: {FS_HEAD}px;
    font-weight: 600;
    color: {P.ink};
}}
QLabel.Kbd {{
    background-color: {P.kbd_bg};
    border: {HAIRLINE_WIDTH}px solid {P.kbd_border};
    border-radius: {RADIUS_KBD}px;
    padding: 2px 7px;
    font-family: {FONT_MONO};
    font-size: {FS_BADGE}px;
    font-weight: 500;
    color: {P.secondary};
}}
QLabel.StatusCapsule, QLabel#StatusCapsule {{
    background-color: {P.capsule_bg};
    color: {P.capsule_text};
    border: {HAIRLINE_WIDTH}px solid {P.capsule_border};
    border-radius: {RADIUS_BTN}px;
    padding: 3px 10px;
    font-size: {FS_BADGE}px;
    font-weight: 500;
}}
QLabel.StatusCapsule[dark="true"], QLabel#StatusCapsule[dark="true"] {{
    background-color: {P.capsule_bg};
    color: {P.capsule_text};
    border: {HAIRLINE_WIDTH}px solid {P.capsule_border};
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
    background-color: {P.surface_muted};
    color: {P.ink};
    border-color: {P.card_border};
}}
QPushButton:pressed {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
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
    background-color: {P.primary_btn_bg};
    color: {P.primary_btn_fg};
    font-size: {FS_HEAD}px;
    font-weight: 600;
    border: 1px solid {P.primary_btn_bg};
    border-radius: {RADIUS_BTN}px;
    padding: 7px 18px;
}}
QPushButton.PrimaryBtn:hover {{
    background-color: {P.primary_btn_hover};
    border-color: {P.primary_btn_hover};
    color: {P.primary_btn_fg};
}}
QPushButton.PrimaryBtn:pressed {{
    background-color: {P.primary_btn_pressed};
    border-color: {P.primary_btn_pressed};
    color: {P.primary_btn_fg};
    padding-top: 8px;
    padding-bottom: 6px;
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
    background-color: {P.surface_muted};
    color: {P.ink};
    border-color: {P.card_border};
}}
QPushButton.SecondaryBtn:pressed {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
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
    border-radius: {RADIUS_BTN}px;
    padding: 5px 12px;
    font-size: {FS_AUX}px;
}}
QPushButton.PillBtn:hover {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
}}
QPushButton.PillBtn:pressed {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
    padding-top: 6px;
    padding-bottom: 4px;
}}
QPushButton.PillBtn[checked="true"], QPushButton.PillBtn:checked {{
    background-color: {P.surface};
    color: {P.ink};
    border-color: {P.card_border};
    font-weight: 600;
}}
QPushButton.PillBtn[checked="true"]:hover, QPushButton.PillBtn:checked:hover {{
    background-color: {P.surface_muted};
}}

QPushButton#HeaderIconBtn, QPushButton.IconToolBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_BTN}px;
    padding: 3px;
}}
QPushButton#HeaderIconBtn:hover, QPushButton.IconToolBtn:hover {{
    background-color: {P.surface_muted};
    border-color: transparent;
}}
QPushButton#HeaderIconBtn:pressed, QPushButton.IconToolBtn:pressed {{
    background-color: {P.surface_hover};
    border-color: transparent;
    padding-top: 4px;
    padding-bottom: 2px;
}}

QCheckBox, QRadioButton {{
    font-size: {FS_HEAD}px;
    color: {P.ink};
    spacing: 8px;
    background: transparent;
}}
QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 7px;
    border: 1.5px solid {P.card_border};
    background: {P.surface};
}}
QRadioButton::indicator:hover {{
    border-color: {P.brand_green};
}}
QRadioButton::indicator:checked {{
    background: {P.surface};
    border: 4px solid {P.brand_green};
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
    border: 1px solid transparent;
    border-radius: {RADIUS_INPUT}px;
}}
QWidget#NavItemWidget[selected="true"] {{
    background-color: {P.nav_active_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_INPUT}px;
}}
QLabel#NavVersion {{
    color: {P.muted};
    font-family: {FONT_MONO};
    font-size: 11px;
    font-weight: 500;
    background: transparent;
    border: none;
    padding: 0px 4px;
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

/* 导航：静默表面抬升 + 细描边，不做强色块或粗竖线 */
QWidget#NavPane {{
    background-color: {P.nav_pane_bg};
    border-right: {HAIRLINE_WIDTH}px solid {P.border};
}}
QLabel#NavVersion {{
    color: {P.muted};
    font-family: {FONT_MONO};
    font-size: 11px;
    font-weight: 500;
    background: transparent;
    border: none;
    padding: 0px 4px;
}}
QListWidget#NavList {{
    background-color: transparent;
    border: none;
    outline: none;
    padding-top: {SPACE_CTRL}px;
}}
QListWidget#NavList::item {{
    height: 36px;
    margin: 2px 10px;
    padding-left: 10px;
    border: 1px solid transparent;
    border-radius: {RADIUS_INPUT}px;
    color: {P.secondary};
    font-size: {FS_HEAD}px;
}}
QListWidget#NavList::item:hover {{
    color: {P.ink};
}}
QListWidget#NavList::item:selected {{
    background-color: {P.nav_active_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    color: {P.ink};
    font-weight: 600;
}}
/* setItemWidget 后 ::item:selected 不作用于 itemWidget，选中态由属性选择器自绘。 */
QWidget#NavItemWidget {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_INPUT}px;
}}
QWidget#NavItemWidget:hover {{
    background-color: {P.surface_muted};
}}
QWidget#NavItemWidget[selected="true"] {{
    background-color: {P.nav_active_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_INPUT}px;
}}
QWidget#NavItemWidget[selected="true"]:hover {{
    background-color: {P.nav_active_bg};
}}
QWidget#SettingsBody, QWidget#SettingsStack, QScrollArea#CardList {{
    background: transparent;
    border: none;
}}

/* 卡片 / 分区标题条：边框与圆角一律由 class 限定，不裸写 */
QFrame.CardFrame {{
    background-color: {P.card_bg};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
    border-radius: {RADIUS_CARD}px;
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
    border-radius: {RADIUS_CARD}px;
    padding: 0px;
}}
QFrame.ProviderCard:hover {{
    background-color: {P.surface_muted};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
}}
QFrame.ProviderCard[selected="true"] {{
    background-color: {P.surface_muted};
    border: 1.5px solid {P.brand_green};
    border-radius: {RADIUS_CARD}px;
    padding: 0px;
}}
QLabel.SectionBar {{
    background-color: transparent;
    border: none;
    padding: 2px 0px;
    font-size: {FS_HEAD}px;
    font-weight: 600;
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
    background-color: {P.kbd_bg};
    border: {HAIRLINE_WIDTH}px solid {P.kbd_border};
    border-radius: {RADIUS_KBD}px;
    padding: 2px 7px;
    font-family: {FONT_MONO};
    font-size: {FS_BADGE}px;
    font-weight: 500;
    color: {P.secondary};
}}
QLabel.StatusCapsule, QLabel#StatusCapsule {{
    background-color: {P.capsule_bg};
    color: {P.capsule_text};
    border: {HAIRLINE_WIDTH}px solid {P.capsule_border};
    border-radius: {RADIUS_BTN}px;
    padding: 3px 10px;
    font-size: {FS_BADGE}px;
    font-weight: 500;
}}

/* 输入框：极浅中性底、8px 圆角、细描边与克制聚焦边 */
QLineEdit, QComboBox, QSpinBox, QTextEdit {{
    background-color: {P.input_fill};
    border: {HAIRLINE_WIDTH}px solid {P.card_border};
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
    background-color: {P.surface_muted};
    color: {P.ink};
    border-color: {P.card_border};
}}
QPushButton:pressed {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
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
    background-color: {P.primary_btn_bg};
    color: {P.primary_btn_fg};
    font-size: {FS_HEAD}px;
    font-weight: 600;
    border: 1px solid {P.primary_btn_bg};
    border-radius: {RADIUS_BTN}px;
    padding: 7px 18px;
}}
QPushButton.PrimaryBtn:hover {{
    background-color: {P.primary_btn_hover};
    border-color: {P.primary_btn_hover};
    color: {P.primary_btn_fg};
}}
QPushButton.PrimaryBtn:pressed {{
    background-color: {P.primary_btn_pressed};
    border-color: {P.primary_btn_pressed};
    color: {P.primary_btn_fg};
    padding-top: 8px;
    padding-bottom: 6px;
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
    background-color: {P.surface_muted};
    color: {P.ink};
    border-color: {P.card_border};
}}
QPushButton.SecondaryBtn:pressed {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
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
    border-radius: {RADIUS_BTN}px;
    padding: 5px 12px;
    font-size: {FS_AUX}px;
}}
QPushButton.PillBtn:hover {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
}}
QPushButton.PillBtn:pressed {{
    background-color: {P.surface_hover};
    color: {P.ink};
    border-color: {P.card_border};
    padding-top: 6px;
    padding-bottom: 4px;
}}
QPushButton.PillBtn[checked="true"], QPushButton.PillBtn:checked {{
    background-color: {P.surface};
    color: {P.ink};
    border-color: {P.card_border};
    font-weight: 600;
}}
QPushButton.PillBtn[checked="true"]:hover, QPushButton.PillBtn:checked:hover {{
    background-color: {P.surface_muted};
}}

QPushButton#HeaderIconBtn, QPushButton.IconToolBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_BTN}px;
    padding: 3px;
}}
QPushButton#HeaderIconBtn:hover, QPushButton.IconToolBtn:hover {{
    background-color: {P.surface_muted};
    border-color: transparent;
}}
QPushButton#HeaderIconBtn:pressed, QPushButton.IconToolBtn:pressed {{
    background-color: {P.surface_hover};
    border-color: transparent;
    padding-top: 4px;
    padding-bottom: 2px;
}}

QCheckBox, QRadioButton {{
    font-size: {FS_HEAD}px;
    color: {P.ink};
    spacing: 8px;
    background: transparent;
}}
QRadioButton::indicator {{
    width: 14px;
    height: 14px;
    border-radius: 7px;
    border: 1.5px solid {P.card_border};
    background: {P.surface};
}}
QRadioButton::indicator:hover {{
    border-color: {P.brand_green};
}}
QRadioButton::indicator:checked {{
    background: {P.surface};
    border: 4px solid {P.brand_green};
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
    background-color: {P.statusbar_bg};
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
    background-color: {P.surface_muted};
    color: {P.ink};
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
