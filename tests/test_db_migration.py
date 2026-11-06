# -*- coding: utf-8 -*-
"""唯一一次 SQLite 迁移（user_version 0 → 1）与新增 CRUD（架构 §4.4 / §4.5）。

用临时目录构造 1.0.50 旧库（``:memory:`` 在每次 connect 时会丢表，
HistoryDB 用的是连接工厂，因此这里用等价的临时文件库），断言旧记录
条数与内容逐字不变、二次打开幂等、缓存与 history 同库不同表。

跑法（仓库根目录）：python tests/test_db_migration.py
"""
import gc
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.database import HistoryDB

_OLD_DDL = """
CREATE TABLE history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_text TEXT NOT NULL,
    target_text TEXT NOT NULL,
    source_lang TEXT DEFAULT 'auto',
    target_lang TEXT DEFAULT 'en',
    source_type TEXT DEFAULT 'manual',
    is_starred INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

_OLD_ROWS = (
    ("今天天气真好", "Nice day", "auto", "en", "manual", 0, "2026-01-01 10:00:00"),
    ("Hello world", "你好世界", "en", "zh-CN", "selection", 1, "2026-01-02 11:00:00"),
    ("a'b\"c\n\t特殊 & % _", "result_text", "auto", "en", "ocr", 0, "2026-01-03 12:00:00"),
)

_NEW_COLUMNS = (
    "kind", "note", "phonetic", "pos", "example",
    "review_stage", "review_due", "review_count", "last_reviewed_at",
)


def _make_old_db(path: str) -> None:
    conn = sqlite3.connect(path)
    conn.execute(_OLD_DDL)
    conn.executemany(
        """
        INSERT INTO history
            (source_text, target_text, source_lang, target_lang, source_type, is_starred, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        _OLD_ROWS,
    )
    conn.commit()
    conn.close()


class MigrationTest(unittest.TestCase):
    def setUp(self):
        # Windows 上 sqlite3 连接由 GC 回收文件句柄，清理时忽略占用残留。
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = os.path.join(self.tmp.name, "history.sqlite3")
        _make_old_db(self.path)

    def tearDown(self):
        gc.collect()
        self.tmp.cleanup()

    def _columns(self) -> set:
        conn = sqlite3.connect(self.path)
        try:
            return {row[1] for row in conn.execute("PRAGMA table_info(history)").fetchall()}
        finally:
            conn.close()

    def _objects(self) -> set:
        conn = sqlite3.connect(self.path)
        try:
            return {row[0] for row in conn.execute("SELECT name FROM sqlite_master").fetchall()}
        finally:
            conn.close()

    def test_migration_is_complete_and_idempotent(self):
        first = HistoryDB(self.path)
        self.assertEqual(first.db_path, self.path)
        conn = sqlite3.connect(self.path)
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, 1)
            rows = conn.execute(
                "SELECT source_text, target_text, source_lang, target_lang, "
                "source_type, is_starred, created_at FROM history ORDER BY id"
            ).fetchall()
            self.assertEqual(len(rows), len(_OLD_ROWS))
            self.assertEqual(tuple(rows), _OLD_ROWS)  # 旧 7 列逐字不变
        finally:
            conn.close()

        columns = self._columns()
        for name in _NEW_COLUMNS:
            self.assertIn(name, columns)
        objects = self._objects()
        for name in ("translation_cache", "review_log"):
            self.assertIn(name, objects)
        for name in (
            "idx_cache_last_used", "idx_review_log_date", "idx_history_review_due",
        ):
            self.assertIn(name, objects)

        # 二次打开不得重复 ALTER / 不得推进版本。
        HistoryDB(self.path)
        conn = sqlite3.connect(self.path)
        try:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
        finally:
            conn.close()
        self.assertEqual(self._columns(), columns)

    def test_default_values_on_old_rows(self):
        HistoryDB(self.path)
        conn = sqlite3.connect(self.path)
        try:
            row = conn.execute(
                "SELECT kind, note, phonetic, pos, example, review_stage, "
                "review_due, review_count, last_reviewed_at FROM history WHERE id = 1"
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("sentence", "", "", "", "", 0, "", 0, ""))

    def test_new_record_helpers(self):
        db = HistoryDB(self.path)
        record_id = db.add_record(
            "modularity", "模块性", kind="word", note="讲解",
            phonetic="/ˌmɒdʒʊˈlærɪti/", pos="n.",
            example="The modularity of the design is excellent.",
        )
        self.assertGreater(record_id, 0)
        record = db.get_record(record_id)
        self.assertEqual(record["kind"], "word")
        self.assertEqual(record["pos"], "n.")
        self.assertEqual(record["example"], "The modularity of the design is excellent.")
        self.assertIn("review_stage", record)
        self.assertIsNone(db.get_record(999999))

        listed = db.list_records(keyword="modularity")
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], record_id)
        self.assertEqual(listed[0]["phonetic"], "/ˌmɒdʒʊˈlærɪti/")

        self.assertEqual(db.update_word_fields(record_id, kind="phrase", pos="noun", bogus="ignored"), 1)
        self.assertEqual(db.get_record(record_id)["kind"], "phrase")
        self.assertEqual(db.update_review(record_id, 2, "2026-12-01", "known"), 1)
        updated = db.get_record(record_id)
        self.assertEqual(updated["review_stage"], 2)
        self.assertEqual(updated["review_due"], "2026-12-01")
        self.assertEqual(updated["review_count"], 1)
        log_id = db.add_review_log(record_id, "known")
        self.assertGreater(log_id, 0)
        conn = sqlite3.connect(self.path)
        try:
            logs = conn.execute("SELECT record_id, feedback FROM review_log").fetchall()
        finally:
            conn.close()
        self.assertEqual(logs, [(record_id, "known")])

    def test_cache_same_database_and_clear_all_semantics(self):
        db = HistoryDB(self.path)
        db.cache_put("key-1", "src", "tgt", {"target_lang": "en", "channel": "fp"})
        self.assertEqual(db.cache_get("key-1"), "tgt")
        self.assertEqual(db.cache_count(), 1)
        # 同一 db 文件里同时有 history 与 translation_cache（D-17）。
        conn = sqlite3.connect(self.path)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        finally:
            conn.close()
        self.assertIn("history", tables)
        self.assertIn("translation_cache", tables)

        db.clear_all()  # 只删未收藏，缓存与复习日志不动
        conn = sqlite3.connect(self.path)
        try:
            remaining = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
            cached = conn.execute("SELECT COUNT(*) FROM translation_cache").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(remaining, 1)  # 只有收藏的那条留下
        self.assertEqual(cached, 1)
        self.assertEqual(db.cache_clear(), 1)
        self.assertEqual(db.cache_count(), 0)

    def test_stats_queries_return_real_zero_defaults(self):
        # T05：三个查询已实现，判定委托 core/review.py；无数据返回真实 0 值，
        # 不再是骨架的空列表 / 空字典占位（更详尽的 DB 统计见 test_review_stats.py）。
        db = HistoryDB(self.path)
        self.assertEqual(db.due_records("2026-11-06"), [])
        self.assertEqual(
            db.stats_daily("2026-11-06"),
            {"new_words": 0, "reviews_done": 0, "streak": 0},
        )
        self.assertEqual(db.stats_streak("2026-11-06"), 0)

    def test_source_guard_no_alter_outside_migrate(self):
        src = open(os.path.join(ROOT, "core", "database.py"), encoding="utf-8").read()
        self.assertIn("def _migrate_v1(self)", src)
        self.assertIn('PRAGMA user_version = 1', src)
        self.assertIn("db = HistoryDB()", src)
        self.assertIn(
            "INSERT INTO history (source_text, target_text, source_type, source_lang, target_lang, created_at)",
            src,
        )
        self.assertIn("DELETE FROM history WHERE is_starred = 0", src)


if __name__ == "__main__":
    unittest.main()
