# -*- coding: utf-8 -*-
"""波 1（T01）配置四处同步 + 老配置零迁移往返守卫（标准库 unittest，零 Qt）。

``ui/settings_window.py`` 顶层 import PySide6，因此本测试**只 ast.parse 读源码**
并调用 ``core.config_schema.apply_defaults``，完全不 import 设置窗口（NFR-8）。

覆盖架构 §4.3 的 5 组断言：

1. ``DEFAULT_CONFIG`` 键集合 == ``_gather_config`` return 键集合；
2. ``_load_values`` 源码含 19 个新键名；
3. ``PAGE_SEARCH_KEYS`` 含 4 个新 section（且页数量不变）；
4. 真实 7 键老 config.json → apply_defaults → json 往返 → 再 apply_defaults，
   19 键全在且值不变；
5. 深拷贝不共享引用 + 用户自定义 ``llm_prompt`` 不被精确匹配迁移改写。

跑法（仓库根目录）：python tests/test_config_roundtrip.py
"""
import ast
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.config_schema import CONFIG_SECTION_KEYS, NEW_CONFIG_KEYS, apply_defaults
from core.settings_search import SECTION_KEYWORDS
from core.styles import PROMPT_MIGRATION, migrate_prompt

SETTINGS_SRC = open(os.path.join(ROOT, "ui", "settings_window.py"), encoding="utf-8").read()
TREE = ast.parse(SETTINGS_SRC)


def _module_value(name: str) -> ast.expr:
    """取模块级赋值语句的右值（兼容 Assign 与带类型标注的 AnnAssign）。"""
    for node in TREE.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
                return node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == name and node.value is not None:
                return node.value
    raise AssertionError(f"未找到模块级变量：{name}")


def _dict_node(name: str) -> ast.Dict:
    node = _module_value(name)
    if not isinstance(node, ast.Dict):
        raise AssertionError(f"{name} 不是字典字面量")
    return node


def _dict_keys(node: ast.Dict) -> set:
    """只取键（都是字符串常量），不 literal_eval 整个字典。

    ``DEFAULT_CONFIG`` 里 ``"hotkeys": dict(DEFAULT_HOTKEYS)`` 是调用表达式，
    整体无法 literal_eval；但键全是常量，取键集合完全够用。
    """
    return {ast.literal_eval(key) for key in node.keys}


def _literal_defaults() -> dict:
    """从源码里可字面量化的默认值重建一份 defaults（不存第二份默认值）。"""
    node = _dict_node("DEFAULT_CONFIG")
    result: dict = {}
    for key_node, value_node in zip(node.keys, node.values):
        key = ast.literal_eval(key_node)
        try:
            result[key] = ast.literal_eval(value_node)
        except (ValueError, TypeError, SyntaxError):
            # hotkeys = dict(DEFAULT_HOTKEYS) 非字面量，跳过；19 个新键全是字面量。
            continue
    return result


def _function(name: str) -> ast.FunctionDef:
    for node in ast.walk(TREE):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"未找到函数：{name}")


def _return_dict_keys(name: str) -> set:
    fn = _function(name)
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return _dict_keys(node.value)
    raise AssertionError(f"{name} 没有返回字典字面量")


class ConfigSkeletonGuardTest(unittest.TestCase):
    """①③：四处同步中最危险的两处，用 ast 源码守卫钉死。"""

    def test_default_keys_equal_gather_keys(self):
        default_keys = _dict_keys(_dict_node("DEFAULT_CONFIG"))
        gather_keys = _return_dict_keys("_gather_config")
        self.assertEqual(default_keys, gather_keys)
        self.assertEqual(len(NEW_CONFIG_KEYS), 19)
        for key in NEW_CONFIG_KEYS:
            self.assertIn(key, default_keys)
            self.assertIn(key, gather_keys)
        # 源码实读 10 个老键 + 19 个新键 = 29（PRD 记 11 老键系计数笔误）。
        self.assertEqual(len(default_keys), 29)
        self.assertEqual(len(default_keys) - len(NEW_CONFIG_KEYS), 10)

    def test_load_values_contains_all_19_keys(self):
        source = ast.get_source_segment(SETTINGS_SRC, _function("_load_values")) or ""
        for key in NEW_CONFIG_KEYS:
            self.assertIn(f'"{key}"', source, f"_load_values 缺少键 {key}")
        self.assertIn("hasattr(self,", source)  # 骨架的控件保护仍在

    def test_page_search_keys_contains_new_sections(self):
        node = _module_value("PAGE_SEARCH_KEYS")
        self.assertIsInstance(node, ast.List)
        self.assertEqual(len(node.elts), 6, "页数量不得改变（D-18）")
        flat: set = set()
        for page in node.elts:
            self.assertIsInstance(page, ast.List)
            for item in page.elts:
                flat.add(ast.literal_eval(item))
        for section in CONFIG_SECTION_KEYS:
            self.assertIn(section, flat)

    def test_section_keywords_cover_required_words(self):
        required = ("术语", "缓存", "剪贴板", "隐私", "语速", "朗读", "复习", "统计", "模型", "下载", "覆盖层", "离线")
        keywords: list = []
        for section in CONFIG_SECTION_KEYS:
            self.assertIn(section, SECTION_KEYWORDS)
            keywords.extend(SECTION_KEYWORDS[section])
        for word in required:
            self.assertIn(word, keywords, f"缺少搜索关键词 {word}")

    def test_load_config_uses_deepcopy_defaults(self):
        self.assertIn("apply_defaults(data, DEFAULT_CONFIG)", SETTINGS_SRC)
        self.assertNotIn("cfg = DEFAULT_CONFIG.copy()", SETTINGS_SRC)
        # _PROMPT_MIGRATION 精确匹配逻辑原样保留（本批不动）。
        self.assertIn("if old_prompt in _PROMPT_MIGRATION:", SETTINGS_SRC)


_LEGACY_7KEY_CONFIG = {
    "engine": "google",
    "triple_space_enabled": True,
    "max_interval_ms": 600,
    "llm_api_url": "https://api.deepseek.com/v1/chat/completions",
    "llm_api_key": "",
    "llm_model": "deepseek-chat",
    "llm_prompt": "Translate to English",
}


class RoundTripTest(unittest.TestCase):
    """④⑤：真实往返 + 深拷贝 + 用户自定义提示词。"""

    def setUp(self):
        self.defaults = _literal_defaults()
        self.old_config = dict(_LEGACY_7KEY_CONFIG)

    def test_old_config_is_7_keys_and_zero_migration(self):
        self.assertEqual(len(self.old_config), 7)
        self.assertEqual(
            set(self.old_config),
            {
                "engine", "triple_space_enabled", "max_interval_ms",
                "llm_api_url", "llm_api_key", "llm_model", "llm_prompt",
            },
        )
        cfg = apply_defaults(self.old_config, self.defaults)
        for key in NEW_CONFIG_KEYS:
            self.assertIn(key, cfg)
            self.assertEqual(cfg[key], self.defaults[key], f"键 {key} 默认值不一致")

    def test_json_roundtrip_keeps_all_new_keys(self):
        cfg = apply_defaults(self.old_config, self.defaults)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(cfg, handle, ensure_ascii=False)
            with open(path, "r", encoding="utf-8") as handle:
                reloaded = json.load(handle)
            cfg2 = apply_defaults(reloaded, self.defaults)
            for key in NEW_CONFIG_KEYS:
                self.assertIn(key, cfg2)
                self.assertEqual(cfg2[key], cfg[key], f"往返后键 {key} 值变了")

    def test_deepcopy_no_shared_reference(self):
        cfg = apply_defaults({}, self.defaults)
        for key in ("style_process_map", "review_stages"):
            self.assertIsNot(cfg[key], self.defaults[key], f"{key} 与默认对象共享引用")
        cfg["style_process_map"]["wechat.exe"] = "changed"
        cfg["review_stages"].append(999)
        self.assertEqual(self.defaults["style_process_map"]["wechat.exe"], "social")
        self.assertEqual(self.defaults["review_stages"], [1, 2, 4, 7, 15, 30])
        another = apply_defaults({}, self.defaults)
        self.assertEqual(another["style_process_map"]["wechat.exe"], "social")
        self.assertEqual(another["review_stages"], [1, 2, 4, 7, 15, 30])

    def test_user_custom_prompt_never_migrated(self):
        custom = "这是我自定义的翻译提示词，别动它。"
        data = dict(self.old_config)
        data["llm_prompt"] = custom
        cfg = apply_defaults(data, self.defaults)
        self.assertEqual(cfg["llm_prompt"], custom)
        self.assertNotIn(custom, PROMPT_MIGRATION)
        self.assertEqual(migrate_prompt(cfg["llm_prompt"]), custom)
        # 精确匹配的旧文案仍会迁移，说明迁移表没丢。
        old_prompt = next(iter(PROMPT_MIGRATION))
        self.assertEqual(migrate_prompt(old_prompt), PROMPT_MIGRATION[old_prompt])


if __name__ == "__main__":
    unittest.main()
