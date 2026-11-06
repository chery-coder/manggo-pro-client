# -*- coding: utf-8 -*-
"""术语表 / CSV 往返 / 缓存键 / 淘汰 / 失败不写（架构 §3.3，零 Qt，内存 SQLite）。

跑法（仓库根目录）：python tests/test_glossary_cache.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import glossary
from core.translation_cache import TranslationCache, channel_fingerprint, make_cache_key

_CACHE_DDL = """
CREATE TABLE translation_cache (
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
"""


class GlossaryTest(unittest.TestCase):
    def test_add_save_load_match_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "glossary.json")
            empty = glossary.load_glossary(path)
            self.assertEqual(empty.version, 0)
            self.assertEqual(empty.entries, [])

            g1 = glossary.add_entry(empty, "评审会", "design review")
            self.assertEqual(g1.version, 1)
            g2 = glossary.add_entry(g1, "迭代", "iteration", case_sensitive=True)
            self.assertEqual(g2.version, 2)
            self.assertEqual(len(g2.entries), 2)

            glossary.save_glossary(path, g2)
            loaded = glossary.load_glossary(path)
            self.assertEqual(loaded.version, 2)
            self.assertEqual(loaded.entries[0].source, "评审会")
            self.assertTrue(loaded.entries[1].case_sensitive)

            matched = glossary.match_entries("明天开评审会，然后进入迭代", loaded)
            self.assertEqual([entry.source for entry in matched], ["评审会", "迭代"])
            prompt = glossary.build_glossary_prompt(matched)
            self.assertIn("评审会 -> design review", prompt)
            self.assertIn("迭代 -> iteration", prompt)
            self.assertEqual(glossary.build_glossary_prompt([]), "")

            g3 = glossary.remove_entry(loaded, "评审会")
            self.assertEqual(g3.version, 3)
            self.assertEqual([e.source for e in g3.entries], ["迭代"])

    def test_case_sensitive_matching(self):
        g = glossary.add_entry(glossary.Glossary(), "API", "接口", case_sensitive=True)
        self.assertEqual(glossary.match_entries("调用 API 接口", g)[0].source, "API")
        self.assertEqual(glossary.match_entries("调用 api 接口", g), [])
        insensitive = glossary.add_entry(glossary.Glossary(), "API", "接口")
        self.assertEqual(len(glossary.match_entries("调用 api 接口", insensitive)), 1)

    def test_csv_roundtrip_bumps_version(self):
        g = glossary.add_entry(glossary.Glossary(), "评审会", "design review")
        g = glossary.add_entry(g, "迭代", "iteration", case_sensitive=True)
        text = glossary.to_csv(g)
        self.assertIn("source,target,case_sensitive", text)
        restored = glossary.from_csv(text, g)
        self.assertEqual(restored.version, g.version + 1)
        self.assertEqual([e.source for e in restored.entries], ["评审会", "迭代"])
        self.assertEqual(restored.entries[0].target, "design review")
        self.assertTrue(restored.entries[1].case_sensitive)
        # 再导出一次，内容稳定（除版本号外）。
        self.assertEqual(glossary.to_csv(restored), text)

    def test_add_duplicate_replaces_and_invalid_source_no_change(self):
        g = glossary.add_entry(glossary.Glossary(), "评审会", "review")
        g2 = glossary.add_entry(g, "评审会", "design review")
        self.assertEqual(len(g2.entries), 1)
        self.assertEqual(g2.entries[0].target, "design review")
        g3 = glossary.add_entry(g2, "   ", "x")
        self.assertEqual(g3.version, g2.version)


class CacheKeyTest(unittest.TestCase):
    def test_every_field_changes_the_key(self):
        base = make_cache_key("评审会", "en", "fp", "", 0)
        self.assertEqual(len(base), 64)
        variants = (
            make_cache_key("评审会", "zh-CN", "fp", "", 0),  # 目标语言
            make_cache_key("评审会", "en", "fp2", "", 0),     # 通道
            make_cache_key("评审会", "en", "fp", "business", 0),  # 风格
            make_cache_key("评审会", "en", "fp", "", 1),      # 术语表版本
            make_cache_key("别的原文", "en", "fp", "", 0),     # 原文
        )
        for variant in variants:
            self.assertNotEqual(base, variant)
        self.assertEqual(make_cache_key("  评审会  ", "en", "fp", "", 0), base)

    def test_channel_fingerprint_excludes_api_key(self):
        cfg = {
            "engine": "llm",
            "llm_api_url": "https://api.example.com/v1",
            "llm_model": "model-a",
            "llm_prompt": "prompt-a",
            "llm_api_key": "SECRET-PLAINTEXT-KEY",
        }
        fingerprint = channel_fingerprint(cfg)
        self.assertEqual(len(fingerprint), 16)
        self.assertNotIn("SECRET-PLAINTEXT-KEY", fingerprint)
        self.assertEqual(fingerprint, channel_fingerprint(dict(cfg, llm_api_key="ANOTHER-KEY")))
        self.assertNotEqual(fingerprint, channel_fingerprint(dict(cfg, llm_model="model-b")))
        self.assertNotEqual(fingerprint, channel_fingerprint(dict(cfg, engine="free")))
        self.assertNotEqual(fingerprint, channel_fingerprint(dict(cfg, llm_prompt="prompt-b")))


class TranslationCacheTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(_CACHE_DDL)
        self.conn.commit()
        self.factory = mock.MagicMock(return_value=self.conn)

    def tearDown(self):
        self.conn.close()

    def _cache(self, **kwargs) -> TranslationCache:
        options = {"enabled": True, "max_chars": 1000, "limit": 5000}
        options.update(kwargs)
        return TranslationCache(self.factory, **options)

    def _meta(self) -> dict:
        return {"target_lang": "en", "channel": "fp", "style": "", "glossary_version": 0}

    def test_put_get_count_clear(self):
        cache = self._cache()
        self.assertIsNone(cache.get("k1"))
        cache.put("k1", "评审会", "design review", self._meta())
        self.assertEqual(cache.get("k1"), "design review")
        self.assertEqual(cache.count(), 1)
        row = self.conn.execute(
            "SELECT target_lang, channel, glossary_version FROM translation_cache WHERE cache_key='k1'"
        ).fetchone()
        self.assertEqual(row, ("en", "fp", 0))
        self.assertEqual(cache.clear(), 1)
        self.assertEqual(cache.count(), 0)

    def test_evict_by_last_used(self):
        # 用大上限插入 5 条，再显式 evict(3) 验证按 last_used 淘汰。
        cache = self._cache()
        for index in range(5):
            cache.put(f"k{index}", f"src{index}", f"tgt{index}", self._meta())
        self.assertEqual(cache.count(), 5)
        # 把 k0 设成最近使用（必须大于当前 time.time() 的 1.79e9 量级），
        # 淘汰时它必须留下。
        self.conn.execute(
            "UPDATE translation_cache SET last_used = ? WHERE cache_key='k0'",
            (10 ** 12,),
        )
        self.conn.commit()
        self.assertEqual(cache.evict(3), 2)
        self.assertEqual(cache.count(), 3)
        self.assertEqual(cache.get("k0"), "tgt0")

    def test_failed_empty_and_oversize_are_not_written(self):
        cache = self._cache(max_chars=10)
        cache.put("empty-target", "src", "", self._meta())
        cache.put("oversize-source", "x" * 11, "tgt", self._meta())
        cache.put("oversize-target", "src", "y" * 11, self._meta())
        self.assertEqual(cache.count(), 0)
        cache.put("ok", "src", "tgt", self._meta())
        self.assertEqual(cache.count(), 1)

    def test_disabled_cache_produces_zero_sql(self):
        factory = mock.MagicMock()
        cache = TranslationCache(factory, enabled=False)
        self.assertIsNone(cache.get("k"))
        cache.put("k", "src", "tgt", self._meta())
        self.assertEqual(cache.clear(), 0)
        self.assertEqual(cache.count(), 0)
        self.assertEqual(cache.evict(10), 0)
        factory.assert_not_called()

    def test_missing_table_is_safe(self):
        empty_conn = sqlite3.connect(":memory:")
        cache = TranslationCache(lambda: empty_conn, enabled=True)
        self.assertIsNone(cache.get("k"))
        cache.put("k", "src", "tgt", self._meta())
        self.assertEqual(cache.count(), 0)
        empty_conn.close()


if __name__ == "__main__":
    unittest.main()
