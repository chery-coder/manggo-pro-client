# -*- coding: utf-8 -*-
"""8 语言表 / 通道码的纯函数表驱动单测（架构 §3.1，零 Qt）。

跑法（仓库根目录）：python tests/test_languages.py
"""
import os
import sys
import unittest
from dataclasses import FrozenInstanceError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import languages


class LanguageTableTest(unittest.TestCase):
    def test_eight_languages_in_frozen_order(self):
        self.assertEqual(len(languages.LANGUAGES), 8)
        self.assertEqual(
            languages.all_codes(),
            ["zh-CN", "en", "ja", "ko", "fr", "de", "es", "ru"],
        )
        self.assertEqual(len(languages.display_names()), 8)
        self.assertEqual(languages.display_names()[0], "中文 (简体)")
        self.assertEqual(languages.display_names()[2], "日本語")

    def test_by_code_known_and_unknown(self):
        zh = languages.by_code("zh-CN")
        self.assertIsNotNone(zh)
        self.assertEqual(zh.name_zh, "中文 (简体)")
        self.assertEqual(zh.prompt_name, "Simplified Chinese")
        self.assertIsNone(zh.youdao)
        self.assertIsNone(languages.by_code("auto"))
        self.assertIsNone(languages.by_code("und"))
        self.assertIsNone(languages.by_code("not-a-language"))

    def test_channel_codes(self):
        self.assertEqual(languages.channel_code("zh-CN", "google"), "zh-CN")
        self.assertEqual(languages.channel_code("zh-CN", "mymemory"), "zh")
        self.assertEqual(languages.channel_code("ja", "mymemory"), "ja")
        self.assertEqual(languages.channel_code("ko", "google"), "ko")
        # 有道 Auto→Auto 无法指定方向，一律 None（D-4）。
        for code in languages.all_codes():
            self.assertIsNone(languages.channel_code(code, "youdao"))
        self.assertEqual(languages.channel_code("auto", "google"), "auto")
        self.assertIsNone(languages.channel_code("auto", "youdao"))
        self.assertIsNone(languages.channel_code("und", "google"))
        self.assertIsNone(languages.channel_code("en", "unknown-channel"))

    def test_prompt_tts_ocr_helpers(self):
        self.assertEqual(languages.prompt_name("ja"), "Japanese")
        self.assertEqual(languages.prompt_name("zh-CN"), "Simplified Chinese")
        self.assertEqual(languages.prompt_name("fr"), "French")
        self.assertEqual(languages.prompt_name("ru"), "Russian")
        self.assertEqual(languages.tts_code("en"), "en")
        self.assertEqual(languages.tts_code("de"), "de")
        self.assertEqual(languages.ocr_model_key("ja"), "ja")
        self.assertEqual(languages.ocr_model_key("ko"), "ko")
        self.assertEqual(languages.ocr_model_key("fr"), "zh_en")
        # 未知语言回落到默认中英模型（老用户零感知）。
        self.assertEqual(languages.ocr_model_key("und"), "zh_en")

    def test_has_spaces(self):
        self.assertFalse(languages.has_spaces("zh-CN"))
        self.assertFalse(languages.has_spaces("ja"))
        self.assertTrue(languages.has_spaces("en"))
        self.assertTrue(languages.has_spaces("ko"))
        self.assertTrue(languages.has_spaces("fr"))

    def test_language_entry_is_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            languages.LANGUAGES[0].code = "xx"


if __name__ == "__main__":
    unittest.main()
