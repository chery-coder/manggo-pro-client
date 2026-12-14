# -*- coding: utf-8 -*-
"""主工作台「翻译完成后失焦自动隐藏」行为测试（2026-11-12 用户反馈）。

需求：工作台完成一次翻译后，窗口失去焦点应自动隐藏（托盘收起），
不再要求手动关闭；用户开始改写原文或重新点翻译时不隐藏。

零真实数据库写入：db.add_record 全程 mock。offscreen 渲染，无窗口闪出。
"""
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"PySide6 unavailable: {exc}")

_APP = QApplication.instance() or QApplication([])

from core.database import db
from ui.main_window import MainWindow


class WorkbenchAutoHideTest(unittest.TestCase):
    def _window(self):
        return MainWindow(mock.MagicMock())

    def _finish_translation(self, win):
        """走真实的完成回调：成功译文 + 历史写入（mock 掉 db）。"""
        with mock.patch("ui.main_window.db") as mock_db:
            win._on_translate_done(
                {"ok": True, "text": "Hello world", "result": "你好，世界"}
            )
        mock_db.add_record.assert_called_once()

    def test_hide_on_deactivate_after_result(self):
        win = self._window()
        win.show()
        self.assertFalse(win.isHidden())

        self._finish_translation(win)
        self.assertTrue(win._auto_hide_after_result)

        # 失去焦点（窗口失活）→ 自动隐藏，标志复位
        win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))
        self.assertTrue(win.isHidden())
        self.assertFalse(win._auto_hide_after_result)

    def test_no_hide_before_result_or_on_failure(self):
        win = self._window()
        win.show()

        # 翻译中 / 失败：失焦不隐藏
        win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))
        self.assertFalse(win.isHidden())

        with mock.patch("ui.main_window.db"):
            win._on_translate_done({"ok": False, "error": "boom"})
        self.assertFalse(win._auto_hide_after_result)
        win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))
        self.assertFalse(win.isHidden())

    def test_reactivate_then_deactivate_stays_open(self):
        win = self._window()
        self._finish_translation(win)
        win.show()
        win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))
        self.assertTrue(win.isHidden())

        # 用户主动重新呼出：这次的失活不再隐藏（一次翻译只自动隐藏一次）
        win.show()
        win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))
        self.assertFalse(win.isHidden())

    def test_editing_source_disables_auto_hide(self):
        win = self._window()
        self._finish_translation(win)
        self.assertTrue(win._auto_hide_after_result)

        # 用户开始改写原文 = 新一轮工作，失焦不隐藏
        win.txt_source.setPlainText("new source text")
        self.assertFalse(win._auto_hide_after_result)
        win.show()
        win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))
        self.assertFalse(win.isHidden())


if __name__ == "__main__":
    unittest.main()
