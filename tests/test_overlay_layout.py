# -*- coding: utf-8 -*-
"""覆盖层布局纯函数：行合并 / 字号 / 换行 / DPI / 多屏（架构 §3.4 / NFR-4）。

固定坐标表驱动，覆盖 100% / 150% / 200% 缩放与多屏原点偏移；
``wrap_text`` 用注入的 ``measure``，不 import Qt。

跑法（仓库根目录）：python tests/test_overlay_layout.py
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import overlay_layout as layout

LAYOUT_SRC = open(os.path.join(ROOT, "core", "overlay_layout.py"), encoding="utf-8").read()


def _row(x: float, y: float, width: float, height: float, text: str, score: float = 0.9):
    """构造一条 ``[box, text, score]`` OCR 行。"""
    box = [[x, y], [x + width, y], [x + width, y + height], [x, y + height]]
    return (box, text, score)


class MergeLinesTest(unittest.TestCase):
    def test_close_lines_merge_and_far_lines_split(self):
        rows = [
            _row(0, 0, 100, 20, "line one"),
            _row(2, 25, 100, 20, "line two"),       # 间距 5 < 1.5×20，左差 2
            _row(0, 100, 100, 20, "line three"),    # 间距 55，另起一段
        ]
        paragraphs = layout.merge_lines(rows)
        self.assertEqual(len(paragraphs), 2)
        self.assertEqual(paragraphs[0]["text"], "line one line two")
        self.assertEqual(paragraphs[1]["text"], "line three")
        self.assertEqual(len(paragraphs[0]["rows"]), 2)
        self.assertEqual(
            paragraphs[0]["box"], [[0, 0], [102, 0], [102, 45], [0, 45]]
        )
        self.assertAlmostEqual(paragraphs[0]["score"], 0.9, places=5)

    def test_left_tolerance_splits_paragraph(self):
        rows = [
            _row(0, 0, 100, 20, "left"),
            _row(50, 25, 100, 20, "indented"),  # 左差 50 > 12
        ]
        self.assertEqual(len(layout.merge_lines(rows)), 2)

    def test_gap_ratio_splits_paragraph(self):
        rows = [
            _row(0, 0, 100, 20, "first"),
            _row(0, 100, 100, 20, "second"),  # 间距 80 > 1.5×20
        ]
        self.assertEqual(len(layout.merge_lines(rows)), 2)

    def test_empty_and_unsorted_input(self):
        self.assertEqual(layout.merge_lines([]), [])
        rows = [_row(0, 100, 50, 10, "bottom"), _row(0, 0, 50, 10, "top")]
        result = layout.merge_lines(rows)
        self.assertEqual([p["text"] for p in result], ["top", "bottom"])


class FontAndWrapTest(unittest.TestCase):
    def test_estimate_font_size_clamped(self):
        self.assertEqual(layout.estimate_font_size(20), 16)
        self.assertEqual(layout.estimate_font_size(2), 10)     # 下限
        self.assertEqual(layout.estimate_font_size(1000), 48)  # 上限
        self.assertEqual(layout.estimate_font_size(0), 10)
        self.assertEqual(layout.estimate_font_size(40, min_px=12, max_px=20), 20)

    def test_wrap_text_with_injected_measure(self):
        measure = lambda text: float(len(text))
        self.assertEqual(layout.wrap_text("hello world", 5, measure), ["hello", "world"])
        self.assertEqual(layout.wrap_text("中文测试", 2, measure), ["中文", "测试"])
        self.assertEqual(layout.wrap_text("", 5, measure), [])
        self.assertEqual(layout.wrap_text("abc", 0, measure), ["abc"])
        self.assertTrue(all(measure(line) <= 3 for line in layout.wrap_text("abcdefgh", 3, measure)))

    def test_no_qt_import(self):
        self.assertNotIn("from PySide6", LAYOUT_SRC)
        self.assertNotIn("import PySide6", LAYOUT_SRC)
        self.assertNotIn("PySide6.Qt", LAYOUT_SRC)


class DprAndScreenRectTest(unittest.TestCase):
    def test_to_device_rect_100_150_200_percent(self):
        rect = (100, 50, 200, 100)
        self.assertEqual(layout.to_device_rect(rect, 1.0), (100, 50, 200, 100))
        self.assertEqual(layout.to_device_rect(rect, 1.5), (150, 75, 300, 150))
        self.assertEqual(layout.to_device_rect(rect, 2.0), (200, 100, 400, 200))
        # 非法 dpr 退化为 1.0，不抛异常。
        self.assertEqual(layout.to_device_rect(rect, 0), rect)

    def test_box_to_screen_rect_all_scales_and_multi_monitor(self):
        box = [[0, 0], [100, 0], [100, 20], [0, 20]]
        self.assertEqual(
            layout.box_to_screen_rect(box, (10, 20), 1.0), (10.0, 20.0, 100.0, 20.0)
        )
        self.assertEqual(
            layout.box_to_screen_rect(box, (10, 20), 1.5),
            (10.0, 20.0, 100 / 1.5, 20 / 1.5),
        )
        self.assertEqual(
            layout.box_to_screen_rect(box, (10, 20), 2.0), (10.0, 20.0, 50.0, 10.0)
        )
        # 第二块屏原点偏移 (1920, 0)。
        self.assertEqual(
            layout.box_to_screen_rect(box, (10, 20), 2.0, (1920, 0)),
            (1930.0, 20.0, 50.0, 10.0),
        )
        # 框本身带偏移时也正确。
        moved = [[50, 30], [150, 30], [150, 50], [50, 50]]
        self.assertEqual(
            layout.box_to_screen_rect(moved, (0, 0), 2.0, (1920, 100)),
            (1945.0, 115.0, 50.0, 10.0),
        )

    def test_empty_box_is_safe(self):
        self.assertEqual(layout.box_to_screen_rect([], (0, 0), 1.0), (0.0, 0.0, 0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
