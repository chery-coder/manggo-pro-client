"""
本地数据存储模块：使用 SQLite 保存翻译历史记录与生词本。

波 1（T02）完成**全批唯一一次**结构升级（PRAGMA user_version: 0 → 1）：
在单个事务内给 ``history`` 追加 9 列、建 ``translation_cache`` / ``review_log``
两张表与 3 个索引。T05 只填查询实现，**禁止任何 ALTER / CREATE /
改 user_version**（架构 §4.4 / §5.1）。

迁移的硬约束：
- 先判 ``user_version >= 1`` 直接返回；
- 每条 ``ALTER`` 前用 ``PRAGMA table_info(history)`` 防重复加列；
- 全部语句包在 ``with conn:`` 单事务，异常整体回滚且版本不推进；
- ``sync_from_original_manggo()`` 的 INSERT 与 ``clear_all()`` 语义原样保留；
- 模块级单例 ``db = HistoryDB()`` 保持（启动时即完成迁移）。
"""
from core.logging import error as _log_error
import os
import sqlite3
import datetime
from typing import List, Dict, Any, Optional

from core.paths import data_file as _data_file
from core.translation_cache import TranslationCache

DB_PATH = _data_file(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "history.sqlite3"))

# 一次迁移追加的 9 列：B 的 5 列 + D 的 4 个复习字段（架构 §4.4）。
_NEW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("kind", "TEXT NOT NULL DEFAULT 'sentence'"),
    ("note", "TEXT NOT NULL DEFAULT ''"),
    ("phonetic", "TEXT NOT NULL DEFAULT ''"),
    ("pos", "TEXT NOT NULL DEFAULT ''"),
    ("example", "TEXT NOT NULL DEFAULT ''"),
    ("review_stage", "INTEGER NOT NULL DEFAULT 0"),
    ("review_due", "TEXT NOT NULL DEFAULT ''"),
    ("review_count", "INTEGER NOT NULL DEFAULT 0"),
    ("last_reviewed_at", "TEXT NOT NULL DEFAULT ''"),
)

# list_records / get_record 统一的列顺序（旧 6 列在前，逐字不变）。
_RECORD_COLUMNS = (
    "id, source_text, target_text, source_type, is_starred, created_at, "
    "source_lang, target_lang, kind, note, phonetic, pos, example, "
    "review_stage, review_due, review_count, last_reviewed_at"
)

# update_word_fields 允许更新的字段白名单（禁止拼接任意列名）。
_WORD_FIELDS: tuple[str, ...] = ("kind", "note", "phonetic", "pos", "example")


def _normalize_today(today: Any) -> str:
    """把 ``date`` / ``datetime`` / 字符串统一成 ``YYYY-MM-DD`` 交给 review 层。

    纯字符串比较即可满足 ``review_due <= today`` 的字典序（§6.7）；
    自然日回溯由 ``core/review.py`` 用 ``datetime.date`` 完成。
    """
    if hasattr(today, "isoformat"):
        return str(today.isoformat())[:10]
    return str(today or "")[:10]


class HistoryDB:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_conn(self):
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_text TEXT NOT NULL,
                    target_text TEXT NOT NULL,
                    source_lang TEXT DEFAULT 'auto',
                    target_lang TEXT DEFAULT 'en',
                    source_type TEXT DEFAULT 'manual', -- 'triple_space', 'selection', 'ocr', 'main_win'
                    is_starred INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
        # 注意：以前这里自动从原版 Manggo 导入历史，导致清空后下次启动
        # 记录又全部回来，且未经询问就读另一个程序的数据（2026-10-28
        # review）。现在只手动触发：历史窗口的“从原版 Manggo 导入”按钮
        # 调用 sync_from_original_manggo()。
        self._migrate_v1()

    def _migrate_v1(self) -> None:
        """把 1.0.50 旧库一次性升级到 user_version=1（幂等、单事务、可回滚）。"""
        with self._get_conn() as conn:
            cur = conn.cursor()
            version = cur.execute("PRAGMA user_version").fetchone()[0]
            if version >= 1:
                return
            existing = {
                row[1] for row in cur.execute("PRAGMA table_info(history)").fetchall()
            }
            for name, ddl in _NEW_COLUMNS:
                if name not in existing:
                    cur.execute(f"ALTER TABLE history ADD COLUMN {name} {ddl}")
            # 与 history 同库不同表，绝不新建 db 文件（D-17）。
            cur.execute("""
                CREATE TABLE IF NOT EXISTS translation_cache (
                    cache_key        TEXT PRIMARY KEY,
                    source_text      TEXT NOT NULL,
                    target_text      TEXT NOT NULL,
                    target_lang      TEXT NOT NULL,
                    channel          TEXT NOT NULL,
                    style            TEXT NOT NULL DEFAULT '',
                    glossary_version INTEGER NOT NULL DEFAULT 0,
                    created_at       REAL NOT NULL,
                    last_used        REAL NOT NULL
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_cache_last_used ON translation_cache(last_used)")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS review_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_id INTEGER NOT NULL,
                    feedback TEXT NOT NULL,
                    reviewed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_review_log_date ON review_log(reviewed_at)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_history_review_due ON history(review_due)")
            cur.execute("PRAGMA user_version = 1")
            conn.commit()

    def _row_to_dict(self, row: tuple) -> Dict[str, Any]:
        """把 ``_RECORD_COLUMNS`` 顺序的一行转成完整记录字典。"""
        return {
            "id": row[0],
            "source_text": row[1],
            "target_text": row[2],
            "source_type": row[3],
            "is_starred": bool(row[4]),
            "created_at": row[5],
            "source_lang": row[6],
            "target_lang": row[7],
            "kind": row[8],
            "note": row[9],
            "phonetic": row[10],
            "pos": row[11],
            "example": row[12],
            "review_stage": row[13],
            "review_due": row[14],
            "review_count": row[15],
            "last_reviewed_at": row[16],
        }

    def sync_from_original_manggo(self) -> int:
        """手动从原版 Manggo 导入历史，返回新导入条数。

        仅由历史窗口按钮调用。去重一次查全量已有（原文，译文）对，
        不再逐条 SELECT；原版库不存在或表结构不对时返回 0 并记日志。
        INSERT 语句保持 1.0.50 原样，新列全部走默认值。
        """
        orig_db = os.path.expandvars(r"%APPDATA%\Manggo\Manggo\history\history.sqlite3")
        if not os.path.exists(orig_db):
            return 0
        imported = 0
        try:
            with sqlite3.connect(orig_db) as o_conn, self._get_conn() as my_conn:
                o_cur = o_conn.cursor()
                my_cur = my_conn.cursor()
                o_cur.execute("SELECT type, source_text, result_text, source_language, target_language, created_at FROM history_entries")
                rows = o_cur.fetchall()
                existing = {
                    (r[0], r[1])
                    for r in my_cur.execute(
                        "SELECT source_text, target_text FROM history"
                    ).fetchall()
                }
                for r in rows:
                    stype, src, tgt, slang, tlang, created_at_ms = r
                    if not src or not tgt:
                        continue
                    clean_src = src.strip()
                    clean_tgt = tgt.strip()
                    if (clean_src, clean_tgt) in existing:
                        continue
                    try:
                        dt = datetime.datetime.fromtimestamp(created_at_ms / 1000.0).strftime('%Y-%m-%d %H:%M:%S')
                    except Exception:
                        dt = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                    my_cur.execute("""
                        INSERT INTO history (source_text, target_text, source_type, source_lang, target_lang, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (clean_src, clean_tgt, f"manggo_{stype}", slang or 'auto', tlang or 'auto', dt))
                    existing.add((clean_src, clean_tgt))
                    imported += 1
                my_conn.commit()
        except Exception as e:
            _log_error("DB", f"Error syncing original manggo history: {e}")
        return imported

    def add_record(
        self,
        source_text: str,
        target_text: str,
        source_type: str = "manual",
        source_lang: str = "auto",
        target_lang: str = "en",
        kind: str = "sentence",
        note: str = "",
        phonetic: str = "",
        pos: str = "",
        example: str = "",
    ) -> int:
        """插入一条历史记录；前 5 个参数与 1.0.50 完全兼容，新增字段可选。"""
        src = source_text.strip()
        tgt = target_text.strip()
        if not src or not tgt:
            return -1

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO history (
                    source_text, target_text, source_type, source_lang, target_lang,
                    created_at, kind, note, phonetic, pos, example
                )
                VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'), ?, ?, ?, ?, ?)
            """, (
                src, tgt, source_type, source_lang, target_lang,
                kind, note, phonetic, pos, example,
            ))
            conn.commit()
            return cursor.lastrowid

    def list_records(self, keyword: str = "", only_starred: bool = False, limit: int = 200) -> List[Dict[str, Any]]:
        """列出记录；返回旧 6 列 + 5 个词卡字段 + 4 个复习字段。"""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            query = f"SELECT {_RECORD_COLUMNS} FROM history WHERE 1=1"
            params: List[Any] = []

            if only_starred:
                query += " AND is_starred = 1"
            if keyword.strip():
                query += " AND (source_text LIKE ? OR target_text LIKE ?)"
                kw = f"%{keyword.strip()}%"
                params.extend([kw, kw])

            query += " ORDER BY id DESC LIMIT ?"
            params.append(limit)

            cursor.execute(query, params)
            rows = cursor.fetchall()
            return [self._row_to_dict(row) for row in rows]

    def get_record(self, record_id: int) -> Optional[Dict[str, Any]]:
        """按 id 取单条完整记录；不存在返回 ``None``。"""
        with self._get_conn() as conn:
            row = conn.cursor().execute(
                f"SELECT {_RECORD_COLUMNS} FROM history WHERE id = ?", (record_id,)
            ).fetchone()
            return self._row_to_dict(row) if row else None

    def update_word_fields(self, record_id: int, **fields: Any) -> int:
        """更新 B 的 5 个词卡字段（白名单 + 参数化），返回受影响行数。"""
        pairs = [(key, fields[key]) for key in _WORD_FIELDS if key in fields]
        if not pairs:
            return 0
        assignments = ", ".join(f"{key} = ?" for key, _ in pairs)
        values: List[Any] = [value for _, value in pairs]
        values.append(record_id)
        with self._get_conn() as conn:
            cur = conn.cursor()
            cur.execute(f"UPDATE history SET {assignments} WHERE id = ?", values)
            conn.commit()
            return max(0, int(cur.rowcount or 0))

    def update_review(self, record_id: int, stage: int, due: str, feedback: str) -> int:
        """写回复习调度结果；``feedback`` 由 ``add_review_log`` 单独记入 review_log。"""
        with self._get_conn() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE history
                SET review_stage = ?, review_due = ?,
                    review_count = review_count + 1,
                    last_reviewed_at = datetime('now', 'localtime')
                WHERE id = ?
                """,
                (int(stage), str(due or ""), int(record_id)),
            )
            conn.commit()
            return max(0, int(cur.rowcount or 0))

    def add_review_log(self, record_id: int, feedback: str) -> int:
        """记一条复习反馈（``known`` / ``vague`` / ``unknown``），返回日志 id。"""
        with self._get_conn() as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO review_log (record_id, feedback) VALUES (?, ?)",
                (int(record_id), str(feedback or "")),
            )
            conn.commit()
            return int(cur.lastrowid or -1)

    def _cache(self) -> TranslationCache:
        """用同一个 db_path 的连接工厂构造缓存读写器（同库不同表）。"""
        return TranslationCache(lambda: self._get_conn())

    def cache_get(self, key: str) -> Optional[str]:
        """读缓存；未命中返回 ``None``。"""
        return self._cache().get(key)

    def cache_put(self, key: str, source: str, target: str, meta: Optional[dict] = None) -> None:
        """写一条完整译文到缓存（失败 / 超长 / 空结果由 TranslationCache 挡掉）。"""
        self._cache().put(key, source, target, meta or {})

    def cache_clear(self) -> int:
        """清空缓存表，返回删除条数（不触碰 history / review_log）。"""
        return self._cache().clear()

    def cache_count(self) -> int:
        """返回缓存条数。"""
        return self._cache().count()

    def _all_records(self) -> List[Dict[str, Any]]:
        """取全量记录（不带 ``list_records`` 的 200 条上限），只做 SELECT。"""
        with self._get_conn() as conn:
            rows = conn.cursor().execute(f"SELECT {_RECORD_COLUMNS} FROM history").fetchall()
            return [self._row_to_dict(row) for row in rows]

    def _review_rows(self) -> List[Dict[str, Any]]:
        """取全量复习日志（``review_log``），只做 SELECT；表缺失时安全返回空列表。"""
        try:
            with self._get_conn() as conn:
                rows = conn.cursor().execute(
                    "SELECT id, record_id, feedback, reviewed_at FROM review_log"
                ).fetchall()
        except sqlite3.Error:
            return []
        return [
            {"id": row[0], "record_id": row[1], "feedback": row[2], "reviewed_at": row[3]}
            for row in rows
        ]

    def due_records(self, today: Any) -> List[Dict[str, Any]]:
        """E / D 的到期词卡查询；到期判定一律委托 ``core/review.due_cards()``。

        只取行、不做判定（架构 §1.3）；**禁止 ALTER / CREATE / 改 user_version**。
        """
        from core import review

        return review.due_cards(self._all_records(), _normalize_today(today))

    def stats_daily(self, today: Any) -> Dict[str, Any]:
        """E 的每日统计：新词 / 复习完成 / 连续天数，判定委托 ``core/review.py``。

        返回 ``{"new_words": int, "reviews_done": int, "streak": int}``；
        无数据时三个值均为 0（不返回空字典冒充未统计）。只做 SELECT。
        """
        from core import review

        return review.daily_stats(
            self._all_records(), self._review_rows(), _normalize_today(today)
        )

    def stats_streak(self, today: Any) -> int:
        """E 的连续复习天数，判定委托 ``core/review.streak_days()``。只做 SELECT。"""
        from core import review

        return review.streak_days(self._review_rows(), _normalize_today(today))

    def toggle_star(self, record_id: int) -> bool:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE history SET is_starred = 1 - is_starred WHERE id = ?", (record_id,))
            conn.commit()
            cursor.execute("SELECT is_starred FROM history WHERE id = ?", (record_id,))
            row = cursor.fetchone()
            return bool(row[0]) if row else False

    def delete_record(self, record_id: int):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM history WHERE id = ?", (record_id,))
            conn.commit()

    def clear_all(self):
        """只删未收藏记录；缓存与复习日志有独立入口，不随它清空（架构 §4.5）。"""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM history WHERE is_starred = 0")
            conn.commit()


db = HistoryDB()
