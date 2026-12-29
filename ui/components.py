"""
展示层共享小组件：只负责长相，不接业务信号之外的逻辑。

主窗口 / 悬浮窗 / 设置诊断面板原来各写一套“朗读 / 复制”按钮与
状态胶囊，这里收敛成同一批构造器，改一处即全站生效。

约定（下游 T02–T05）：
- 5 个旧构造器签名与返回类型保持不变，现有窗口零改动继续可用。
- 新增构造器一律用 ``setProperty("class", ...)`` / ``setObjectName(...)``
  挂 QSS；**容器（QFrame）绝不裸写 border / padding 行内样式**，
  叶子 QLabel / QPushButton 的 color / font-size 行内样式无害。
- 属性选择器（``selected`` / ``checked`` / ``dark``）改值后必须
  ``widget.style().polish(widget)`` 才会重绘，构造器内部已做自动同步。
- 绿主色取自 ``theme.BRAND_GREEN*``；橙点缀只用于星标与服务商卡菱形
  图标（``theme.WARM_ACCENT``），其余位置不得用橙。
"""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ui import icons, theme


# ============================================================================
# 旧构造器：签名与返回类型一字不改
# ============================================================================

def make_card(parent=None) -> QFrame:
    """白色圆角卡片（需配合 theme.WINDOW_STYLESHEET / SETTINGS_STYLESHEET 使用）。"""
    card = QFrame(parent)
    card.setProperty("class", "CardFrame")
    return card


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


# ============================================================================
# S5 · 新增共享构造器（PRD §6 圆角 / 字号 / 间距规范）
# ============================================================================

def make_section_bar(text: str, parent=None) -> QLabel:
    """浅灰圆角分区标题条：15px / 700，挂 ``QLabel.SectionBar`` 样式。

    用于设置页「预设 AI 翻译通道服务商」「连接参数 · DeepSeek」
    「全局热键」「输入法就地转译触发特性」等分区头。
    """
    bar = QLabel(text, parent)
    bar.setProperty("class", "SectionBar")
    bar.setWordWrap(True)
    return bar


def _sync_pill_state(button: QPushButton) -> None:
    """checkable 状态变化后触发 QSS 重绘。

    注意：``checked`` 是 ``QAbstractButton`` 的内置 bool Q_PROPERTY，
    **不要**用 ``setProperty("checked", "true" / "false")`` 去覆盖——Qt 会把
    字符串转成 bool（``"false"`` 也是非空真值），反而误把按钮设为选中态。
    样式表用 ``[checked="true"]`` 与 ``:checked`` 双选择器读取内置属性。
    """
    button.style().polish(button)


def make_pill_button(
    text: str,
    *,
    icon_kind: str = "",
    checked: bool = False,
    parent=None,
) -> QPushButton:
    """    全圆角胶囊按钮：挂 ``QPushButton.PillBtn``，选中态由内置 ``checked``
    属性驱动（QSS 用 ``[checked="true"]`` 与 ``:checked`` 双选择器）。

    构造器内部已把 ``toggled`` 接到 ``style().polish()``，下游直接
    ``setChecked()`` 或用 ``QButtonGroup`` 互斥即可，无需手动同步属性。
    图标为 QPainter 现画。
    """
    button = QPushButton(text, parent)
    button.setProperty("class", "PillBtn")
    button.setCheckable(True)
    button.setChecked(checked)
    if icon_kind:
        button.setIcon(icons.create_line_icon(icon_kind, theme.SECONDARY, 14))
    button.toggled.connect(lambda _on, btn=button: _sync_pill_state(btn))
    return button


def make_kbd(text: str, parent=None) -> QLabel:
    """等宽小键帽：4px 圆角，挂 ``QLabel.Kbd``（底部状态栏 Ctrl / Enter / Space）。"""
    label = QLabel(text, parent)
    label.setProperty("class", "Kbd")
    label.setAlignment(Qt.AlignCenter)
    return label


def make_provider_card(
    title: str,
    subtitle: str,
    latency: str,
    *,
    icon_kind: str = "bolt",
    preset_key: str = "",
    parent=None,
) -> QFrame:
    """AI 服务商卡片：图标 + 标题 + 延迟胶囊 + 说明，挂 ``QFrame.ProviderCard``。

    选中态由下游设 ``card.setProperty("selected", "true")`` 并
    ``card.style().polish(card)``（QSS 会渲染浅绿底 + 2px 绿边）。
    ``preset_key`` 同时写入 Python 属性与 Qt 动态属性，供 T03 反查
    ``cmb_preset.setCurrentText(...)`` 时不破坏 ``_gather_config()``。
    菱形图标按稿为橙点缀，闪电等其余图标为绿主色。
    """
    card = QFrame(parent)
    card.setProperty("class", "ProviderCard")
    card.setProperty("selected", "false")
    card.setProperty("preset_key", preset_key)
    card.preset_key = preset_key
    card.provider_title = title
    card.icon_kind = icon_kind

    mode = theme.current_mode()
    P = theme.PALETTES.get(mode, theme.PALETTES["light"])
    icon_color = P["secondary"]
    root = QVBoxLayout(card)
    root.setContentsMargins(14, 12, 14, 12)
    root.setSpacing(6)

    head = QHBoxLayout()
    head.setSpacing(8)

    icon_box = QFrame(card)
    icon_box.setFixedSize(24, 24)
    icon_box.setStyleSheet(
        f"background-color: {P['surface_muted']}; border: 1px solid {P['border']}; border-radius: 6px;"
    )
    ib_l = QHBoxLayout(icon_box)
    ib_l.setContentsMargins(0, 0, 0, 0)
    ib_l.setAlignment(Qt.AlignCenter)

    icon_label = QLabel(icon_box)
    icon_label.setPixmap(icons.create_line_icon(icon_kind, icon_color, 14).pixmap(QSize(14, 14)))
    icon_label.setFixedSize(14, 14)
    ib_l.addWidget(icon_label)
    head.addWidget(icon_box)

    title_label = QLabel(title, card)
    title_label.setStyleSheet(
        f"color: {P['ink']}; font-size: 13px; font-weight: 600; background: transparent;"
    )
    head.addWidget(title_label)
    head.addStretch(1)

    if latency:
        latency_label = QLabel(latency, card)
        latency_label.setStyleSheet(
            f"color: {P['muted']}; font-family: {theme.FONT_MONO}; "
            f"font-size: {theme.FS_BADGE}px; background: transparent;"
        )
        head.addWidget(latency_label)
    root.addLayout(head)

    desc = QLabel(subtitle, card)
    desc.setWordWrap(True)
    desc.setStyleSheet(
        f"color: {P['secondary']}; font-size: {theme.FS_AUX}px; line-height: 1.4; background: transparent;"
    )
    root.addWidget(desc)
    return card


def make_vocabulary_card(
    word: str,
    phonetic: str,
    pos: str,
    definition: str,
    *,
    starred: bool = True,
    parent=None,
) -> QFrame:
    """词汇卡四层信息：加粗词条 + 灰色音标 + 词性释义 + 绿勾 / 橙星。

    挂 ``QFrame.VocabularyCard``（12px 圆角 + 1px 细边）。长文本
    ``setWordWrap(True)``，不还原设计稿 x≈580 的硬裁。
    """
    mode = theme.current_mode()
    P = theme.PALETTES.get(mode, theme.PALETTES["light"])
    card = QFrame(parent)
    card.setProperty("class", "VocabularyCard")
    root = QVBoxLayout(card)
    root.setContentsMargins(16, 12, 16, 12)
    root.setSpacing(6)

    head = QHBoxLayout()
    head.setSpacing(theme.SPACE_CTRL)
    word_label = QLabel(word, card)
    word_label.setStyleSheet(
        f"color: {P['ink']}; font-size: 15px; font-weight: 600; background: transparent;"
    )
    head.addWidget(word_label)
    phonetic_label = QLabel(phonetic, card)
    phonetic_label.setStyleSheet(
        f"color: {P['muted']}; font-family: {theme.FONT_MONO}; "
        f"font-size: {theme.FS_AUX}px; background: transparent;"
    )
    head.addWidget(phonetic_label)
    head.addStretch(1)

    star_label = QLabel(card)
    star_kind = "star_filled" if starred else "star_outline"
    star_color = P["brand_green"] if starred else P["muted"]
    star_label.setPixmap(
        icons.create_line_icon(star_kind, star_color, 14).pixmap(QSize(14, 14))
    )
    star_label.setFixedSize(14, 14)
    head.addWidget(star_label)
    root.addLayout(head)

    def_row = QHBoxLayout()
    def_row.setSpacing(6)
    if pos:
        pos_label = QLabel(pos, card)
        pos_label.setStyleSheet(
            f"color: {P['brand_green']}; font-family: {theme.FONT_MONO}; "
            f"font-size: {theme.FS_BADGE}px; background: transparent;"
        )
        def_row.addWidget(pos_label, 0, Qt.AlignTop)
    definition_label = QLabel(definition.strip(), card)
    definition_label.setWordWrap(True)
    definition_label.setStyleSheet(
        f"color: {P['secondary']}; font-size: {theme.FS_AUX}px; background: transparent;"
    )
    def_row.addWidget(definition_label, 1)
    root.addLayout(def_row)

    foot = QHBoxLayout()
    foot.setSpacing(6)
    saved_label = QLabel("已收录至生词本", card)
    saved_label.setStyleSheet(
        f"color: {P['muted']}; font-size: {theme.FS_BADGE}px; background: transparent;"
    )
    foot.addWidget(saved_label)
    foot.addStretch(1)
    root.addLayout(foot)
    return card


def make_status_capsule(text: str, *, dark: bool = False, parent=None) -> QLabel:
    """全圆角状态胶囊：浅绿底绿字；深色版深绿底浅绿字。

    同时挂 objectName ``StatusCapsule`` 与 class ``StatusCapsule``，
    ``dark`` 属性供 ``[dark="true"]`` 属性选择器使用。标题栏
    ``set_dark()`` 会更新该属性并 polish。
    """
    label = QLabel(text, parent)
    label.setObjectName("StatusCapsule")
    label.setProperty("class", "StatusCapsule")
    label.setProperty("dark", "true" if dark else "false")
    label.setAlignment(Qt.AlignCenter)
    return label
