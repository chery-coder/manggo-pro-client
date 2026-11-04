"""
展示层共享小组件：只负责长相，不接业务信号之外的逻辑。

主窗口 / 悬浮窗 / 设置诊断面板原来各写一套“朗读 / 复制”按钮与
状态胶囊，这里收敛成同一批构造器，改一处即全站生效。

悬浮结果发现已全面改版（2026-11）：卡片、次级卡、来源徽标、图标按钮
也收敛到这里，float_window / snipping 不再自己拼 QSS，样式一律来自
ui.theme 的令牌与样式函数。
"""
from PySide6.QtWidgets import QFrame, QLabel, QPushButton
from PySide6.QtGui import QColor

from ui import theme


def token_color(token: str, alpha: int = 255) -> QColor:
    """把 theme 令牌（#RRGGBB）转成 QColor，可带 alpha。

    用处：截图遮罩、自定义绘制里需要 QColor 的地方仍然只能用令牌，
    不允许在业务文件里出现十六进制字面量。
    """
    color = QColor()
    color.setNamedColor(token)
    color.setAlpha(alpha)
    return color


def make_card(parent=None) -> QFrame:
    """白色圆角卡片（需配合 theme.WINDOW_STYLESHEET / SETTINGS_STYLESHEET 使用）。"""
    card = QFrame(parent)
    card.setProperty("class", "CardFrame")
    return card


def make_float_card(parent=None) -> QFrame:
    """悬浮结果窗最外层白卡：白底 + 发丝描边 + 16px 圆角。

    走类选择器（FloatCard）而不是裸样式：容器上的裸 border/padding 会
    漏继承给子 label，历史上把整张卡的每个标签都描了一圈边。
    """
    card = QFrame(parent)
    card.setProperty("class", "FloatCard")
    card.setStyleSheet(theme.float_card_stylesheet())
    return card


def make_float_sub_card(kind: str = "source", parent=None) -> QFrame:
    """悬浮卡片内部的次级卡：kind=source 灰底原文，kind=target 绿边译文。"""
    card = QFrame(parent)
    card.setProperty("class", "FloatSubCard")
    card.setStyleSheet(theme.float_sub_card_stylesheet(kind))
    return card


def make_float_card_header(kind: str = "source", parent=None) -> QFrame:
    """次级卡顶部标题条（放“原文 / 译文”字样与操作按钮）。

    原文标题条透明（融进灰底卡），译文标题条浅绿底。
    """
    header = QFrame(parent)
    header.setProperty("class", "FloatCardHeader")
    header.setStyleSheet(theme.float_card_header_stylesheet(kind))
    return header


def make_inline_label(
    text: str,
    size: int = 12,
    weight: int = 400,
    color: str = theme.SECONDARY,
    parent=None,
) -> QLabel:
    """行内文字标签（标题 / 次级说明 / 卡片标题）。

    样式整体包在 QLabel { } 里，并显式写 background: transparent，
    避免父控件的背景色被继承到标签上出现方块底色。
    """
    label = QLabel(text, parent)
    label.setStyleSheet(
        f"QLabel {{ color: {color}; font-size: {size}px; font-weight: {weight}; "
        f"background: transparent; border: none; padding: 0px; }}"
    )
    return label


def make_source_badge(source_type: str = "selection", parent=None) -> QLabel:
    """来源徽标 chip：selection 走绿系，ocr 走橙系。"""
    kind = "ocr" if source_type == "ocr" else "selection"
    badge = QLabel("截图 OCR" if kind == "ocr" else "划词选取", parent)
    badge.setStyleSheet(theme.source_badge_stylesheet(kind))
    return badge


def make_section_label(text: str, kind: str = "title", parent=None) -> QLabel:
    """kind: title / desc / field，对应样式表里的 SectionTitle 等 class。"""
    label = QLabel(text, parent)
    label.setProperty(
        "class",
        {"title": "SectionTitle", "desc": "SectionDesc", "field": "FieldLabel"}.get(kind, "SectionTitle"),
    )
    return label


def make_status_badge(text: str, success: bool, parent=None) -> QLabel:
    label = QLabel(text, parent)
    label.setStyleSheet(theme.badge_stylesheet(success))
    return label


def make_action_button(text: str, kind: str = "secondary", parent=None) -> QPushButton:
    """kind: primary / secondary / text，对应样式表里的 PrimaryBtn 等 class。"""
    button = QPushButton(text, parent)
    button.setProperty(
        "class",
        {"primary": "PrimaryBtn", "secondary": "SecondaryBtn", "text": "TextBtn"}.get(kind, "SecondaryBtn"),
    )
    return button


def make_small_button(text: str, parent=None) -> QPushButton:
    """悬浮窗 60x20 的朗读 / 复制小按钮（固定尺寸由调用方设置）。"""
    button = QPushButton(text, parent)
    button.setStyleSheet(theme.small_action_stylesheet())
    return button


def make_icon_button(text: str, tooltip: str = "", size: int = 26, parent=None) -> QPushButton:
    """无框圆形图标按钮：标题栏的星标 / 关闭等。

    size 同时是热区和直径，保证 ≥26x26 的最小点击区；hover 铺浅灰底、
    文字转 ACCENT（关闭按钮的“悬停变橙”就来自这里）。
    """
    button = QPushButton(text, parent)
    button.setToolTip(tooltip)
    button.setFixedSize(size, size)
    button.setStyleSheet(theme.ghost_icon_button_stylesheet(size))
    return button
