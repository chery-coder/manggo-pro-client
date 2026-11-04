# -*- coding: utf-8 -*-
"""主窗口样式修复的守卫测试（1.0.49，用户实机截图反馈）。

三件事：语言下拉的文字在雅黑下视觉偏高（QComboBox 从共用
规则拆出，上下内边距 9/5 抵消字体度量不对称）；下拉箭头缺失
（主题补 combo_arrow_stylesheet，主窗口追加，设置页同款问题
1.0.14 只补了自己）；交换按钮的 "⇄" 字符雅黑无字形、实机画
成两个点（改 QPainter 现画图标）。
"""
import os
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class ThemeComboTest(unittest.TestCase):
    SRC = _read("ui", "theme.py")

    def test_combo_has_own_rule_with_offset_padding(self):
        # 只查 WINDOW_STYLESHEET 段：SETTINGS_STYLESHEET 是设置页
        # 自己的样式（本次不动），里面仍保留四控件共用规则。
        window_part = self.SRC.split("SETTINGS_STYLESHEET = ")[0]
        self.assertIn("QComboBox {{", window_part)
        self.assertIn("padding: 9px 10px 5px;", window_part)
        self.assertIn("QLineEdit, QSpinBox, QTextEdit {{", window_part)
        self.assertNotIn("QLineEdit, QComboBox, QSpinBox", window_part)

    def test_combo_arrow_helper(self):
        self.assertIn("def combo_arrow_stylesheet()", self.SRC)
        self.assertIn("chevron_down.png", self.SRC)
        self.assertIn("QComboBox::down-arrow", self.SRC)


class MainWindowStyleTest(unittest.TestCase):
    SRC = _read("ui", "main_window.py")

    def test_arrow_stylesheet_applied(self):
        self.assertIn("theme.combo_arrow_stylesheet()", self.SRC)

    def test_swap_button_uses_drawn_icon(self):
        # 按钮构造不再用字形字符（注释里提到该字符不算）
        self.assertNotIn('QPushButton("⇄"', self.SRC)
        self.assertIn("create_swap_icon(theme.SECONDARY)", self.SRC)
        self.assertIn('setToolTip("交换语言")', self.SRC)

    def test_right_panel_gutter(self):
        self.assertIn("r_layout.setContentsMargins(4, 0, 0, 0)", self.SRC)


class IconsTest(unittest.TestCase):
    def test_swap_icon_drawn_not_font(self):
        src = _read("ui", "icons.py")
        self.assertIn("def create_swap_icon(", src)
        self.assertIn("drawLine", src)


if __name__ == "__main__":
    unittest.main()
