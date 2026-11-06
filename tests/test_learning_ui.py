# -*- coding: utf-8 -*-
"""T05 学习界面组守卫测试（架构 §3.5 / §3.8 / §5 T05，零 Qt）。

体例沿用 ``tests/test_main_window_style.py``：只读源码文本做守卫断言，
外加 ``core.review`` / ``core.exporters`` 两个零 Qt 纯函数模块的表驱动测试。
**本文件不 import PySide6、不 import 任何 ui 模块、不连数据库**，
因此可在无显示环境单独运行：``python tests/test_learning_ui.py``。

覆盖：
1. ``history_window.py`` 不再含写死的复习周期文案与假计数；
2. 双栏主从视图守卫：``QSplitter`` / ``refresh_data`` / ``db.list_records``
   及未改动的业务方法仍在；
3. ``CSVExporter`` 列名等于冻结的 ``CSV_COLUMNS`` 且产物可被 ``csv.reader`` 解析；
4. ``make_cloze`` 表驱动：挖空 / 选项 / 答案 / 干扰项来自本地词卡；
5. 三档反馈经 ``next_review`` 得到 §3.5 阶段表的正确日期。
"""
import csv
import io
import os
import re
import sys
import unittest
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import exporters, review

_TODAY = date(2026, 11, 6)

_HISTORY_SRC = open(
    os.path.join(ROOT, "ui", "history_window.py"), encoding="utf-8"
).read()
_LEARNING_SRC = open(
    os.path.join(ROOT, "ui", "learning_dialog.py"), encoding="utf-8"
).read()


def _iso(days: int, base: date = _TODAY) -> str:
    """基准日加 N 天的 ``YYYY-MM-DD``。"""
    return (base + timedelta(days=days)).isoformat()


class HistorySourceGuardTest(unittest.TestCase):
    """① 写死文案与假计数已移除。"""

    def test_hardcoded_review_hint_is_gone(self):
        self.assertNotIn("艾宾浩斯复习周期：第 3 阶段", _HISTORY_SRC)
        self.assertNotIn("连续答对 2 次将进入下一阶段", _HISTORY_SRC)
        self.assertIn("review.review_hint(", _HISTORY_SRC)
        self.assertIn("date.today()", _HISTORY_SRC)

    def test_fake_counts_are_gone(self):
        for fake in ("1,420", "全部 (1420)", "★ 生词本 (128)", "截图 (310)"):
            with self.subTest(fake=fake):
                self.assertNotIn(fake, _HISTORY_SRC)
        # 计数改为真实查询：模块级辅助函数 + 数据驱动胶囊文案。
        self.assertIn("def _record_counts()", _HISTORY_SRC)
        self.assertIn("def _window_title(", _HISTORY_SRC)
        self.assertIn("db.list_records(keyword=\"\", only_starred=False)", _HISTORY_SRC)
        self.assertIn("f\"全部 ({counts['all']})\"", _HISTORY_SRC)


class SplitterGuardTest(unittest.TestCase):
    """② 双栏主从视图未被重写（守卫）。"""

    def test_splitter_and_refresh_path_still_present(self):
        self.assertIn("QSplitter(Qt.Horizontal, body)", _HISTORY_SRC)
        self.assertIn("splitter.addWidget(left)", _HISTORY_SRC)
        self.assertIn("splitter.addWidget(self.detail)", _HISTORY_SRC)
        self.assertIn("def refresh_data(self):", _HISTORY_SRC)
        self.assertIn("db.list_records(keyword=keyword, only_starred=only_starred)",
                      _HISTORY_SRC)

    def test_untouched_business_methods_still_present(self):
        for marker in (
            "def showEvent(self, event):",
            "def _import_from_original(self):",
            "def _clear_unstarred(self):",
            "def _on_star_clicked(self, rec_id: int) -> None:",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, _HISTORY_SRC)

    def test_learning_entry_points_wired(self):
        for marker in (
            "db.update_review(",
            "db.add_review_log(",
            "db.stats_daily(",
            "db.stats_streak(",
            "review.next_review(",
            "review.due_cards(",
            "exporters.export(",
            "exporters.CSV_COLUMNS",
            "QFileDialog.getSaveFileName(",
            "NotImplementedError",
            "AttributeError",
            "统计暂不可用",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, _HISTORY_SRC)

    def test_no_raw_hex_colors_in_new_ui_files(self):
        """单一令牌源：两个 UI 文件里不得出现裸十六进制色值。"""
        for src in (_HISTORY_SRC, _LEARNING_SRC):
            self.assertIsNone(re.search(r"#[0-9a-fA-F]{6}\b", src))


class LearningDialogSourceGuardTest(unittest.TestCase):
    """N16 冻结签名与纯函数出题链路守卫。"""

    def test_frozen_signals_and_methods(self):
        for marker in (
            "class LearningDialog(QWidget):",
            "def show_due(self, records: list[dict]) -> None:",
            "def show_stats(self, stats: dict) -> None:",
            "def show_quiz(self, q: dict) -> None:",
            "feedback_given = Signal(int, str)",
            "export_requested = Signal(str)",
            "review.make_cloze(",
            "review.due_cards(",
            "review.next_review(",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, _LEARNING_SRC)

    def test_feedback_keys_are_the_three_frozen_ones(self):
        for key in ("known", "vague", "unknown"):
            with self.subTest(key=key):
                self.assertIn(f'"{key}"', _HISTORY_SRC)
                self.assertIn(f'"{key}"', _LEARNING_SRC)


class CsvColumnsTest(unittest.TestCase):
    """③ CSV 冻结列名 + csv.reader 可解析（架构 §3.8）。"""

    _RECORDS = [
        {
            "source_text": "modularity",
            "target_text": "模块性",
            "kind": "word",
            "phonetic": "/ˌmɒdʒʊˈlærɪti/",
            "pos": "n.",
            "example": "The modularity is excellent.",
            "note": "词根 module",
            "created_at": "2026-11-06 10:00:00",
            "review_stage": 2,
            "review_due": "2026-11-10",
        },
        {"source_text": "iteration", "target_text": "迭代", "review_stage": 0},
    ]

    def test_csv_exporter_header_equals_frozen_columns(self):
        text = exporters.CSVExporter().export(self._RECORDS)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(tuple(rows[0]), exporters.CSV_COLUMNS)
        self.assertEqual(
            exporters.CSV_COLUMNS,
            (
                "Front", "Back", "Kind", "Phonetic", "POS", "Example",
                "Note", "CreatedAt", "ReviewStage", "ReviewDue",
            ),
        )

    def test_export_text_is_parseable_and_every_row_has_full_width(self):
        text = exporters.export(self._RECORDS)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(len(rows), len(self._RECORDS) + 1)
        for row in rows:
            self.assertEqual(len(row), len(exporters.CSV_COLUMNS))
        self.assertEqual(rows[1][0], "modularity")
        self.assertEqual(rows[1][1], "模块性")
        self.assertEqual(rows[2][0], "iteration")
        self.assertEqual(rows[2][2], "")  # 缺字段补空单元格

    def test_empty_export_still_has_frozen_header(self):
        rows = list(csv.reader(io.StringIO(exporters.CSVExporter().export([]))))
        self.assertEqual(rows, [list(exporters.CSV_COLUMNS)])


class ClozeTableTest(unittest.TestCase):
    """④ 完形填空出题表驱动：题目全部来自本地词卡字段。"""

    _CASES = (
        # 题面词卡, 干扰项池, 期望答案, 期望出现在选项中的本地干扰项
        (
            {"source_text": "modularity",
             "example": "The modularity of the design is excellent."},
            [{"source_text": "iteration"}, {"source_text": "review"},
             {"source_text": "context"}],
            "modularity",
            ("iteration", "review", "context"),
        ),
        (
            {"source_text": "iteration",
             "example": "Each iteration improves the result."},
            [{"source_text": "modularity"}],
            "iteration",
            ("modularity",),
        ),
        (
            {"source_text": "review", "example": ""},
            [{"source_text": "context"}, {"source_text": "iterate"}],
            "review",
            ("context", "iterate"),
        ),
        (
            {"source_text": "context", "example": "Read it in ____ please."},
            [],
            "context",
            (),
        ),
    )

    def test_question_options_answer_and_local_distractors(self):
        self.assertEqual(review.REVIEW_STAGES, (1, 2, 4, 7, 15, 30))
        for record, pool, answer, distractors in self._CASES:
            with self.subTest(answer=answer):
                quiz = review.make_cloze(record, pool)
                self.assertIn("____", quiz["question"])
                self.assertNotIn(answer, quiz["question"])
                self.assertEqual(quiz["answer"], answer)
                self.assertEqual(quiz["blank"], answer)
                self.assertEqual(len(quiz["options"]), 4)
                self.assertEqual(len(set(quiz["options"])), 4)
                self.assertIn(answer, quiz["options"])
                for distractor in distractors:
                    self.assertIn(distractor, quiz["options"])

    def test_pool_is_the_only_source_of_local_options(self):
        """除答案外，出现在选项里的本地词必须来自传入的词卡池。"""
        record = {
            "source_text": "modularity",
            "example": "The modularity of the design is excellent.",
        }
        pool = [{"source_text": "iteration"}, {"source_text": "review"}]
        quiz = review.make_cloze(record, pool)
        local_candidates = {
            str(item.get("source_text", "")).strip() for item in pool
        }
        for option in quiz["options"]:
            if option != quiz["answer"]:
                self.assertTrue(
                    option in local_candidates
                    or option in ("translate", "vocabulary", "context")
                    or option.startswith("选项"),
                    msg=f"干扰项不是本地词卡或固定占位：{option}",
                )


class StageTableTest(unittest.TestCase):
    """⑤ 三档反馈 → §3.5 阶段表日期（认识进档 / 模糊停留 / 不认识退档）。"""

    _CASES = (
        # stage, feedback, 期望新阶段, 期望间隔天数
        (0, "known", 1, 2),
        (2, "known", 3, 7),
        (5, "known", 5, 30),      # 封顶
        (0, "vague", 0, 1),      # 停当前阶段
        (3, "vague", 3, 7),
        (4, "vague", 4, 15),
        (0, "unknown", 0, 1),    # 退回第一阶段
        (4, "unknown", 0, 1),
        (5, "unknown", 0, 1),
    )

    def test_three_feedbacks_match_frozen_stage_table(self):
        self.assertEqual(review.REVIEW_STAGES, (1, 2, 4, 7, 15, 30))
        for stage, feedback, expected_stage, expected_days in self._CASES:
            with self.subTest(stage=stage, feedback=feedback):
                new_stage, due = review.next_review(stage, feedback, _TODAY)
                self.assertEqual(new_stage, expected_stage)
                # 期望间隔必须就是阶段表里的那一项（§3.5）。
                self.assertEqual(review.REVIEW_STAGES[expected_stage], expected_days)
                self.assertEqual(due, _iso(expected_days))
                self.assertEqual(len(due), 10)

    def test_cross_month_and_leap_day_arithmetic(self):
        leap_stage, leap_due = review.next_review(0, "known", date(2024, 2, 28))
        self.assertEqual(leap_stage, 1)
        self.assertEqual(leap_due, "2024-03-01")
        _, year_end_due = review.next_review(0, "known", date(2026, 12, 30))
        self.assertEqual(year_end_due, "2027-01-01")

    def test_unknown_feedback_value_is_explicit_error(self):
        with self.assertRaises(ValueError):
            review.next_review(0, "maybe", _TODAY)


if __name__ == "__main__":
    unittest.main()
