# -*- coding: utf-8 -*-
"""P0 修复回归守卫（零 Qt / 零 GUI 依赖，源码 AST + 静态契约）。

覆盖：
1. ui/snipping.py 必须导入 IS_WINDOWS，消除 start_snipping 的 NameError；
2. 模型下载放进 QThread，不在 Qt 主线程同步调用 mgr.download；
3. _save_and_apply 保留运行时配置键（update_deferred_version / model_sha256）；
4. iOS 键盘 touchView 只覆盖按键区，不遮挡顶栏候选词/剪贴板栏。
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _func(src, name):
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"未找到函数 {name}")


class SnippingImportTest(unittest.TestCase):
    def test_is_windows_imported(self):
        src = _read("ui/snipping.py")
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "core.platform":
                imported.update(a.name for a in node.names)
        self.assertIn("IS_WINDOWS", imported)
        self.assertIn("IS_MAC", imported)
        self.assertIn("if IS_WINDOWS:", src)


class SettingsThreadAndConfigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = _read("ui/settings_window.py")
        cls.tree = ast.parse(cls.src)

    def _class(self, name):
        for node in self.tree.body:
            if isinstance(node, ast.ClassDef) and node.name == name:
                return node
        raise AssertionError(f"未找到类 {name}")

    def test_model_download_uses_qthread(self):
        worker = self._class("_ModelDownloadWorker")
        self.assertTrue(any(isinstance(b, ast.Name) and b.id == "QThread"
                            for b in worker.bases))
        run_src = ast.get_source_segment(self.src, _func(self.src, "run"))
        self.assertIn("self.mgr.download(", run_src)
        handler_src = ast.get_source_segment(self.src, _func(self.src, "_on_model_download_clicked"))
        self.assertIn("_ModelDownloadWorker(", handler_src)
        self.assertNotIn("mgr.download(key, _on_progress)", handler_src)

    def test_save_and_apply_preserves_runtime_keys(self):
        src = ast.get_source_segment(self.src, _func(self.src, "_save_and_apply"))
        self.assertIn("new_cfg = dict(self.config or {})", src)
        self.assertIn("new_cfg.update(self._gather_config())", src)
        self.assertIn("save_config(new_cfg)", src)


class IOSTouchLayerTest(unittest.TestCase):
    def test_candidate_bar_avoids_uiscrollview_ios26_blur(self):
        src = _read("mobile/ios/ManggoKeyboard/KeyboardViewController.swift")
        self.assertIn("class CandidateStripView: UIView", src)
        self.assertIn("class CandidateDrawerView: UIView", src)
        self.assertNotIn("candidateScrollView", src)
        self.assertNotIn("candidateGridScrollView", src)
        self.assertIn("showKeyPopup", src)
        self.assertIn("toggleCandidateGrid", src)


if __name__ == "__main__":
    unittest.main()
