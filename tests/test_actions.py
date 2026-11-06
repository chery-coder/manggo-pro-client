# -*- coding: utf-8 -*-
"""FR-1 判定核心：语言检测 / 动作决策 / 风格解析（架构 §3.2，零 Qt）。

同时守卫：
- ``Decision`` dataclass **不含 process_name 字段**（NFR-2）；
- ``core/styles.py`` 下沉的 4 条模板文案与 5 条迁移条目，与
  ``ui/settings_window.py`` 旧定义**逐字一致**（A12 / D-16）。

跑法（仓库根目录）：python tests/test_actions.py
"""
import ast
import dataclasses
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import languages
from core.actions import UNSUPPORTED_MESSAGE, Action, Decision, decide_action
from core.lang_detect import detect_language, script_ratios
from core.styles import (
    PROMPT_MIGRATION,
    PROMPT_TEMPLATES,
    STYLE_KEYS,
    migrate_prompt,
    normalize_process_name,
    resolve_style,
    style_prompt,
)

# T05：风格模板的**唯一数据源**已收敛到 core/styles.py，设置窗口只留 import
# 别名、不再保留任何字面量镜像（PRD A12 / NFR-9）。守卫随之改读 core，并
# 用 ast 提取字面量做逐字比对——既守住单一数据源，也守住文案没被改坏。
STYLES_SRC = open(os.path.join(ROOT, "core", "styles.py"), encoding="utf-8").read()
ACTIONS_SRC = open(os.path.join(ROOT, "core", "actions.py"), encoding="utf-8").read()


def _module_dict(name: str) -> dict:
    """从 core/styles.py 提取模块级字典字面量（零 Qt；兼容带类型注解的赋值）。"""
    tree = ast.parse(STYLES_SRC)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and node.value is not None
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"core/styles.py 未找到模块级字典：{name}")


class DetectLanguageTest(unittest.TestCase):
    def test_table_driven(self):
        cases = (
            ("今天天气真好", "zh-CN"),
            ("これはテストです", "ja"),
            ("안녕하세요", "ko"),
            ("Привет мир", "ru"),
            ("Hello world, nice to meet you", "en"),
            ("我在写 Python 代码", "zh-CN"),  # 中英混排归中文
            ("Je vous remercie pour votre aide", "fr"),
            ("Der Hund ist nicht hier", "de"),
            ("Hola y gracias por su ayuda", "es"),
            ("123456 !!!...", "und"),
            ("   ", "und"),
            ("", "und"),
            ("Ελληνικά", "und"),  # 表外脚本
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(detect_language(text), languages.by_code(expected).code if expected != "und" else languages.UND)

    def test_script_ratios(self):
        ratios = script_ratios("中文abc")
        self.assertEqual(
            set(ratios),
            {"han", "kana", "hangul", "cyrillic", "latin", "other"},
        )
        self.assertAlmostEqual(sum(ratios.values()), 1.0, places=5)
        self.assertAlmostEqual(ratios["han"], 0.4, places=5)
        self.assertAlmostEqual(ratios["latin"], 0.6, places=5)
        empty = script_ratios("")
        self.assertTrue(all(value == 0.0 for value in empty.values()))


class DecideActionTest(unittest.TestCase):
    def setUp(self):
        self.config = {
            "default_target_lang": "en",
            "other_lang_target": "zh-CN",
            "english_action": "translate_zh",
            "default_style": "",
            "style_process_map": {
                "wechat.exe": "social",
                "outlook.exe": "business",
                "code.exe": "code",
            },
        }

    def test_chinese_translates_to_default_target(self):
        decision = decide_action("今天天气真好", self.config)
        self.assertEqual(decision.action, Action.TRANSLATE)
        self.assertEqual(decision.source_lang, "zh-CN")
        self.assertEqual(decision.target_lang, "en")
        self.assertEqual(decision.message, "")

    def test_chinese_style_by_process_name(self):
        self.assertEqual(
            decide_action("今天天气真好", self.config, "WeChat.exe").style, "social"
        )
        self.assertEqual(
            decide_action("今天天气真好", self.config, "OUTLOOK.EXE").style, "business"
        )
        self.assertEqual(
            decide_action("今天天气真好", self.config, "notepad.exe").style, ""
        )

    def test_english_three_modes(self):
        polish = decide_action("Please review this design", dict(self.config, english_action="polish"), "code.exe")
        self.assertEqual(polish.action, Action.POLISH)
        self.assertEqual(polish.target_lang, "en")
        self.assertEqual(polish.style, "code")
        skip = decide_action("Please review this design", dict(self.config, english_action="skip"))
        self.assertEqual(skip.action, Action.SKIP)
        self.assertEqual(skip.message, "已按设置跳过英文文本")
        default = decide_action("Please review this design", self.config)
        self.assertEqual(default.action, Action.TRANSLATE)
        self.assertEqual(default.target_lang, "zh-CN")

    def test_other_supported_languages(self):
        samples = {
            "これはテストです": "ja",
            "안녕하세요": "ko",
            "Je vous remercie pour votre aide": "fr",
            "Der Hund ist nicht hier": "de",
            "Hola y gracias por su ayuda": "es",
            "Привет мир": "ru",
        }
        for text, expected in samples.items():
            with self.subTest(text=text):
                decision = decide_action(text, self.config)
                self.assertEqual(decision.action, Action.TRANSLATE)
                self.assertEqual(decision.source_lang, expected)
                self.assertEqual(decision.target_lang, "zh-CN")
        custom = decide_action("これはテストです", dict(self.config, other_lang_target="en"))
        self.assertEqual(custom.target_lang, "en")

    def test_unsupported_language_is_explicit(self):
        for text in ("", "123456", "!!!...", "Ελληνικά"):
            with self.subTest(text=text):
                decision = decide_action(text, self.config)
                self.assertEqual(decision.action, Action.UNSUPPORTED)
                self.assertEqual(decision.message, UNSUPPORTED_MESSAGE)
                self.assertEqual(decision.message, "当前语言不在支持范围")

    def test_decision_has_no_process_name_field(self):
        fields = {field.name for field in dataclasses.fields(Decision)}
        self.assertNotIn("process_name", fields)
        self.assertEqual(
            fields, {"action", "source_lang", "target_lang", "style", "message"}
        )
        # 源码守卫：Decision 类体里绝不出现 process_name 字段。
        class_node = next(
            node
            for node in ast.parse(ACTIONS_SRC).body
            if isinstance(node, ast.ClassDef) and node.name == "Decision"
        )
        decision_src = ast.get_source_segment(ACTIONS_SRC, class_node) or ""
        self.assertNotIn("process_name", decision_src)


class StylesTest(unittest.TestCase):
    def setUp(self):
        self.config = {
            "default_style": "",
            "style_process_map": {
                "wechat.exe": "social",
                "outlook.exe": "business",
                "winword.exe": "business",
                "code.exe": "code",
            },
        }

    def test_templates_downstairs_are_verbatim(self):
        # 运行时值 == core/styles.py 里的字面量（确认没有第二份数据源）。
        self.assertEqual(PROMPT_TEMPLATES, _module_dict("PROMPT_TEMPLATES"))
        self.assertEqual(len(PROMPT_TEMPLATES), 4)
        self.assertEqual(PROMPT_MIGRATION, _module_dict("PROMPT_MIGRATION"))
        self.assertEqual(len(PROMPT_MIGRATION), 5)
        # 再与 1.0.50 设置页原文逐字比对，防止「下沉」过程中悄悄改了文案。
        self.assertEqual(PROMPT_TEMPLATES, {
            "💼 职场商务 & 外企口语": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
            "🎓 学术论文 & 正式严谨": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
            "💬 社交日常 & 俚语口语": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
            "💻 极简代码注释 & 变量": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text.",
        })
        self.assertEqual(
            PROMPT_MIGRATION[
                "You are a professional translator. Translate the given Chinese text directly into idiomatic, natural English. Output ONLY the English translation without quotes or explanations."
            ],
            "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations.",
        )

    def test_style_keys_and_style_prompt(self):
        self.assertEqual(STYLE_KEYS, ("", "business", "academic", "social", "code"))
        self.assertEqual(style_prompt("business"), PROMPT_TEMPLATES["💼 职场商务 & 外企口语"])
        self.assertEqual(style_prompt("social"), PROMPT_TEMPLATES["💬 社交日常 & 俚语口语"])
        self.assertEqual(style_prompt(""), "")
        self.assertEqual(style_prompt("unknown"), "")

    def test_normalize_process_name(self):
        self.assertEqual(normalize_process_name(r"C:\Program Files\WeChat\WeChat.exe"), "wechat")
        self.assertEqual(normalize_process_name("OUTLOOK.EXE"), "outlook")
        self.assertEqual(normalize_process_name("/usr/bin/code"), "code")
        self.assertEqual(normalize_process_name(""), "")
        self.assertEqual(normalize_process_name(None), "")

    def test_resolve_style(self):
        self.assertEqual(resolve_style("WeChat.exe", self.config), "social")
        self.assertEqual(resolve_style(r"C:\Office\OUTLOOK.EXE", self.config), "business")
        self.assertEqual(resolve_style("WINWORD.exe", self.config), "business")
        self.assertEqual(resolve_style("notepad.exe", self.config), "")
        self.assertEqual(resolve_style("", self.config), "")
        self.assertEqual(resolve_style(None, self.config), "")
        with_default = dict(self.config, default_style="academic")
        self.assertEqual(resolve_style("notepad.exe", with_default), "academic")
        # 非 Windows 传空串 / 空配置也不报错。
        self.assertEqual(resolve_style("", {}), "")

    def test_migrate_prompt_exact_match_only(self):
        for old, new in PROMPT_MIGRATION.items():
            with self.subTest(old=old[:30]):
                self.assertEqual(migrate_prompt(old), new)
        custom = "我自己写的提示词（不要改）"
        self.assertEqual(migrate_prompt(custom), custom)
        self.assertEqual(migrate_prompt(""), "")


if __name__ == "__main__":
    unittest.main()
