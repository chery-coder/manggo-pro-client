# -*- coding: utf-8 -*-
"""iOS 拼音引擎回归（连拼 / 补全 / 容错 / 简拼 / 云端保守合并）。

实现位于 ``mobile/ios/ManggoKeyboard/PinyinEngine.swift`` + ``PinyinLexicon.swift``。
这里在 macOS + 有 swiftc 时直接编译并运行 ``tools/ios-pinyin/main.swift``；
其他平台（CI Linux 等）自动跳过，不阻塞跨平台测试集。

单独跑：python tests/test_ios_pinyin_engine.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYBOARD_DIR = os.path.join(ROOT, "mobile", "ios", "ManggoKeyboard")


class IosPinyinEngineTest(unittest.TestCase):
    def test_lexicon_and_project_wiring(self):
        """PinyinLexicon.swift 必须被加入 ManggoKeyboard target 的 Sources。"""
        pbx_path = os.path.join(ROOT, "mobile", "ios", "Runner.xcodeproj", "project.pbxproj")
        with open(pbx_path, encoding="utf-8") as f:
            pbx = f.read()
        self.assertIn("PinyinLexicon.swift in Sources", pbx)
        self.assertIn("AB0000000000000000000015", pbx)
        lex = os.path.join(KEYBOARD_DIR, "PinyinLexicon.swift")
        self.assertTrue(os.path.isfile(lex))
        with open(lex, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('static let charLexicon = """', text)
        self.assertIn('static let wordLexicon = """', text)
        # 口语高频词必须在词表里（防止重新生成词库时回退到新闻语料权重）
        self.assertIn("ni'hao 你好 ", text)
        self.assertIn("jin'tian 今天 ", text)

    def test_engine_behavior(self):
        """编译并运行 Swift 引擎测试；无 swiftc 的平台跳过。"""
        if sys.platform != "darwin" or shutil.which("swiftc") is None:
            self.skipTest("需要 macOS + swiftc 才能运行 iOS 拼音引擎测试")
        tmpdir = tempfile.mkdtemp(prefix="manggo-pinyin-test-")
        try:
            binary = os.path.join(tmpdir, "pinyin_engine_tests")
            sources = [
                os.path.join(KEYBOARD_DIR, "PinyinEngine.swift"),
                os.path.join(KEYBOARD_DIR, "PinyinLexicon.swift"),
                os.path.join(ROOT, "tools", "ios-pinyin", "main.swift"),
            ]
            build = subprocess.run(
                ["swiftc", "-O"] + sources + ["-o", binary],
                capture_output=True, text=True, timeout=180,
            )
            self.assertEqual(build.returncode, 0, msg=build.stderr[-2000:])
            run = subprocess.run([binary], capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, msg=(run.stdout + run.stderr)[-3000:])
            self.assertIn("ALL TESTS PASSED", run.stdout)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
