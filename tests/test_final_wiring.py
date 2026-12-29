# -*- coding: utf-8 -*-
"""T05 收尾接线的零 Qt 源码守卫（架构 §5 T05 / A12 / §3.4 / §3.6）。

本文件**不 import 任何 Qt / UI 模块**：``ui/settings_window.py`` 顶层就导入
PySide6，因此全部断言只读源码文本 + ``ast``；另外两组是 core 纯函数：
``core.styles`` 的 4 条模板 / 5 条迁移条目与 ``core.config_schema`` 的
19 键冻结清单。

钉死 4 条底线：

1. A12 单一数据源：设置窗口不再自带 ``PROMPT_TEMPLATES`` /
   ``_PROMPT_MIGRATION`` 模块级字典字面量，但 ``load_config()`` 的
   ``if old_prompt in _PROMPT_MIGRATION:`` 精确匹配逻辑仍在；
2. 19 个新配置键集合未因 T05 收尾增删（DEFAULT_CONFIG == _gather_config）；
3. ``main.py`` 的离线后端 / 识别语言 / 覆盖层接线齐全；
4. ``core/styles.py`` 的 4 条模板与 1.0.50 旧文案逐字一致（写死基线，
   改坏 core 也不会因为自比对而蒙混过关）。

跑法（仓库根目录）：python tests/test_final_wiring.py
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.config_schema import NEW_CONFIG_KEYS
from core.styles import PROMPT_MIGRATION, PROMPT_TEMPLATES

SETTINGS_SRC = open(os.path.join(ROOT, "ui", "settings_window.py"), encoding="utf-8").read()
MAIN_SRC = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
STYLES_SRC = open(os.path.join(ROOT, "core", "styles.py"), encoding="utf-8").read()

# 1.0.50 设置页的 4 条风格模板原文（逐字基线，不许改坏）。
EXPECTED_TEMPLATES_1050 = {
    "💼 职场商务 & 外企口语": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
    "🎓 学术论文 & 正式严谨": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
    "💬 社交日常 & 俚语口语": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
    "💻 极简代码注释 & 变量": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text.",
}

# 1.0.50 旧提示词 → 中性版的新提示词（5 条精确匹配迁移）。
EXPECTED_MIGRATION_1050 = {
    "You are a professional translator. Translate the given Chinese text directly into idiomatic, natural English. Output ONLY the English translation without quotes or explanations.": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations.",
    "You are an expert bilingual business communicator. Translate the given Chinese text into natural, polite, and professional workplace English. Output ONLY the translated text.": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
    "You are an academic translation assistant. Translate the text into formal, precise academic English with rigorous terminology. Output ONLY the translation.": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
    "You are a native English speaker. Translate the text into casual, authentic, and modern spoken English. Output ONLY the translation.": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
    "You are a software engineer. Translate the text into concise, professional English code comment or commit message format. Output ONLY the translated text.": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text.",
}


def _module_value(source: str, name: str):
    """取模块级赋值右值；兼容 Assign 与带类型标注的 AnnAssign。"""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return node.value
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and node.value is not None
        ):
            return node.value
    raise AssertionError(f"未找到模块级变量：{name}")


def _dict_keys(node: ast.Dict) -> set:
    """只取字符串常量键；默认值里有非字面量调用时整体 literal_eval 会失败。"""
    return {ast.literal_eval(key) for key in node.keys}


def _function(source: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"未找到函数：{name}")


def _return_dict_keys(source: str, name: str) -> set:
    fn = _function(source, name)
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return _dict_keys(node.value)
    raise AssertionError(f"{name} 没有返回字典字面量")


class SingleSourceGuardTest(unittest.TestCase):
    """① A12：模板只在 core/styles.py 存一份，load_config 迁移逻辑不丢。"""

    def test_no_module_level_literals_in_settings(self):
        self.assertIn("from core.styles import PROMPT_TEMPLATES", SETTINGS_SRC)
        self.assertNotIn("PROMPT_TEMPLATES = {", SETTINGS_SRC)
        self.assertNotIn("_PROMPT_MIGRATION = {", SETTINGS_SRC)

    def test_load_config_migration_kept(self):
        self.assertIn("if old_prompt in _PROMPT_MIGRATION:", SETTINGS_SRC)
        self.assertIn("apply_defaults(data, DEFAULT_CONFIG)", SETTINGS_SRC)
        # 业务取模板仍走 import 进来的权威字典，不是本地第二份数据。
        self.assertIn("PROMPT_TEMPLATES.get(tpl_name)", SETTINGS_SRC)

    def test_core_styles_is_the_only_literal_source(self):
        literal = ast.literal_eval(_module_value(STYLES_SRC, "PROMPT_TEMPLATES"))
        migration = ast.literal_eval(_module_value(STYLES_SRC, "PROMPT_MIGRATION"))
        self.assertEqual(literal, PROMPT_TEMPLATES)
        self.assertEqual(migration, PROMPT_MIGRATION)


class ConfigKeysFrozenTest(unittest.TestCase):
    """② 19 键集合冻结：本批不许增删任何键。"""

    def test_default_keys_equal_gather_keys(self):
        default_node = _module_value(SETTINGS_SRC, "DEFAULT_CONFIG")
        self.assertIsInstance(default_node, ast.Dict)
        default_keys = _dict_keys(default_node)
        gather_keys = _return_dict_keys(SETTINGS_SRC, "_gather_config")
        self.assertEqual(default_keys, gather_keys)
        self.assertEqual(len(NEW_CONFIG_KEYS), 19)
        for key in NEW_CONFIG_KEYS:
            self.assertIn(key, default_keys, f"DEFAULT_CONFIG 缺少键 {key}")
            self.assertIn(key, gather_keys, f"_gather_config 缺少键 {key}")
        # 10 个老键 + 19 个新键，与波 1 的 29 键基线一致。
        self.assertEqual(len(default_keys), 29)

    def test_ocr_defaults_unchanged(self):
        self.assertIn('"ocr_display": "card"', SETTINGS_SRC)
        self.assertIn('"clipboard_watch_enabled": False', SETTINGS_SRC)
        self.assertIn('"ocr_model_lang": "zh-CN"', SETTINGS_SRC)
        self.assertIn('"model_download_base": ""', SETTINGS_SRC)


class MainWiringGuardTest(unittest.TestCase):
    """③ main.py 收尾：离线后端 / 识别语言 / 覆盖层三段接线。"""

    def test_offline_backend_initialized(self):
        for token in ("BackendRegistry", "OllamaBackend", "ModelManager",
                      "self.offline_mgr", "self.offline_registry"):
            self.assertIn(token, MAIN_SRC)
        # 默认 card / 在线路径的容错：可选能力缺失时不得拖垮启动。
        self.assertIn("except (ImportError, AttributeError, NotImplementedError)", MAIN_SRC)
        self.assertIn('self.config.get("ocr_display", "card")', MAIN_SRC)

    def test_ocr_model_lang_synced(self):
        self.assertIn("ocr_model_lang", MAIN_SRC)
        self.assertIn("_ocr_setter(new_cfg)", MAIN_SRC)
        self.assertIn("getattr(ocr_engine, \"set_config\", None)", MAIN_SRC)
        self.assertIn("ocr_display", MAIN_SRC)

    def test_overlay_uses_boxes_and_screen_geometry(self):
        for token in ("recognize_boxes", "overlay_layout.merge_lines",
                      "def _overlay_geometry(", "show_segments(",
                      "screenshot_geometry.connect", "ScreenGeometry"):
            self.assertIn(token, MAIN_SRC)
        self.assertIn("self.float_win.display(", MAIN_SRC)  # 覆盖层关闭后结果仍进历史

    def test_t03_t04_logic_not_rewritten(self):
        self.assertIn(
            'def _inplace_translate(self, text: str, process_name: str = "")', MAIN_SRC
        )
        self.assertEqual(MAIN_SRC.count("translate_func=self._inplace_translate"), 3)
        self.assertIn("should_translate(", MAIN_SRC)


class SettingsWiringGuardTest(unittest.TestCase):
    """④ 设置页 T05：模型下载状态 / 进度 / 学习统计入口。"""

    def test_model_status_and_progress_wired(self):
        for token in ("ModelManager", "ModelSpec", "mgr.status(key)",
                      "self.mgr.download(self.key, self.progress.emit)",
                      "_ModelDownloadWorker", "QProgressBar",
                      "bar_model_download", "lbl_model_status",
                      "未安装离线模型", "model_download_base"):
            self.assertIn(token, SETTINGS_SRC)

    def test_all_six_download_states_are_mapped(self):
        for state in ("NOT_INSTALLED", "DOWNLOADING", "VERIFYING",
                      "READY", "FAILED", "CANCELLED"):
            self.assertIn(state, SETTINGS_SRC)
        self.assertIn("_model_progress_percent", SETTINGS_SRC)
        self.assertIn("_refresh_model_progress", SETTINGS_SRC)

    def test_learning_stats_entry_is_fault_tolerant(self):
        for token in ("学习统计", "ui.learning_dialog import LearningDialog",
                      "show_stats(", "统计暂不可用",
                      "except (ImportError, NotImplementedError"):
            self.assertIn(token, SETTINGS_SRC)


class VerbatimTemplateTest(unittest.TestCase):
    """④ core/styles.py 的 4 条模板 / 5 条迁移与 1.0.50 原文逐字一致。"""

    def test_four_templates_are_verbatim(self):
        self.assertEqual(len(PROMPT_TEMPLATES), 4)
        self.assertEqual(PROMPT_TEMPLATES, EXPECTED_TEMPLATES_1050)
        literal = ast.literal_eval(_module_value(STYLES_SRC, "PROMPT_TEMPLATES"))
        self.assertEqual(literal, EXPECTED_TEMPLATES_1050)

    def test_five_migrations_are_verbatim(self):
        self.assertEqual(len(PROMPT_MIGRATION), 5)
        self.assertEqual(PROMPT_MIGRATION, EXPECTED_MIGRATION_1050)
        literal = ast.literal_eval(_module_value(STYLES_SRC, "PROMPT_MIGRATION"))
        self.assertEqual(literal, EXPECTED_MIGRATION_1050)


if __name__ == "__main__":
    unittest.main()
