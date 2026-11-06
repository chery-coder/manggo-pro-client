# -*- coding: utf-8 -*-
"""P6 剪贴板语言门槛 + 节流（架构 §2.1 N13 / D-9，零 Qt）。

``now`` 由调用方注入，连续复制 10 次表驱动验证不产生卡片风暴。

跑法（仓库根目录）：python tests/test_clipboard_watch.py
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.clipboard_watch import ClipboardThrottle, should_translate

_ENABLED = {"clipboard_watch_enabled": True, "clipboard_throttle_ms": 1200}
_WATCH_SRC = open(os.path.join(ROOT, "core", "clipboard_watch.py"), encoding="utf-8").read()


class ShouldTranslateTest(unittest.TestCase):
    def test_default_is_off(self):
        self.assertFalse(should_translate("今天天气真好", {}, "", 0.0, 100.0))
        self.assertFalse(
            should_translate("今天天气真好", {"clipboard_watch_enabled": False}, "", 0.0, 100.0)
        )

    def test_enabled_supported_text_passes(self):
        self.assertTrue(should_translate("今天天气真好", _ENABLED, "", 0.0, 100.0))
        self.assertTrue(should_translate("Hello world", _ENABLED, "", 0.0, 100.0))
        self.assertTrue(should_translate("これはテストです", _ENABLED, "", 0.0, 100.0))

    def test_language_gate_blocks_before_any_request(self):
        for text in ("", "   ", "123456", "!!!...", "Ελληνικά"):
            with self.subTest(text=text):
                self.assertFalse(should_translate(text, _ENABLED, "", 0.0, 100.0))

    def test_duplicate_text_blocked(self):
        self.assertFalse(
            should_translate("今天天气真好", _ENABLED, "今天天气真好", 0.0, 100.0)
        )

    def test_throttle_interval(self):
        self.assertFalse(should_translate("今天天气真好", _ENABLED, "别的文本", 10.0, 10.5))
        self.assertFalse(should_translate("今天天气真好", _ENABLED, "别的文本", 10.0, 11.19))
        self.assertTrue(should_translate("今天天气真好", _ENABLED, "别的文本", 10.0, 11.5))

    def test_custom_throttle(self):
        config = {"clipboard_watch_enabled": True, "clipboard_throttle_ms": 500}
        self.assertFalse(should_translate("今天天气真好", config, "x", 0.0, 0.49))
        self.assertTrue(should_translate("今天天气真好", config, "x", 0.0, 0.5))

    def test_no_polling_in_core_module(self):
        self.assertNotIn("QTimer", _WATCH_SRC)
        self.assertNotIn("pyperclip", _WATCH_SRC)
        self.assertNotIn("urlopen", _WATCH_SRC)


class ClipboardThrottleTest(unittest.TestCase):
    def test_ten_rapid_copies_do_not_storm(self):
        throttle = ClipboardThrottle(1200)
        accepted = [
            throttle.should_accept(f"今天天气真好 {index}", index * 0.01)
            for index in range(10)
        ]
        self.assertEqual(sum(1 for value in accepted if value), 1)
        self.assertTrue(accepted[0])

    def test_accept_after_interval_and_reset(self):
        throttle = ClipboardThrottle(1000)
        self.assertTrue(throttle.should_accept("中文文本 A", 0.0))
        self.assertFalse(throttle.should_accept("中文文本 B", 0.2))
        self.assertTrue(throttle.should_accept("中文文本 C", 1.2))
        throttle.reset()
        self.assertTrue(throttle.should_accept("中文文本 D", 1.3))

    def test_unsupported_text_never_accepted(self):
        throttle = ClipboardThrottle(0)
        self.assertFalse(throttle.should_accept("12345", 1.0))
        self.assertFalse(throttle.should_accept("", 2.0))


if __name__ == "__main__":
    unittest.main()
