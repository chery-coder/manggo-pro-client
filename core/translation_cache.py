"""翻译缓存：键计算 / 查询 / 写入 / 最近使用淘汰（FR-2，架构 §3.3）。

表 ``translation_cache`` 与 ``history`` **同库不同表**，建表由
``core/database.py::_migrate_v1()`` 一次性完成（本模块只读写，不建表）。

写入规则（NFR-1 / NFR-6 / A9）：

- 仅完整成功结果才写：空译文 / 失败 / 中断一律由调用方不调 ``put``；
- 超长文本（``len > max_chars``）不写；
- ``enabled=False`` 时 ``get`` / ``put`` / ``clear`` / ``evict`` 直接返回，
  **零 SQL**；
- 上限 ``limit``（默认 5000）按 ``last_used`` 升序淘汰。

缓存键 = SHA-256(原文 strip + 目标语言 + 通道指纹 + 风格 + 术语表版本)，
分隔符 ``\\x1f`` 防拼接歧义；通道指纹**不含 ``llm_api_key`` 明文**。
"""
from __future__ import annotations

import hashlib
import sqlite3
import time
from typing import Callable

_SEP = "\x1f"


def channel_fingerprint(config: dict) -> str:
    """通道指纹：``sha256(engine | url | model | prompt)[:16]``。

    刻意不含 ``llm_api_key``：Key 变更不改变缓存键（Key 错误本来就不会
    产生缓存写入），同时保证 Key 明文 / 密文绝不进入指纹或日志（NFR-3）。
    """
    cfg = config or {}
    payload = _SEP.join(
        [
            str(cfg.get("engine", "") or ""),
            str(cfg.get("llm_api_url", "") or ""),
            str(cfg.get("llm_model", "") or ""),
            str(cfg.get("llm_prompt", "") or ""),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def make_cache_key(
    text: str,
    target_lang: str,
    channel: str,
    style: str,
    glossary_version: int,
) -> str:
    """按冻结算法计算缓存键；任一字段变化，键必变。"""
    payload = _SEP.join(
        [
            (text or "").strip(),
            str(target_lang or ""),
            str(channel or ""),
            str(style or ""),
            str(glossary_version),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class TranslationCache:
    """``translation_cache`` 表的读写封装（连接由外部工厂注入，便于 ``:memory:`` 单测）。

    Args:
        conn_factory: 无参可调用对象，返回一个 ``sqlite3.Connection``。
            ``:memory:`` 场景请返回**同一个**连接对象。
        enabled: 缓存总开关（对应 ``config["cache_enabled"]``）。
        max_chars: 单条原文 / 译文最大字符数，超出不写。
        limit: 表内最大条数，按 ``last_used`` 升序淘汰。
    """

    def __init__(
        self,
        conn_factory: Callable[[], sqlite3.Connection],
        enabled: bool = True,
        max_chars: int = 1000,
        limit: int = 5000,
    ) -> None:
        self._conn_factory = conn_factory
        self.enabled: bool = bool(enabled)
        self.max_chars: int = int(max_chars)
        self.limit: int = int(limit)

    def get(self, key: str) -> str | None:
        """查缓存并刷新 ``last_used``；未命中 / 表未建 / 关闭时返回 ``None``。"""
        if not self.enabled or not key:
            return None
        try:
            conn = self._conn_factory()
            cur = conn.cursor()
            row = cur.execute(
                "SELECT target_text FROM translation_cache WHERE cache_key = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            cur.execute(
                "UPDATE translation_cache SET last_used = ? WHERE cache_key = ?",
                (time.time(), key),
            )
            conn.commit()
            return str(row[0])
        except sqlite3.Error:
            # 缓存层任何故障都不能影响翻译主链路。
            return None

    def put(self, key: str, source: str, target: str, meta: dict) -> None:
        """写入一条完整译文；失败 / 空结果 / 超长 / 关闭缓存均不写。"""
        if not self.enabled or not key or not target:
            return
        if len(source or "") > self.max_chars or len(target) > self.max_chars:
            return
        info = meta or {}
        now = time.time()
        try:
            conn = self._conn_factory()
            cur = conn.cursor()
            cur.execute(
                """
                INSERT OR REPLACE INTO translation_cache
                    (cache_key, source_text, target_text, target_lang, channel,
                     style, glossary_version, created_at, last_used)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    source or "",
                    target,
                    str(info.get("target_lang", "") or ""),
                    str(info.get("channel", "") or ""),
                    str(info.get("style", "") or ""),
                    int(info.get("glossary_version", 0) or 0),
                    now,
                    now,
                ),
            )
            conn.commit()
        except (sqlite3.Error, TypeError, ValueError):
            return
        self.evict(self.limit)

    def delete(self, key: str) -> int:
        """删除指定缓存键，用于清理「原文冒充译文」的坏条目。"""
        if not self.enabled or not key:
            return 0
        try:
            conn = self._conn_factory()
            cur = conn.cursor()
            cur.execute("DELETE FROM translation_cache WHERE cache_key = ?", (key,))
            deleted = max(0, int(cur.rowcount or 0))
            conn.commit()
            return deleted
        except sqlite3.Error:
            return 0

    def clear(self) -> int:
        """清空缓存表，返回删除条数；关闭缓存时零 SQL 并返回 0。"""
        if not self.enabled:
            return 0
        try:
            conn = self._conn_factory()
            cur = conn.cursor()
            cur.execute("DELETE FROM translation_cache")
            deleted = max(0, int(cur.rowcount or 0))
            conn.commit()
            return deleted
        except sqlite3.Error:
            return 0

    def count(self) -> int:
        """返回缓存条数；表未建返回 0。"""
        if not self.enabled:
            return 0
        try:
            conn = self._conn_factory()
            row = conn.cursor().execute("SELECT COUNT(*) FROM translation_cache").fetchone()
            return int(row[0]) if row else 0
        except sqlite3.Error:
            return 0

    def evict(self, limit: int) -> int:
        """按 ``last_used`` 升序淘汰到 ``limit`` 条以内，返回删除条数。"""
        if not self.enabled:
            return 0
        cap = max(0, int(limit))
        try:
            conn = self._conn_factory()
            cur = conn.cursor()
            row = cur.execute("SELECT COUNT(*) FROM translation_cache").fetchone()
            total = int(row[0]) if row else 0
            overflow = total - cap
            if overflow <= 0:
                return 0
            cur.execute(
                """
                DELETE FROM translation_cache
                WHERE cache_key IN (
                    SELECT cache_key FROM translation_cache
                    ORDER BY last_used ASC LIMIT ?
                )
                """,
                (overflow,),
            )
            deleted = max(0, int(cur.rowcount or 0))
            conn.commit()
            return deleted
        except sqlite3.Error:
            return 0
