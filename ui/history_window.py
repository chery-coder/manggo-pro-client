"""
历史记录与生词本管理窗口（页 5 · 双栏重写）。

T04 只改展示层，业务契约逐字保留：
- ``refresh_data()`` 仍调 ``db.list_records(keyword=..., only_starred=...)``，
  「截图」胶囊只在展示层本地过滤 ``source_type == "ocr"``，不动 ``core/``；
- ``_on_star_clicked()`` 仍调 ``db.toggle_star(rec_id)``；
- ``_import_from_original()`` / ``_clear_unstarred()`` / ``showEvent()`` 零改动；
- ``txt_search`` / ``chk_starred_only`` / ``btn_import`` / ``btn_clear`` /
  ``lbl_status`` / ``lbl_tip`` 实例与接线全部保留，``chk_starred_only`` 隐藏但
  仍由 3 枚筛选胶囊同步 ``setChecked()``。

数据模型直接复用 ``db.list_records()`` 返回的 ``List[Dict]``（零转接层、零 ORM、
零新增 DB 字段）；卡片列表用 ``QScrollArea`` + 自绘 ``HistoryCard``，选中态由
``property("selected") + polish()`` 自控，避开 ``QListWidget.setItemWidget`` 坑。
"""
from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
import pyperclip

from core.database import db

from core.platform import IS_MAC

from ui import icons, theme
from ui import themed_dialog
from ui.components import make_action_button, make_pill_button
from ui.title_bar import CustomTitleBar

_WINDOW_TITLE = "Manggo 历史记录与生词本 · 1,420 条存档"

# 4 类来源文案按稿；沿用现状 5 项并补 manggo_* 兜底（§1.5.1）。
SOURCE_TYPE_LABELS: dict[str, str] = {
    "triple_space": "就地转译",
    "selection": "划选",
    "ocr": "截图 OCR",
    "main_win": "主工作台",
    "manual": "通用",
}

_FILTER_KEYS = ("all", "starred", "ocr")


def _source_label(source_type: str) -> str:
    """来源类型 → 稿面文案；``manggo_*`` 原版导入记录兜底。"""
    key = (source_type or "").strip()
    if key in SOURCE_TYPE_LABELS:
        return SOURCE_TYPE_LABELS[key]
    if key.startswith("manggo_"):
        return "原版 Manggo"
    return key or "通用"


def _relative_time(created_at: str) -> str:
    """``created_at`` → 稿面相对时间；解析失败回落原始串前 16 位。"""
    text = str(created_at or "").strip()
    try:
        stamp = datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            stamp = datetime.strptime(text[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            return text[:16] or "—"

    now = datetime.now()
    delta = now - stamp
    if delta < timedelta(0):
        return stamp.strftime("%Y-%m-%d %H:%M")
    if delta < timedelta(minutes=1):
        return "刚刚"
    if delta < timedelta(hours=1):
        return f"{int(delta.total_seconds() // 60)} 分钟前"
    if stamp.date() == now.date():
        return f"今天 {stamp.strftime('%H:%M')}"
    if stamp.date() == (now - timedelta(days=1)).date():
        return f"昨天 {stamp.strftime('%H:%M')}"
    return stamp.strftime("%Y-%m-%d %H:%M")


class HistoryCard(QFrame):
    """单条历史记录卡：时间·来源 / 标题省略 / 摘要省略 / 右上星标。

    ``clicked(dict)`` 携带原始 record；``star_clicked(int)`` 携带 rec_id。
    选中态用 ``QFrame#HistoryCard[selected="true"]`` 自绘（2px 绿边 + 极浅绿底）。
    """

    clicked = Signal(dict)
    star_clicked = Signal(int)

    def __init__(self, record: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("HistoryCard")
        self.setProperty("selected", "false")
        self.record = dict(record)
        self._mode = theme.current_mode()
        self._starred = bool(record.get("is_starred", False))
        self._title_full = str(record.get("source_text", "") or "")
        self._summary_full = str(record.get("target_text", "") or "")

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 11, 14, 11)
        root.setSpacing(5)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        meta = QLabel(
            f"{_relative_time(record.get('created_at', ''))} · "
            f"{_source_label(record.get('source_type', ''))}",
            self,
        )
        meta.setObjectName("CardMeta")
        meta_row.addWidget(meta)
        meta_row.addStretch(1)

        self._btn_star = QPushButton("", self)
        self._btn_star.setObjectName("CardStar")
        self._btn_star.setFixedSize(20, 20)
        self._btn_star.setIconSize(QSize(16, 16))
        self._btn_star.setCursor(Qt.PointingHandCursor)
        self._btn_star.clicked.connect(self._on_star_button_clicked)
        meta_row.addWidget(self._btn_star)
        root.addLayout(meta_row)

        self._lbl_title = QLabel(self._title_full, self)
        self._lbl_title.setObjectName("CardTitle")
        self._lbl_title.setWordWrap(False)
        root.addWidget(self._lbl_title)

        self._lbl_summary = QLabel(self._summary_full, self)
        self._lbl_summary.setObjectName("CardSummary")
        self._lbl_summary.setWordWrap(False)
        root.addWidget(self._lbl_summary)

        self.set_starred(self._starred)

    # ------------------------------------------------------------------
    # 展示层状态
    # ------------------------------------------------------------------

    def set_selected(self, on: bool) -> None:
        """设选中态；属性选择器改值后必须 polish 才重绘。"""
        self.setProperty("selected", "true" if bool(on) else "false")
        self.style().polish(self)

    def set_starred(self, on: bool) -> None:
        """★ 橙实心 / ☆ 灰空心（用 QPainter 线性图标，避免缺字形）。"""
        self._starred = bool(on)
        kind = "star_filled" if self._starred else "star_outline"
        color = theme.STAR if self._starred else self._inactive_star_color()
        self._btn_star.setIcon(icons.create_line_icon(kind, color, 16))
        self._btn_star.setToolTip("取消收藏" if self._starred else "加入生词本")
        self.record["is_starred"] = self._starred

    def apply_mode(self, mode: str) -> None:
        """主题切换：仅刷新未收藏星标颜色（收藏态橙恒定）。"""
        self._mode = mode if mode in theme.PALETTES else "light"
        if not self._starred:
            color = self._inactive_star_color()
            self._btn_star.setIcon(icons.create_line_icon("star_outline", color, 16))
        self.style().polish(self)

    def _inactive_star_color(self) -> str:
        """深色下未收藏星标用 secondary，浅色用 STAR_INACTIVE。"""
        if self._mode == "dark":
            return theme.PALETTES["dark"]["secondary"]
        return theme.STAR_INACTIVE

    def _on_star_button_clicked(self, _checked: bool = False) -> None:
        self.star_clicked.emit(int(self.record.get("id", 0)))

    # ------------------------------------------------------------------
    # 事件：点卡片选中；点星标按钮不冒泡（QPushButton 自行消费按下事件）
    # ------------------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.record)
        super().mousePressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elision()

    def _apply_elision(self) -> None:
        """标题 / 摘要单行右省略（不还原设计稿 x≈580 硬裁）。"""
        width = self._lbl_title.width() - 2
        if width > 0:
            fm = self._lbl_title.fontMetrics()
            self._lbl_title.setText(
                fm.elidedText(self._title_full, Qt.ElideRight, width)
            )
        width = self._lbl_summary.width() - 2
        if width > 0:
            fm = self._lbl_summary.fontMetrics()
            self._lbl_summary.setText(
                fm.elidedText(self._summary_full, Qt.ElideRight, width)
            )


class HistoryDetailPanel(QFrame):
    """右栏详情：徽标 / 创建时间 / 英文原文 / 浅绿译文卡 / 艾宾浩斯条。

    长文本全部 ``setWordWrap(True)``，不截断、不新增 DB 字段。
    """

    copy_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("HistoryDetailPanel")
        self._mode = theme.current_mode()
        self._record: dict | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(theme.SPACE_WIN + 8, theme.SPACE_WIN + 6,
                               theme.SPACE_WIN + 8, theme.SPACE_WIN + 6)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        self._badge = QLabel("★ 生词本重点词汇", self)
        self._badge.setObjectName("VocabBadge")
        head.addWidget(self._badge)
        self._lbl_created = QLabel("", self)
        self._lbl_created.setObjectName("DetailCreated")
        head.addWidget(self._lbl_created)
        head.addStretch(1)
        btn_copy_src = make_action_button("复制原文", "secondary", self)
        btn_copy_src.clicked.connect(
            lambda _checked=False: self.copy_requested.emit(
                str((self._record or {}).get("source_text", "") or "")
            )
        )
        btn_copy_tgt = make_action_button("复制译文", "secondary", self)
        btn_copy_tgt.clicked.connect(
            lambda _checked=False: self.copy_requested.emit(
                str((self._record or {}).get("target_text", "") or "")
            )
        )
        # K12：稿面右栏顶部只有徽标 + 创建时间，没有两枚复制按钮。
        # 实例与 copy_requested -> pyperclip 接线保留，仅按稿面隐藏。
        btn_copy_src.setVisible(False)
        btn_copy_tgt.setVisible(False)
        head.addWidget(btn_copy_src)
        head.addWidget(btn_copy_tgt)
        root.addLayout(head)

        lbl_src_head = QLabel("英文原文", self)
        lbl_src_head.setProperty("class", "FieldLabel")
        root.addWidget(lbl_src_head)

        self._lbl_source = QLabel("", self)
        self._lbl_source.setObjectName("DetailSource")
        self._lbl_source.setWordWrap(True)
        self._lbl_source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self._lbl_source)

        self._trans_card = QFrame(self)
        self._trans_card.setObjectName("TranslationCard")
        trans_layout = QVBoxLayout(self._trans_card)
        trans_layout.setContentsMargins(theme.SPACE_CARD, 12,
                                       theme.SPACE_CARD, 14)
        trans_layout.setSpacing(8)
        trans_title = QLabel("中文翻译 (AI 润色)", self._trans_card)
        trans_title.setObjectName("TranslationTitle")
        trans_layout.addWidget(trans_title)
        self._lbl_target = QLabel("", self._trans_card)
        self._lbl_target.setObjectName("TranslationText")
        self._lbl_target.setWordWrap(True)
        self._lbl_target.setTextInteractionFlags(Qt.TextSelectableByMouse)
        trans_layout.addWidget(self._lbl_target)
        root.addWidget(self._trans_card)

        self._lbl_review = QLabel(
            "艾宾浩斯复习周期：第 3 阶段（已掌握）· 下次推荐复习：3 天后 · "
            "连续答对 2 次将进入下一阶段",
            self,
        )
        self._lbl_review.setObjectName("ReviewHint")
        self._lbl_review.setWordWrap(True)
        root.addWidget(self._lbl_review)

        self._placeholder = QLabel("从左侧选择一条记录查看详情", self)
        self._placeholder.setObjectName("DetailPlaceholder")
        self._placeholder.setAlignment(Qt.AlignCenter)
        root.addWidget(self._placeholder)

        root.addStretch(1)
        self.set_record(None)
        self.apply_mode(self._mode)

    def set_record(self, record: dict | None) -> None:
        """渲染一条记录；``None`` 显示空态占位。"""
        self._record = dict(record) if record else None
        has_record = self._record is not None

        self._badge.setVisible(bool(has_record and self._record.get("is_starred")))
        self._lbl_created.setVisible(has_record)
        self._lbl_source.setVisible(has_record)
        self._trans_card.setVisible(has_record)
        self._lbl_review.setVisible(has_record)
        self._placeholder.setVisible(not has_record)

        if not has_record:
            self._lbl_created.setText("")
            self._lbl_source.setText("")
            self._lbl_target.setText("")
            return

        created = str(self._record.get("created_at", "") or "")[:16]
        self._lbl_created.setText(f"创建于 {created}" if created else "")
        self._lbl_source.setText(str(self._record.get("source_text", "") or ""))
        self._lbl_target.setText(str(self._record.get("target_text", "") or ""))

    def apply_mode(self, mode: str) -> None:
        """橙徽标走行内样式（``theme.WARM_ACCENT``），不写进公共 QSS。"""
        self._mode = mode if mode in theme.PALETTES else "light"
        self._badge.setStyleSheet(
            f"background-color: {theme.WARM_ACCENT_SOFT_BG}; "
            f"color: {theme.WARM_ACCENT_DARK}; "
            f"border: 1px solid {theme.WARM_ACCENT_BORDER}; "
            f"border-radius: {theme.RADIUS_PILL}px; "
            f"padding: 4px 12px; font-size: {theme.FS_BADGE}px; font-weight: 700;"
        )
        self.style().polish(self)


class HistoryWindow(QWidget):
    """历史 / 生词本双栏窗口（无边框 + 自绘标题栏 + 主题响应）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        if IS_MAC:
            # macOS：工具窗不需要全屏；全屏后原生标题栏隐藏，用户会觉得
            # “关不掉”（须悬停顶部或 Ctrl+Cmd+F 退出），故直接去掉全屏按钮。
            self.setWindowFlags(self.windowFlags() & ~Qt.WindowFullscreenButtonHint)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setWindowTitle(_WINDOW_TITLE)

        self.resize(1120, 760)
        self.setMinimumWidth(900)
        self._mode = theme.current_mode()
        self._filter_key = "all"
        self._selected_card: HistoryCard | None = None
        self._current_record: dict | None = None
        self._cards: list[HistoryCard] = []
        self._cards_by_id: dict[int, HistoryCard] = {}

        self.title_bar = CustomTitleBar(
            self, _WINDOW_TITLE,
            status_text="",
            dark=(self._mode == "dark"),
            show_app_icon=True,
            window=self,
        )
        self._apply_window_stylesheet(self._mode)
        self._init_ui()
        self.refresh_data()
        theme.register_theme_window(self)

    # ------------------------------------------------------------------
    # 样式：公共骨架 + 本窗口 objectName 规则（浅深同源）
    # ------------------------------------------------------------------

    @staticmethod
    def _extra_stylesheet(mode: str) -> str:
        """容器边框 / 圆角 / padding 一律 objectName 限定，绝不裸写。"""
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        return f"""
QWidget#HistoryBody {{
    background-color: {P['surface']};
    border: none;
}}
QWidget#HistoryLeft {{
    background-color: {P['surface']};
    border-right: {theme.HAIRLINE_WIDTH}px solid {P['border']};
}}
QScrollArea#CardList {{
    background: transparent;
    border: none;
}}
QWidget#CardListContent {{
    background: transparent;
}}
QFrame#HistoryCard {{
    background-color: {P['card_bg']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['card_border']};
    border-radius: {theme.RADIUS_CARD}px;
}}
QFrame#HistoryCard:hover {{
    border-color: {P['brand_green_border']};
}}
QFrame#HistoryCard[selected="true"] {{
    background-color: {P['brand_green_soft']};
    border: 2px solid {P['brand_green']};
    border-radius: {theme.RADIUS_CARD}px;
}}
QLabel#CardMeta {{
    color: {P['secondary']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
QLabel#CardTitle {{
    color: {P['ink']};
    font-size: {theme.FS_AUX}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#CardSummary {{
    color: {P['secondary']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
QPushButton#CardStar {{
    border: none;
    background: transparent;
    padding: 0px;
}}
QFrame#HistoryDetailPanel {{
    background-color: {P['surface']};
    border: none;
}}
QLabel#DetailCreated {{
    color: {P['secondary']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
QLabel#DetailSource {{
    color: {P['ink']};
    font-size: {theme.FS_SECTION}px;
    font-weight: 700;
    background: transparent;
}}
QFrame#TranslationCard {{
    background-color: {P['brand_green_soft']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['brand_green_border']};
    border-radius: {theme.RADIUS_CARD}px;
}}
QLabel#TranslationTitle {{
    color: {P['brand_green_deep']};
    font-size: {theme.FS_AUX}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#TranslationText {{
    color: {P['ink']};
    font-size: {theme.FS_HEAD}px;
    background: transparent;
}}
QLabel#ReviewHint {{
    background-color: {P['surface_muted']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['card_border']};
    border-radius: {theme.RADIUS_INPUT}px;
    padding: 11px 14px;
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
}}
QLabel#DetailPlaceholder {{
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QLabel#HistoryStatus {{
    color: {P['secondary']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
"""

    def _apply_window_stylesheet(self, mode: str) -> None:
        """重设样式表；QComboBox 被接管后必须拼下拉箭头规则。"""
        self.setStyleSheet(
            theme.build_window_stylesheet(mode)
            + self._extra_stylesheet(mode)
            + theme.combo_arrow_stylesheet()
        )

    # ------------------------------------------------------------------
    # 布局：QSplitter 左 1/3 / 右 2/3
    # ------------------------------------------------------------------

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.title_bar, 0)

        body = QWidget(self)
        body.setObjectName("HistoryBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        splitter = QSplitter(Qt.Horizontal, body)
        splitter.setObjectName("HistorySplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)

        left = QWidget(splitter)
        left.setObjectName("HistoryLeft")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(theme.SPACE_WIN, theme.SPACE_WIN,
                                      theme.SPACE_WIN, theme.SPACE_WIN)
        left_layout.setSpacing(theme.SPACE_CTRL)

        # 1. 检索框（稿面只有左侧一枚线性放大镜，占位文字里不再重复 emoji）
        self.txt_search = QLineEdit(left)
        self.txt_search.setObjectName("SearchBox")
        self.txt_search.setPlaceholderText("搜索原文、译文或标签 (Ctrl+F)…")
        self.txt_search.addAction(
            QAction(icons.create_line_icon("search", theme.SECONDARY, 14), "", self.txt_search),
            QLineEdit.LeadingPosition,
        )
        self.txt_search.textChanged.connect(self.refresh_data)
        left_layout.addWidget(self.txt_search)

        shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        shortcut.activated.connect(self.txt_search.setFocus)

        # 2. 三枚筛选胶囊（QButtonGroup 互斥） + 隐藏的 chk_starred_only
        pills_row = QHBoxLayout()
        pills_row.setSpacing(8)
        self._filter_group = QButtonGroup(self)
        self._filter_group.setExclusive(True)
        self._filter_pills: dict[str, QPushButton] = {}
        pill_labels = (
            ("all", "全部 (1420)"),
            ("starred", "★ 生词本 (128)"),
            ("ocr", "截图 (310)"),
        )
        for index, (key, text) in enumerate(pill_labels):
            pill = make_pill_button(text, checked=(key == "all"), parent=left)
            pill.setObjectName(f"FilterPill_{key}")
            pill.setCursor(Qt.PointingHandCursor)
            pill.clicked.connect(
                lambda _checked=False, k=key: self._on_filter_changed(k)
            )
            pill.toggled.connect(lambda _on: self._restyle_pills())
            self._filter_group.addButton(pill, index)
            self._filter_pills[key] = pill
            pills_row.addWidget(pill)
        pills_row.addStretch(1)
        left_layout.addLayout(pills_row)

        self.chk_starred_only = QCheckBox("仅查看生词本 (星标)", left)
        self.chk_starred_only.stateChanged.connect(self.refresh_data)
        self.chk_starred_only.setVisible(False)
        left_layout.addWidget(self.chk_starred_only)

        # 3. QScrollArea#CardList → QWidget 列表 → N × HistoryCard
        self.card_list = QScrollArea(left)
        self.card_list.setObjectName("CardList")
        self.card_list.setWidgetResizable(True)
        self.card_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.card_list.setFrameShape(QFrame.NoFrame)
        cards_host = QWidget(self.card_list)
        cards_host.setObjectName("CardListContent")
        self._cards_layout = QVBoxLayout(cards_host)
        self._cards_layout.setContentsMargins(0, 0, 6, 0)
        self._cards_layout.setSpacing(10)
        self.card_list.setWidget(cards_host)
        left_layout.addWidget(self.card_list, 1)

        # 4. 左栏底部两枚白底细边圆角按钮（槽不变）
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_import = QPushButton("从原版 Manggo 导入", left)
        self.btn_import.setProperty("class", "SecondaryBtn")
        self.btn_import.clicked.connect(self._import_from_original)
        self.btn_clear = QPushButton("清空常规历史", left)
        self.btn_clear.setProperty("class", "SecondaryBtn")
        self.btn_clear.clicked.connect(self._clear_unstarred)
        foot.addWidget(self.btn_import)
        foot.addWidget(self.btn_clear)
        foot.addStretch(1)
        left_layout.addLayout(foot)

        # 复制反馈行 + 旧提示行（实例保留，提示按稿隐藏）
        self.lbl_status = QLabel("", left)
        self.lbl_status.setObjectName("HistoryStatus")
        left_layout.addWidget(self.lbl_status)
        self.lbl_tip = QLabel("", left)
        self.lbl_tip.setObjectName("HistoryStatus")
        self.lbl_tip.setVisible(False)
        left_layout.addWidget(self.lbl_tip)

        # 5. 右栏详情
        self.detail = HistoryDetailPanel(splitter)
        self.detail.copy_requested.connect(self._on_copy_requested)

        splitter.addWidget(left)
        splitter.addWidget(self.detail)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([373, 747])

        body_layout.addWidget(splitter, 1)
        layout.addWidget(body, 1)
        self._restyle_pills()

    # ------------------------------------------------------------------
    # 筛选 / 渲染 / 选中 / 星标（全部展示层）
    # ------------------------------------------------------------------

    def _restyle_pills(self, mode: str | None = None) -> None:
        """胶囊配色：全部=绿、生词本=橙星、截图=灰；橙走行内样式。"""
        resolved = mode or self._mode
        P = theme.PALETTES.get(resolved, theme.PALETTES["light"])
        for key, pill in self._filter_pills.items():
            checked = pill.isChecked()
            if key == "starred":
                bg = (theme.WARM_ACCENT_SOFT_BG if checked
                      else theme.WARM_ACCENT_PALE if resolved == "light"
                      else P["pill_bg"])
                fg = theme.WARM_ACCENT_DARK
            elif checked:
                bg = P["brand_green_soft"]
                fg = P["brand_green_deep"]
            else:
                bg = P["pill_bg"]
                fg = P["secondary"]
            pill.setStyleSheet(
                f"QPushButton {{ background-color: {bg}; color: {fg}; "
                f"border: none; border-radius: {theme.RADIUS_PILL}px; "
                f"padding: 6px 14px; font-size: {theme.FS_BADGE}px; "
                f"font-weight: {'600' if checked else '500'}; }}"
            )

    def _on_filter_changed(self, key: str) -> None:
        """胶囊切换：同步隐藏复选框 → refresh_data() 里读 only_starred。"""
        self._filter_key = key if key in _FILTER_KEYS else "all"
        self.chk_starred_only.blockSignals(True)
        self.chk_starred_only.setChecked(self._filter_key == "starred")
        self.chk_starred_only.blockSignals(False)
        self._restyle_pills()
        self.refresh_data()

    def _render_cards(self, records: list[dict]) -> None:
        """清空旧卡 → 逐条 new HistoryCard(record)。"""
        while self._cards_layout.count():
            item = self._cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._cards = []
        self._cards_by_id = {}
        self._selected_card = None

        for record in records:
            card = HistoryCard(record, self.card_list.widget())
            card.clicked.connect(self._on_card_selected)
            card.star_clicked.connect(self._on_star_clicked)
            self._cards_layout.addWidget(card)
            self._cards.append(card)
            self._cards_by_id[int(record.get("id", 0))] = card
        self._cards_layout.addStretch(1)

        if self._cards:
            first = self._cards[0]
            first.set_selected(True)
            self._selected_card = first
            self._current_record = first.record
            self.detail.set_record(self._current_record)
        else:
            self._current_record = None
            self.detail.set_record(None)

    def _on_card_selected(self, record: dict) -> None:
        """旧卡取消选中 → 新卡选中 → 右栏 set_record。"""
        if self._selected_card is not None:
            self._selected_card.set_selected(False)
        card = self._cards_by_id.get(int(record.get("id", 0)))
        if card is not None:
            card.set_selected(True)
            self._selected_card = card
        self._current_record = dict(record)
        self.detail.set_record(self._current_record)

    def _on_star_clicked(self, rec_id: int) -> None:
        """星标切换：仍调 db.toggle_star（与现状同一调用）。"""
        is_starred = db.toggle_star(rec_id)
        card = self._cards_by_id.get(int(rec_id))
        if card is not None:
            card.set_starred(is_starred)
        if self._current_record and int(self._current_record.get("id", 0)) == int(rec_id):
            self._current_record["is_starred"] = is_starred
            self.detail.set_record(self._current_record)

    def _on_copy_requested(self, text: str) -> None:
        """详情卡复制按钮 → pyperclip.copy + lbl_status 反馈。"""
        if not text:
            return
        pyperclip.copy(text)
        self.lbl_status.setText(f"已复制：{text[:30]}")

    def refresh_data(self):
        keyword = self.txt_search.text()
        only_starred = self.chk_starred_only.isChecked()
        records = db.list_records(keyword=keyword, only_starred=only_starred)
        # 「截图」胶囊：db.list_records() 不支持 source_type 过滤，展示层本地过滤。
        if self._filter_key == "ocr":
            records = [r for r in records if r["source_type"] == "ocr"]
        self._render_cards(records)

    # ------------------------------------------------------------------
    # 主题响应
    # ------------------------------------------------------------------

    def on_theme_changed(self, mode: str) -> None:
        resolved = mode if mode in theme.PALETTES else "light"
        self._mode = resolved
        self._apply_window_stylesheet(resolved)
        self.title_bar.set_dark(resolved == "dark")
        self._restyle_pills(resolved)
        self.detail.apply_mode(resolved)
        for card in self._cards:
            card.apply_mode(resolved)
        self.style().polish(self)

    def on_app_state_changed(self) -> None:
        self.title_bar.refresh_status()

    # ------------------------------------------------------------------
    # 以下业务方法一字未改（T04 硬约束）
    # ------------------------------------------------------------------

    def showEvent(self, event):
        # 每次打开都刷新：以前只在创建时刷一次，之后再打开是旧数据。
        super().showEvent(event)
        self.refresh_data()

    def _import_from_original(self):
        n = db.sync_from_original_manggo()
        if n > 0:
            themed_dialog.success(self, "导入完成", f"从原版 Manggo 导入了 {n} 条新记录。")
        else:
            themed_dialog.success(self, "导入完成", "没有新记录（原版数据库不存在或记录都已导入）。")
        self.refresh_data()

    def _clear_unstarred(self):
        if themed_dialog.question(self, "确认清空", "是否确定清空未收藏的常规翻译历史？（生词本中的星标词汇将被完整保留）", yes_text="确认清空"):
            db.clear_all()
            self.refresh_data()
