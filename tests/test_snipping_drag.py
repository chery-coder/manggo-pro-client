# -*- coding: utf-8 -*-
"""截图遮罩「待确认选区拖动 / 缩放」行为测试（2026-11-13 用户反馈）。

需求：画好选区（松开左键进入待确认态）后，选区内整体拖动移动、
角边把手缩放；点击选区外仍是「放弃重框」，确认 / 取消行为不变。

不抓真实屏幕：直接构造 widget 并预置 _pending_rect，
用合成的 QMouseEvent 驱动状态机。offscreen 渲染。
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    from PySide6.QtCore import QEvent, QPoint, QPointF, QRect
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"PySide6 unavailable: {exc}")

_APP = QApplication.instance() or QApplication([])

from ui.snipping import SnippingWidget, _MIN_SELECT_SIZE


def _mouse(widget, kind, x, y):
    types = {
        "press": QEvent.Type.MouseButtonPress,
        "move": QEvent.Type.MouseMove,
        "release": QEvent.Type.MouseButtonRelease,
    }
    ev = QMouseEvent(
        types[kind], QPointF(float(x), float(y)),
        __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.LeftButton,
        __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.LeftButton,
        __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.NoModifier,
    )
    if kind == "press":
        widget.mousePressEvent(ev)
    elif kind == "move":
        widget.mouseMoveEvent(ev)
    else:
        widget.mouseReleaseEvent(ev)


class SnippingDragTest(unittest.TestCase):
    def _widget(self, pending=QRect(100, 100, 200, 100)):
        w = SnippingWidget()
        w.setGeometry(0, 0, 1920, 1080)
        w._pending_rect = QRect(pending)
        return w

    def test_hit_zone_detection(self):
        w = self._widget()
        # 内部 → 整体拖动；四角 / 四边 → 缩放；远处 → 空串（重新框选）
        self.assertEqual(w._hit_zone(QPoint(200, 150)), "move")
        self.assertEqual(w._hit_zone(QPoint(101, 101)), "tl")
        self.assertEqual(w._hit_zone(QPoint(299, 199)), "br")
        self.assertEqual(w._hit_zone(QPoint(300, 150)), "r")
        self.assertEqual(w._hit_zone(QPoint(200, 100)), "t")
        self.assertEqual(w._hit_zone(QPoint(800, 800)), "")

    def test_drag_inside_moves_rect(self):
        w = self._widget()
        _mouse(w, "press", 200, 150)          # 选区内部按下
        self.assertEqual(w._drag_mode, "move")
        _mouse(w, "move", 260, 180)           # 向右下拖 60/30
        _mouse(w, "release", 260, 180)
        self.assertEqual(w._drag_mode, "")
        self.assertEqual(w._pending_rect, QRect(160, 130, 200, 100))
        self.assertFalse(w.is_snipping)       # 不应进入重新框选

    def test_resize_right_edge_grows(self):
        w = self._widget()
        _mouse(w, "press", 300, 150)          # 右边中点按下
        self.assertEqual(w._drag_mode, "r")
        _mouse(w, "move", 360, 150)           # 右缘外扩 60px
        _mouse(w, "release", 360, 150)
        self.assertEqual(w._pending_rect, QRect(100, 100, 260, 100))

    def test_resize_corner_and_min_size(self):
        w = self._widget()
        _mouse(w, "press", 300, 200)          # 右下角按下
        self.assertEqual(w._drag_mode, "br")
        _mouse(w, "move", -200, -200)         # 大幅左上收：越过最小尺寸触发钳制
        _mouse(w, "release", -200, -200)
        rect = w._pending_rect
        # right 下限 = left + _MIN_SELECT_SIZE（QRect 闭区间 → 宽 11），
        # 与旧释放判定 width() > 10 的最小可选宽度一致。
        self.assertEqual(rect.right(), 110)
        self.assertEqual(rect.bottom(), 110)
        self.assertEqual(rect.width(), _MIN_SELECT_SIZE + 1)
        self.assertEqual(rect.height(), _MIN_SELECT_SIZE + 1)
        self.assertEqual(rect, QRect(100, 100, _MIN_SELECT_SIZE + 1, _MIN_SELECT_SIZE + 1))

    def test_move_clamped_to_overlay_bounds(self):
        w = self._widget(pending=QRect(1800, 1000, 100, 60))
        _mouse(w, "press", 1850, 1030)
        _mouse(w, "move", 2600, 1600)         # 远超 1920x1080 遮罩
        _mouse(w, "release", 2600, 1600)
        self.assertEqual(w._pending_rect, QRect(1820, 1020, 100, 60))

    def test_press_outside_still_restarts_drawing(self):
        w = self._widget()
        _mouse(w, "press", 800, 800)          # 选区外按下 = 放弃重框
        self.assertTrue(w.is_snipping)
        self.assertTrue(w._pending_rect.isEmpty())
        self.assertEqual(w._drag_mode, "")

    def test_cancel_resets_drag_state(self):
        w = self._widget()
        _mouse(w, "press", 200, 150)
        w._cancel_snipping()
        self.assertEqual(w._drag_mode, "")
        self.assertTrue(w._pending_rect.isEmpty())


if __name__ == "__main__":
    unittest.main()
