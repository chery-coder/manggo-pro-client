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

T05 增量（D / E / F）：仅替换模块级写死的假计数、把复习提示改为
``core.review.review_hint()`` 数据驱动，并新增三档复习反馈 / 统计视图 /
完形填空自测 / CSV 导出入口。双栏 ``QSplitter`` 主从视图、``refresh_data()``、
``showEvent``、``_import_from_original``、``_clear_unstarred`` 逐字保留，
没有重写窗口结构。
"""
import csv
import io
from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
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

from core import exporters, review
from core.database import db

from core.platform import IS_MAC

from ui import icons, theme
from ui import themed_dialog
from ui.components import make_action_button, make_pill_button, make_section_label
from ui.learning_dialog import LearningDialog
from ui.title_bar import CustomTitleBar

# 基础标题不含计数；真实条数由 _window_title() 在刷新时拼上。
_WINDOW_TITLE = "Manggo 历史记录与生词本"

# 三档复习反馈：键 → 稿面文案。键必须等于 core.review.next_review 的入参。
_FEEDBACK_ITEMS: tuple[tuple[str, str], ...] = (
    ("known", "认识"),
    ("vague", "模糊"),
    ("unknown", "不认识"),
)
_FEEDBACK_KEYS: tuple[str, ...] = tuple(key for key, _label in _FEEDBACK_ITEMS)
_FEEDBACK_LABELS: dict[str, str] = dict(_FEEDBACK_ITEMS)

# 4 类来源文案按稿；沿用现状 5 项并补 manggo_* 兜底（§1.5.1）。
SOURCE_TYPE_LABELS: dict[str, str] = {
    "triple_space": "就地转译",
    "selection": "划选",
    "ocr": "截图 OCR",
    "main_win": "主工作台",
    "manual": "通用",
}

_FILTER_KEYS = ("all", "starred", "ocr")


def _window_title(count: int) -> str:
    """按真实存档条数生成窗口标题（替换模块级写死的假计数文案）。"""
    return f"{_WINDOW_TITLE} · {max(0, int(count))} 条存档"


def _record_counts() -> dict[str, int]:
    """从 ``db.list_records()`` 的真实结果统计三类计数。

    只读展示层已有的查询接口，不新增 DB 字段、不改 ``refresh_data()``；
    查询不可用时返回全 0，由界面显式显示 0，绝不编造数字（并发容错）。
    """
    counts = {"all": 0, "starred": 0, "ocr": 0}
    try:
        records = db.list_records(keyword="", only_starred=False) or []
    except (NotImplementedError, AttributeError, TypeError):
        return counts
    for record in records:
        if not isinstance(record, dict):
            continue
        counts["all"] += 1
        if bool(record.get("is_starred")):
            counts["starred"] += 1
        if str(record.get("source_type", "") or "").strip() == "ocr":
            counts["ocr"] += 1
    return counts


def _stat_value(data: dict, keys: tuple[str, ...]) -> int:
    """按候选键名读取非负整数统计值；缺失 / 非法返回 0（不编造）。"""
    for key in keys:
        if key not in data:
            continue
        try:
            return max(0, int(data[key] or 0))
        except (TypeError, ValueError):
            return 0
    return 0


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
    """右栏详情：徽标 / 创建时间 / 英文原文 / 浅绿译文卡 / 复习提示条。

    复习提示改由 ``core.review.review_hint()`` 按记录真实字段生成；下方
    三枚反馈按钮只发信号，写回由 ``HistoryWindow`` 统一完成。长文本全部
    ``setWordWrap(True)``，不截断、不新增 DB 字段。
    """

    copy_requested = Signal(str)
    feedback_given = Signal(int, str)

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

        # 快捷工具行：朗读、复制对照
        self._action_row = QWidget(self)
        act_layout = QHBoxLayout(self._action_row)
        act_layout.setContentsMargins(0, 0, 0, 0)
        act_layout.setSpacing(theme.SPACE_CTRL)

        self._btn_speak = QPushButton("朗读", self._action_row)
        self._btn_speak.setIcon(icons.create_line_icon("speaker", theme.SECONDARY, 14))
        self._btn_speak.setProperty("class", "SecondaryBtn")
        self._btn_speak.setCursor(Qt.PointingHandCursor)
        self._btn_speak.clicked.connect(self._on_speak_clicked)
        act_layout.addWidget(self._btn_speak)

        self._btn_copy = QPushButton("复制对照", self._action_row)
        self._btn_copy.setIcon(icons.create_line_icon("copy", theme.SECONDARY, 14))
        self._btn_copy.setProperty("class", "SecondaryBtn")
        self._btn_copy.setCursor(Qt.PointingHandCursor)
        self._btn_copy.clicked.connect(self._on_copy_clicked)
        act_layout.addWidget(self._btn_copy)
        act_layout.addStretch(1)
        root.addWidget(self._action_row)

        # 复习提示条：文案由 review_hint() 在 set_record() 里按真实字段生成，
        # 这里只留空标签，不再写死任何阶段 / 天数文案。
        self._lbl_review = QLabel("", self)
        self._lbl_review.setObjectName("ReviewHint")
        self._lbl_review.setWordWrap(True)
        root.addWidget(self._lbl_review)

        # 三档复习反馈：共享构造器（SecondaryBtn）+ 公共 QSS，不另写样式。
        self._lbl_feedback_head = make_section_label("复习反馈", "field", self)
        root.addWidget(self._lbl_feedback_head)
        self._feedback_row = QWidget(self)
        feedback_layout = QHBoxLayout(self._feedback_row)
        feedback_layout.setContentsMargins(0, 0, 0, 0)
        feedback_layout.setSpacing(theme.SPACE_CTRL)
        for key, label in _FEEDBACK_ITEMS:
            button = make_action_button(label, "secondary", self._feedback_row)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, k=key: self._emit_feedback(k)
            )
            feedback_layout.addWidget(button)
        feedback_layout.addStretch(1)
        root.addWidget(self._feedback_row)

        self._placeholder = QLabel("从左侧选择一条记录查看详情", self)
        self._placeholder.setObjectName("DetailPlaceholder")
        self._placeholder.setAlignment(Qt.AlignCenter)
        root.addWidget(self._placeholder)

        root.addStretch(1)
        self.set_record(None)
        self.apply_mode(self._mode)

    def set_record(self, record: dict | None) -> None:
        """渲染一条记录；``None`` 显示空态占位。

        复习提示由 ``review.review_hint(record, today)`` 数据驱动生成，
        ``review_due`` 为空时该纯函数返回「未加入复习计划」。
        """
        self._record = dict(record) if record else None
        has_record = self._record is not None

        self._badge.setVisible(bool(has_record and self._record.get("is_starred")))
        self._lbl_created.setVisible(has_record)
        self._lbl_source.setVisible(has_record)
        self._trans_card.setVisible(has_record)
        self._action_row.setVisible(has_record)
        self._lbl_review.setVisible(has_record)
        self._lbl_feedback_head.setVisible(has_record)
        self._feedback_row.setVisible(has_record)
        self._placeholder.setVisible(not has_record)

        if not has_record:
            self._lbl_created.setText("")
            self._lbl_source.setText("")
            self._lbl_target.setText("")
            self._lbl_review.setText("")
            return

        created = str(self._record.get("created_at", "") or "")[:16]
        self._lbl_created.setText(f"创建于 {created}" if created else "")
        self._lbl_source.setText(str(self._record.get("source_text", "") or ""))
        self._lbl_target.setText(str(self._record.get("target_text", "") or ""))
        self._lbl_review.setText(review.review_hint(self._record, date.today()))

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

    def _emit_feedback(self, feedback: str) -> None:
        """三档按钮 → ``feedback_given(记录 id, 反馈键)``；本面板不写库。"""
        record = self._record or {}
        self.feedback_given.emit(int(record.get("id", 0) or 0), str(feedback))

    def _on_speak_clicked(self) -> None:
        if self._record:
            text = str(self._record.get("source_text", "") or self._record.get("target_text", "") or "")
            if text:
                from core.tts import tts_player
                tts_player.speak(text)

    def _on_copy_clicked(self) -> None:
        if self._record:
            src = str(self._record.get("source_text", "") or "")
            tgt = str(self._record.get("target_text", "") or "")
            pyperclip.copy(f"{src}\n{tgt}")
            self._btn_copy.setText("已复制 ✓")
            self._btn_copy.setIcon(icons.create_line_icon("check", theme.BRAND_GREEN, 14))
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1200, lambda: (
                self._btn_copy.setText("复制对照"),
                self._btn_copy.setIcon(icons.create_line_icon("copy", theme.SECONDARY, 14))
            ))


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
        # 学习窗口懒加载：仅在用户点「复习 / 自测 / 统计」时创建，
        # 避免离屏预览与纯展示路径多构造一个顶层窗口。
        self._learning_dialog: LearningDialog | None = None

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
        theme.enable_window_shadow(self)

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
    background-color: {P['surface_muted']};
    border-color: {P['card_border']};
}}
QFrame#HistoryCard[selected="true"] {{
    background-color: {P['surface_muted']};
    border: 1.5px solid {P['brand_green']};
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
        layout.setContentsMargins(1, 1, 1, 1)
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
        _find_key = "⌘F" if IS_MAC else "Ctrl+F"
        self.txt_search.setPlaceholderText(f"搜索原文、译文或标签 ({_find_key})")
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
        counts = _record_counts()
        pill_labels = (
            ("all", f"全部 ({counts['all']})"),
            ("starred", f"生词本 ({counts['starred']})"),
            ("ocr", f"截图 OCR ({counts['ocr']})"),
        )
        for index, (key, text) in enumerate(pill_labels):
            icon_kind = "star_filled" if key == "starred" else "frame" if key == "ocr" else ""
            pill = make_pill_button(text, icon_kind=icon_kind, checked=(key == "all"), parent=left)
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

        # T05：学习功能工具行（全部复用共享构造器，不另写一套样式）。
        learn_row = QHBoxLayout()
        learn_row.setSpacing(theme.SPACE_CTRL)
        self.btn_due = make_action_button("今日复习", "secondary", left)
        self.btn_due.clicked.connect(lambda _checked=False: self._open_due())
        self.btn_quiz = make_action_button("完形填空", "secondary", left)
        self.btn_quiz.clicked.connect(lambda _checked=False: self._open_quiz())
        self.btn_stats = make_action_button("学习统计", "secondary", left)
        self.btn_stats.clicked.connect(lambda _checked=False: self._open_stats())
        self.btn_export = make_action_button("导出 CSV", "primary", left)
        self.btn_export.clicked.connect(lambda _checked=False: self._on_export_csv())
        for button in (self.btn_due, self.btn_quiz, self.btn_stats, self.btn_export):
            button.setCursor(Qt.PointingHandCursor)
            learn_row.addWidget(button)
        learn_row.addStretch(1)
        left_layout.addLayout(learn_row)

        # 统计小结：常驻可读展示；数据层未就绪时显式说明，不显示假数据。
        self.lbl_stats = QLabel("", left)
        self.lbl_stats.setObjectName("HistoryStatus")
        self.lbl_stats.setWordWrap(True)
        left_layout.addWidget(self.lbl_stats)
        self._refresh_stats_label()

        # 导入 / 清空后原槽会调 refresh_data()，这里只补一次计数同步，
        # 不改动那两个业务方法本体。
        self.btn_import.clicked.connect(lambda _checked=False: self._refresh_counts())
        self.btn_clear.clicked.connect(lambda _checked=False: self._refresh_counts())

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
        self.detail.feedback_given.connect(self._on_review_feedback)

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
                border = theme.WARM_ACCENT_BORDER if checked else "transparent"
                pill.setIcon(icons.create_line_icon("star_filled", theme.WARM_ACCENT, 13))
            elif checked:
                bg = P["brand_green_soft"]
                fg = P["brand_green_deep"]
                border = P["brand_green_border"]
                if key == "ocr":
                    pill.setIcon(icons.create_line_icon("frame", P["brand_green_deep"], 13))
            else:
                bg = P["pill_bg"]
                fg = P["secondary"]
                border = "transparent"
                if key == "ocr":
                    pill.setIcon(icons.create_line_icon("frame", P["secondary"], 13))
            pill.setStyleSheet(
                f"QPushButton {{ background-color: {bg}; color: {fg}; "
                f"border: 1px solid {border}; border-radius: {theme.RADIUS_PILL}px; "
                f"padding: 5px 13px; font-size: {theme.FS_BADGE}px; "
                f"font-weight: {'600' if checked else '500'}; }}"
                f"QPushButton:hover {{ background-color: {P['brand_green_soft']}; border-color: {P['brand_green_border']}; }}"
                f"QPushButton:pressed {{ background-color: {P['brand_green_pale']}; padding-top: 6px; padding-bottom: 4px; }}"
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
        """清空旧卡 → 逐条 new HistoryCard(record)。

        渲染前顺带刷新真实计数：``refresh_data()`` / ``showEvent`` / 导入 /
        清空都会走到这里，因此无需改动那些业务方法本体。
        """
        self._refresh_counts()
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
        if self._learning_dialog is not None:
            self._learning_dialog.on_theme_changed(resolved)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isMaximized():
            painter = QPainter(self)
            border_color = theme.window_border_color(getattr(self, "_mode", "light"))
            painter.setPen(border_color)
            painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

    def on_app_state_changed(self) -> None:
        self.title_bar.refresh_status()

    # ------------------------------------------------------------------
    # T05 · 学习功能：真实计数 / 复习反馈 / 统计 / 自测 / CSV 导出
    #
    # 并发容错：db.stats_daily / db.stats_streak / db.due_records 由另一批
    # 并行填充，此刻可能仍是抛 NotImplementedError 的骨架，或假库里缺该
    # 方法（AttributeError）。一律用 try/except (NotImplementedError,
    # AttributeError) 兜底显示 0 或「统计暂不可用」；TypeError 仅为兼容
    # 对方 today 参数类型，同样不冒充成功、不让窗口崩溃。
    # ------------------------------------------------------------------

    def _refresh_counts(self) -> dict[str, int]:
        """用真实记录刷新三枚胶囊与窗口标题（替换模块级写死的假计数）。

        计数来自 ``db.list_records()`` 的返回条数，与 ``refresh_data()``
        同源；查询不可用时显式显示 0，绝不编造数字。
        """
        counts = _record_counts()
        labels = {
            "all": f"全部 ({counts['all']})",
            "starred": f"生词本 ({counts['starred']})",
            "ocr": f"截图 OCR ({counts['ocr']})",
        }
        for key, pill in self._filter_pills.items():
            if key in labels:
                pill.setText(labels[key])
        title = _window_title(counts["all"])
        self.setWindowTitle(title)
        self.title_bar.set_title(title)
        return counts

    def _all_records(self) -> list[dict]:
        """安全读取全量记录；数据层未就绪返回空列表（不冒充成功）。"""
        try:
            return list(db.list_records(keyword="", only_starred=False) or [])
        except (NotImplementedError, AttributeError, TypeError):
            return []

    def _collect_stats(self) -> dict:
        """汇总 E 的三项统计；并行批次骨架未填完时标记 ``available=False``。

        空字典 / 0 都只是骨架的安全默认值，**不代表已统计成功**（NFR-6），
        因此只有拿到非空 daily 字典才认为可用，并显式返回「统计暂不可用」。
        """
        today = date.today()
        result: dict = {
            "available": False,
            "new_words": 0,
            "reviews_done": 0,
            "streak_days": 0,
        }
        try:
            daily = db.stats_daily(today)
        except (NotImplementedError, AttributeError, TypeError):
            daily = None
        try:
            streak = db.stats_streak(today)
        except (NotImplementedError, AttributeError, TypeError):
            streak = None
        if isinstance(daily, dict) and daily:
            result["available"] = True
            result["new_words"] = _stat_value(
                daily, ("new_words", "new_today", "new_cards", "new")
            )
            result["reviews_done"] = _stat_value(
                daily, ("reviews_done", "reviewed_today", "review_count", "reviews")
            )
            result["streak_days"] = _stat_value(
                daily, ("streak_days", "streak", "continuous_days")
            )
        if isinstance(streak, (int, float)) and not isinstance(streak, bool):
            result["streak_days"] = max(0, int(streak))
        return result

    def _refresh_stats_label(self, stats: dict | None = None) -> dict:
        """刷新左栏常驻统计小结；不可用显示「统计暂不可用」。"""
        data = stats if stats is not None else self._collect_stats()
        if data.get("available"):
            text = (
                f"今日新词 {data['new_words']} · "
                f"复习完成 {data['reviews_done']} · "
                f"连续 {data['streak_days']} 天"
            )
        else:
            text = "统计暂不可用（数据层尚未就绪）"
        self.lbl_stats.setText(text)
        return data

    def _due_records(self, today: date) -> list[dict]:
        """到期词卡：优先数据层查询，骨架期回退 ``review.due_cards`` 纯函数。"""
        try:
            due = list(db.due_records(today) or [])
        except (NotImplementedError, AttributeError, TypeError):
            due = []
        if due:
            return due
        return review.due_cards(self._all_records(), today)

    def _ensure_learning_dialog(self) -> LearningDialog:
        """懒加载学习窗口；两个信号统一接到本窗口的业务槽。"""
        if self._learning_dialog is None:
            dialog = LearningDialog()
            dialog.feedback_given.connect(self._on_review_feedback)
            dialog.export_requested.connect(self._on_export_csv)
            self._learning_dialog = dialog
        return self._learning_dialog

    @staticmethod
    def _show_learning_dialog(dialog: LearningDialog) -> None:
        """把学习窗口提到前台（重复点击不重建窗口）。"""
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _open_due(self) -> None:
        """「今日复习」→ 真实到期集合 → LearningDialog.show_due()。"""
        dialog = self._ensure_learning_dialog()
        dialog.show_due(self._due_records(date.today()))
        self._show_learning_dialog(dialog)

    def _open_quiz(self) -> None:
        """「完形填空」→ 本地词卡池 → LearningDialog.start_quiz()。"""
        dialog = self._ensure_learning_dialog()
        due = self._due_records(date.today())
        pool = due or [r for r in self._all_records() if r.get("is_starred")]
        dialog.start_quiz(pool)
        self._show_learning_dialog(dialog)

    def _open_stats(self) -> None:
        """「学习统计」→ db.stats_daily / db.stats_streak → show_stats()。"""
        dialog = self._ensure_learning_dialog()
        stats = self._collect_stats()
        self._refresh_stats_label(stats)
        dialog.show_stats(stats)
        self._show_learning_dialog(dialog)

    def _on_export_csv(self, name: str = "csv") -> None:
        """导出 CSV：列名必须是冻结的 ``CSV_COLUMNS``，只写本地文件。

        ``core.exporters.export(records)`` 默认走已注册的 ``CSVExporter``；
        导出前用 ``csv.reader`` 复核表头，防止后续换导出器破坏列名契约。
        文件用 ``UTF8_BOM`` 保证 Excel 中文不乱码，且不写日志、不进更新包。
        """
        if str(name or "csv") != exporters.CSVExporter.name:
            themed_dialog.error(self, "导出失败", "当前只支持 CSV 导出。")
            return
        records = self._all_records()
        try:
            text = exporters.export(records)
        except (KeyError, ValueError) as exc:
            themed_dialog.error(self, "导出失败", f"CSV 导出器不可用：{exc}")
            return
        header = next(csv.reader(io.StringIO(text)), [])
        if list(header) != list(exporters.CSV_COLUMNS):
            themed_dialog.error(self, "导出失败", "CSV 列名与冻结列名不一致，已取消导出。")
            return
        path, _selected_filter = QFileDialog.getSaveFileName(
            self, "导出生词本 CSV", "manggo_vocabulary.csv", "CSV 文件 (*.csv)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(exporters.UTF8_BOM + text)
        except OSError as exc:
            themed_dialog.error(self, "导出失败", f"写入文件失败：{exc}")
            return
        themed_dialog.success(
            self, "导出完成",
            f"已按冻结列名导出 {len(records)} 条记录到：{path}",
        )

    def _on_review_feedback(self, rec_id: int, feedback: str) -> None:
        """三档反馈写回：``next_review`` 算日期 → 写 DB → 刷新详情与统计。

        右栏三档按钮与学习窗口的 ``feedback_given`` 共用同一个槽，
        避免两处各写一套持久化实现；下一复习日期一律由纯函数计算。
        """
        if feedback not in _FEEDBACK_KEYS:
            self.lbl_status.setText("未知的复习反馈，未写回。")
            return
        record = self._current_record
        if not record or int(record.get("id", 0) or 0) != int(rec_id or 0):
            card = self._cards_by_id.get(int(rec_id or 0))
            record = card.record if card is not None else None
        if not record:
            record = dict(self._current_record or {})
        if not record:
            self.lbl_status.setText("请先选择一条记录再给出复习反馈。")
            return
        target_id = int(record.get("id", 0) or 0)
        if target_id <= 0:
            self.lbl_status.setText("该记录尚未入库，无法写回复习反馈。")
            return
        try:
            stage = int(record.get("review_stage", 0) or 0)
        except (TypeError, ValueError):
            stage = 0
        new_stage, due = review.next_review(stage, feedback, date.today())
        try:
            db.update_review(target_id, new_stage, due, feedback)
            db.add_review_log(target_id, feedback)
        except (NotImplementedError, AttributeError, TypeError):
            self.lbl_status.setText("复习写回暂不可用（数据层尚未就绪）")
            return
        # 本地记录同步，避免为了刷新一条文案再查一次库。
        record["review_stage"] = new_stage
        record["review_due"] = due
        try:
            record["review_count"] = int(record.get("review_count", 0) or 0) + 1
        except (TypeError, ValueError):
            record["review_count"] = 1
        if (self._current_record is not None
                and int(self._current_record.get("id", 0) or 0) == target_id):
            self._current_record = record
        card = self._cards_by_id.get(target_id)
        if card is not None:
            card.record = dict(record)
        self.detail.set_record(record)
        self._refresh_stats_label()
        self.lbl_status.setText(
            f"已记录「{_FEEDBACK_LABELS[feedback]}」，下次复习：{due}"
        )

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
