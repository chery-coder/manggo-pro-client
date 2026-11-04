"""
UI 展示层唯一色板与样式来源。

规则：
- 所有窗口只用这里的 token / 样式函数，不再各写一套十六进制颜色。
- 色板以设置窗口原有的琥珀主题为准（#EA580C 系），悬浮窗 / 主窗口
  原来用的 #e67e22 / #27ae60 统一收敛到这套色板，行为与布局不变。
- SETTINGS_STYLESHEET 由 settings_window.py 迁移至此，settings_window.py
  改为从这里导入，避免两份样式漂移。原先块里的十六进制字面量已统一换成
  上面的令牌（渲染结果与替换前逐字符相等，已用字符串比对验证），QSS 自带
  的大括号在 f-string 中写成双括号；改这块时务必保持 f 前缀。
"""

# ---- 色板（方案 A · 留白 + 托盘图标橙色，2026-10-28 定稿） ----
# 全应用只用两档文字色 + 一档细线 + 一个主题色；其余旧 token 全部
# 收敛到这组值上，名字保留以免各窗口的引用处大面积改动。
ACCENT = "#EA580C"
ACCENT_DARK = "#C2410C"
ACCENT_DEEP = "#9A3412"
ACCENT_SOFT_BG = "#FFF7ED"
ACCENT_SOFT_BORDER = "#FDBA74"
ACCENT_PALE = "#FFEDD5"
ACCENT_BG = "#FFFAF5"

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

# 芒果绿主色（品牌 Primary）。
# 来源：mobile-ui-mockups/design-spec.html 的 Primary 色阶（#2ECC71 / #27AE60 /
# #1E8449），桌面端与移动端共用同一套品牌值。绿色负责品牌与"译文"，
# 橙色（ACCENT）仍负责强调 / 危险操作 / 收藏点缀，两者不再互相顶替。
PRIMARY = "#2ECC71"
PRIMARY_PRESS = "#27AE60"
PRIMARY_DEEP = "#1E8449"
PRIMARY_SOFT_BG = "#EAFBF0"
PRIMARY_SOFT_BORDER = "#A7E8C4"
PRIMARY_TEXT = "#0E3A24"
PRIMARY_PALE = "#DFF5E8"

# 滚动条滑块：自绘滚动条共用的一档暖灰，原来在 SETTINGS_STYLESHEET 里裸写。
SCROLLBAR_HANDLE = "#D8D3CC"

# 悬浮卡片文本框的内容内边距（theme 保持零依赖，只存值）：
# - 横向 8px：兼作正文与右侧滚动条之间的留白；
# - 纵向 6px：参与原文框「整行高度」的计算（见 float_window._source_row_height），
#   注释与取值放在同一处，两边不会各自漂移。
FLOAT_TEXT_PADDING_X = 8
FLOAT_TEXT_PADDING_Y = 6

# V2 名字保留，值已是方案 A：白底 + 暖炭文字 + 暖灰次要文字，
# 细分隔线代替色块卡片；橙色只做点缀（当前项竖线、开关开启态、
# 文字链、保存主按钮）。
PAPER = "#FFFFFF"
WARM_GRAY = "#8A857C"
WARM_FAINT = "#8A857C"
HAIRLINE = "#ECECEE"
INPUT_FILL = "#F7F7F8"

SUCCESS = "#27AE60"
SUCCESS_DARK = "#059669"
SUCCESS_BG = "#DCFCE7"
SUCCESS_TEXT = "#15803D"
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

STAR = "#EA580C"
STAR_INACTIVE = "#D6D3D1"
DARK_BG = "#1F2937"
DARK_PANEL = "#374151"
TOAST_TRANSLATING = "#EA580C"
TOAST_SUCCESS = "#FFFFFF"
TOAST_ERROR = "#FFFFFF"

FONT_FAMILY = '"Microsoft YaHei", "Segoe UI", sans-serif'
FONT_MONO = 'Consolas, "Segoe UI", monospace'


def badge_stylesheet(success: bool) -> str:
    """状态小胶囊（设置窗口测试诊断面板、托盘状态行共用）。"""
    if success:
        return (
            f"background: {SUCCESS_BG}; color: {SUCCESS_TEXT}; font-weight: bold; "
            "padding: 4px 10px; border-radius: 12px; font-size: 11px;"
        )
    return (
        f"background: {ERROR_BG}; color: {ERROR_TEXT}; font-weight: bold; "
        "padding: 4px 10px; border-radius: 12px; font-size: 11px;"
    )


def small_action_stylesheet() -> str:
    """悬浮窗里 60x20 的朗读 / 复制小按钮：安静文字按钮，暖灰字 + 细线边。"""
    return (
        f"font-size: 11px; border: 1px solid {BORDER_STRONG}; border-radius: 4px; "
        f"color: {SECONDARY}; background: transparent;"
    )


def ghost_button_stylesheet(color: str = TEXT_FAINT) -> str:
    """无框图标按钮（悬浮窗关闭 / 星标）。"""
    return f"border: none; color: {color}; cursor: pointer;"


def _with_alpha(token: str, alpha: float) -> str:
    """把 #RRGGBB 令牌转成 rgba(r, g, b, a)。

    theme 必须保持零依赖（禁止 import PySide6），所以这里手写解析，
    不让调用方自己去拼十六进制字面量。alpha 取 0–1。
    """
    value = token.lstrip("#")
    red = int(value[0:2], 16)
    green = int(value[2:4], 16)
    blue = int(value[4:6], 16)
    return f"rgba({red}, {green}, {blue}, {alpha})"


def float_card_stylesheet() -> str:
    """悬浮结果窗最外层白卡：白底 + 1px 发丝描边 + 16px 圆角。

    只挂 QFrame.FloatCard：容器上写裸 border/padding 会漏继承给子 label，
    造成每张卡自己多一圈边框 / 子标签被撑大（settings 热键行已踩过一次）；
    阴影交给 QGraphicsDropShadowEffect，这里不重复画。
    """
    return f"""
    QFrame.FloatCard {{
        background-color: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 16px;
    }}
    """


def float_sub_card_stylesheet(kind: str = "source") -> str:
    """悬浮卡片内部的次级卡。

    source：原文，灰底 + 发丝边 + 12px 圆角（"被引用"的次级信息）；
    target：译文，白底 + 浅绿描边 + 12px 圆角（页面主信息）。
    同样只挂 QFrame.FloatSubCard 类选择器。
    """
    if kind == "target":
        return f"""
    QFrame.FloatSubCard {{
        background-color: {SURFACE};
        border: 1px solid {PRIMARY_SOFT_BORDER};
        border-radius: 12px;
    }}
    """
    return f"""
    QFrame.FloatSubCard {{
        background-color: {SURFACE_MUTED};
        border: 1px solid {BORDER};
        border-radius: 12px;
    }}
    """


def float_card_header_stylesheet(kind: str = "source") -> str:
    """次级卡顶部标题条：译文用浅绿底、原文透明底（融进灰卡）。"""
    if kind == "target":
        return f"""
    QFrame.FloatCardHeader {{
        background-color: {PRIMARY_SOFT_BG};
        border: none;
        border-top-left-radius: 12px;
        border-top-right-radius: 12px;
    }}
    """
    return """
    QFrame.FloatCardHeader {
        background-color: transparent;
        border: none;
    }
    """


def float_text_edit_stylesheet(kind: str = "source") -> str:
    """悬浮卡里的只读文本框。

    基础属性必须整体包进 QTextEdit { }：裸属性与 QScrollBar:: 选择器混写时
    Qt 会整段解析失败（实测），包起来后也顺带避免样式漏给子滚动条。
    文本框本身透明 + 无边框，底色由外层次级卡提供；内容内边距取自上面的
    FLOAT_TEXT_PADDING_X/Y（两张卡一致）。行尾"半行防裁"不在 padding 里做，
    由 float_window 按 QTextLayout 的真实行盒把余数吸收进 viewport 底边距
    （见 float_window._row_phase_margin / _sync_source_height）。
    """
    if kind == "target":
        body = f"font-size: 14px; font-weight: 500; color: {TEXT_PRIMARY};"
    else:
        body = f"font-size: 12px; color: {TEXT};"
    return f"""
    QTextEdit {{
        background: transparent;
        border: none;
        padding: {FLOAT_TEXT_PADDING_Y}px {FLOAT_TEXT_PADDING_X}px;
        {body}
        selection-background-color: {ACCENT_PALE};
        selection-color: {ACCENT_DARK};
    }}
    """


def source_badge_stylesheet(kind: str = "selection") -> str:
    """来源徽标 chip：selection 绿底 / ocr 橙底。

    11px / 600、padding 2px 8px、圆角 999px（pill 形），
    底取 P 档浅色而非实色，白底标题栏里不至于抢标题的视觉重量。
    """
    if kind == "ocr":
        background, foreground = ACCENT_PALE, ACCENT_DARK
    else:
        background, foreground = PRIMARY_PALE, PRIMARY_TEXT
    return f"""
    QLabel {{
        background-color: {background};
        color: {foreground};
        font-size: 11px;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 999px;
        border: none;
    }}
    """


def snip_hint_stylesheet() -> str:
    """截图遮罩底部提示条 chip：墨底（INK + alpha）白字、圆角 8、12px。"""
    return f"""
    QLabel {{
        background-color: {_with_alpha(INK, 0.88)};
        color: {SURFACE};
        font-size: 12px;
        border-radius: 8px;
        padding: 8px 14px;
        border: none;
    }}
    """


def ghost_icon_button_stylesheet(size: int = 26) -> str:
    """无框圆形图标按钮（悬浮窗标题栏的星标 / 关闭）。

    size 同时决定点击热区（≥26x26，符合最小点击区要求）；
    hover 铺一层浅灰底、文字转 ACCENT（关闭 hover 转橙即出自这里）。
    """
    radius = max(4, size // 2)
    return f"""
    QPushButton {{
        border: none;
        background-color: transparent;
        border-radius: {radius}px;
        color: {TEXT_FAINT};
        font-size: 14px;
        padding: 0px;
        min-width: {size}px;
        min-height: {size}px;
    }}
    QPushButton:hover {{
        background-color: {SURFACE_MUTED};
        color: {ACCENT};
    }}
    QPushButton:pressed {{
        background-color: {ACCENT_PALE};
    }}
    """


def toast_stylesheet(status: str) -> str:
    """Toast 墨色小 pill：三种状态同一墨底，转译中图标取主题橙，
    成功 / 失败图标为白色，状态只靠图标形状区分。"""
    # 墨底与描边原来裸写十进制 rgb 值，绕过令牌；改走 _with_alpha(INK/SURFACE)，
    # 渲染结果与改前完全一致。状态色同样只取自令牌区：
    # 转译中取主题橙，failed / error 与 success 均为白色（靠图标形状区分）。
    if status == "translating":
        text = TOAST_TRANSLATING
    elif status in ("failed", "error"):
        text = TOAST_ERROR
    else:
        text = TOAST_SUCCESS
    return f"""
        QWidget {{
            background-color: {_with_alpha(INK, 0.92)};
            border-radius: 8px;
            border: 1px solid {_with_alpha(SURFACE, 0.15)};
        }}
        QLabel {{
            color: {text};
            background: transparent;
            border: none;
        }}
    """


# 托盘右键菜单：跟设置窗口同一套琥珀主题，原生菜单不再裸奔。
TRAY_MENU_STYLESHEET = f"""
    QMenu {{
        background-color: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 8px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 6px 18px 6px 12px;
        border-radius: 6px;
        color: {TEXT_PRIMARY};
        font-size: 12px;
    }}
    QMenu::item:selected {{
        background-color: {ACCENT_PALE};
        color: {ACCENT_DARK};
    }}
    QMenu::item:disabled {{
        color: {TEXT_FAINT};
    }}
    QMenu::separator {{
        height: 1px;
        background: {BORDER};
        margin: 4px 8px;
    }}
"""

# 通用窗口样式：卡片 / 按钮 class / 输入框 / 下拉弹层 / 复选框 / 滑块。
# 方案 A：窗口底统一纯白（QWidget 通用规则在前，class 与控件规则在后，
# 同级选择器以后出现的为准，所以输入框、按钮等仍按各自规则着色）。
WINDOW_STYLESHEET = f"""
QWidget {{
    background-color: {SURFACE};
}}
QSplitter::handle {{
    background: {BORDER};
}}
QSplitter::handle:horizontal {{
    width: 1px;
}}
QSplitter::handle:vertical {{
    height: 1px;
}}
QFrame.CardFrame {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
    padding: 16px 18px;
}}
QFrame.CardFrame:hover {{
    border-color: {ACCENT_SOFT_BORDER};
}}
QLabel.SectionTitle {{
    font-size: 14px;
    font-weight: bold;
    color: {TEXT_PRIMARY};
}}
QLabel.SectionDesc {{
    font-size: 12px;
    color: {TEXT_MUTED};
    line-height: 1.4;
}}
QLabel.FieldLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {TEXT_SECONDARY};
}}
QLineEdit, QComboBox, QSpinBox, QTextEdit {{
    background-color: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 7px 10px;
    font-size: 12px;
    color: {TEXT};
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus {{
    border: 1.5px solid {ACCENT};
    background-color: {ACCENT_BG};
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
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: {ACCENT_PALE};
    selection-color: {ACCENT_DARK};
}}
QComboBox QAbstractItemView::item, QComboBox QListView::item {{
    min-height: 32px;
    padding: 6px 12px;
    color: {TEXT_PRIMARY};
    background-color: {SURFACE};
    border-radius: 6px;
    font-size: 12px;
    border: none;
}}
QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover {{
    background-color: {ACCENT_SOFT_BG};
    color: {ACCENT};
}}
QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected {{
    background-color: {ACCENT_PALE};
    color: {ACCENT_DARK};
    font-weight: bold;
}}
QPushButton.PrimaryBtn {{
    background-color: {ACCENT};
    color: {SURFACE};
    font-size: 13px;
    font-weight: 600;
    border: none;
    border-radius: 7px;
    padding: 8px 20px;
}}
QPushButton.PrimaryBtn:hover {{
    background-color: {ACCENT_DARK};
}}
QPushButton.PrimaryBtn:pressed {{
    background-color: {ACCENT_DEEP};
}}
QPushButton.SecondaryBtn {{
    background-color: {SURFACE};
    color: {TEXT_SECONDARY};
    font-size: 12px;
    font-weight: 500;
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 6px 14px;
}}
QPushButton.SecondaryBtn:hover {{
    background-color: {SURFACE_GRAY};
    border-color: {TEXT_FAINT};
}}
QPushButton.TextBtn {{
    background: transparent;
    color: {ACCENT};
    font-size: 12px;
    font-weight: 500;
    border: none;
    padding: 4px 8px;
}}
QPushButton.TextBtn:hover {{
    text-decoration: underline;
}}
QCheckBox {{
    font-size: 13px;
    color: {TEXT_PRIMARY};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1px solid {BORDER_STRONG};
    background: {SURFACE};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}
QSlider::groove:horizontal {{
    height: 6px;
    background: {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {SURFACE};
    border: 2px solid {ACCENT};
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: {ACCENT_PALE};
}}
"""


# ---- 设置窗口样式（原 settings_window.py 原样迁移，内容未改） ----
SETTINGS_STYLESHEET = f"""
QWidget#SettingsWindow {{
    background-color: {SURFACE};
    font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
}}

/* 重设计：导航激活态为浅橙底 + 左侧 3px 橙条 + 橙字加粗 */
QListWidget#NavList {{
    background-color: transparent;
    border: none;
    outline: none;
    padding-top: 20px;
}}
QListWidget#NavList::item {{
    height: 36px;
    margin: 2px 12px;
    padding-left: 12px;
    border-left: 3px solid transparent;
    color: {TEXT};
    font-size: 14px;
}}
QListWidget#NavList::item:hover {{
    color: {TEXT};
}}
QListWidget#NavList::item:selected {{
    background-color: {ACCENT_SOFT_BG};
    border-left: 3px solid {ACCENT};
    color: {ACCENT};
    font-weight: bold;
}}

/* 重设计：卡片统一白底 + {BORDER} 细边 + 16px 圆角；内边距由卡片布局的
   contentsMargins 给（20px），这里不重复加 padding，避免双倍缩进。 */
QFrame.CardFrame {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 16px;
    padding: 0px;
}}
QFrame.CardFrame:hover {{
    border: 1px solid {BORDER};
}}

/* 重设计：分区标题 15px 加粗深色，下一行配 12px 灰色说明（SectionDesc）。 */
QLabel.SectionHead {{
    font-size: 15px;
    font-weight: bold;
    color: {TEXT};
}}

/* 标题规范 */
QLabel.SectionTitle {{
    font-size: 14px;
    font-weight: bold;
    color: {TEXT};
}}
QLabel.SectionDesc {{
    font-size: 12px;
    color: {TEXT_MUTED};
    line-height: 1.4;
}}
QLabel.FieldLabel {{
    font-size: 12px;
    font-weight: 600;
    color: {TEXT};
}}

/* 输入框与下拉框：浅灰底无边框、8px 圆角，聚焦时出现 2px 琥珀边。 */
QLineEdit, QComboBox, QSpinBox, QTextEdit {{
    background-color: {SURFACE_MUTED};
    border: none;
    border-radius: 8px;
    padding: 7px 10px;
    font-size: 12px;
    color: {TEXT};
    selection-background-color: {ACCENT};
}}

/* V2：滑块改细线 + 小圆 thumb，不再是粗彩条 */
QSlider::groove:horizontal {{
    height: 3px;
    background-color: {BORDER};
    border-radius: 1px;
}}
QSlider::handle:horizontal {{
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 8px;
    background-color: {SURFACE};
    border: 1px solid {STAR_INACTIVE};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus {{
    /* 整数宽度：1.5px 分数边框在 Qt 光栅化时上下边渲染不一致，
    底边最容易看起来缺一块（搜索框焦点下边框被遮挡）；边框只向
    内生长，不改变布局尺寸，不会被裁。 */
    border: 2px solid {ACCENT};
    background-color: {SURFACE};
}}
/* 微调框上下按钮：加宽到 24px，让 ▲▼ 上下分明、不挤成一小点 */
QSpinBox::up-button, QSpinBox::down-button {{
    width: 24px;
    border: none;
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}

/* 下拉菜单弹出层 (彻底消除 Windows 黑色外边框，呈现现代化柔和浅边) */
QComboBoxPrivateContainer {{
    border: none;
    background-color: transparent;
}}
QComboBox QAbstractItemView, QComboBox QListView {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: {ACCENT_PALE};
    selection-color: {ACCENT_DARK};
}}
QComboBox QAbstractItemView::item, QComboBox QListView::item {{
    min-height: 32px;
    padding: 6px 12px;
    color: {TEXT};
    background-color: {SURFACE};
    border-radius: 6px;
    font-size: 12px;
    border: none;
}}
QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover {{
    background-color: {ACCENT_SOFT_BG};
    color: {ACCENT};
}}
QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected {{
    background-color: {ACCENT_PALE};
    color: {ACCENT_DARK};
    font-weight: bold;
}}

/* 按钮规范 */
QPushButton.PrimaryBtn {{
    background-color: {ACCENT};
    color: {SURFACE};
    font-size: 13px;
    font-weight: 600;
    border: none;
    border-radius: 7px;
    padding: 8px 20px;
}}
QPushButton.PrimaryBtn:hover {{
    background-color: {ACCENT_DARK};
}}
QPushButton.PrimaryBtn:pressed {{
    background-color: {ACCENT_DEEP};
}}

QPushButton.SecondaryBtn {{
    background-color: {SURFACE};
    color: {TEXT};
    font-size: 12px;
    font-weight: 500;
    border: 1px solid {BORDER};
    border-radius: 6px;
    padding: 6px 14px;
}}
QPushButton.SecondaryBtn:hover {{
    background-color: {SURFACE_MUTED};
    border-color: {TEXT_MUTED};
}}

QPushButton.TextBtn {{
    background: transparent;
    color: {ACCENT};
    font-size: 12px;
    font-weight: 500;
    border: none;
    padding: 4px 8px;
}}
QPushButton.TextBtn:hover {{
    text-decoration: underline;
}}

/* 复选框样式 */
QCheckBox {{
    font-size: 13px;
    color: {TEXT};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1px solid {BORDER};
    background: {SURFACE};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
}}

/* 热键行：只能用类选择器挂边框——行内裸样式会把 border/padding 漏到子 label 上，
   造成每行出现两条分隔线、行高被撑大（2026-10-28 实测）。 */
QFrame.HotkeyRow {{
    background: transparent;
    border-bottom: 1px solid {BORDER};
}}
/* 顶栏/底栏：同样只能用对象名挂边框，行内裸样式会漏给搜索框和按钮。 */
QFrame#SettingsHeader {{
    background-color: {SURFACE};
    border-bottom: 1px solid {BORDER};
}}
QFrame#SettingsFooter {{
    background-color: {SURFACE};
    border-top: 1px solid {BORDER};
}}
/* 搜索框：常驻 2px 透明边框，焦点时只换颜色不改尺寸，底边不再被裁。 */
QLineEdit.SearchBox {{
    border: 2px solid transparent;
}}
QLineEdit.SearchBox:focus {{
    border: 2px solid {ACCENT};
    background: {SURFACE};
}}

/* 滚动条：自绘细条，不用原生样式。原生条在 macOS 上渲染成带上下
   箭头的硬边框宽条，与白色卡片风格脱节（用户 1.0.35 截图红框反馈）；
   与悬浮卡片的滚动条同一套语言：无边框、无箭头、滑块常驻、悬停变橙。 */
QScrollBar:vertical {{
    border: none;
    background: transparent;
    width: 10px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: {SCROLLBAR_HANDLE};
    min-height: 28px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical:hover {{
    background: {ACCENT};
}}
QScrollBar::handle:vertical:pressed {{
    background: {ACCENT_DARK};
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
    background: {SCROLLBAR_HANDLE};
    min-width: 28px;
    border-radius: 5px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {ACCENT};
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

/* 注意：滑块样式只用上面 V2 那组（细线 + {STAR_INACTIVE} 拇指边框，无彩条）；
   这里曾经有第二组橙色滑块规则，会把 V2 的覆盖掉，已删除，勿重复添加。 */
"""
