# -*- coding: utf-8 -*-
"""守卫：标题栏窗口控制按钮按平台分侧（Windows 右侧 / macOS 左侧）。

用户实测 Windows 上仍是 macOS 的左三圆点布局。本测试做源码级守卫：
平台判定、Windows 右置布局、最大化符号切换、macOS 分支不被删、
以及三个窗口动作的原语义（close 只隐藏 / 最小化 / 最大化还原）。
"""
import pathlib
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "ui" / "title_bar.py"


class TitleBarPlatformTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = SRC.read_text(encoding="utf-8")

    def test_platform_switch_and_windows_right_layout(self):
        self.assertIn("from core.platform import IS_WINDOWS", self.src)
        self.assertIn("self._win_style: bool = IS_WINDOWS", self.src)
        # 从右缘往左排：close 最右，从左到右为 最小化 / 最大化 / 关闭
        self.assertIn("ctrl_right = width", self.src)
        self.assertIn("for button in reversed(self._ctrl_buttons):", self.src)
        self.assertIn("_WIN_BTN_W = 46", self.src)
        self.assertIn("QPushButton#WinBtnClose:hover", self.src)
        self.assertIn("right = ctrl_right - 8", self.src)

    def test_macos_dots_branch_preserved(self):
        self.assertIn('self._make_dot("TitleDotClose"', self.src)
        self.assertIn('self._make_dot("TitleDotMin"', self.src)
        self.assertIn('self._make_dot("TitleDotMax"', self.src)
        self.assertIn("if self._win_style:", self.src)

    def test_window_actions_semantics_unchanged(self):
        # 红点/关闭键只 close() 隐藏窗口，绝不 QApplication.quit()
        self.assertIn("win.close()", self.src)
        self.assertIn("self.closed.emit()", self.src)
        self.assertIn("win.showMinimized()", self.src)
        self.assertIn("self.minimized.emit()", self.src)
        self.assertIn("win.showMaximized()", self.src)
        self.assertIn("self.maximizeToggled.emit(maximized)", self.src)

    def test_maximize_glyph_toggles(self):
        self.assertIn(
            'self._btn_max.set_kind("restore" if maximized else "maximize")',
            self.src,
        )
        self.assertIn("self._refresh_max_glyph(maximized)", self.src)


if __name__ == "__main__":
    unittest.main()
