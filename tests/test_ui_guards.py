# -*- coding: utf-8 -*-
"""T04 UI 主线接线的零 Qt 源码守卫（标准库 unittest，不 import 任何 UI 模块）。

沙箱里没有可用的 Qt 显示环境，因此沿用 ``test_main_window_style.py`` 的
``_read(*parts)`` 文本断言体例，钉死「扩功能不许推倒旧资产」的几条底线：
旧按钮实例名 / 精确方法签名、语言下拉前 3 项与业务映射、截图几何复用、
历史双栏视图、ocr_display 默认值、剪贴板隐私说明、P6 默认关闭。
"""
import os
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class FloatWindowGuardTest(unittest.TestCase):
    SRC = _read("ui", "float_window.py")

    def test_old_button_instances_kept(self):
        for name in ("self.btn_speak_src", "self.btn_copy_src",
                     "self.btn_speak_tgt", "self.btn_copy_tgt", "self.btn_star"):
            self.assertIn(name, self.SRC)

    def test_exact_method_signatures_kept(self):
        self.assertIn("def _flash_button(self, btn, text, ms=1200)", self.SRC)
        self.assertIn("def _on_copy(self, btn, text)", self.SRC)
        self.assertIn("def _on_speak(self, btn, text)", self.SRC)
        self.assertIn("on_done=lambda: self._speak_done.emit()", self.SRC)

    def test_new_features_present(self):
        for token in ("self.cmb_rate", "self.btn_replay", "self.btn_word_card",
                      "self.btn_polish_diff", "来自缓存", "术语未命中",
                      "def append_delta(", "def show_polish_diff("):
            self.assertIn(token, self.SRC)


class MainWindowGuardTest(unittest.TestCase):
    SRC = _read("ui", "main_window.py")

    def test_first_three_items_unchanged(self):
        self.assertIn(
            'self.cmb_src.addItems(["自动检测", "中文 (简体)", "英语 (English)"])',
            self.SRC,
        )
        self.assertIn(
            'self.cmb_tgt.addItems(["自动检测 (目标)", "英语 (English)", "中文 (简体)"])',
            self.SRC,
        )

    def test_first_three_map_entries_unchanged(self):
        self.assertIn('_SRC_MAP = {0: "auto", 1: "zh-CN", 2: "en"', self.SRC)
        self.assertIn('_TGT_MAP = {0: "auto", 1: "en", 2: "zh-CN"', self.SRC)

    def test_extra_languages_and_new_features(self):
        for code in ('"ja"', '"ko"', '"fr"', '"de"', '"es"', '"ru"'):
            self.assertIn(code, self.SRC)
        for token in ("self.btn_polish_mode", "word_diff", "def _on_word_picked("):
            self.assertIn(token, self.SRC)

    def test_business_method_names_kept(self):
        for name in ("def do_translate(self)", "def _on_translate_done(self, payload)",
                     "def keyPressEvent(self, event)", "def _swap_lang(self)",
                     "def set_hotkeys(self, hotkeys)"):
            self.assertIn(name, self.SRC)


class SnippingGuardTest(unittest.TestCase):
    SRC = _read("ui", "snipping.py")

    def test_device_rect_and_geometry_signal(self):
        self.assertIn("def _to_device_rect(", self.SRC)
        self.assertIn("to_device_rect(", self.SRC)
        self.assertIn("screenshot_geometry = Signal(object)", self.SRC)
        self.assertIn("ScreenGeometry(", self.SRC)
        self.assertIn("self.screenshot_captured.emit(pil_img)", self.SRC)


class HistoryGuardTest(unittest.TestCase):
    SRC = _read("ui", "history_window.py")

    def test_dual_pane_and_data_source_not_rewritten(self):
        self.assertIn("def refresh_data(self)", self.SRC)
        self.assertIn("db.list_records(", self.SRC)
        self.assertIn("QSplitter", self.SRC)


class SettingsGuardTest(unittest.TestCase):
    SRC = _read("ui", "settings_window.py")

    def test_ocr_display_defaults_to_card(self):
        self.assertIn('"ocr_display": "card"', self.SRC)
        self.assertIn('"clipboard_watch_enabled": False', self.SRC)

    def test_clipboard_privacy_notice_present(self):
        self.assertIn("隐私说明", self.SRC)
        self.assertIn("不会进行任何剪贴板轮询", self.SRC)

    def test_templates_come_from_core_single_source(self):
        # T05：core.styles 是**唯一**数据源，设置页只留 import 别名，
        # 不再保留任何字典字面量镜像（PRD A12 / NFR-9）。
        # 波 1 的 AST 守卫已同步改为读 core/styles.py，无需第二份文案。
        self.assertIn("from core.styles import PROMPT_TEMPLATES", self.SRC)
        self.assertIn("PROMPT_MIGRATION as _PROMPT_MIGRATION", self.SRC)
        self.assertIn("PROMPT_TEMPLATES.get(tpl_name)", self.SRC)
        self.assertIn("if old_prompt in _PROMPT_MIGRATION:", self.SRC)
        self.assertNotIn("PROMPT_TEMPLATES = {", self.SRC)
        self.assertNotIn("_PROMPT_MIGRATION = {", self.SRC)

    def test_19_keys_still_written_literally(self):
        for key in ("default_target_lang", "english_action", "style_process_map",
                    "glossary_case_sensitive", "cache_enabled", "ocr_display",
                    "clipboard_watch_enabled", "tts_rate", "review_stages"):
            self.assertIn(f'"{key}"', self.SRC)


class MainEntryGuardTest(unittest.TestCase):
    SRC = _read("main.py")

    def test_p6_polling_is_guarded(self):
        self.assertIn("should_translate(", self.SRC)
        self.assertIn("QTimer", self.SRC)
        self.assertIn("clipboard_watch_enabled", self.SRC)
        self.assertIn("def _sync_clipboard_watch(", self.SRC)

    def test_ocr_display_routes_both_ways(self):
        self.assertIn('ocr_display', self.SRC)
        self.assertIn("recognize_boxes", self.SRC)
        self.assertIn("overlay_layout.merge_lines", self.SRC)

    def test_t03_inplace_wiring_untouched(self):
        self.assertIn("def _inplace_translate(self, text: str, process_name: str = \"\")", self.SRC)
        self.assertEqual(self.SRC.count("translate_func=self._inplace_translate"), 3)
