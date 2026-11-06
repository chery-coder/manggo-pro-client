# -*- coding: utf-8 -*-
"""E 学习统计的纯函数表驱动测试（架构 §3.5 / §6.7），零 Qt、零 SQL。

覆盖：每日新词 / 复习完成 / 连续天数；跨天 / 跨月 / 闰日（2024-02-29）
边界；同一天多条只算一个自然日；非字典行与缺失字段；无数据返回 0 不报错。

跑法（仓库根目录）：python tests/test_review_stats.py
"""
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import review
from core.database import HistoryDB


def _review(day, feedback="known"):
    """构造一条复习日志；``day`` 可为 date / datetime / 字符串。"""
    if isinstance(day, (date, datetime)):
        stamp = day.isoformat()
    else:
        stamp = str(day)
    if len(stamp) == 10:
        stamp += " 09:30:00"
    return {"record_id": 1, "feedback": feedback, "reviewed_at": stamp}


def _record(day):
    """构造一条历史 / 词卡记录。"""
    if isinstance(day, (date, datetime)):
        stamp = day.isoformat()
    else:
        stamp = str(day)
    if len(stamp) == 10:
        stamp += " 12:00:00"
    return {"source_text": "word", "created_at": stamp}


class DailyStatsTest(unittest.TestCase):
    def test_counts_only_today_and_delegates_streak(self):
        today = date(2026, 11, 6)
        records = [
            _record("2026-11-06 08:00:00"),
            _record("2026-11-06 23:59:59"),
            _record("2026-11-05 08:00:00"),
            _record(date(2026, 11, 4)),
            {"source_text": "no-date"},
            None,
            "not-a-dict",
        ]
        review_rows = [
            _review("2026-11-06 10:00:00"),
            _review("2026-11-06 18:00:00"),
            _review("2026-11-05 10:00:00"),
            {"reviewed_at": ""},
            None,
        ]
        stats = review.daily_stats(records, review_rows, today)
        self.assertEqual(set(stats), {"new_words", "reviews_done", "streak"})
        self.assertEqual(stats["new_words"], 2)
        self.assertEqual(stats["reviews_done"], 2)
        # 11-06 与 11-05 都有复习记录 → 连续 2 天（判定委托 streak_days）。
        self.assertEqual(stats["streak"], 2)

    def test_no_data_returns_zero_dict_without_raising(self):
        today = date(2026, 11, 6)
        self.assertEqual(
            review.daily_stats([], [], today),
            {"new_words": 0, "reviews_done": 0, "streak": 0},
        )
        self.assertEqual(review.streak_days([], today), 0)
        self.assertEqual(review.daily_stats(None, None, today)["streak"], 0)
        self.assertEqual(review.streak_days([None, "bad", {}], today), 0)

    def test_today_accepts_string_and_datetime(self):
        rows = [_review("2026-11-06 07:00:00")]
        records = [_record("2026-11-06 07:00:00")]
        for today in ("2026-11-06", date(2026, 11, 6), datetime(2026, 11, 6, 23, 0)):
            with self.subTest(today=today):
                self.assertEqual(review.daily_stats(records, rows, today)["new_words"], 1)
                self.assertEqual(review.streak_days(rows, today), 1)

    def test_cross_day_reviews_are_not_counted_as_today(self):
        today = date(2026, 11, 6)
        rows = [_review("2026-11-07 00:01:00"), _review("2026-11-05 23:59:59")]
        stats = review.daily_stats([], rows, today)
        self.assertEqual(stats["reviews_done"], 0)
        self.assertEqual(stats["streak"], 0)  # 今天没复习，连续天数从 0 起算


class StreakDaysTest(unittest.TestCase):
    def test_consecutive_days_table_driven(self):
        cases = (
            # (today, 有复习记录的自然日, 期望连续天数, 说明)
            (date(2026, 11, 6), ["2026-11-06"], 1, "只有今天"),
            (date(2026, 11, 6), ["2026-11-06", "2026-11-05", "2026-11-04"], 3, "连续三天"),
            (date(2026, 11, 6), ["2026-11-06", "2026-11-04"], 1, "中间断一天"),
            (date(2026, 11, 6), ["2026-11-05", "2026-11-04"], 0, "今天没复习不算"),
            (date(2026, 11, 6), [], 0, "无数据"),
        )
        for today, days, expected, note in cases:
            with self.subTest(note=note):
                rows = [_review(day) for day in days]
                self.assertEqual(review.streak_days(rows, today), expected)

    def test_duplicate_reviews_same_day_count_once(self):
        today = date(2026, 11, 6)
        rows = [
            _review("2026-11-06 08:00:00"),
            _review("2026-11-06 12:00:00"),
            _review("2026-11-06 23:00:00"),
            _review("2026-11-05 08:00:00"),
        ]
        self.assertEqual(review.streak_days(rows, today), 2)

    def test_cross_month_boundary(self):
        # 11 月 30 日 → 12 月 1 日（跨月不能用减 86400 秒的写法）。
        today = date(2026, 12, 1)
        rows = [
            _review(date(2026, 12, 1)),
            _review(date(2026, 11, 30)),
            _review(date(2026, 11, 29)),
        ]
        self.assertEqual(review.streak_days(rows, today), 3)

    def test_cross_year_boundary(self):
        today = date(2027, 1, 1)
        rows = [
            _review(date(2027, 1, 1)),
            _review(date(2026, 12, 31)),
            _review(date(2026, 12, 30)),
        ]
        self.assertEqual(review.streak_days(rows, today), 3)

    def test_leap_day_boundary(self):
        # 2024 是闰年：2 月 29 日必须被算进连续天数。
        today = date(2024, 3, 1)
        rows = [
            _review(date(2024, 3, 1)),
            _review(date(2024, 2, 29)),
            _review(date(2024, 2, 28)),
            _review(date(2024, 2, 27)),
        ]
        self.assertEqual(review.streak_days(rows, today), 4)
        # 非闰年 2026-03-01 往前是 2 月 28 日，不存在 2 月 29 日。
        rows_2026 = [
            _review(date(2026, 3, 1)),
            _review(date(2026, 2, 28)),
            _review(date(2026, 2, 27)),
        ]
        self.assertEqual(review.streak_days(rows_2026, date(2026, 3, 1)), 3)

    def test_date_arithmetic_matches_timedelta_over_long_streak(self):
        today = date(2024, 3, 1)
        days = [today - timedelta(days=offset) for offset in range(40)]
        rows = [_review(day) for day in reversed(days)]
        self.assertEqual(review.streak_days(rows, today), 40)

    def test_invalid_or_missing_dates_are_ignored(self):
        today = date(2026, 11, 6)
        rows = [
            _review("2026-11-06 08:00:00"),
            {"reviewed_at": "not-a-date"},
            {"reviewed_at": None},
            {"record_id": 2},
            [],
            42,
        ]
        self.assertEqual(review.streak_days(rows, today), 1)
        self.assertEqual(review.daily_stats([], rows, today)["reviews_done"], 1)

    def test_alternative_date_keys(self):
        today = date(2026, 11, 6)
        rows = [
            {"date": "2026-11-06"},
            {"review_date": "2026-11-05 10:00:00"},
            {"created_at": "2026-11-04 10:00:00"},
        ]
        self.assertEqual(review.streak_days(rows, today), 3)


class StatsQueryTest(unittest.TestCase):
    """DB 查询层：只取行、判定委托 review.py，内存 / 临时文件 SQLite 通过。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.db = HistoryDB(os.path.join(self.tmp.name, "history.sqlite3"))

    def test_daily_stats_due_records_and_streak_over_sqlite(self):
        today = "2026-11-06"
        record_id = self.db.add_record("hello", "你好")
        with self.db._get_conn() as conn:
            conn.execute(
                "UPDATE history SET created_at = ?, review_due = ?, is_starred = 1 WHERE id = ?",
                (today + " 08:00:00", today, record_id),
            )
            conn.execute(
                "INSERT INTO review_log (record_id, feedback, reviewed_at) VALUES (?, ?, ?)",
                (record_id, "known", today + " 09:00:00"),
            )
            conn.execute(
                "INSERT INTO review_log (record_id, feedback, reviewed_at) VALUES (?, ?, ?)",
                (record_id, "vague", "2026-11-05 09:00:00"),
            )
            conn.commit()

        self.assertEqual(len(self.db.due_records(today)), 1)
        self.assertEqual(
            self.db.stats_daily(today),
            {"new_words": 1, "reviews_done": 1, "streak": 2},
        )
        self.assertEqual(self.db.stats_streak(today), 2)

    def test_empty_database_returns_zero_without_error(self):
        today = "2026-11-06"
        self.assertEqual(self.db.due_records(today), [])
        self.assertEqual(
            self.db.stats_daily(today),
            {"new_words": 0, "reviews_done": 0, "streak": 0},
        )
        self.assertEqual(self.db.stats_streak(today), 0)


if __name__ == "__main__":
    unittest.main()
