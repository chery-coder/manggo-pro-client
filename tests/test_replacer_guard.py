# -*- coding: utf-8 -*-
"""T03 验收测试（三）：三端 replacer 接线 + NFR-2 隐私源码守卫。

跑法（仓库根目录）：python tests/test_replacer_guard.py

**零 Qt**：本文件不 import 任何 replacer / main 模块（它们顶层 import
PySide6 / pyperclip / ctypes.windll），只读源码文本断言，沿用
``tests/test_main_window_style.py`` 与 ``tests/test_space_guard.py`` 的体例。

NFR-2 检查用 ``tokenize`` 先屏蔽注释与文档字符串，只保留可执行代码行，
避免把「说明文字里提到 process_name 与 messages」误判成隐私泄漏；
真正要拦的是把进程名拼进日志 / 历史 / 请求 payload 的**代码**。

覆盖点（架构 §5 T03 + PRD 第 5 节 FR-1 / NFR-2）：
- 三份 replacer 均接入 ``decide_action`` 且 ``contains_chinese()`` 仍在；
- ``main.py`` 三处 ``translate_func`` 全部指向 ``self._inplace_translate``，
  已无 ``trans_mgr.translate_to_en``；
- 新增路径不出现 ``process_name`` 与 ``_log(`` / ``add_record`` / ``messages``
  同行拼接；
- ``tests/test_space_guard.py`` 的单参源码守卫没被改成多参。
"""
from __future__ import annotations

import io
import os
import re
import sys
import tokenize
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_REPLACERS = (
    ("core", "replacer.py"),
    ("core", "replacer_macos.py"),
    ("core", "replacer_linux.py"),
)

# 进程名一旦与这三者同行拼接，就落到日志 / 历史 / 请求里了（NFR-2）。
_FORBIDDEN_WITH_PROCESS_NAME = ("_log(", "add_record", "messages")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def _code_lines(src):
    """把注释 / 字符串字面量替换成空格，返回只含可执行代码的行列表。

    Python 3.12+ 的 f-string 会被拆成 FSTRING_* token（不是 STRING），
    因此 ``_log(f"...{process_name}")`` 里的 ``_log(`` 与 ``process_name``
    仍会保留，不会被这条屏蔽逻辑漏掉。
    """
    rows = src.splitlines()
    masked = [list(row) for row in rows]
    text = src if src.endswith("\n") else src + "\n"
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError):
        return rows
    for tok in tokens:
        if tok.type not in (tokenize.COMMENT, tokenize.STRING):
            continue
        (start_row, start_col), (end_row, end_col) = tok.start, tok.end
        for row in range(start_row, end_row + 1):
            idx = row - 1
            if idx < 0 or idx >= len(masked):
                continue
            left = start_col if row == start_row else 0
            right = end_col if row == end_row else len(masked[idx])
            for col in range(max(0, left), min(right, len(masked[idx]))):
                masked[idx][col] = " "
    return ["".join(chars) for chars in masked]


# ==========================================================================
# 1. 三端接线守卫
# ==========================================================================
class ReplacerWiringGuardTest(unittest.TestCase):
    def test_three_replacers_import_and_call_decide_action(self):
        for parts in _REPLACERS:
            with self.subTest(file=parts[-1]):
                src = _read(*parts)
                self.assertIn("from core.actions import Action, decide_action", src)
                self.assertIn("decide_action(", src, parts[-1] + " 必须真正调用判定函数")

    def test_three_replacers_accept_runtime_config(self):
        """架构 §5 T03：__init__ 增可选 config，设置页改配置后行为同步。"""
        for parts in _REPLACERS:
            with self.subTest(file=parts[-1]):
                src = _read(*parts)
                self.assertIn("config: dict | None = None", src)
                self.assertIn("self.config = config or {}", src)
                self.assertIn("self.last_style", src)

    def test_contains_chinese_method_still_present(self):
        """改造只替换判定入口，contains_chinese() 方法本身必须保留。"""
        for parts in _REPLACERS:
            with self.subTest(file=parts[-1]):
                self.assertIn("def contains_chinese(self, text: str)", _read(*parts))

    def test_main_three_translate_funcs_all_point_to_inplace_translate(self):
        main = _read("main.py")
        wired = re.findall(r"translate_func\s*=\s*([^,\n]+)", main)
        self.assertEqual(len(wired), 3, "三端各有一处 translate_func 接线")
        self.assertEqual(
            [value.strip() for value in wired],
            ["self._inplace_translate"] * 3,
        )

    def test_main_has_no_translate_to_en_wiring(self):
        main = _read("main.py")
        self.assertNotIn("trans_mgr.translate_to_en", main)
        self.assertNotIn("translate_func=self.trans_mgr.translate_to_en", main)

    def test_inplace_translate_is_the_single_decision_and_cache_entry(self):
        main = _read("main.py")
        self.assertIn(
            "def _inplace_translate(self, text: str, process_name: str = \"\")", main
        )
        self.assertIn("decision = decide_action(text, self.config, process_name)", main)
        self.assertIn("self.trans_mgr.translate_with_meta(", main)
        self.assertIn("self.last_inplace_from_cache = bool(result.from_cache)", main)
        self.assertIn("来自缓存", main, "缓存命中必须在 UI 层有「来自缓存」文案")

    def test_config_change_is_synced_to_replacer(self):
        main = _read("main.py")
        self.assertIn("def _on_config_changed(self, new_cfg: dict)", main)
        self.assertIn("self.replacer.config = new_cfg", main)


# ==========================================================================
# 2. NFR-2 隐私守卫：进程名只用来选风格，绝不落日志 / 历史 / 请求
# ==========================================================================
class ProcessNamePrivacyGuardTest(unittest.TestCase):
    def test_process_name_never_concatenated_with_log_history_or_messages(self):
        targets = list(_REPLACERS) + [("main.py",)]
        for parts in targets:
            src = _read(*parts)
            for line_no, line in enumerate(_code_lines(src), start=1):
                if "process_name" not in line:
                    continue
                for bad in _FORBIDDEN_WITH_PROCESS_NAME:
                    with self.subTest(file=parts[-1], line=line_no, bad=bad):
                        self.assertNotIn(
                            bad, line,
                            "{}:{} 把进程名与 {} 同行拼接（NFR-2）".format(
                                parts[-1], line_no, bad
                            ),
                        )

    def test_process_name_only_reaches_style_resolver_and_decision(self):
        """白名单：三份 replacer 里进程名只出现在风格解析 / 动作判定 / 取名字处。"""
        allowed = (
            "def _fg_process_name(",
            "_fg_process_name(",
            "resolve_style(process_name",
            "decide_action(",
            "_is_translatable(",
            "process_name: str =",
            "process_name =",
            "process_name)",
        )
        for parts in _REPLACERS:
            with self.subTest(file=parts[-1]):
                for line_no, line in enumerate(_code_lines(_read(*parts)), start=1):
                    code = line.strip()
                    if not code or "process_name" not in code:
                        continue
                    self.assertTrue(
                        any(token in code for token in allowed),
                        "{}:{} 进程名出现在非预期位置: {}".format(
                            parts[-1], line_no, code
                        ),
                    )


# ==========================================================================
# 3. 单参调用守卫：test_space_guard.py 的精确字符串不能被改成多参
# ==========================================================================
class SingleArgTranslateFuncGuardTest(unittest.TestCase):
    _EXACT_CALL = "translated_en = self.translate_func(clean_text)"

    def test_space_guard_still_asserts_single_arg_call(self):
        guard = _read("tests", "test_space_guard.py")
        self.assertIn(self._EXACT_CALL, guard)
        self.assertIsNone(
            re.search(r"self\.translate_func\(clean_text\s*,", guard),
            "既有守卫的单参断言不能被改成多参",
        )

    def test_three_replacers_keep_single_arg_call(self):
        for parts in _REPLACERS:
            with self.subTest(file=parts[-1]):
                src = _read(*parts)
                self.assertIn(self._EXACT_CALL, src)
                self.assertIsNone(
                    re.search(r"self\.translate_func\(clean_text\s*,", src),
                    parts[-1] + " 的 translate_func 不得改成多参",
                )


if __name__ == "__main__":
    unittest.main()
