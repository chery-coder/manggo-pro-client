# -*- coding: utf-8 -*-
"""
D / E / F 的统一学习交互壳（架构 §2.1 N16 / §3.5 / §3.9 时序图）。

本类只负责「渲染 + 发信号」，不直接写数据库、不直接选文件路径：

- 到期集合判定走 ``core.review.due_cards``；
- 完形填空出题走 ``core.review.make_cloze``，作答判定只比对其返回的
  ``answer`` 字段（纯本地词卡字段，免费通道下不依赖模型）；
- 三档反馈的下一复习日期预览走 ``core.review.next_review``；
- 持久化由 ``HistoryWindow`` 收到 ``feedback_given`` / ``export_requested``
  后统一完成，避免两处各写一套业务实现。

样式全部复用 ``ui.theme`` 的令牌与 ``ui.components`` 的共享构造器，
本文件不写任何裸十六进制色值、不另造一套卡片样式。
"""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import review
from ui import theme
from ui.components import (
    make_action_button,
    make_card,
    make_section_label,
    make_status_capsule,
)

# 三档反馈：稿面文案 → 传给 ``next_review`` / ``feedback_given`` 的键。
_FEEDBACK_ITEMS: tuple[tuple[str, str], ...] = (
    ("认识", "known"),
    ("模糊", "vague"),
    ("不认识", "unknown"),
)
_FEEDBACK_LABELS: dict[str, str] = {key: text for text, key in _FEEDBACK_ITEMS}

# 统计字段的容错别名：并行批次填充 ``stats_daily`` 时键名可能不同，
# 这里按优先级依次尝试，读不到一律显示 0（绝不编造数值）。
_NEW_WORD_KEYS: tuple[str, ...] = (
    "new_words", "new_today", "daily_new", "new_cards", "new",
)
_REVIEW_KEYS: tuple[str, ...] = (
    "reviews_done", "reviewed_today", "review_count", "reviews", "done",
)
_STREAK_KEYS: tuple[str, ...] = (
    "streak_days", "streak", "continuous_days", "days",
)


def _stat_int(stats: dict, keys: tuple[str, ...]) -> int:
    """按候选键名读取一个非负整数统计值；缺失 / 非法一律返回 0。"""
    for key in keys:
        if key not in stats:
            continue
        try:
            return max(0, int(stats[key] or 0))
        except (TypeError, ValueError):
            return 0
    return 0


class LearningDialog(QWidget):
    """复习反馈 / 完形填空自测 / 学习统计的统一交互窗口。

    信号：

    - ``feedback_given(int, str)``：``(记录 id, 反馈键)``，由历史窗口写回
      ``db.update_review`` + ``db.add_review_log``；
    - ``export_requested(str)``：请求导出（当前只发 ``"csv"``），由历史窗口
      调 ``core.exporters.export`` 并写本地文件。
    """

    feedback_given = Signal(int, str)
    export_requested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("学习中心 · 复习 / 自测 / 统计")
        self.resize(520, 420)
        self._mode: str = theme.current_mode()
        self._records: list[dict] = []
        self._quiz: dict = {}
        self._stats: dict = {}
        self._current_record_id: int = 0
        self._current_stage: int = 0
        self._option_buttons: list[QPushButton] = []
        self._init_ui()
        self._apply_stylesheet(self._mode)
        theme.register_theme_window(self)

    # ------------------------------------------------------------------
    # 构建与主题
    # ------------------------------------------------------------------

    def _init_ui(self) -> None:
        """构建：标题 / 内容卡 / 4 选 1 选项行 / 三档反馈行 / 底部按钮。"""
        root = QVBoxLayout(self)
        root.setContentsMargins(theme.SPACE_WIN, theme.SPACE_WIN,
                               theme.SPACE_WIN, theme.SPACE_WIN)
        root.setSpacing(theme.SPACE_CTRL)

        head_row = QHBoxLayout()
        head_row.setSpacing(theme.SPACE_CTRL)
        head_row.addWidget(make_section_label("学习中心", "title", self))
        self._badge = make_status_capsule("", parent=self)
        self._badge.setVisible(False)
        head_row.addWidget(self._badge)
        head_row.addStretch(1)
        root.addLayout(head_row)

        card = make_card(self)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(theme.SPACE_CARD, theme.SPACE_CARD,
                                      theme.SPACE_CARD, theme.SPACE_CARD)
        card_layout.setSpacing(theme.SPACE_CTRL)

        self._lbl_body = QLabel("", card)
        self._lbl_body.setWordWrap(True)
        self._lbl_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._lbl_body.setAlignment(Qt.AlignTop)
        card_layout.addWidget(self._lbl_body)

        options_row = QHBoxLayout()
        options_row.setSpacing(theme.SPACE_CTRL)
        for index in range(4):
            button = make_action_button("", "secondary", card)
            button.setCursor(Qt.PointingHandCursor)
            button.setVisible(False)
            button.clicked.connect(
                lambda _checked=False, i=index: self._on_option_clicked(i)
            )
            self._option_buttons.append(button)
            options_row.addWidget(button)
        card_layout.addLayout(options_row)

        self._lbl_result = QLabel("", card)
        self._lbl_result.setWordWrap(True)
        self._lbl_result.setProperty("class", "SectionDesc")
        card_layout.addWidget(self._lbl_result)
        root.addWidget(card, 1)

        root.addWidget(make_section_label("复习反馈", "field", self))
        feedback_row = QHBoxLayout()
        feedback_row.setSpacing(theme.SPACE_CTRL)
        for text, key in _FEEDBACK_ITEMS:
            button = make_action_button(text, "secondary", self)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, k=key: self._on_feedback_clicked(k)
            )
            feedback_row.addWidget(button)
        feedback_row.addStretch(1)
        root.addLayout(feedback_row)

        foot_row = QHBoxLayout()
        foot_row.setSpacing(theme.SPACE_CTRL)
        btn_export = make_action_button("导出 CSV", "primary", self)
        btn_export.clicked.connect(
            lambda _checked=False: self.export_requested.emit("csv")
        )
        btn_close = make_action_button("关闭", "secondary", self)
        btn_close.clicked.connect(lambda _checked=False: self.close())
        foot_row.addWidget(btn_export)
        foot_row.addStretch(1)
        foot_row.addWidget(btn_close)
        root.addLayout(foot_row)

    def _apply_stylesheet(self, mode: str) -> None:
        """只套公共窗口骨架（唯一令牌源），不追加本窗口私有裸色值。"""
        resolved = mode if mode in theme.PALETTES else "light"
        self.setStyleSheet(theme.build_window_stylesheet(resolved))
        self.style().polish(self)

    def on_theme_changed(self, mode: str) -> None:
        """主题切换：按 ``theme`` 调度重设样式表（duck typing 回调）。"""
        self._mode = mode if mode in theme.PALETTES else "light"
        self._badge.setProperty("dark", "true" if self._mode == "dark" else "false")
        self._apply_stylesheet(self._mode)
        self.style().polish(self._badge)

    # ------------------------------------------------------------------
    # 对外渲染入口（架构 N16 冻结签名）
    # ------------------------------------------------------------------

    @staticmethod
    def _stage_of(source: dict) -> int:
        """从记录 / 题目字典读复习阶段；缺失或非法回落第一阶段。"""
        data = source or {}
        for key in ("review_stage", "stage"):
            if key in data:
                try:
                    return int(data.get(key) or 0)
                except (TypeError, ValueError):
                    return 0
        return 0

    def show_due(self, records: list[dict]) -> None:
        """渲染今日到期词卡；到期判定统一委托 ``review.due_cards`` 纯函数。"""
        due = review.due_cards(list(records or []), date.today())
        self._records = [dict(record) for record in due]
        self._quiz = {}
        self._hide_options()
        self._lbl_result.setText("")
        first = self._records[0] if self._records else {}
        self._current_record_id = int(first.get("id", 0) or 0)
        self._current_stage = self._stage_of(first)
        self._badge.setText(f"待复习 {len(self._records)} 张")
        self._badge.setVisible(True)
        if not self._records:
            self._lbl_body.setText(
                "暂无到期词卡。收藏一条记录并给出复习反馈后即可开始。"
            )
            return
        lines = [f"今日待复习共 {len(self._records)} 张："]
        for record in self._records[:12]:
            word = str(record.get("source_text", "") or "").strip()
            meaning = str(record.get("target_text", "") or "").strip()
            planned = str(record.get("review_due", "") or "").strip()
            lines.append(f"· {word} — {meaning}（计划 {planned or '未排期'}）")
        if len(self._records) > 12:
            lines.append(f"… 其余 {len(self._records) - 12} 张略")
        self._lbl_body.setText("\n".join(lines))

    def start_quiz(self, records: list[dict]) -> None:
        """从本地词卡出一题完形填空（``review.make_cloze``，不依赖模型）。

        ``records`` 同时作题面与干扰项池：第一张作题面，其余作干扰项来源；
        整个过程只读本地字段，免费通道下同样可用（F 验收）。
        """
        pool = [dict(record) for record in (records or [])
                if isinstance(record, dict)]
        if not pool:
            self.show_quiz({})
            return
        quiz = review.make_cloze(pool[0], pool[1:])
        quiz["record_id"] = int(pool[0].get("id", 0) or 0)
        quiz["stage"] = self._stage_of(pool[0])
        self.show_quiz(quiz)

    def show_quiz(self, q: dict) -> None:
        """渲染一道 4 选 1 完形填空题；``q`` 由 ``review.make_cloze`` 生成。"""
        self._quiz = dict(q or {})
        self._current_record_id = int(self._quiz.get("record_id", 0) or 0)
        self._current_stage = self._stage_of(self._quiz)
        self._lbl_result.setText("")
        self._badge.setText("完形填空自测")
        self._badge.setVisible(True)
        question = str(self._quiz.get("question", "") or "").strip()
        options = list(self._quiz.get("options") or [])
        if not question or not options:
            self._lbl_body.setText("暂无可出题的词卡。请先收藏记录并补充例句。")
            self._hide_options()
            return
        self._lbl_body.setText(question)
        for index, button in enumerate(self._option_buttons):
            if index < len(options):
                button.setText(str(options[index]))
                button.setVisible(True)
                button.setEnabled(True)
            else:
                button.setVisible(False)

    def show_stats(self, stats: dict) -> None:
        """渲染每日新词 / 复习完成 / 连续天数；不可用显式说明。"""
        self._stats = dict(stats or {})
        self._quiz = {}
        self._hide_options()
        self._badge.setText("学习统计")
        self._badge.setVisible(True)
        available = bool(self._stats.get("available", bool(self._stats)))
        if not available:
            notice = "统计暂不可用（数据层尚未就绪）"
            self._lbl_result.setText(notice)
            lines = [notice]
        else:
            self._lbl_result.setText("")
            lines = []
        lines.append(f"每日新词：{_stat_int(self._stats, _NEW_WORD_KEYS) if available else 0}")
        lines.append(f"复习完成：{_stat_int(self._stats, _REVIEW_KEYS) if available else 0}")
        lines.append(f"连续天数：{_stat_int(self._stats, _STREAK_KEYS) if available else 0} 天")
        self._lbl_body.setText("\n".join(lines))

    # ------------------------------------------------------------------
    # 交互：作答判定与三档反馈（均只发信号，写回由历史窗口负责）
    # ------------------------------------------------------------------

    def _hide_options(self) -> None:
        """隐藏 4 选 1 选项行并复位按钮状态。"""
        for button in self._option_buttons:
            button.setVisible(False)
            button.setEnabled(True)
            button.setText("")

    def _on_option_clicked(self, index: int) -> None:
        """比对 ``make_cloze`` 返回的 ``answer`` 判定对错，并联动复习反馈。"""
        if not self._quiz:
            return
        options = list(self._quiz.get("options") or [])
        if not 0 <= index < len(options):
            return
        chosen = str(options[index])
        answer = str(self._quiz.get("answer", "") or "")
        correct = bool(answer) and chosen == answer
        if correct:
            self._lbl_result.setText("回答正确，已按「认识」记录一次复习。")
        else:
            self._lbl_result.setText(
                f"回答错误，正确答案是：{answer or '（题目缺少答案）'}"
            )
        for button in self._option_buttons:
            button.setEnabled(False)
        self.feedback_given.emit(
            int(self._current_record_id), "known" if correct else "unknown"
        )

    def _on_feedback_clicked(self, feedback: str) -> None:
        """三档反馈：用 ``review.next_review`` 预览下一复习日期并发信号。"""
        try:
            _new_stage, due = review.next_review(
                self._current_stage, feedback, date.today()
            )
        except ValueError:
            self._lbl_result.setText("未知的复习反馈，未记录本次复习。")
            return
        label = _FEEDBACK_LABELS.get(feedback, feedback)
        self._lbl_result.setText(
            f"已选择「{label}」，下次复习：{due}（由历史窗口写回）"
        )
        self.feedback_given.emit(int(self._current_record_id), str(feedback))
