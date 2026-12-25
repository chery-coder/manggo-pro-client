# -*- coding: utf-8 -*-
"""系统代理隧道复用与后台保活的回归测试（零外部网络依赖）。

背景：本机开着系统 HTTP 代理时，旧实现把代理请求交回 urllib 每次重建
CONNECT 隧道 + TLS（实测约 2.3s），三次空格 / 划词翻译每次都白等握手；
现在连接池直连代理建隧道并整条复用（冷 2.8s -> 热 0.4s），并后台心跳
保活。这里用 mock 验证代理判定、隧道参数与阶段化竞速。
"""
from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core.translator as T
from core.translator import FreeTranslator, TranslationError, _KeepAlivePool, _proxy_for


class ProxyResolveTest(unittest.TestCase):
    def test_https_through_http_proxy_returns_tunnel_target(self):
        with mock.patch.object(T.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:1082"}), \
                mock.patch.object(T.urllib.request, "proxy_bypass", return_value=False):
            proxy, legacy = _proxy_for("https://translate.googleapis.com/translate_a/single")
        self.assertFalse(legacy)
        self.assertEqual(proxy, ("127.0.0.1", 1082, {}))

    def test_proxy_credentials_become_tunnel_auth_header(self):
        with mock.patch.object(T.urllib.request, "getproxies", return_value={"https": "http://u:p@127.0.0.1:8080"}), \
                mock.patch.object(T.urllib.request, "proxy_bypass", return_value=False):
            proxy, legacy = _proxy_for("https://translate.googleapis.com/x")
        self.assertFalse(legacy)
        self.assertEqual(proxy[0], "127.0.0.1")
        self.assertEqual(proxy[1], 8080)
        self.assertEqual(proxy[2]["Proxy-Authorization"], "Basic dTpw")

    def test_socks_proxy_falls_back_to_legacy_urllib(self):
        with mock.patch.object(T.urllib.request, "getproxies", return_value={"https": "socks5://127.0.0.1:7890"}), \
                mock.patch.object(T.urllib.request, "proxy_bypass", return_value=False):
            proxy, legacy = _proxy_for("https://translate.googleapis.com/x")
        self.assertIsNone(proxy)
        self.assertTrue(legacy)

    def test_local_llm_url_never_uses_proxy(self):
        with mock.patch.object(T.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:1082"}):
            self.assertEqual(_proxy_for("http://127.0.0.1:11434/v1/chat/completions"), (None, False))

    def test_proxy_bypass_host_goes_direct(self):
        with mock.patch.object(T.urllib.request, "getproxies", return_value={"https": "http://127.0.0.1:1082"}), \
                mock.patch.object(T.urllib.request, "proxy_bypass", return_value=True):
            self.assertEqual(_proxy_for("https://translate.googleapis.com/x"), (None, False))

    def test_no_proxy_configured_goes_direct(self):
        with mock.patch.object(T.urllib.request, "getproxies", return_value={}):
            self.assertEqual(_proxy_for("https://translate.googleapis.com/x"), (None, False))


class PoolTunnelTest(unittest.TestCase):
    def test_acquire_builds_https_connection_to_proxy_with_connect_tunnel(self):
        pool = _KeepAlivePool()
        created = {}

        class FakeConn:
            sock = None

            def __init__(self, host, port, timeout, context):
                self.host = host
                self.port = port
                created["conn"] = self

            def set_tunnel(self, host, port, headers=None):
                created["tunnel"] = (host, port, headers)

        with mock.patch.object(T.http.client, "HTTPSConnection", FakeConn):
            conn, reused = pool._acquire(
                ("https", "translate.googleapis.com", 443, ("127.0.0.1", 1082)),
                2.5,
                target=("translate.googleapis.com", 443),
                proxy=("127.0.0.1", 1082, {"Proxy-Authorization": "Basic xx"}),
            )
        self.assertFalse(reused)
        self.assertEqual(created["conn"].host, "127.0.0.1")
        self.assertEqual(created["conn"].port, 1082)
        self.assertEqual(
            created["tunnel"],
            ("translate.googleapis.com", 443, {"Proxy-Authorization": "Basic xx"}),
        )
        self.assertIs(conn, created["conn"])

    def test_direct_https_does_not_tunnel(self):
        pool = _KeepAlivePool()
        seen = {}

        class FakeConn:
            sock = None

            def __init__(self, host, port, timeout, context):
                seen["host"] = host
                seen["port"] = port

            def set_tunnel(self, *a, **k):
                raise AssertionError("直连不应设置隧道")

        with mock.patch.object(T.http.client, "HTTPSConnection", FakeConn):
            pool._acquire(
                ("https", "translate.googleapis.com", 443, None),
                2.5,
                target=("translate.googleapis.com", 443),
                proxy=None,
            )
        self.assertEqual(seen, {"host": "translate.googleapis.com", "port": 443})


class CooledChannelDeferredTest(unittest.TestCase):
    def _patch_channels(self, tr, impl):
        calls = []
        lock = threading.Lock()

        def fake(channel):
            with lock:
                calls.append(channel)
            return impl(channel)

        tr._try_youdao = lambda *a, **k: fake("youdao")
        tr._try_google = lambda *a, **k: fake("google")
        tr._try_mymemory = lambda *a, **k: fake("mymemory")
        return calls

    def test_cooled_channel_not_started_while_healthy_backup_available(self):
        tr = FreeTranslator()
        # 首选 Google；有道已鉴权失效冷却中（不应再白发 401 请求）
        tr._record_fail("youdao", 120.0)
        tr._channel_latency["google"] = 0.05

        def impl(channel):
            if channel == "google":
                return None, False
            if channel == "mymemory":
                return "备选译文", False
            raise AssertionError("冷却中的有道不应在健康备选存在时被调用")

        self._patch_channels(tr, impl)
        out = tr.translate("hello", "en", "zh-CN")
        self.assertEqual(out, "备选译文")

    def test_cooled_channel_used_as_last_resort(self):
        tr = FreeTranslator()
        tr._record_fail("youdao", 120.0)
        tr._channel_latency["google"] = 0.05

        def impl(channel):
            if channel == "youdao":
                return "有道兜底", False
            return None, False

        calls = self._patch_channels(tr, impl)
        out = tr.translate("hello", "en", "zh-CN")
        self.assertEqual(out, "有道兜底")
        self.assertIn("youdao", calls)

    def test_all_fail_still_raises_when_cooled_channels_exhausted(self):
        tr = FreeTranslator()
        tr._record_fail("youdao", 120.0)
        self._patch_channels(tr, lambda ch: (None, False))
        with self.assertRaises(TranslationError):
            tr.translate("hello", "en", "zh-CN")


class WarmAndKeepWarmTest(unittest.TestCase):
    def test_warm_up_probes_all_three_without_polluting_latency(self):
        tr = FreeTranslator()
        seen = []
        lock = threading.Lock()
        done = threading.Event()

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            with lock:
                seen.append(url)
                if len(seen) >= 3:
                    done.set()
            resp = mock.MagicMock()
            if "aidemo.youdao.com" in url:
                resp.read.return_value = b'{"code":401,"msg":"not login"}'
            elif "mymemory" in url:
                resp.read.return_value = b'{"responseData":{"translatedText":"ni hao"}}'
            else:
                resp.read.return_value = b'[[["ni hao","hi"]]]'
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        with mock.patch("core.translator.urllib.request.urlopen", side_effect=fake_urlopen):
            tr.warm_up()
            self.assertTrue(done.wait(2.0), f"应并发探测三条通道，实际 {seen}")
            time.sleep(0.05)
        joined = "\n".join(seen)
        for host in ("aidemo.youdao.com", "translate.googleapis.com", "mymemory.translated.net"):
            self.assertIn(host, joined)
        # 握手/隧道耗时不计入 EWMA，避免把快通道误判为慢通道
        self.assertEqual(tr._channel_latency, {})

    def test_start_keepwarm_pings_periodically_and_is_idempotent(self):
        tr = FreeTranslator()
        calls = []
        lock = threading.Lock()

        def fake_ping():
            with lock:
                calls.append(time.monotonic())
            return True

        tr._keepalive_google = fake_ping
        tr.start_keepwarm(interval=0.05)
        tr.start_keepwarm(interval=0.05)  # 幂等，不重复起线程
        time.sleep(0.28)
        self.assertGreaterEqual(len(calls), 2)
        threads = [t for t in threading.enumerate() if t.name == "translate-keepwarm"]
        self.assertEqual(len(threads), 1)


if __name__ == "__main__":
    unittest.main()
