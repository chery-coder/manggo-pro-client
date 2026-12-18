"""守卫：划选抓取路径必须全程有日志（用户实测：失败时控制台空白、
无从分辨授权/投递/剪贴板）。含 AXIsProcessTrusted 的签名声明检查
（ctypes 指针/签名纪律：声明要落在实际使用的句柄上）。"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAIN = (ROOT / "main.py").read_text(encoding="utf-8")
HOOK_MAC = (ROOT / "core" / "hook_macos.py").read_text(encoding="utf-8")
TRAY = (ROOT / "ui" / "tray.py").read_text(encoding="utf-8")


class SelectionLoggingTest(unittest.TestCase):
    def test_mac_selection_logs_start_attempts_and_failure(self):
        self.assertIn("[SELECTION] mac capture start", MAIN)
        self.assertIn("accessibility_trusted", MAIN)
        self.assertIn("[SELECTION] mac capture failed", MAIN)
        self.assertIn("post_ok", MAIN)

    def test_linux_selection_logs_failure(self):
        self.assertIn("[SELECTION] linux capture failed", MAIN)

    def test_ax_trusted_helper_declares_its_signatures(self):
        self.assertIn("AXIsProcessTrusted.argtypes", HOOK_MAC)
        self.assertIn("AXIsProcessTrusted.restype", HOOK_MAC)
        self.assertIn("def is_accessibility_trusted", HOOK_MAC)

    def test_post_key_reports_success(self):
        self.assertIn("return ok", HOOK_MAC)
        self.assertIn("return post_key(keycode, flags=kCGEventFlagMaskCommand)", HOOK_MAC)
        self.assertIn("kCGEventSourceStatePrivate", HOOK_MAC)

    def test_tray_selection_is_async_and_restores_mac_focus(self):
        # 托盘菜单点击「划选文本翻译」必须在后台线程执行，不能阻塞 Qt 主线程，
        # 且 macOS 需先记下弹窗前的前台外部应用并切回焦点再抓选区。
        self.assertIn("self.tray.open_selection_requested.connect(self._on_tray_selection)", MAIN)
        self.assertIn("def _on_tray_selection(self):", MAIN)
        self.assertIn("activate_app_by_pid(", MAIN)
        self.assertIn("change_count()", MAIN)
        self.assertIn("def _remember_external_app(self):", TRAY)
        self.assertIn("def consume_last_external_pid(self)", TRAY)


if __name__ == "__main__":
    unittest.main()
