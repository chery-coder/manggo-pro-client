# -*- coding: utf-8 -*-
"""T03 验收测试（一）：翻译链 / 缓存前后置 / 术语表 / SSE 流式。

跑法（仓库根目录）：python tests/test_translator_ext.py

体例沿用 ``tests/test_translator.py``：标准库 ``unittest`` + ``unittest.mock``，
``sys.path`` 注入仓库根，**零 Qt、零真实网络**。所有通道用内存 SQLite 缓存与
假 ``urlopen`` 注入；断言针对真实返回值 / 真实请求 payload / 真实落库条数，
而不是「文件里有这个函数」。

覆盖点（架构 §5 T03 完成判据 + PRD 第 5 节 FR-1/FR-2/P5）：
- 目标语言非中英时跳过有道；MyMemory ``langpair`` 走 ``languages.channel_code``；
  三家全跳过时抛可读 ``TranslationError``。
- 缓存：第二次零请求 + ``from_cache``、断网仍返回缓存、四类禁写场景、
  换通道 / 风格 / 术语表版本后键必变。
- 术语表：LLM system prompt 只含本次命中条目；免费通道只标 ``glossary_missed``
  且不改写译文。
- 流式：分块增量拼接 == 返回值 == 一次性结果；中断 / 超时抛错且零落库；
  免费通道不启用流式。
- 回归：``allow_public_fallback`` 默认仍为 ``False``。
"""
from __future__ import annotations

import inspect
import json
import os
import sqlite3
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import languages
from core.actions import Decision
from core.glossary import Glossary, GlossaryEntry
from core.translation_cache import TranslationCache, channel_fingerprint, make_cache_key
from core.translator import (
    FreeTranslator,
    LLMTranslator,
    TranslateResult,
    TranslationError,
    TranslationManager,
    _iter_sse_chunks,
)


# --------------------------------------------------------------------------
# 测试替身：内存 SQLite（与 tests/test_glossary_cache.py 的表结构逐字一致）
# --------------------------------------------------------------------------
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


def _json_response(payload):
    """造一个支持 ``with ... as resp`` 且 ``resp.read()`` 返回 JSON 的响应。"""
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _sse_response(pieces, *, done=True, raw_lines=None):
    """造一个既支持 ``with`` 又支持逐行迭代的 SSE 响应。

    ``_iter_sse_chunks`` 直接 ``for raw_line in resp``，所以这里用
    ``__iter__`` 返回字节行迭代器；``raw_lines`` 用于构造非法分块。
    """
    lines = list(raw_lines) if raw_lines is not None else []
    if raw_lines is None:
        for piece in pieces:
            body = json.dumps({"choices": [{"delta": {"content": piece}}]})
            lines.append(("data: " + body + "\n").encode("utf-8"))
        if done:
            lines.append(b"data: [DONE]\n")
    resp = mock.MagicMock()
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    resp.__iter__.return_value = iter(lines)
    return resp


def _free_ok(request, timeout=None):
    """三家免费通道都返回同一句译文；未知 URL 直接让测试失败。"""
    url = request.full_url
    if "aidemo.youdao.com" in url:
        return _json_response({"translation": ["Hello world"]})
    if "googleapis" in url:
        # Google gtx 的 data[0] 是 [[译文, 原文], ...]
        return _json_response([[["Hello world", "hello"]]])
    if "mymemory" in url:
        return _json_response({"responseData": {"translatedText": "Hello world"}})
    raise AssertionError("意外请求了非免费通道地址: " + url)


def _llm_ok(request, timeout=None):
    return _json_response({"choices": [{"message": {"content": "Hello world"}}]})


def _make_manager(config=None, *, cache_enabled=True, max_chars=1000, glossary=None):
    """造一个注入内存缓存 + 空术语表的 TranslationManager。

    注入缓存可绕开 ``_make_cache()`` 里的 ``core.database`` 单例；注入术语表
    可绕开 ``_load_glossary()`` 的文件 IO，保证测试零磁盘、零 Qt。
    """
    conn = sqlite3.connect(":memory:")
    conn.execute(_CACHE_DDL)
    conn.commit()
    cache = TranslationCache(
        lambda: conn, enabled=cache_enabled, max_chars=max_chars, limit=5000
    )
    cfg = {"engine": "free"}
    if config:
        cfg.update(config)
    manager = TranslationManager(
        cfg, cache=cache, glossary=glossary if glossary is not None else Glossary()
    )
    return manager, cache, conn


def _rows(conn):
    """真实查库：缓存表里到底落了几条（比只看 ``put`` 调用更硬）。"""
    return conn.execute("SELECT COUNT(*) FROM translation_cache").fetchone()[0]


_URL_OPEN = "core.translator.urllib.request.urlopen"


# ==========================================================================
# 1. 免费通道：有道方向守卫、MyMemory langpair、全跳过显式报错
# ==========================================================================
class FreeChannelLanguageTest(unittest.TestCase):
    def test_non_cn_en_target_never_requests_youdao_and_langpair_comes_from_table(self):
        """目标语言 ja / ko / fr 时：有道 0 次，langpair 由 channel_code 拼出。"""
        cases = [
            ("auto", "ja"),
            ("zh-CN", "ja"),
            ("en", "ko"),
            ("ja", "fr"),
        ]
        for source_lang, target_lang in cases:
            with self.subTest(source_lang=source_lang, target_lang=target_lang):
                seen = []

                def fake(request, timeout=None):
                    url = request.full_url
                    seen.append(url)
                    # 强制 Google 失败，逼流程走到 MyMemory 才能校验 langpair。
                    if "googleapis" in url:
                        raise urllib.error.URLError("google 不可用")
                    if "mymemory" in url:
                        return _json_response(
                            {"responseData": {"translatedText": "译文"}}
                        )
                    raise AssertionError("有道被请求了（应跳过）: " + url)

                with mock.patch(_URL_OPEN, side_effect=fake):
                    out = FreeTranslator().translate(
                        "你好", source_lang=source_lang, target_lang=target_lang
                    )

                self.assertEqual(out, "译文")
                self.assertFalse(
                    any("aidemo.youdao.com" in url for url in seen),
                    "非中英方向绝不能请求有道 Auto→Auto",
                )
                mm_urls = [url for url in seen if "mymemory" in url]
                self.assertEqual(len(mm_urls), 1)
                src_code = languages.channel_code(source_lang, "mymemory")
                if source_lang == "auto":
                    # MyMemory 不认 auto 源语言（403 错误串）：auto 时发送
                    # 本地检测出的具体语言码，不再原样把 auto 发过去。
                    from core.lang_detect import detect_language

                    detected = detect_language("你好")
                    src_code = languages.channel_code(detected, "mymemory")
                expected = "{}|{}".format(
                    src_code,
                    languages.channel_code(target_lang, "mymemory"),
                )
                self.assertIn("langpair=" + expected, mm_urls[0])
                self.assertNotIn("langpair=zh|en", mm_urls[0])

    def test_all_three_channels_skipped_raises_readable_error_with_zero_requests(self):
        """``und``（不可判定）让 Google / MyMemory 都拿不到码，三家全跳过。"""
        with mock.patch(_URL_OPEN) as opener:
            with self.assertRaises(TranslationError) as cm:
                FreeTranslator().translate(
                    "你好", source_lang="auto", target_lang="und"
                )
        opener.assert_not_called()
        message = str(cm.exception)
        self.assertIn("免费通道", message)
        self.assertTrue(
            "不支持该目标语言" in message or "切换" in message,
            "必须给出可读的处置建议，而不是空异常: " + message,
        )

    def test_cn_en_direction_still_uses_youdao(self):
        """回归：跳过逻辑不能误伤原有中英方向。"""
        with mock.patch(_URL_OPEN, side_effect=_free_ok) as opener:
            out = FreeTranslator().translate(
                "你好", source_lang="auto", target_lang="en"
            )
        self.assertEqual(out, "Hello world")
        self.assertIn(
            "aidemo.youdao.com", opener.call_args.args[0].full_url
        )


# ==========================================================================
# 2. _iter_sse_chunks / TranslateResult / request_json（T03 新增公共面）
# ==========================================================================
class SseParsingTest(unittest.TestCase):
    def test_bytes_and_str_lines_are_both_parsed(self):
        lines = [
            b"data: " + json.dumps({"choices": [{"delta": {"content": "A"}}]}).encode() + b"\n",
            "data: " + json.dumps({"choices": [{"delta": {"content": "B"}}]}) + "\n",
            b": keep-alive comment\n",
            b"ignored line without data prefix\n",
            b"data: [DONE]\n",
        ]
        self.assertEqual(list(_iter_sse_chunks(lines)), ["A", "B"])

    def test_done_stops_iteration(self):
        after = b"data: " + json.dumps({"choices": [{"delta": {"content": "LATE"}}]}).encode() + b"\n"
        lines = [b"data: [DONE]\n", after]
        self.assertEqual(list(_iter_sse_chunks(lines)), [])

    def test_empty_choices_and_missing_content_are_skipped(self):
        lines = [
            b'data: {"choices": []}\n',
            b'data: {"choices": [{"delta": {}}]}\n',
            b"data: [DONE]\n",
        ]
        self.assertEqual(list(_iter_sse_chunks(lines)), [])

    def test_invalid_json_raises_translation_error(self):
        with self.assertRaises(TranslationError) as cm:
            list(_iter_sse_chunks([b"data: {not-json\n"]))
        self.assertIn("流式响应解析失败", str(cm.exception))


class TranslateResultTest(unittest.TestCase):
    def test_defaults_and_independent_mutable_list(self):
        first = TranslateResult("A")
        second = TranslateResult("B")
        self.assertFalse(first.from_cache)
        self.assertEqual(first.glossary_missed, [])
        self.assertEqual(first.channel, "")
        first.glossary_missed.append("评审会")
        self.assertEqual(second.glossary_missed, [])

    def test_all_fields_roundtrip(self):
        result = TranslateResult("译文", True, ["评审会"], "fp-123")
        self.assertEqual(result.text, "译文")
        self.assertTrue(result.from_cache)
        self.assertEqual(result.glossary_missed, ["评审会"])
        self.assertEqual(result.channel, "fp-123")


class RequestJsonTest(unittest.TestCase):
    def _llm(self):
        return LLMTranslator("https://api.deepseek.com/v1", "sk-test", "deepseek-chat")

    def test_returns_raw_model_text_with_single_user_message(self):
        captured = {}

        def fake(request, timeout=None):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            return _json_response(
                {"choices": [{"message": {"content": '```json\n{"a": 1}\n```'}}]}
            )

        with mock.patch(_URL_OPEN, side_effect=fake):
            out = self._llm().request_json("给我一张词卡")
        self.assertEqual(out, '```json\n{"a": 1}\n```')
        self.assertEqual(
            captured["payload"]["messages"],
            [{"role": "user", "content": "给我一张词卡"}],
        )
        self.assertNotIn("stream", captured["payload"])

    def test_401_raises_with_key_hint(self):
        def fake(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", None, None)

        with mock.patch(_URL_OPEN, side_effect=fake):
            with self.assertRaises(TranslationError) as cm:
                self._llm().request_json("x")
        self.assertIn("Key", str(cm.exception))

    def test_other_http_error_and_transport_error_raise_translation_error(self):
        for exc in (
            urllib.error.HTTPError("https://api.deepseek.com/v1", 500, "bad", None, None),
            urllib.error.URLError("断网"),
        ):
            with self.subTest(exc=type(exc).__name__):
                with mock.patch(_URL_OPEN, side_effect=exc):
                    with self.assertRaises(TranslationError) as cm:
                        self._llm().request_json("x")
                self.assertIn("结构化请求失败", str(cm.exception))


# ==========================================================================
# 3. P5 流式：增量拼接 == 返回值 == 一次性结果；中断 / 超时显式报错
# ==========================================================================
class StreamTranslateTest(unittest.TestCase):
    def _llm(self):
        return LLMTranslator("https://api.deepseek.com/v1", "sk-test", "deepseek-chat")

    def test_joined_deltas_equal_stream_return_and_one_shot_result(self):
        pieces = ["Hello", ", ", "world"]
        expected = "Hello, world"

        def fake(request, timeout=None):
            payload = json.loads(request.data.decode("utf-8"))
            if payload.get("stream"):
                return _sse_response(pieces)
            return _json_response(
                {"choices": [{"message": {"content": expected}}]}
            )

        with mock.patch(_URL_OPEN, side_effect=fake):
            deltas = []
            stream_result = self._llm().translate_stream(
                "你好", on_delta=deltas.append
            )
            one_shot = self._llm().translate("你好")

        self.assertEqual("".join(deltas), expected)
        self.assertEqual(stream_result, expected)
        self.assertEqual("".join(deltas), one_shot)

    def test_cancel_raises_and_leaves_no_partial_delta(self):
        with mock.patch(_URL_OPEN, return_value=_sse_response(["Hel", "lo"])):
            deltas = []
            with self.assertRaises(TranslationError) as cm:
                self._llm().translate_stream(
                    "你好", on_delta=deltas.append, cancel=lambda: True
                )
        self.assertIn("取消", str(cm.exception))
        self.assertEqual(deltas, [], "中断不得把半截增量交给上层")

    def test_malformed_chunk_and_empty_stream_raise(self):
        bad = _sse_response([], raw_lines=[b"data: {bad-json\n"])
        empty = _sse_response([])
        for resp, keyword in ((bad, "解析失败"), (empty, "无内容")):
            with self.subTest(keyword=keyword):
                with mock.patch(_URL_OPEN, return_value=resp):
                    with self.assertRaises(TranslationError) as cm:
                        self._llm().translate_stream("你好")
                self.assertIn(keyword, str(cm.exception))

    def test_transport_timeout_raises_translation_error(self):
        with mock.patch(_URL_OPEN, side_effect=TimeoutError("read timed out")):
            with self.assertRaises(TranslationError) as cm:
                self._llm().translate_stream("你好")
        self.assertIn("流式输出失败", str(cm.exception))


# ==========================================================================
# 4. FR-2 缓存：命中 / 断网兜底 / 四类禁写 / 键必变
# ==========================================================================
class CacheBehaviourTest(unittest.TestCase):
    def test_second_translate_makes_zero_new_requests_and_flags_from_cache(self):
        manager, cache, conn = _make_manager()
        with mock.patch(_URL_OPEN, side_effect=_free_ok) as opener:
            first = manager.translate_with_meta("你好", target_lang="en")
            calls_after_first = opener.call_count
            second = manager.translate_with_meta("你好", target_lang="en")

        self.assertEqual(first.text, "Hello world")
        self.assertFalse(first.from_cache)
        self.assertTrue(second.from_cache, "第二次必须标「来自缓存」")
        self.assertEqual(second.text, "Hello world")
        self.assertEqual(calls_after_first, 1)
        self.assertEqual(opener.call_count, calls_after_first, "第二次 urlopen 必须 0 次")
        self.assertEqual(_rows(conn), 1)

    def test_cached_text_still_returned_under_urlerror_and_flagged_from_cache(self):
        manager, cache, conn = _make_manager()
        with mock.patch(_URL_OPEN, side_effect=_free_ok):
            manager.translate_with_meta("你好", target_lang="en")

        with mock.patch(
            _URL_OPEN, side_effect=urllib.error.URLError("断网")
        ) as opener:
            result = manager.translate_with_meta("你好", target_lang="en")

        # ``from_cache`` 即 UI「来自缓存」标记的唯一数据源（main.py:_inplace_translate）。
        self.assertTrue(result.from_cache)
        self.assertEqual(result.text, "Hello world")
        self.assertEqual(result.glossary_missed, [])
        opener.assert_not_called()

    def test_failure_does_not_write_cache(self):
        manager, cache, conn = _make_manager()
        with mock.patch.object(manager.cache, "put", wraps=manager.cache.put) as put:
            with mock.patch(
                _URL_OPEN, side_effect=urllib.error.URLError("三家全挂")
            ):
                with self.assertRaises(TranslationError):
                    manager.translate_with_meta("你好", target_lang="en")
        self.assertEqual(put.call_count, 0)
        self.assertEqual(_rows(conn), 0)

    def test_stream_interrupt_and_timeout_do_not_write_cache(self):
        for label, opener_side_effect, cancel in (
            ("中断", None, lambda: True),
            ("超时", TimeoutError("read timed out"), None),
        ):
            with self.subTest(label=label):
                manager, cache, conn = _make_manager(
                    {"engine": "llm", "llm_stream_enabled": True}
                )
                patch_kw = (
                    {"return_value": _sse_response(["Hel", "lo"])}
                    if opener_side_effect is None
                    else {"side_effect": opener_side_effect}
                )
                with mock.patch.object(
                    manager.cache, "put", wraps=manager.cache.put
                ) as put:
                    with mock.patch(_URL_OPEN, **patch_kw):
                        with self.assertRaises(TranslationError):
                            manager.translate_with_meta(
                                "你好", target_lang="en",
                                on_delta=lambda _piece: None, cancel=cancel,
                            )
                self.assertEqual(put.call_count, 0, label + " 不得写缓存")
                self.assertEqual(_rows(conn), 0, label + " 不得留半截译文")

    def test_oversize_text_does_not_write_cache(self):
        # 两道阈值都设 40：manager 的 cache_max_chars 与 TranslationCache.max_chars。
        manager, cache, conn = _make_manager(
            {"cache_max_chars": 40}, max_chars=40
        )
        long_text = "中文内容" * 12  # 48 字 > 40
        self.assertGreater(len(long_text), 40)
        with mock.patch.object(manager.cache, "put", wraps=manager.cache.put) as put:
            with mock.patch(_URL_OPEN, side_effect=_free_ok):
                result = manager.translate_with_meta(long_text, target_lang="en")
        self.assertTrue(result.text)
        self.assertEqual(put.call_count, 0)
        self.assertEqual(_rows(conn), 0)

    def test_disabled_cache_reads_and_writes_nothing(self):
        manager, cache, conn = _make_manager(cache_enabled=False)
        with mock.patch.object(
            cache, "_conn_factory", wraps=cache._conn_factory
        ) as factory:
            with mock.patch(_URL_OPEN, side_effect=_free_ok) as opener:
                first = manager.translate_with_meta("你好", target_lang="en")
                second = manager.translate_with_meta("你好", target_lang="en")
        self.assertFalse(first.from_cache)
        self.assertFalse(second.from_cache)
        self.assertEqual(opener.call_count, 2, "关闭缓存后两句都不能命中")
        self.assertFalse(factory.called, "关闭缓存必须零 SQL")
        self.assertEqual(_rows(conn), 0)

    def test_cache_key_changes_with_channel_style_and_glossary_version(self):
        """纯函数层：任一维度变化，SHA-256 键必变；原文 strip 归一。"""
        base = make_cache_key("你好", "en", "fp0", "", 0)
        self.assertNotEqual(base, make_cache_key("你好", "en", "fp1", "", 0))
        self.assertNotEqual(base, make_cache_key("你好", "en", "fp0", "business", 0))
        self.assertNotEqual(base, make_cache_key("你好", "en", "fp0", "", 7))
        self.assertEqual(base, make_cache_key("  你好  ", "en", "fp0", "", 0))

        cfg = {
            "engine": "llm", "llm_api_url": "https://api.x/v1",
            "llm_model": "m", "llm_prompt": "p",
        }
        self.assertNotEqual(
            channel_fingerprint(cfg),
            channel_fingerprint({**cfg, "llm_model": "m2"}),
        )
        self.assertEqual(
            channel_fingerprint(cfg),
            channel_fingerprint({**cfg, "llm_api_key": "sk-secret"}),
            "API Key 明文绝不参与指纹（NFR-3）",
        )

    def test_channel_style_and_glossary_version_bust_cache_in_real_flow(self):
        """行为层：换通道指纹 / 风格 / 术语表版本，同一句都必须重新请求。"""
        manager, cache, conn = _make_manager({"llm_prompt": "p0"})
        with mock.patch(_URL_OPEN, side_effect=_free_ok) as opener:
            manager.translate_with_meta("你好", target_lang="en")
            manager.translate_with_meta("你好", target_lang="en")  # 命中
            c1 = opener.call_count
            manager.translate_with_meta(
                "你好", target_lang="en", style="business"
            )
            c2 = opener.call_count
            manager.translate_with_meta(
                "你好", target_lang="en", glossary=Glossary(version=7)
            )
            c3 = opener.call_count
            manager.update_config({"llm_prompt": "p1"})  # 通道指纹重建
            manager.translate_with_meta("你好", target_lang="en")
            c4 = opener.call_count
        self.assertEqual((c1, c2, c3, c4), (1, 2, 3, 4))
        self.assertEqual(_rows(conn), 4)


# ==========================================================================
# 5. FR-2 术语表：LLM 只带命中条目；免费通道只提示不改写
# ==========================================================================
class GlossaryBehaviourTest(unittest.TestCase):
    @staticmethod
    def _glossary():
        return Glossary(
            3,
            [
                GlossaryEntry("评审会", "design review"),
                GlossaryEntry("量子", "quantum"),
            ],
        )

    def test_llm_system_prompt_contains_only_matched_entries(self):
        manager, cache, conn = _make_manager(
            {"engine": "llm"}, glossary=self._glossary()
        )
        captured = {}

        def fake(request, timeout=None):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            return _json_response(
                {"choices": [{"message": {"content": "design review minutes"}}]}
            )

        with mock.patch(_URL_OPEN, side_effect=fake):
            result = manager.translate_with_meta("评审会纪要", target_lang="en")

        content = captured["payload"]["messages"][0]["content"]
        self.assertIn("评审会 -> design review", content)
        self.assertNotIn("量子", content, "未命中条目不得进 prompt")
        self.assertNotIn("quantum", content)
        self.assertEqual(
            captured["payload"]["messages"][1]["content"], "评审会纪要"
        )
        self.assertEqual(result.glossary_missed, [])
        self.assertEqual(result.text, "design review minutes")

    def test_free_channel_miss_only_flags_and_never_rewrites_translation(self):
        manager, cache, conn = _make_manager(glossary=self._glossary())
        with mock.patch(_URL_OPEN, side_effect=_free_ok):
            result = manager.translate_with_meta("评审会纪要", target_lang="en")

        self.assertEqual(result.text, "Hello world", "免费通道不得改写译文")
        self.assertEqual(result.glossary_missed, ["评审会"])
        self.assertFalse(result.from_cache)

    def test_free_channel_no_miss_when_expected_translation_present(self):
        manager, cache, conn = _make_manager(glossary=self._glossary())

        def fake(request, timeout=None):
            return _json_response({"translation": ["design review 纪要"]})

        with mock.patch(_URL_OPEN, side_effect=fake):
            result = manager.translate_with_meta("评审会纪要", target_lang="en")
        self.assertEqual(result.glossary_missed, [])


# ==========================================================================
# 6. A9 免费通道不启用流式 / 旧包装 / 默认回退开关 / NFR-2 接口契约
# ==========================================================================
class WiringAndRegressionTest(unittest.TestCase):
    def test_free_engine_never_uses_stream_or_llm_one_shot(self):
        manager, cache, conn = _make_manager(
            {"engine": "free", "llm_stream_enabled": True}
        )
        deltas = []
        with mock.patch(_URL_OPEN, side_effect=_free_ok):
            with mock.patch.object(
                LLMTranslator, "translate_stream",
                side_effect=AssertionError("免费通道不得启用流式"),
            ):
                with mock.patch.object(
                    LLMTranslator, "translate",
                    side_effect=AssertionError("免费通道不得走 LLM 一次性"),
                ):
                    result = manager.translate_with_meta(
                        "你好", target_lang="en", on_delta=deltas.append
                    )
        self.assertIs(manager.active_translator, manager.free_translator)
        self.assertEqual(result.text, "Hello world")
        self.assertEqual(deltas, [])

    def test_legacy_translate_wrapper_and_translate_to_en_still_work(self):
        manager, cache, conn = _make_manager()
        with mock.patch(_URL_OPEN, side_effect=_free_ok):
            self.assertEqual(manager.translate("你好", target_lang="en"), "Hello world")
            self.assertEqual(manager.translate_to_en("你好"), "Hello world")

    def test_allow_public_fallback_defaults_to_false(self):
        """回归：1.0.50 三条公共回退断言的前提——默认绝不回退。"""
        llm = LLMTranslator("https://api.deepseek.com/v1", "sk-test", "deepseek-chat")
        self.assertIs(llm.allow_public_fallback, False)
        manager, cache, conn = _make_manager({"engine": "llm"})
        self.assertIs(manager.active_translator.allow_public_fallback, False)

    def test_nfr2_no_process_name_in_llm_prompt_api_or_decision(self):
        """NFR-2：进程名不能成为 LLM 提示词入参，也不能进 Decision 字段。"""
        params = inspect.signature(LLMTranslator._build_system_prompt).parameters
        self.assertNotIn("process_name", params)
        self.assertNotIn("process_name", Decision.__dataclass_fields__)
        self.assertIn("style", params)


if __name__ == "__main__":
    unittest.main()
