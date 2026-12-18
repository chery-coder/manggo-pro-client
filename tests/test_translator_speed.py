# -*- coding: utf-8 -*-
"""翻译提速优化的回归测试：Keep-Alive 连接池、通道冷却、长文本并发分段、并发去重。

零外部网络依赖：连接池测试起本机 127.0.0.1 临时 HTTP 服务验证真实 TCP 复用与 gzip；
其余测试用 unittest.mock 伪造 urlopen 验证调度与并发行为。
"""
from __future__ import annotations

import gzip
import http.server
import json
import os
import sqlite3
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.glossary import Glossary
from core.translation_cache import TranslationCache
from core.translator import (
    FreeTranslator,
    TranslationManager,
    _KeepAlivePool,
)


def _json_response(payload):
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


class KeepAlivePoolTest(unittest.TestCase):
    def test_reuses_single_tcp_connection_and_decodes_gzip_and_raises_http_error(self):
        accepted = []

        class CountingServer(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def get_request(self):
                accepted.append(1)
                return super().get_request()

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                pass

            def do_GET(self):
                if self.path == "/err":
                    body = b'{"error":"unauthorized"}'
                    self.send_response(401)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = gzip.compress(b'{"ok":true,"path":"' + self.path.encode() + b'"}')
                self.send_response(200)
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = CountingServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        pool = _KeepAlivePool()
        try:
            req1 = urllib.request.Request(f"http://127.0.0.1:{port}/one")
            with pool.open(req1, timeout=3.0) as r1:
                self.assertEqual(json.loads(r1.read().decode("utf-8"))["path"], "/one")
            req2 = urllib.request.Request(f"http://127.0.0.1:{port}/two")
            with pool.open(req2, timeout=3.0) as r2:
                self.assertEqual(json.loads(r2.read().decode("utf-8"))["path"], "/two")
            # 两次请求必须复用同一条 TCP 连接
            self.assertEqual(len(accepted), 1)

            req_err = urllib.request.Request(f"http://127.0.0.1:{port}/err")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                pool.open(req_err, timeout=3.0)
            self.assertEqual(cm.exception.code, 401)
        finally:
            pool.close_all()
            server.shutdown()
            server.server_close()


class FreeChannelCooldownAndParallelTest(unittest.TestCase):
    def test_youdao_auth_401_cools_down_and_is_skipped_next_call(self):
        tr = FreeTranslator()
        seen = []

        def fake_urlopen(request, timeout=None):
            url = request.full_url
            seen.append(url)
            if "aidemo.youdao.com" in url:
                return _json_response({"code": 401, "msg": "not login"})
            if "googleapis" in url:
                return _json_response([[["Hello", "你好"]]])
            raise AssertionError("unexpected url: " + url)

        with mock.patch("core.translator.urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertEqual(tr.translate("你好", "zh-CN", "en"), "Hello")
            seen.clear()
            # 第二次请求：有道处于冷却期，直接命中 Google，不再白等有道
            self.assertEqual(tr.translate("你好世界", "zh-CN", "en"), "Hello")

        self.assertEqual(len(seen), 1)
        self.assertIn("googleapis", seen[0])

    def test_long_text_chunks_run_in_parallel_and_preserve_order(self):
        tr = FreeTranslator()
        active = 0
        max_active = 0
        lock = threading.Lock()

        def fake_once(chunk, source_lang, target_lang):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.08)
            with lock:
                active -= 1
            return f"[{chunk[:5]}]"

        tr._translate_once = fake_once
        text = "\n\n".join(f"P{i:03d} " + ("x" * 400) for i in range(4))
        t0 = time.monotonic()
        out = tr.translate(text, "en", "zh-CN")
        elapsed = time.monotonic() - t0

        self.assertGreaterEqual(max_active, 2, "长文本分段必须并发执行")
        self.assertLess(elapsed, 0.25, "4 段各 80ms 并发应远快于串行 320ms")
        self.assertIn("[P000 ]", out)
        self.assertIn("[P003 ]", out)
        self.assertLess(out.index("[P000 ]"), out.index("[P001 ]"))
        self.assertLess(out.index("[P002 ]"), out.index("[P003 ]"))


class InFlightDedupTest(unittest.TestCase):
    def test_concurrent_identical_requests_share_one_network_call(self):
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        conn.execute(
            "CREATE TABLE translation_cache ("
            "cache_key TEXT PRIMARY KEY, source_text TEXT NOT NULL, target_text TEXT NOT NULL, "
            "target_lang TEXT NOT NULL, channel TEXT NOT NULL, style TEXT NOT NULL DEFAULT '', "
            "glossary_version INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, last_used REAL NOT NULL)"
        )
        conn.commit()
        self.addCleanup(conn.close)

        cache = TranslationCache(lambda: conn, enabled=True)
        mgr = TranslationManager({"engine": "free"}, cache=cache, glossary=Glossary())

        calls = 0
        lock = threading.Lock()

        def fake_urlopen(request, timeout=None):
            nonlocal calls
            with lock:
                calls += 1
            time.sleep(0.08)
            return _json_response({"translation": ["Hello"]})

        results = []
        with mock.patch("core.translator.urllib.request.urlopen", side_effect=fake_urlopen):
            threads = [
                threading.Thread(
                    target=lambda: results.append(mgr.translate_with_meta("你好", target_lang="en").text)
                )
                for _ in range(3)
            ]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=5.0)

        self.assertEqual(results, ["Hello", "Hello", "Hello"])
        self.assertEqual(calls, 1)


if __name__ == "__main__":
    unittest.main()
