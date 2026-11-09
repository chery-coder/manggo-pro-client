"""浏览器插件本地桥接服务单测（标准库 unittest，零 Qt、零真实网络）。

真实起一个只监听 127.0.0.1 的 ThreadingHTTPServer，用 urllib 打本地回环，
覆盖路由 / 鉴权 / CORS / 脱敏 / 错误处理；端口用 0 由系统分配，绝不撞用户端口。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import bridge_server as bs  # noqa: E402


class FakeTranslator:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def translate_with_meta(self, text, source_lang="auto", target_lang="auto",
                            style="", action="translate"):
        self.calls.append((text, source_lang, target_lang, style, action))
        if self.fail:
            raise RuntimeError("通道炸了")
        return SimpleNamespace(
            text="译:" + text, from_cache=False, channel="fake", glossary_missed=[]
        )


class FakeDB:
    def __init__(self):
        self.records = []
        self.starred = []

    def add_record(self, **kwargs):
        self.records.append(kwargs)
        return len(self.records)

    def toggle_star(self, record_id):
        self.starred.append(record_id)
        return True


def call(port, path, body=None, headers=None, method=None):
    url = "http://127.0.0.1:%d%s" % (port, path)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"))
    request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            raw = response.read()
            return response.status, (json.loads(raw.decode("utf-8")) if raw else {}), dict(response.headers)
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {}
        headers = dict(error.headers)
        error.close()
        return error.code, payload, headers


class PureFunctionTest(unittest.TestCase):
    def test_origin_whitelist(self):
        self.assertTrue(bs.origin_allowed(""))
        self.assertTrue(bs.origin_allowed("chrome-extension://abcdef"))
        self.assertTrue(bs.origin_allowed("MOZ-EXTENSION://UUID"))
        self.assertTrue(bs.origin_allowed("safari-web-extension://x"))
        self.assertFalse(bs.origin_allowed("https://evil.example.com"))
        self.assertFalse(bs.origin_allowed("null"))
        self.assertFalse(bs.origin_allowed("file://"))

    def test_host_whitelist_blocks_dns_rebinding(self):
        self.assertTrue(bs.host_allowed("127.0.0.1:17839"))
        self.assertTrue(bs.host_allowed("localhost:17839"))
        self.assertTrue(bs.host_allowed("[::1]:17839"))
        self.assertFalse(bs.host_allowed("evil.example.com"))
        self.assertFalse(bs.host_allowed(""))

    def test_token_compare(self):
        class Headers(dict):
            def get(self, key, default=None):
                return super().get(key, default)

        self.assertTrue(bs.token_matches(Headers(), ""))
        self.assertTrue(bs.token_matches(Headers({"X-Manggo-Token": "abc"}), "abc"))
        self.assertTrue(bs.token_matches(Headers({"Authorization": "Bearer abc"}), "abc"))
        self.assertFalse(bs.token_matches(Headers({"X-Manggo-Token": "abd"}), "abc"))
        self.assertFalse(bs.token_matches(Headers(), "abc"))

    def test_public_config_is_redacted(self):
        config = {
            "engine": "llm", "default_target_lang": "ja", "default_style": "business",
            "llm_api_key": "SUPER-SECRET", "llm_api_url": "https://x/v1",
            "llm_prompt": "internal prompt", "cache_enabled": False,
        }
        public = bs.public_config(config, "1.2.3")
        self.assertEqual(public["engine"], "llm")
        self.assertEqual(public["defaultTargetLang"], "ja")
        self.assertNotIn("llm_api_key", public)
        self.assertNotIn("llm_api_url", public)
        self.assertNotIn("llm_prompt", public)
        self.assertNotIn("SUPER-SECRET", json.dumps(public))

    def test_resolve_params_matches_desktop_decision(self):
        cfg = {"default_target_lang": "en", "other_lang_target": "zh-CN",
               "english_action": "translate_zh", "default_style": ""}
        zh = bs.resolve_translation_params("这是一段中文", {"action": "auto"}, cfg)
        self.assertFalse(zh["skip"])
        self.assertEqual(zh["targetLang"], "en")
        self.assertEqual(zh["sourceLang"], "zh-CN")

        en = bs.resolve_translation_params("hello world", {"action": "auto"}, cfg)
        self.assertEqual(en["targetLang"], "zh-CN")

        explicit = bs.resolve_translation_params("hello", {"targetLang": "ja", "action": "translate"}, cfg)
        self.assertEqual(explicit["targetLang"], "ja")

    def test_skip_action_for_english_when_configured(self):
        cfg = {"english_action": "skip"}
        decision = bs.resolve_translation_params("already english", {"action": "inplace"}, cfg)
        self.assertTrue(decision["skip"])
        self.assertTrue(decision["message"])


class BridgeHTTPTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.logs = []
        cls.controller = bs.BridgeController(
            translator=FakeTranslator(),
            database=FakeDB(),
            config={"engine": "llm", "default_target_lang": "en", "llm_api_key": "SECRET"},
            version="1.0.50",
            port=0,
            logger=lambda level, tag, msg: cls.logs.append((level, tag, msg)),
            state_path=os.path.join(cls.tmp.name, "bridge.json"),
        )
        if not cls.controller.start():
            raise RuntimeError("测试桥接服务未能启动")
        cls.port = cls.controller.port

    @classmethod
    def tearDownClass(cls):
        cls.controller.stop()
        cls.tmp.cleanup()

    def setUp(self):
        self.controller.translator.calls.clear()
        self.controller.database.records.clear()
        self.controller.database.starred.clear()

    def test_health_requires_no_token_and_exposes_no_secret(self):
        status, payload, headers = call(self.port, "/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["app"], "manggo-pro-client")
        self.assertEqual(payload["protocol"], bs.BRIDGE_PROTOCOL)
        self.assertNotIn("token", payload)          # 不泄露令牌本身
        self.assertFalse(payload.get("requireToken"))  # 但可以声明是否强制鉴权
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")

    def test_config_is_redacted_over_http(self):
        status, payload, _ = call(self.port, "/config")
        self.assertEqual(status, 200)
        self.assertNotIn("SECRET", json.dumps(payload))
        self.assertEqual(payload["config"]["defaultTargetLang"], "en")

    def test_translate(self):
        status, payload, _ = call(self.port, "/translate", {"text": "你好", "action": "auto"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["text"], "译:你好")
        self.assertEqual(payload["channel"], "fake")
        self.assertEqual(payload["targetLang"], "en")
        self.assertEqual(len(self.controller.translator.calls), 1)

    def test_translate_empty_text(self):
        status, payload, _ = call(self.port, "/translate", {"text": "   "})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "empty_text")

    def test_translate_too_long(self):
        status, payload, _ = call(self.port, "/translate", {"text": "x" * (bs.MAX_TEXT_CHARS + 1)})
        self.assertEqual(status, 413)
        self.assertEqual(payload["error"]["code"], "text_too_long")

    def test_history_and_word(self):
        body = {"sourceText": "原文", "targetText": "译文", "sourceType": "browser_selection",
                "sourceLang": "zh-CN", "targetLang": "en"}
        status, payload, _ = call(self.port, "/history", body)
        self.assertEqual(status, 200)
        self.assertEqual(payload["id"], 1)
        self.assertEqual(self.controller.database.records[0]["source_type"], "browser_selection")
        self.assertEqual(self.controller.database.records[0]["kind"], "sentence")

        status, payload, _ = call(self.port, "/word", body)
        self.assertEqual(status, 200)
        self.assertTrue(payload["starred"])
        self.assertEqual(self.controller.database.records[1]["kind"], "word")
        self.assertEqual(self.controller.database.starred, [2])

    def test_unknown_source_type_is_sanitized(self):
        status, _, _ = call(self.port, "/history", {
            "sourceText": "a", "targetText": "b", "sourceType": "DROP TABLE history"})
        self.assertEqual(status, 200)
        self.assertEqual(self.controller.database.records[0]["source_type"], "browser_selection")

    def test_unknown_endpoint(self):
        status, payload, _ = call(self.port, "/nope")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"]["code"], "not_found")

    def test_web_origin_is_rejected(self):
        status, payload, _ = call(self.port, "/config", headers={"Origin": "https://evil.example.com"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "origin_denied")

    def test_extension_origin_is_allowed_and_echoed(self):
        origin = "chrome-extension://abcdefghijklmnop"
        status, _, headers = call(self.port, "/config", headers={"Origin": origin})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), origin)

    def test_host_header_is_rejected(self):
        status, payload, _ = call(self.port, "/config", headers={"Host": "evil.example.com"})
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "host_denied")

    def test_preflight_has_private_network_header(self):
        status, _, headers = call(self.port, "/translate", method="OPTIONS",
                                  headers={"Origin": "moz-extension://uuid"})
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("Access-Control-Allow-Private-Network"), "true")

    def test_body_limit(self):
        huge = json.dumps({"text": "x" * (bs.MAX_BODY_BYTES + 10)}).encode("utf-8")
        request = urllib.request.Request(
            "http://127.0.0.1:%d/translate" % self.port, data=huge, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertEqual(response.status, 413)
        except urllib.error.HTTPError as error:
            self.assertEqual(error.code, 413)
        except urllib.error.URLError:
            # 服务端在读完 body 前就拒绝，客户端可能直接看到连接重置，也算正确拒绝。
            pass

    def test_state_file_contains_real_port(self):
        self.assertTrue(os.path.exists(self.controller.state_path))
        with open(self.controller.state_path, "r", encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["port"], self.port)
        self.assertEqual(state["protocol"], bs.BRIDGE_PROTOCOL)

    def test_stop_removes_state_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "b.json")
            controller = bs.BridgeController(
                translator=FakeTranslator(), database=FakeDB(), config={},
                port=0, state_path=state_path, logger=lambda *args: None)
            self.assertTrue(controller.start())
            self.assertTrue(os.path.exists(state_path))
            controller.stop()
            self.assertFalse(os.path.exists(state_path))
            controller.stop()  # 幂等，不抛

    def test_logs_never_contain_text_or_key(self):
        call(self.port, "/translate", {"text": "TOP-SECRET-CONTENT"})
        joined = " ".join(msg for _, _, msg in self.logs)
        self.assertNotIn("TOP-SECRET-CONTENT", joined)
        self.assertNotIn("SECRET", joined)


class TokenProtectedTest(unittest.TestCase):
    def test_token_enforcement(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = bs.BridgeController(
                translator=FakeTranslator(), database=FakeDB(), config={},
                port=0, token="t0ken", state_path=os.path.join(tmp, "b.json"),
                logger=lambda *args: None,
            )
            self.assertTrue(controller.start())
            try:
                status, payload, _ = call(controller.port, "/config")
                self.assertEqual(status, 401)
                self.assertEqual(payload["error"]["code"], "token_invalid")

                status, _, _ = call(controller.port, "/config",
                                    headers={"X-Manggo-Token": "t0ken"})
                self.assertEqual(status, 200)

                # 预检不带自定义头，也必须放行（否则浏览器永远不会发真正的 POST）
                status, _, _ = call(controller.port, "/translate", method="OPTIONS",
                                    headers={"Origin": "chrome-extension://abc"})
                self.assertEqual(status, 204)
            finally:
                controller.stop()


class WiringTest(unittest.TestCase):
    """与项目既有守卫同口径：main.py 顶层 import PySide6，只读源码文本不 import。"""

    def test_main_wires_bridge_lifecycle(self):
        with open(os.path.join(ROOT, "main.py"), "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("from core.bridge_server import start_bridge as _start_bridge", source)
        self.assertIn("from core.bridge_server import stop_bridge as _stop_bridge", source)
        self.assertIn("self.bridge.update_config(new_cfg)", source)
        self.assertIn("translator=self.trans_mgr", source)
        self.assertIn("database=db", source)

    def test_default_config_not_touched(self):
        """桥接配置走环境变量，不能往 29 键 DEFAULT_CONFIG 里加键。"""
        with open(os.path.join(ROOT, "ui", "settings_window.py"), "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("bridge_port", source)
        self.assertNotIn("bridge_token", source)


if __name__ == "__main__":
    unittest.main()
