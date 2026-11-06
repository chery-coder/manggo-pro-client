# -*- coding: utf-8 -*-
"""复习阶段表 / 到期集合 / 完形填空 / 复习提示 / 统计（架构 §3.5，零 Qt）。

T05 已把 ``daily_stats`` / ``streak_days`` 填成真实实现，本测试改为断言
真实结果；统计的跨天 / 跨月 / 闰日边界表驱动见 ``tests/test_review_stats.py``。

跑法（仓库根目录）：python tests/test_review.py
"""
import os
import sys
import unittest
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import review

_TODAY = date(2026, 11, 6)


def _due(days: int) -> str:
    return (_TODAY + timedelta(days=days)).isoformat()


class StageTableTest(unittest.TestCase):
    def test_stages_are_frozen(self):
        self.assertEqual(review.REVIEW_STAGES, (1, 2, 4, 7, 15, 30))

    def test_next_review_three_feedbacks(self):
        cases = (
            # stage, feedback, 期望新阶段, 期望间隔天数
            (0, "known", 1, 2),
            (2, "known", 3, 7),
            (5, "known", 5, 30),      # 封顶
            (0, "vague", 0, 1),      # 停当前阶段
            (3, "vague", 3, 7),
            (4, "unknown", 0, 1),    # 退回第一阶段
            (5, "unknown", 0, 1),
        )
        for stage, feedback, expected_stage, expected_days in cases:
            with self.subTest(stage=stage, feedback=feedback):
                new_stage, due = review.next_review(stage, feedback, _TODAY)
                self.assertEqual(new_stage, expected_stage)
                self.assertEqual(due, _due(expected_days))
                self.assertEqual(len(due), 10)  # YYYY-MM-DD

    def test_unknown_feedback_is_explicit_error(self):
        with self.assertRaises(ValueError):
            review.next_review(0, "maybe", _TODAY)

    def test_cross_month_and_leap_day_use_date_arithmetic(self):
        new_stage, due = review.next_review(0, "known", date(2024, 2, 28))
        self.assertEqual(new_stage, 1)
        self.assertEqual(due, "2024-03-01")  # 闰年 2 月 29 日 + 2 天
        _, due2 = review.next_review(0, "known", date(2026, 12, 30))
        self.assertEqual(due2, "2027-01-01")  # 跨年


class DueCardsTest(unittest.TestCase):
    def test_due_cards_filters_correctly(self):
        records = [
            {"id": 1, "is_starred": 1, "review_due": _due(-1)},
            {"id": 2, "is_starred": 1, "review_due": _due(0)},
            {"id": 3, "is_starred": 1, "review_due": _due(5)},   # 未到期
            {"id": 4, "is_starred": 0, "review_due": _due(-1)},  # 未收藏
            {"id": 5, "is_starred": 1, "review_due": ""},        # 未排期
            {"id": 6, "is_starred": True, "review_due": _due(-3)},
        ]
        self.assertEqual(
            [r["id"] for r in review.due_cards(records, _TODAY)], [1, 2, 6]
        )
        self.assertEqual(review.due_cards([], _TODAY), [])


class ClozeTest(unittest.TestCase):
    def setUp(self):
        self.record = {
            "source_text": "modularity",
            "example": "The modularity of the design is excellent.",
        }
        self.pool = [
            {"source_text": "modularity"},
            {"source_text": "iteration"},
            {"source_text": "review"},
            {"source_text": "context"},
        ]

    def test_question_options_answer_from_local_fields(self):
        quiz = review.make_cloze(self.record, self.pool)
        self.assertIn("____", quiz["question"])
        self.assertNotIn("modularity", quiz["question"])
        self.assertEqual(len(quiz["options"]), 4)
        self.assertIn(quiz["answer"], quiz["options"])
        self.assertEqual(quiz["answer"], "modularity")
        self.assertEqual(quiz["blank"], "modularity")
        self.assertIn("iteration", quiz["options"])  # 干扰项来自同批词卡
        self.assertEqual(len(set(quiz["options"])), 4)

    def test_filler_options_when_pool_is_small(self):
        quiz = review.make_cloze(self.record, [])
        self.assertEqual(len(quiz["options"]), 4)
        self.assertEqual(len(set(quiz["options"])), 4)
        self.assertEqual(quiz["options"][0], "modularity")

    def test_no_example_still_produces_pure_function_result(self):
        quiz = review.make_cloze({"source_text": "word", "example": ""}, self.pool)
        self.assertIn("____", quiz["question"])
        self.assertEqual(len(quiz["options"]), 4)


class ReviewHintTest(unittest.TestCase):
    def test_hint_is_data_driven_and_not_hardcoded(self):
        hint = review.review_hint(
            {"review_due": _due(3), "review_stage": 1, "review_count": 4}, _TODAY
        )
        self.assertIn(_due(3), hint)
        self.assertIn("第 2 阶段", hint)
        self.assertIn("已复习 4 次", hint)
        self.assertNotIn("艾宾浩斯复习周期：第 3 阶段", hint)

        today_hint = review.review_hint({"review_due": _due(0), "review_stage": 0}, _TODAY)
        self.assertIn("今日待复习", today_hint)
        self.assertEqual(review.review_hint({"review_due": ""}, _TODAY), "未加入复习计划")


class StatsImplementationTest(unittest.TestCase):
    """T05：骨架已填成真实统计，无数据返回 0 不报错（NFR-6）。"""

    def test_daily_stats_returns_zero_counts_for_empty_input(self):
        self.assertEqual(
            review.daily_stats([], [], _TODAY),
            {"new_words": 0, "reviews_done": 0, "streak": 0},
        )
        self.assertEqual(review.streak_days([], _TODAY), 0)

    def test_daily_stats_counts_real_rows(self):
        records = [
            {"created_at": "2026-11-06 08:00:00"},
            {"created_at": "2026-11-05 08:00:00"},
        ]
        review_rows = [
            {"reviewed_at": "2026-11-06 09:00:00"},
            {"reviewed_at": "2026-11-05 09:00:00"},
        ]
        stats = review.daily_stats(records, review_rows, _TODAY)
        self.assertEqual(stats["new_words"], 1)
        self.assertEqual(stats["reviews_done"], 1)
        self.assertEqual(stats["streak"], 2)


if __name__ == "__main__":
    unittest.main()
