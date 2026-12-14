# -*- coding: utf-8 -*-
"""划词卡片「译文弹出后失焦自动隐藏」行为测试（2026-11-13 用户反馈）。

需求：划词翻译卡片弹出完整译文后，用户点击窗口外其他地方（窗口失活）
应自动收起，不再要求手动关闭；与主工作台 7720d70 同款语义。

零真实数据库写入：display() 里的 db.add_record 全程 mock。
offscreen 渲染，无窗口闪出。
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

from ui.float_window import FloatResultWindow


def _deactivate(win):
    win.changeEvent(QEvent(QEvent.Type.WindowDeactivate))


class FloatAutoHideTest(unittest.TestCase):
    def _display(self, win):
        """走真实 display()：完整译文弹出 + 历史写入（mock 掉 db）。"""
        with mock.patch("ui.float_window.db") as mock_db:
            win.display("划词翻译", "Hello world", "你好，世界")
        mock_db.add_record.assert_called_once()

    def test_hide_on_deactivate_after_result(self):
        win = FloatResultWindow()
        self._display(win)
        win.show()
        self.assertFalse(win.isHidden())
        self.assertTrue(win._auto_hide_after_result)

        # 失去焦点（窗口失活）→ 自动隐藏，标志复位
        _deactivate(win)
        self.assertTrue(win.isHidden())
        self.assertFalse(win._auto_hide_after_result)

    def test_no_hide_without_displayed_result(self):
        win = FloatResultWindow()
        win.show()
        # 没有弹出过译文（例如手动 show）：失焦不隐藏
        _deactivate(win)
        self.assertFalse(win.isHidden())

    def test_each_display_rearms_flag(self):
        win = FloatResultWindow()
        self._display(win)
        win.show()
        _deactivate(win)
        self.assertTrue(win.isHidden())

        # 下一次划词再次弹出：本轮结果重新武装自动隐藏
        self._display(win)
        win.show()
        self.assertFalse(win.isHidden())
        self.assertTrue(win._auto_hide_after_result)
        _deactivate(win)
        self.assertTrue(win.isHidden())

    def test_popup_open_does_not_hide(self):
        win = FloatResultWindow()
        self._display(win)
        win.show()
        # 语速下拉等 Qt 弹出层打开时抢焦点不算「点到别处」，不隐藏
        with mock.patch("ui.float_window.QApplication") as mock_app:
            mock_app.activePopupWidget.return_value = object()
            _deactivate(win)
        self.assertFalse(win.isHidden())
        # 标志保持武装：弹出层关闭后的真正失活仍会隐藏
        _deactivate(win)
        self.assertTrue(win.isHidden())


if __name__ == "__main__":
    unittest.main()
