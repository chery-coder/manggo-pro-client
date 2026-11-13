# -*- coding: utf-8 -*-
"""静默更新的守卫测试（1.0.47）：后台备包 + 一键静默安装。

备包往返用打桩的 download_and_verify（不联网）；脚本生成器是
纯函数直接断言关键片段；设置窗口/弹窗只做源码级守卫。
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import updater


class PrepareRoundTripTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from unittest import mock

        self.tmp = tempfile.mkdtemp(prefix="upd-test-")
        self._orig_cache = updater.update_cache_dir
        self._orig_dl = updater.download_and_verify
        updater.update_cache_dir = lambda: self.tmp
        # 这条用例走的是 Linux 的 deb 备包路径；在 Windows 上跑测试时
        # select_asset 只会找 Windows 包，必须把平台钉成 linux，
        # 否则测的就不是它想测的东西了。
        self._platform = mock.patch.object(sys, "platform", "linux")
        self._platform.start()

        def fake_dl(url, dest, tag, progress_cb=None, download_base=None):
            with open(dest, "wb") as f:
                f.write(b"fake-package-bytes")
            return dest

        updater.download_and_verify = fake_dl

    def tearDown(self):
        updater.update_cache_dir = self._orig_cache
        updater.download_and_verify = self._orig_dl
        self._platform.stop()

    def _release(self, version="9.9.9"):
        return {
            "version": version,
            "tag": f"v{version}",
            "body": "notes",
            "assets": [
                {
                    "name": f"manggo-pro-client_{version}_amd64.deb",
                    "url": "https://example.invalid/pkg.deb",
                }
            ],
        }

    def test_prepare_read_verify_discard(self):
        meta = updater.prepare_update(self._release())
        self.assertEqual(meta["kind"], "linux_deb")
        self.assertTrue(os.path.isfile(meta["path"]))
        meta_file = os.path.join(self.tmp, "9.9.9", "meta.json")
        self.assertTrue(os.path.isfile(meta_file))
        # 幂等：再备一次同版本直接返回（download 不应被重复调用；
        # 这里靠 path 不变 + 无异常间接验证）
        self.assertEqual(updater.prepare_update(self._release())["path"], meta["path"])
        self.assertEqual(updater.read_prepared()["version"], "9.9.9")
        self.assertTrue(updater.verify_prepared(meta))
        # 篡改包文件 → 复验必须失败
        with open(meta["path"], "ab") as f:
            f.write(b"x")
        self.assertFalse(updater.verify_prepared(meta))
        updater.discard_prepared(meta)
        self.assertIsNone(updater.read_prepared())

    def test_read_prepared_skips_corrupt(self):
        bad = os.path.join(self.tmp, "1.2.3")
        os.makedirs(bad)
        with open(os.path.join(bad, "meta.json"), "w") as f:
            f.write("{not json")
        self.assertIsNone(updater.read_prepared())


class ScriptBuilderTest(unittest.TestCase):
    def test_windows_setup_script(self):
        ps = updater.build_windows_setup_script(
            42, "C:\\a\\Setup.exe", "C:\\a\\App.exe",
            "C:\\a\\setup-install.log", "C:\\a\\install-status.txt",
        )
        self.assertIn("Wait-Process -Id 42", ps)
        self.assertIn("/VERYSILENT", ps)
        self.assertIn("Start-Process -FilePath 'C:\\a\\App.exe'", ps)

    def test_windows_setup_script_harden(self):
        """静默安装失败排查加固（互斥竞争/零日志）：关键片段守卫。"""
        ps = updater.build_windows_setup_script(
            42, "C:\\a\\Setup.exe", "C:\\a\\App.exe",
            "C:\\a\\setup-install.log", "C:\\a\\install-status.txt",
        )
        # 安装器日志落盘（/LOG=），失败不再是零日志
        self.assertIn("/LOG=", ps)
        self.assertIn("C:\\a\\setup-install.log", ps)
        # 先等可能还活着的前一个 Setup 实例退出，防 Inno 全局互斥静默退出
        self.assertIn("ManggoProClient-Setup", ps)
        self.assertIn("Wait-Process -Timeout 600", ps)
        # 最终 ExitCode 落盘，安装结果可查
        self.assertIn("Set-Content", ps)
        self.assertIn("C:\\a\\install-status.txt", ps)
        # ExitCode 非 0 时歇 5 秒重试一次
        self.assertIn("ExitCode -ne 0", ps)
        self.assertIn("Start-Sleep -Seconds 5", ps)
        # 最后一行仍是无条件重开应用（成败都要把应用拉回来）
        last = ps.strip().splitlines()[-1]
        self.assertEqual(last, "Start-Process -FilePath 'C:\\a\\App.exe'")

    def test_windows_setup_script_quoted_log_path(self):
        r"""/LOG= 项必须自带内层双引号：PS 5.1 的 Start-Process
        -ArgumentList 只按空格拼接、不给含空格的项自动加引号，
        C:\Program Files 这类安装目录下日志路径会被裂成两个参数。"""
        log_path = "C:\\Program Files\\Manggo Pro\\updates\\setup-install.log"
        ps = updater.build_windows_setup_script(
            42, "C:\\a\\Setup.exe", "C:\\a\\App.exe",
            log_path, "C:\\a\\install-status.txt",
        )
        # 该参数项以 "/LOG= 开头、以 " 结尾（内层双引号随项传入）
        self.assertIn('"/LOG=' + log_path + '"', ps)

    def test_windows_portable_script(self):
        ps = updater.build_windows_portable_script(
            42, "C:\\cache\\staged", "D:\\port", "D:\\port\\ManggoProClient.exe"
        )
        self.assertIn("robocopy", ps)
        self.assertIn("/E", ps)

    def test_linux_script(self):
        sh = updater.build_linux_install_script(42, "/tmp/x.deb", "/opt/app", "/tmp/l.log")
        self.assertIn("pkexec dpkg -i", sh)
        self.assertIn("PID=42", sh)

    def test_portable_staged_root(self):
        import tempfile

        root = tempfile.mkdtemp()
        inner = os.path.join(root, "ManggoProClient")
        os.makedirs(inner)
        with open(os.path.join(inner, "ManggoProClient.exe"), "wb") as f:
            f.write(b"")
        self.assertEqual(updater._portable_staged_root(root), inner)
        self.assertEqual(updater._portable_staged_root(inner), inner)


class FlowSourceTest(unittest.TestCase):
    SETTINGS = open(
        os.path.join(os.path.dirname(__file__), "..", "ui", "settings_window.py"),
        encoding="utf-8",
    ).read()
    DIALOG = open(
        os.path.join(os.path.dirname(__file__), "..", "ui", "update_dialog.py"),
        encoding="utf-8",
    ).read()

    def test_silent_flow_wired(self):
        for needle in (
            "def _auto_check_update",
            'self._start_update_worker("prepare"',
            "def _install_prepared",
            "update_deferred_version",
            "updater.verify_prepared(meta)",
        ):
            self.assertIn(needle, self.SETTINGS)

    def test_old_two_step_flow_gone(self):
        self.assertNotIn("_handle_downloaded", self.SETTINGS)
        self.assertNotIn("_handle_mac_self_update", self.SETTINGS)
        self.assertNotIn("退出并安装", self.SETTINGS)
        self.assertNotIn("退出并更新", self.SETTINGS)

    def test_dialog_prepared_line(self):
        self.assertIn("prepared=False", self.DIALOG)
        self.assertIn("更新包已下载完成", self.DIALOG)


if __name__ == "__main__":
    unittest.main()
