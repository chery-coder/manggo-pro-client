"""守卫：截图遮罩不得进操作系统原生全屏（macOS 会新建 Space 导致关闭后黑屏，
Windows 双屏会被锚定收缩到单屏）；统一使用 Qt.WindowNoState + 虚拟桌面几何覆盖。"""
import pathlib
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "ui" / "snipping.py"


class SnippingMacFullscreenTest(unittest.TestCase):
    def test_mac_branch_avoids_native_fullscreen(self):
        src = SRC.read_text(encoding="utf-8")
        self.assertIn("self.setWindowState(Qt.WindowNoState)", src)
        self.assertNotIn("setWindowState(Qt.WindowFullScreen)", src)
        self.assertNotIn("showFullScreen()", src)


if __name__ == "__main__":
    unittest.main()
