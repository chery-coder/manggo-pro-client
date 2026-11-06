# -*- coding: utf-8 -*-
"""T03 验收测试（四）：跨文件契约、既有回退语义与隐私守卫。

跑法（仓库根目录）：python tests/test_guards.py

零 Qt、零真实网络：通道全部用 ``unittest.mock`` 替换，缓存用 ``:memory:``
SQLite 自建同结构表，不依赖 ``core.database`` 的模块级单例。与另外三个
T03 测试文件的分工：``test_translator_ext.py`` 管缓存/术语/流式行为，
``test_tts.py`` 管朗读，``test_replacer_guard.py`` 管三端源码接线，
本文件管「1.0.50 不能被改坏的契约」与跨模块边界。

覆盖点（架构 §5 T03 完成判据 + §6.5 NFR-2/3）：
- ``tests/test_translator.py`` 的 3 条公共回退断言仍在，且运行时逐条复验；
  ``allow_public_fallback`` 默认仍是 ``False``。
- ``_iter_sse_chunks`` 的 ``data:`` / ``[DONE]`` / 坏 JSON 解析口径。
- ``channel_fingerprint`` 绝不含 ``llm_api_key`` 明文；缓存键五要素任一变化必变。
- ``TranslateResult`` 四字段与空文本的零请求短路。
- 免费通道不启用流式；免费通道术语未命中只标记、不改写译文。
- ``engine == "offline"`` 时 ``ModelNotInstalledError`` 包装成 ``TranslationError``。
- 源码守卫：translator payload 无进程名、TTS ``on_done`` 仍第 2 位、
  ``main.py`` 三处 ``translate_func`` 全部指向 ``_inplace_translate``。
"""
import json
import os
import sqlite3
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.glossary import Glossary, GlossaryEntry
from core.offline_backend import BackendRegistry, ModelNotInstalledError
from core.translation_cache import TranslationCache, channel_fingerprint, make_cache_key
from core.translator import (
    FreeTranslator,
    LLMTranslator,
    TranslateResult,
    TranslationError,
    TranslationManager,
    _iter_sse_chunks,
)


def _read(*parts):
    """读取仓库内源码文本（统一 UTF-8，供源码级守卫使用）。"""
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def _memory_cache(enabled: bool = True) -> TranslationCache:
    """建一张与 ``_migrate_v1()`` 同结构的内存缓存表，返回绑定它的缓存对象。"""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE translation_cache (
            cache_key TEXT PRIMARY KEY,
            source_text TEXT,
            target_text TEXT,
            target_lang TEXT,
            channel TEXT,
            style TEXT,
            glossary_version INTEGER,
            created_at REAL,
            last_used REAL
        )
        """
    )
    return TranslationCache(lambda: conn, enabled=enabled, max_chars=1000, limit=5000)


def _manager(config: dict | None = None, cache: TranslationCache | None = None,
             glossary: Glossary | None = None) -> TranslationManager:
    """构造一个不落盘、不联网的 TranslationManager。"""
    cfg = dict(config or {})
    cfg.setdefault("engine", "free")
    return TranslationManager(
        cfg,
        cache=cache if cache is not None else _memory_cache(),
        glossary=glossary if glossary is not None else Glossary(),
    )


class ExistingFallbackGuardTest(unittest.TestCase):
    """1.0.50 的三条公共回退断言必须原样通过，默认开关不得被波 2 改坏。"""

    SRC = _read("tests", "test_translator.py")

    def test_three_fallback_assertions_are_still_present(self):
        for name in (
            "test_401_raises_and_never_falls_back",
            "test_non_auth_failure_without_fallback_raises",
            "test_non_auth_failure_with_fallback_uses_free_channels",
        ):
            self.assertIn(name, self.SRC)

    def test_allow_public_fallback_defaults_to_false(self):
        llm = LLMTranslator("https://api.deepseek.com/v1", "sk-test", "deepseek-chat")
        self.assertIs(llm.allow_public_fallback, False)

    def test_401_never_falls_back(self):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", None, None
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with mock.patch.object(
                FreeTranslator, "translate",
                side_effect=AssertionError("must not fall back on 401"),
            ):
                with self.assertRaises(TranslationError) as ctx:
                    LLMTranslator(
                        "https://api.deepseek.com/v1", "sk-test", "m"
                    ).translate("你好")
        self.assertIn("Key", str(ctx.exception))

    def test_non_auth_failure_without_fallback_raises_without_calling_free(self):
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
        ):
            with mock.patch.object(FreeTranslator, "translate") as free:
                with self.assertRaises(TranslationError):
                    LLMTranslator(
                        "https://api.deepseek.com/v1", "k", "m",
                        allow_public_fallback=False,
                    ).translate("你好")
        self.assertEqual(free.call_count, 0)

    def test_explicit_fallback_uses_free_channels(self):
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
        ):
            with mock.patch.object(FreeTranslator, "translate", return_value="Hello"):
                out = LLMTranslator(
                    "https://api.deepseek.com/v1", "k", "m",
                    allow_public_fallback=True,
                ).translate("你好")
        self.assertEqual(out, "Hello")


class SseParserTest(unittest.TestCase):
    """P5 的 SSE 解析：只产出 delta.content，坏块显式报错。"""

    def test_parses_delta_and_done(self):
        lines = [
            b"data: " + json.dumps(
                {"choices": [{"delta": {"content": "Hel"}}]}
            ).encode("utf-8") + b"\n",
            "data: " + json.dumps({"choices": [{"delta": {"content": "lo"}}]}),
            "data: [DONE]",
            "data: " + json.dumps({"choices": [{"delta": {"content": "ignored"}}]}),
        ]
        self.assertEqual(list(_iter_sse_chunks(lines)), ["Hel", "lo"])

    def test_ignores_non_data_lines_and_empty_choices(self):
        lines = [
            "event: ping",
            "data: " + json.dumps({"choices": []}),
            "data: " + json.dumps({"choices": [{"delta": {}}]}),
            "",
        ]
        self.assertEqual(list(_iter_sse_chunks(lines)), [])

    def test_bad_json_raises_translation_error(self):
        with self.assertRaises(TranslationError):
            list(_iter_sse_chunks(["data: {not json"]))

    def test_empty_stream_yields_nothing(self):
        self.assertEqual(list(_iter_sse_chunks([])), [])


class FingerprintGuardTest(unittest.TestCase):
    """缓存键算法冻结：五要素必变，API Key 绝不进入指纹（NFR-3）。"""

    BASE = {
        "engine": "llm",
        "llm_api_url": "https://api.deepseek.com/v1",
        "llm_model": "deepseek-chat",
        "llm_prompt": "global prompt",
    }

    def test_api_key_never_enters_fingerprint(self):
        without_key = channel_fingerprint(self.BASE)
        with_key = channel_fingerprint(dict(self.BASE, llm_api_key="sk-SUPER-SECRET"))
        self.assertEqual(without_key, with_key)
        self.assertNotIn("sk-SUPER-SECRET", with_key)
        self.assertEqual(len(with_key), 16)

    def test_every_channel_field_invalidates_fingerprint(self):
        base = channel_fingerprint(self.BASE)
        for key in ("engine", "llm_api_url", "llm_model", "llm_prompt"):
            changed = dict(self.BASE)
            changed[key] = str(changed[key]) + "-changed"
            self.assertNotEqual(base, channel_fingerprint(changed), key)

    def test_cache_key_depends_on_all_five_fields(self):
        base = make_cache_key("你好", "en", "ch", "social", 3)
        variants = (
            make_cache_key("你好!", "en", "ch", "social", 3),
            make_cache_key("你好", "ja", "ch", "social", 3),
            make_cache_key("你好", "en", "ch-2", "social", 3),
            make_cache_key("你好", "en", "ch", "business", 3),
            make_cache_key("你好", "en", "ch", "social", 4),
        )
        for variant in variants:
            self.assertNotEqual(base, variant)

    def test_cache_key_is_stable_hex_and_strips_text(self):
        key = make_cache_key("  你好  ", "en", "ch", "", 0)
        self.assertEqual(len(key), 64)
        self.assertEqual(key, make_cache_key("你好", "en", "ch", "", 0))
        int(key, 16)  # 必须是合法十六进制 SHA-256


class TranslateResultGuardTest(unittest.TestCase):
    """统一返回体与空文本短路（不发任何请求）。"""

    def test_fields_and_safe_defaults(self):
        result = TranslateResult("Hello")
        self.assertEqual(result.text, "Hello")
        self.assertFalse(result.from_cache)
        self.assertEqual(result.glossary_missed, [])
        self.assertEqual(result.channel, "")

    def test_missed_and_channel_are_independent_per_instance(self):
        first = TranslateResult("a")
        second = TranslateResult("b")
        first.glossary_missed.append("术语")
        self.assertEqual(second.glossary_missed, [])

    def test_empty_text_short_circuits_without_network(self):
        mgr = _manager()
        with mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("must not request")
        ):
            out = mgr.translate_with_meta("   ")
        self.assertEqual(out.text, "")
        self.assertFalse(out.from_cache)
        self.assertEqual(out.channel, mgr._channel)

    def test_cache_hit_is_flagged_from_cache(self):
        mgr = _manager({"engine": "free"})
        with mock.patch.object(FreeTranslator, "translate", return_value="Hello") as free:
            first = mgr.translate_with_meta("你好")
            second = mgr.translate_with_meta("你好")
        self.assertFalse(first.from_cache)
        self.assertTrue(second.from_cache)
        self.assertEqual(second.text, "Hello")
        self.assertEqual(free.call_count, 1)


class FreeChannelGuardTest(unittest.TestCase):
    """A9 / A10：免费通道不流式、术语未命中只提示。"""

    def test_free_channel_never_streams(self):
        deltas = []
        mgr = _manager({"engine": "free"})
        with mock.patch.object(FreeTranslator, "translate", return_value="Hello"):
            out = mgr.translate_with_meta("你好", on_delta=deltas.append)
        self.assertEqual(out.text, "Hello")
        self.assertEqual(deltas, [])

    def test_free_channel_glossary_miss_only_flags(self):
        glossary = Glossary(1, [GlossaryEntry("苹果", "Apple", False)])
        mgr = _manager({"engine": "free"}, glossary=glossary)
        with mock.patch.object(
            FreeTranslator, "translate", return_value="I like pingguo"
        ):
            out = mgr.translate_with_meta("苹果")
        self.assertEqual(out.text, "I like pingguo")
        self.assertEqual(out.glossary_missed, ["苹果"])

    def test_llm_system_prompt_only_contains_matched_entries(self):
        glossary = Glossary(
            2,
            [
                GlossaryEntry("苹果", "Apple", False),
                GlossaryEntry("香蕉", "Banana", False),
            ],
        )
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            resp = mock.MagicMock()
            resp.read.return_value = json.dumps(
                {"choices": [{"message": {"content": "I like Apple"}}]}
            ).encode("utf-8")
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        mgr = _manager({"engine": "llm", "llm_stream_enabled": False}, glossary=glossary)
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = mgr.translate_with_meta("苹果")
        system = captured["payload"]["messages"][0]["content"]
        self.assertIn("Apple", system)
        self.assertNotIn("Banana", system)
        self.assertNotIn("wechat", system.lower())
        self.assertNotIn("outlook", system.lower())
        self.assertEqual(out.text, "I like Apple")


class OfflineRoutingGuardTest(unittest.TestCase):
    """离线引擎：模型未安装必须显式报错，绝不静默回退在线通道。"""

    def test_missing_backend_raises_translation_error(self):
        mgr = _manager({"engine": "offline"})
        with mock.patch.object(BackendRegistry, "active", return_value=None):
            with self.assertRaises(TranslationError) as ctx:
                mgr.translate_with_meta("你好")
        self.assertIn("离线", str(ctx.exception))

    def test_model_not_installed_is_wrapped(self):
        backend = mock.MagicMock()
        backend.translate.side_effect = ModelNotInstalledError("未安装离线模型")
        mgr = _manager({"engine": "offline"})
        with mock.patch.object(BackendRegistry, "active", return_value=backend):
            with self.assertRaises(TranslationError) as ctx:
                mgr.translate_with_meta("你好")
        self.assertIn("未安装离线模型", str(ctx.exception))


class SourceContractGuardTest(unittest.TestCase):
    """源码级契约：进程名禁写、TTS 签名兼容、main.py 三处接线。"""

    TRANSLATOR = _read("core", "translator.py")
    TTS = _read("core", "tts.py")
    MAIN = _read("main.py")

    def test_translator_has_no_process_name_at_all(self):
        # payload / messages / 日志构造都不能出现进程名变量（NFR-2）。
        self.assertNotIn("process_name", self.TRANSLATOR)

    def test_tts_signature_keeps_on_done_second_and_locked_wrapper(self):
        self.assertIn(
            "def speak(self, text: str, on_done=None, lang=None, rate=None)", self.TTS
        )
        self.assertIn("def _speak_locked(self, text: str)", self.TTS)
        self.assertIn("def _speak_locked_ex(self, text: str, lang=None, rate=None)", self.TTS)
        self.assertIn("def is_speaking(self)", self.TTS)

    def test_main_uses_inplace_translate_three_times(self):
        self.assertEqual(
            self.MAIN.count("translate_func=self._inplace_translate,"), 3
        )
        self.assertNotIn(
            "translate_func=self.trans_mgr.translate_to_en", self.MAIN
        )
        self.assertIn("def _inplace_translate(self, text: str", self.MAIN)
        self.assertIn("self.replacer.config = new_cfg", self.MAIN)

    def test_translator_keeps_legacy_helpers(self):
        for token in (
            "def is_predominantly_chinese(text: str) -> bool:",
            "def split_text_chunks(",
            "def translate_to_en(self, text: str) -> str:",
            "def update_config(self, new_config:",
        ):
            self.assertIn(token, self.TRANSLATOR)


if __name__ == "__main__":
    unittest.main()
