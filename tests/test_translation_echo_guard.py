# -*- coding: utf-8 -*-
"""原文回显（source echo）守卫回归测试：免费通道下沉、坏缓存自愈、缓存主链路。

背景：有道对 OCR 粘连文字 / 快捷键 / URL 会原样回显原文，旧实现第一家
拿到原文就 ``return``，且 ``translate_with_meta`` 把原文写进缓存形成
「永不再重试」的自锁，界面上表现为「没有翻译」。本测试锁定修复后行为。

零真实网络请求：全部用 ``unittest.mock`` 伪造 urlopen 与内存 SQLite。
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

from core.glossary import Glossary
from core.translation_cache import TranslationCache, channel_fingerprint, make_cache_key
from core.translator import (
    FreeTranslator,
    TranslationError,
    TranslationManager,
    _is_partial_echo,
    _is_source_echo,
    _is_missing_target_lang,
)

ECHO_TEXT = "UnlockallavailableCloudflarefeatures\nResendverificationemail\nX"
GOOD_ZH = "解锁所有可用的 Cloudflare 功能\n重新发送验证邮件\nX"

# 2026-11-12 PayPal 横幅实测样本：OCR 粘连文本，有道分词式翻译只把
# You → 你，其余原样返回——精确回显判定拦不住的部分回显。
PARTIAL_SOURCE = (
    "Tostartacceptingpayments,addmoreprofileinfo\n"
    "You'refreetoexploreyouraccount, butweneedtoconfirm it'sreallyyou."
)
PARTIAL_RESULT = (
    "Tostartacceptingpayments, addmoreprofileinfo\n"
    "你'refreetoexploreyouraccount, butweneedtoconfirm it'sreallyyou."
)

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
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _youdao_echo():
    return _json_response({"translation": [ECHO_TEXT]})


def _youdao_partial():
    return _json_response({"translation": [PARTIAL_RESULT]})


def _google(text):
    # translate_a/single 响应：data[0] 是 [译文, 原文, ...] 段列表
    return _json_response([[[text, ECHO_TEXT]]])


def _mymemory(text):
    return _json_response({"responseData": {"translatedText": text}})


class SourceEchoHelperTest(unittest.TestCase):
    def test_whitespace_normalized_comparison(self):
        self.assertTrue(_is_source_echo("Unlock all features", "Unlockallfeatures"))
        self.assertTrue(_is_source_echo(ECHO_TEXT, ECHO_TEXT))
        self.assertTrue(_is_source_echo("Click here", "click here."))
        self.assertFalse(_is_source_echo("Hello", "你好"))
        self.assertFalse(_is_source_echo("", "x"))
        self.assertFalse(_is_source_echo("x", ""))
        self.assertFalse(_is_source_echo("   ", "   "))

    def test_missing_target_lang(self):
        self.assertTrue(_is_missing_target_lang("Cancel", "Cancel", "zh-CN"))
        self.assertTrue(_is_missing_target_lang("Hello world", "Hello world", "auto"))
        self.assertFalse(_is_missing_target_lang("Hello world", "你好世界", "zh-CN"))
        self.assertFalse(_is_missing_target_lang("你好世界", "Hello world", "en"))


class FreeTranslatorEchoGuardTest(unittest.TestCase):
    def test_youdao_echo_falls_through_to_google(self):
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_echo()
            if "googleapis" in url:
                return _google(GOOD_ZH)
            self.fail("MyMemory 不该被调用：Google 已给出有效译文")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = FreeTranslator().translate(ECHO_TEXT, "auto", "zh-CN")
        self.assertEqual(out, GOOD_ZH)
        self.assertNotEqual(out, ECHO_TEXT)

    def test_all_three_echo_raises(self):
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_echo()
            if "googleapis" in url:
                return _google(ECHO_TEXT)
            if "mymemory" in url:
                return _mymemory(ECHO_TEXT)
            self.fail("unexpected url: " + url)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(TranslationError) as cm:
                FreeTranslator().translate(ECHO_TEXT, "auto", "zh-CN")
        self.assertIn("原文", str(cm.exception))

    def test_all_network_fail_keeps_original_error(self):
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
        ):
            with self.assertRaises(TranslationError) as cm:
                FreeTranslator().translate("Hello world")
        self.assertIn("免费通道全部失败", str(cm.exception))


class CacheDeleteTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(_CACHE_DDL)
        self.conn.commit()
        self.cache = TranslationCache(lambda: self.conn, enabled=True)

    def tearDown(self):
        self.conn.close()

    def _meta(self):
        return {"target_lang": "zh-CN", "channel": "fp", "style": "", "glossary_version": 0}

    def test_delete_removes_only_target_key(self):
        self.cache.put("bad", ECHO_TEXT, ECHO_TEXT, self._meta())
        self.cache.put("good", "Hello", "你好", self._meta())
        self.assertEqual(self.cache.count(), 2)
        self.assertEqual(self.cache.delete("bad"), 1)
        self.assertIsNone(self.cache.get("bad"))
        self.assertEqual(self.cache.get("good"), "你好")
        self.assertEqual(self.cache.count(), 1)

    def test_delete_disabled_is_noop(self):
        cache = TranslationCache(lambda: self.conn, enabled=False)
        self.assertEqual(cache.delete("bad"), 0)


class ManagerSelfHealTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(_CACHE_DDL)
        self.conn.commit()
        self.cache = TranslationCache(lambda: self.conn, enabled=True)
        self.config = {"engine": "free", "cache_enabled": True}
        self.manager = TranslationManager(
            self.config, cache=self.cache, glossary=Glossary()
        )

    def tearDown(self):
        self.conn.close()

    def _key(self, text, target_lang="zh-CN"):
        return make_cache_key(
            text.strip(), target_lang, channel_fingerprint(self.config), "", 0
        )

    def test_bad_cache_entry_is_deleted_and_real_translation_runs(self):
        key = self._key(ECHO_TEXT)
        # 早期版本留下的坏缓存：source_text == target_text（原文冒充译文）
        self.conn.execute(
            "INSERT INTO translation_cache "
            "(cache_key, source_text, target_text, target_lang, channel, style, "
            " glossary_version, created_at, last_used) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, ECHO_TEXT, ECHO_TEXT, "zh-CN", channel_fingerprint(self.config),
             "", 0, 0.0, 0.0),
        )
        self.conn.commit()
        self.assertEqual(self.cache.get(key), ECHO_TEXT)

        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_echo()
            if "googleapis" in url:
                return _google(GOOD_ZH)
            self.fail("unexpected url: " + url)

        with mock.patch.object(
            self.cache, "delete", wraps=self.cache.delete
        ) as delete_spy:
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = self.manager.translate_with_meta(ECHO_TEXT, "auto", "zh-CN")

        delete_spy.assert_called_once_with(key)
        self.assertFalse(result.from_cache)
        self.assertEqual(result.text, GOOD_ZH)
        # 坏条目已被真译文覆盖，不再回显原文
        self.assertEqual(self.cache.get(key), GOOD_ZH)

    def test_good_translation_caches_and_second_call_hits(self):
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_echo()
            if "googleapis" in url:
                return _google(GOOD_ZH)
            self.fail("unexpected url: " + url)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            first = self.manager.translate_with_meta(ECHO_TEXT, "auto", "zh-CN")
        self.assertFalse(first.from_cache)
        self.assertEqual(first.text, GOOD_ZH)

        # 第二次必须命中缓存，绝不再发网络请求
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=AssertionError("缓存命中不应发起网络请求"),
        ):
            second = self.manager.translate_with_meta(ECHO_TEXT, "auto", "zh-CN")
        self.assertTrue(second.from_cache)
        self.assertEqual(second.text, GOOD_ZH)


class TranslateToEnGuardTest(unittest.TestCase):
    """设置页「测试当前翻译」走 translate_to_en，也必须过回显守卫。"""

    def _manager(self, config):
        conn = sqlite3.connect(":memory:")
        conn.execute(_CACHE_DDL)
        conn.commit()
        self.addCleanup(conn.close)
        cache = TranslationCache(lambda: conn, enabled=True)
        return TranslationManager(config, cache=cache, glossary=Glossary())

    def test_llm_echoing_source_raises_instead_of_reporting_success(self):
        config = {
            "engine": "llm",
            "llm_api_url": "https://api.deepseek.com/v1",
            "llm_api_key": "sk-test",
            "llm_model": "deepseek-chat",
        }
        manager = self._manager(config)

        def fake_urlopen(request, timeout=None):
            # 模型把原文原样回显，旧实现会当成「✓ 测试连接成功」。
            return _json_response(
                {"choices": [{"message": {"content": "manggo-pro-client"}}]}
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(TranslationError):
                manager.translate_to_en("manggo-pro-client")

    def test_llm_good_translation_still_passes(self):
        config = {
            "engine": "llm",
            "llm_api_url": "https://api.deepseek.com/v1",
            "llm_api_key": "sk-test",
            "llm_model": "deepseek-chat",
        }
        manager = self._manager(config)

        def fake_urlopen(request, timeout=None):
            return _json_response(
                {"choices": [{"message": {"content": "Hello world"}}]}
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertEqual(manager.translate_to_en("你好"), "Hello world")


class PartialEchoHelperTest(unittest.TestCase):
    """部分回显判定：半翻译（只翻零星词）必须被识别，正常译文不误伤。"""

    def test_partial_translation_detected(self):
        self.assertTrue(_is_partial_echo(PARTIAL_SOURCE, PARTIAL_RESULT))
        # 词数不足 5 的精确回显不归本判定管（由 _is_source_echo 负责拦截）
        self.assertFalse(_is_partial_echo(ECHO_TEXT, ECHO_TEXT))

    def test_real_translation_not_flagged(self):
        self.assertFalse(_is_partial_echo(PARTIAL_SOURCE, GOOD_ZH))
        # 专名保留的正常中译（PayPal / KYC / ITIN 之类）
        en = "PayPal requires identity verification (KYC) for new accounts in New Zealand"
        zh = "PayPal 要求新西兰的新账户进行身份验证（KYC）。"
        self.assertFalse(_is_partial_echo(en, zh))

    def test_mixed_cjk_source_never_flagged(self):
        # 中英混排源里英文专名原样保留是正常译文，不能误伤
        src = "A New Zealand PayPal account 能不能付款ChatGPT的企业版本的订阅"
        out = "Can A New Zealand PayPal account pay for the ChatGPT business subscription"
        self.assertFalse(_is_partial_echo(src, out))

    def test_short_source_never_flagged(self):
        # 词数不足的短文本（Individual → 个人）不判定
        self.assertFalse(_is_partial_echo("Individual\nSoleProprietorship", "个人\nSoleProprietorship"))
        self.assertFalse(_is_partial_echo("", ""))
        self.assertFalse(_is_partial_echo("Hello", ""))


class PartialEchoGuardTest(unittest.TestCase):
    """免费通道部分回显：下沉下一家、不写缓存、坏缓存自愈、全拦时抛错。"""

    def test_youdao_partial_echo_falls_through_to_google(self):
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_partial()
            if "googleapis" in url:
                return _google(GOOD_ZH)
            self.fail("MyMemory 不该被调用：Google 已给出有效译文")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = FreeTranslator().translate(PARTIAL_SOURCE, "auto", "zh-CN")
        self.assertEqual(out, GOOD_ZH)

    def test_all_three_partial_echo_raises(self):
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_partial()
            if "googleapis" in url:
                return _google(PARTIAL_RESULT)
            if "mymemory" in url:
                return _mymemory(PARTIAL_RESULT)
            self.fail("unexpected url: " + url)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(TranslationError):
                FreeTranslator().translate(PARTIAL_SOURCE, "auto", "zh-CN")


class PartialEchoCacheTest(unittest.TestCase):
    """部分回显不得写缓存；已写入的旧坏条目命中时自愈删除并重翻。"""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute(_CACHE_DDL)
        self.conn.commit()
        self.cache = TranslationCache(lambda: self.conn, enabled=True)
        self.config = {"engine": "free", "cache_enabled": True}
        self.manager = TranslationManager(
            self.config, cache=self.cache, glossary=Glossary()
        )

    def tearDown(self):
        self.conn.close()

    def _key(self, text, target_lang="zh-CN"):
        return make_cache_key(
            text.strip(), target_lang, channel_fingerprint(self.config), "", 0
        )

    def test_partial_echo_not_written_to_cache(self):
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_partial()
            if "googleapis" in url:
                return _google(PARTIAL_RESULT)
            if "mymemory" in url:
                return _mymemory(PARTIAL_RESULT)
            self.fail("unexpected url: " + url)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(TranslationError):
                self.manager.translate_with_meta(PARTIAL_SOURCE, "auto", "zh-CN")
        self.assertIsNone(self.cache.get(self._key(PARTIAL_SOURCE)))

    def test_cached_partial_entry_self_heals(self):
        key = self._key(PARTIAL_SOURCE)
        # 1.1.1 留下的坏缓存：半翻译结果被当成译文写入
        self.conn.execute(
            "INSERT INTO translation_cache "
            "(cache_key, source_text, target_text, target_lang, channel, style, "
            " glossary_version, created_at, last_used) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, PARTIAL_SOURCE, PARTIAL_RESULT, "zh-CN",
             channel_fingerprint(self.config), "", 0, 0.0, 0.0),
        )
        self.conn.commit()
        self.assertEqual(self.cache.get(key), PARTIAL_RESULT)

        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_partial()
            if "googleapis" in url:
                return _google(GOOD_ZH)
            self.fail("unexpected url: " + url)

        with mock.patch.object(
            self.cache, "delete", wraps=self.cache.delete
        ) as delete_spy:
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = self.manager.translate_with_meta(PARTIAL_SOURCE, "auto", "zh-CN")

        delete_spy.assert_called_once_with(key)
        self.assertFalse(result.from_cache)
        self.assertEqual(result.text, GOOD_ZH)
        self.assertEqual(self.cache.get(key), GOOD_ZH)


class LLMPartialEchoTest(unittest.TestCase):
    """LLM 通道的部分回显同样要拦；润色（polish）的轻度改写不能误伤。"""

    def _manager(self):
        conn = sqlite3.connect(":memory:")
        conn.execute(_CACHE_DDL)
        conn.commit()
        self.addCleanup(conn.close)
        cache = TranslationCache(lambda: conn, enabled=True)
        config = {
            "engine": "llm",
            "llm_api_url": "https://api.deepseek.com/v1",
            "llm_api_key": "sk-test",
            "llm_model": "deepseek-chat",
        }
        return TranslationManager(config, cache=cache, glossary=Glossary())

    def test_llm_partial_echo_raises_on_translate(self):
        manager = self._manager()

        def fake_urlopen(request, timeout=None):
            return _json_response(
                {"choices": [{"message": {"content": PARTIAL_RESULT}}]}
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(TranslationError):
                manager.translate_with_meta(PARTIAL_SOURCE, "en", "en")

    def test_polish_minimal_rewrite_not_flagged(self):
        manager = self._manager()

        def fake_urlopen(request, timeout=None):
            return _json_response(
                {"choices": [{"message": {"content": PARTIAL_RESULT}}]}
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = manager.translate_with_meta(
                PARTIAL_SOURCE, "en", "en", "", "polish"
            )
        # 同样的轻度改写，action=polish 是合法产物，不得拦截
        self.assertEqual(out.text, PARTIAL_RESULT)


class CacheWithoutDeleteTest(unittest.TestCase):
    """测试可注入鸭子类型 cache；缺 delete 时只跳过清理，不得中断翻译。"""

    def test_self_heal_tolerates_cache_without_delete(self):
        class _NoDeleteCache:
            enabled = True

            def __init__(self, bad_text):
                self.bad_text = bad_text

            def get(self, key):
                return self.bad_text

            def put(self, *args, **kwargs):
                return None

        manager = TranslationManager(
            {"engine": "free"},
            cache=_NoDeleteCache(ECHO_TEXT),
            glossary=Glossary(),
        )

        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "youdao" in url:
                return _youdao_echo()
            if "googleapis" in url:
                return _google(GOOD_ZH)
            self.fail("unexpected url: " + url)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            result = manager.translate_with_meta(ECHO_TEXT, "auto", "zh-CN")

        self.assertFalse(result.from_cache)
        self.assertEqual(result.text, GOOD_ZH)


if __name__ == "__main__":
    unittest.main()
