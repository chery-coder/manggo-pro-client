# -*- coding: utf-8 -*-
"""悬浮翻译窗按钮反馈的守卫测试（源码级：沙箱无 Qt）。

用户实测“按钮都没触发反馈”：小按钮样式缺 :hover/:pressed、
复制静默、朗读无状态。守卫：主题小按钮带按压态；TTS 有在播
状态与完成回调；悬浮窗四个按钮都接了带反馈的处理函数。
"""
import os
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class ThemePressedStateTest(unittest.TestCase):
    def test_small_action_has_hover_and_pressed(self):
        theme = _read("ui", "theme.py")
        body = theme.split("def small_action_stylesheet")[1].split("def ")[0]
        self.assertIn("QPushButton:hover", body)
        self.assertIn("QPushButton:pressed", body)


class TtsStateTest(unittest.TestCase):
    def test_speak_callback_and_counter(self):
        tts = _read("core", "tts.py")
        self.assertIn("def speak(self, text: str", tts)
        self.assertIn("lang=None", tts)
        self.assertIn("rate=None", tts)
        self.assertIn("def is_speaking(self)", tts)
        self.assertIn("def _speak_locked(self, text: str)", tts)


class FloatFeedbackTest(unittest.TestCase):
    SRC = _read("ui", "float_window.py")

    def test_buttons_are_attributes_with_feedback_handlers(self):
        for name in ("self.btn_speak_src", "self.btn_copy_src",
                     "self.btn_speak_tgt", "self.btn_copy_tgt"):
            self.assertIn(name, self.SRC)
        self.assertIn("def _on_copy(self, btn, text)", self.SRC)
        self.assertIn("def _on_speak(self, btn, text)", self.SRC)
        self.assertIn("def _flash_button(self, btn, text, ms=1200)", self.SRC)

    def test_feedback_texts_and_signal(self):
        self.assertIn("已复制 ✓", self.SRC)
        self.assertIn("朗读中…", self.SRC)
        self.assertIn("_speak_done = Signal()", self.SRC)
        self.assertIn("on_done=lambda: self._speak_done.emit()", self.SRC)


if __name__ == "__main__":
    unittest.main()
