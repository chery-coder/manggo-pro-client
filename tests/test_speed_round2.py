# -*- coding: utf-8 -*-
"""第二轮提速的回归测试：翻译通道短窗口 + 并发竞速、连接预热、OCR 复用与

AX 进程路径查询。全部零外部网络依赖，用 mock / 纯逻辑验证。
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

from core.translator import FreeTranslator, TranslationError


class FreeChannelRaceTest(unittest.TestCase):
    def _patch_channels(self, tr, impl):
        calls = []
        lock = threading.Lock()

        def fake(clean_text, target_lang, **kwargs):
            channel = kwargs.get("channel")
            with lock:
                calls.append(channel)
            return impl(channel)

        # 统一替换三个 _try_*，避免联网
        tr._try_youdao = lambda *a, **k: fake("x", "x", channel="youdao")
        tr._try_google = lambda *a, **k: fake("x", "x", channel="google")
        tr._try_mymemory = lambda *a, **k: fake("x", "x", channel="mymemory")
        return calls

    def test_primary_fast_path_sends_one_request_only(self):
        tr = FreeTranslator()
        calls = self._patch_channels(tr, lambda ch: ("你好", False))
        t0 = time.monotonic()
        out = tr.translate("hello", "en", "zh-CN")
        elapsed = time.monotonic() - t0
        self.assertEqual(out, "你好")
        self.assertEqual(calls, ["youdao"], "首选成功时不应多发其它通道请求")
        self.assertLess(elapsed, 0.3)

    def test_primary_failure_races_remaining_and_returns_first_success(self):
        tr = FreeTranslator()

        def impl(channel):
            if channel == "youdao":
                return None, False
            if channel == "google":
                time.sleep(0.8)
                return "谷歌", False
            return "我的记忆", False

        calls = self._patch_channels(tr, impl)
        t0 = time.monotonic()
        out = tr.translate("hello world", "en", "zh-CN")
        elapsed = time.monotonic() - t0
        self.assertEqual(out, "我的记忆")
        self.assertIn("google", calls)
        self.assertIn("mymemory", calls)
        # 不等 Google 的 0.8s，MyMemory 先返回就立即出结果
        self.assertLess(elapsed, 0.5, f"应并发竞速，实际耗时 {elapsed:.2f}s")

    def test_slow_primary_still_wins_if_it_returns_before_race_result(self):
        tr = FreeTranslator()

        def impl(channel):
            if channel == "youdao":
                time.sleep(0.25)
                return "有道", False
            time.sleep(0.7)
            return "其它", False

        self._patch_channels(tr, impl)
        t0 = time.monotonic()
        out = tr.translate("hello", "en", "zh-CN")
        elapsed = time.monotonic() - t0
        # 宽限窗口内首选未回包，其余通道并发；0.25s 首选先到仍可胜出
        self.assertEqual(out, "有道")
        self.assertLess(elapsed, 0.5)

    def test_echo_is_never_returned_and_other_channel_used(self):
        tr = FreeTranslator()

        def impl(channel):
            if channel == "youdao":
                return None, True  # 原文回显
            return "译文", False

        self._patch_channels(tr, impl)
        self.assertEqual(tr.translate("hello", "en", "zh-CN"), "译文")

    def test_all_echo_raises_explicit_error(self):
        tr = FreeTranslator()
        self._patch_channels(tr, lambda ch: (None, True))
        with self.assertRaises(TranslationError) as cm:
            tr.translate("hello", "en", "zh-CN")
        self.assertIn("原文", str(cm.exception))

    def test_all_fail_raises_network_error(self):
        tr = FreeTranslator()
        self._patch_channels(tr, lambda ch: (None, False))
        with self.assertRaises(TranslationError) as cm:
            tr.translate("hello", "en", "zh-CN")
        self.assertIn("全部失败", str(cm.exception))


class MyMemoryAutoSourceTest(unittest.TestCase):
    def test_mymemory_never_sends_auto_langpair(self):
        """MyMemory 不认 auto 源语言（403 错误串）；自动检测时须换成具体码。"""
        tr = FreeTranslator()
        urls = []

        def fake_urlopen(req, timeout=None):
            urls.append(req.full_url)
            resp = mock.MagicMock()
            if "mymemory" in req.full_url:
                resp.read.return_value = (
                    b'{"responseData":{"translatedText":"\xe4\xbd\xa0\xe5\xa5\xbd"}}'
                )
            elif "googleapis" in req.full_url:
                raise TimeoutError("offline")
            else:
                resp.read.return_value = b'{"code":401,"msg":"not login"}'
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        with mock.patch("core.translator.urllib.request.urlopen", side_effect=fake_urlopen):
            out = tr.translate("hello", "auto", "zh-CN")
        self.assertEqual(out, "你好")
        mm_urls = [u for u in urls if "mymemory" in u]
        self.assertTrue(mm_urls)
        for url in mm_urls:
            self.assertNotIn("|auto", url)
            self.assertNotIn("auto|", url)


class FreeWarmUpTest(unittest.TestCase):
    def test_warm_up_probes_channels_once_and_cools_dead_one(self):
        tr = FreeTranslator()
        calls = []
        lock = threading.Lock()

        def fake_urlopen(req, timeout=None):
            with lock:
                calls.append(req.full_url)
            resp = mock.MagicMock()
            if "aidemo.youdao.com" in req.full_url:
                resp.read.return_value = b'{"code":401,"msg":"not login"}'
            else:
                resp.read.return_value = b'[[["ni","hi"]]]'
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        with mock.patch("core.translator.urllib.request.urlopen", side_effect=fake_urlopen):
            tr.warm_up()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and (
                len(calls) < 2 or "youdao" not in tr._channel_cooldown
            ):
                time.sleep(0.01)
            self.assertGreaterEqual(len(calls), 2)
            self.assertIn("youdao", tr._channel_cooldown)
            before = len(calls)
            tr.warm_up()  # 幂等，不再发请求
            time.sleep(0.05)
            self.assertEqual(len(calls), before)


class OcrSpeedGuardTest(unittest.TestCase):
    def test_ocr_passes_real_use_cls_key_and_reuses_rows(self):
        from pathlib import Path

        root = Path(ROOT)
        ocr_src = (root / "core" / "ocr.py").read_text(encoding="utf-8")
        main_src = (root / "main.py").read_text(encoding="utf-8")
        # RapidOCR 实际读 Global.use_cls；旧名 use_angle_cls 会被静默忽略
        self.assertIn('"use_cls": USE_ANGLE_CLS', ocr_src)
        self.assertIn("def text_from_rows", ocr_src)
        # overlay 已有 rows 时不再跑第二遍完整 OCR
        self.assertIn("text_from_rows(rows) if rows else", main_src)
        # 遮罩弹起即预热
        start = main_src.index("def _on_snipping_requested")
        body = main_src[start:start + 600]
        self.assertIn("ocr_engine.preload_async()", body)

    def test_text_from_rows_matches_recognize_image(self):
        try:
            from core.ocr import OCREngine
        except ImportError as exc:
            self.skipTest(f"OCR 依赖不可用: {exc}")

        rows = [
            [[[0, 0], [1, 0], [1, 1], [0, 1]], "  第一行 ", 0.9],
            [[[0, 2], [1, 2], [1, 3], [0, 3]], "   ", 0.1],
            [[[0, 4], [1, 4], [1, 5], [0, 5]], "second", 0.8],
        ]

        class Stub(OCREngine):
            def recognize_boxes(self, pil_image):
                return rows

        self.assertEqual(OCREngine.text_from_rows(rows), "第一行\nsecond")
        self.assertEqual(Stub().recognize_image(object()), "第一行\nsecond")


class AxProcPathTest(unittest.TestCase):
    def test_proc_pidpath_resolves_self_without_subprocess(self):
        if sys.platform != "darwin":
            self.skipTest("macOS only")
        from core import ax_macos

        path = ax_macos._proc_pidpath(os.getpid())
        self.assertTrue(path.startswith("/"), path)
        self.assertEqual(os.path.basename(path), os.path.basename(os.path.realpath(sys.executable)))
        # 回退链路仍保留
        with open(os.path.join(ROOT, "core", "ax_macos.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("def _ps_comm", src)
        self.assertTrue(hasattr(ax_macos, "_ps_comm"))


if __name__ == "__main__":
    unittest.main()
