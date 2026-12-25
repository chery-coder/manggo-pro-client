"""core/hotkeys 解析与校验的单测（标准库 unittest，不依赖 Qt）。

跑法（仓库根目录）：python3 tests/test_hotkeys.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.hotkeys import (
    DEFAULT_HOTKEYS_MAC,
    DEFAULT_HOTKEYS_WINDOWS,
    format_hotkey,
    normalize_hotkeys,
    parse_hotkey,
    validate_hotkeys,
)


class ParseHotkeyTest(unittest.TestCase):
    def test_basic(self):
        mods, vk, label = parse_hotkey("Alt+Q", allow_cmd=False)
        self.assertEqual(mods, frozenset({"Alt"}))
        self.assertEqual(vk, ord("Q"))
        self.assertEqual(label, "Alt+Q")

    def test_modifier_order_normalized(self):
        # 修饰键按 Ctrl、Alt、Shift、Cmd 顺序，主键大写。
        self.assertEqual(parse_hotkey("Shift+Ctrl+q", allow_cmd=False)[2], "Ctrl+Shift+Q")

    def test_control_alias_and_space(self):
        self.assertEqual(parse_hotkey("Control+Space", allow_cmd=False)[2], "Ctrl+Space")
        self.assertEqual(parse_hotkey("Alt+Space", allow_cmd=False)[2], "Alt+Space")

    def test_function_keys_and_digits(self):
        self.assertEqual(parse_hotkey("Alt+F12", allow_cmd=False)[1], 0x6F + 12)
        self.assertEqual(parse_hotkey("Ctrl+5", allow_cmd=False)[1], ord("5"))

    def test_invalid(self):
        self.assertIsNone(parse_hotkey("Q", allow_cmd=False))  # 没有修饰键
        self.assertIsNone(parse_hotkey("Win+Q", allow_cmd=False))  # Win 不支持
        self.assertIsNone(parse_hotkey("Alt+Foo", allow_cmd=False))  # 主键非法
        self.assertIsNone(parse_hotkey("Alt+", allow_cmd=False))  # 空主键
        self.assertIsNone(parse_hotkey("Alt++Q", allow_cmd=False))  # 空段
        self.assertIsNone(parse_hotkey("", allow_cmd=False))
        self.assertIsNone(parse_hotkey(None, allow_cmd=False))


class NormalizeHotkeysTest(unittest.TestCase):
    def test_missing_falls_back_to_windows_defaults(self):
        self.assertEqual(normalize_hotkeys({}, is_mac=False), DEFAULT_HOTKEYS_WINDOWS)

    def test_missing_falls_back_to_mac_defaults(self):
        self.assertEqual(normalize_hotkeys({}, is_mac=True), DEFAULT_HOTKEYS_MAC)

    def test_invalid_falls_back_to_its_default(self):
        out = normalize_hotkeys({"selection": "Q", "screenshot": "Alt+W",
                                 "workbench": "Alt+M", "voice": "Alt+Space"},
                                is_mac=False)
        self.assertEqual(out["selection"], "Alt+Q")

    def test_duplicate_gets_an_unused_default(self):
        # 先到的 selection 占住 Alt+W；后到的 screenshot 重复，
        # 先回退到自己的默认值（还是 Alt+W，仍重复），再找第一个
        # 没被用的默认值 Alt+Q 顶上。
        out = normalize_hotkeys({"selection": "Alt+W", "screenshot": "Alt+W",
                                 "workbench": "Alt+M", "voice": "Alt+Space"},
                                is_mac=False)
        self.assertEqual(len(set(out.values())), 4)
        self.assertEqual(out["selection"], "Alt+W")
        self.assertEqual(out["screenshot"], "Alt+Q")

    def test_non_dict_falls_back_to_defaults(self):
        self.assertEqual(normalize_hotkeys(None, is_mac=False), DEFAULT_HOTKEYS_WINDOWS)
        self.assertEqual(normalize_hotkeys("Alt+Q", is_mac=False), DEFAULT_HOTKEYS_WINDOWS)


class ValidateHotkeysTest(unittest.TestCase):
    def test_valid_windows(self):
        self.assertIsNone(validate_hotkeys(DEFAULT_HOTKEYS_WINDOWS, is_mac=False))

    def test_duplicate_reports_both_actions(self):
        cfg = dict(DEFAULT_HOTKEYS_WINDOWS)
        cfg["screenshot"] = "Alt+Q"
        err = validate_hotkeys(cfg, is_mac=False)
        self.assertIn("重复", err)

    def test_invalid_reports_action(self):
        cfg = dict(DEFAULT_HOTKEYS_WINDOWS)
        cfg["voice"] = "Space"
        err = validate_hotkeys(cfg, is_mac=False)
        self.assertIn("无效", err)


class MacHotkeysTest(unittest.TestCase):
    """macOS 按 Apple HIG：Command 主修饰键、避开系统快捷键、⌃⌥⇧⌘ 符号展示。"""

    def test_mac_defaults_are_command_based_and_unique(self):
        self.assertEqual(set(DEFAULT_HOTKEYS_MAC), set(DEFAULT_HOTKEYS_WINDOWS))
        self.assertEqual(len(set(DEFAULT_HOTKEYS_MAC.values())), 4)
        for combo in DEFAULT_HOTKEYS_MAC.values():
            mods, _vk, _label = parse_hotkey(combo, allow_cmd=True)
            self.assertIn("Cmd", mods)
            self.assertNotIn("Ctrl", mods)  # 避免与系统 Control 功能冲突
        # 避开 Apple 标准系统快捷键
        for combo in ("Cmd+Q", "Cmd+W", "Cmd+M", "Cmd+Space", "Shift+Cmd+Q",
                      "Shift+Cmd+S", "Shift+Cmd+3", "Shift+Cmd+4", "Shift+Cmd+5",
                      "Cmd+Alt+T", "Cmd+Alt+M", "Cmd+Alt+S"):
            self.assertNotIn(combo, DEFAULT_HOTKEYS_MAC.values())
        self.assertEqual(DEFAULT_HOTKEYS_MAC, {
            "selection": "Cmd+Shift+E",
            "screenshot": "Cmd+Shift+X",
            "workbench": "Cmd+Shift+M",
            "voice": "Cmd+Shift+L",
        })
        # 四个默认值自身也不能命中系统保留组合
        from core.hotkeys import is_reserved_mac_hotkey
        for combo in DEFAULT_HOTKEYS_MAC.values():
            self.assertFalse(is_reserved_mac_hotkey(combo))

    def test_cmd_aliases_and_order(self):
        mods, vk, label = parse_hotkey("Command+Option+Shift+q", allow_cmd=True)
        self.assertEqual(mods, frozenset({"Cmd", "Alt", "Shift"}))
        self.assertEqual(vk, ord("Q"))
        # Apple HIG 修饰键顺序：Ctrl, Alt, Shift, Cmd
        self.assertEqual(label, "Alt+Shift+Cmd+Q")
        self.assertEqual(parse_hotkey("Ctrl+Alt+Shift+Cmd+Q", allow_cmd=True)[2],
                         "Ctrl+Alt+Shift+Cmd+Q")

    def test_cmd_rejected_on_non_mac(self):
        self.assertIsNone(parse_hotkey("Cmd+Shift+E", allow_cmd=False))
        if sys.platform != "darwin":
            self.assertIsNone(parse_hotkey("Cmd+Shift+E"))

    def test_mac_system_reserved_shortcuts_rejected(self):
        from core.hotkeys import is_reserved_mac_hotkey
        for combo in ("Cmd+Q", "Command+W", "Cmd+M", "Cmd+Space",
                      "Shift+Cmd+3", "Shift+Cmd+4"):
            self.assertIsNone(parse_hotkey(combo, allow_cmd=True))
            self.assertTrue(is_reserved_mac_hotkey(combo))
        self.assertFalse(is_reserved_mac_hotkey("Shift+Cmd+E"))
        self.assertIn("系统快捷键", validate_hotkeys(
            {**DEFAULT_HOTKEYS_MAC, "voice": "Cmd+Q"}, is_mac=True
        ))

    def test_format_hotkey_symbols(self):
        self.assertEqual(format_hotkey("Cmd+Shift+E", mac_style=True), "⇧⌘E")
        self.assertEqual(format_hotkey("Cmd+Shift+M", mac_style=True), "⇧⌘M")
        self.assertEqual(format_hotkey("Ctrl+Alt+Shift+Cmd+Q", mac_style=True), "⌃⌥⇧⌘Q")
        self.assertEqual(format_hotkey("Alt+M", mac_style=False), "Alt M")

    def test_validate_and_normalize_mac(self):
        self.assertIsNone(validate_hotkeys(DEFAULT_HOTKEYS_MAC, is_mac=True))
        # 老用户的 Alt+Q/W/M/Space 配置在 macOS 依然合法（向后兼容）
        self.assertIsNone(validate_hotkeys(DEFAULT_HOTKEYS_WINDOWS, is_mac=True))
        self.assertEqual(normalize_hotkeys(DEFAULT_HOTKEYS_WINDOWS, is_mac=True),
                         DEFAULT_HOTKEYS_WINDOWS)
        cfg = dict(DEFAULT_HOTKEYS_MAC)
        cfg["screenshot"] = cfg["selection"]
        self.assertIn("重复", validate_hotkeys(cfg, is_mac=True))
        cfg = dict(DEFAULT_HOTKEYS_MAC)
        cfg["voice"] = "Cmd+Q"
        self.assertIn("系统快捷键", validate_hotkeys(cfg, is_mac=True))
        cfg["voice"] = "Command+Shift+Y"  # 合法自定义: ⇧⌘Y
        self.assertIsNone(validate_hotkeys(cfg, is_mac=True))
        err = validate_hotkeys({**DEFAULT_HOTKEYS_MAC, "voice": "Q"}, is_mac=True)
        self.assertIn("Command", err)


class MacHookMappingTest(unittest.TestCase):
    """macOS 钩子把 ⌘ 翻译成引擎的 'Cmd'，且自定义绑定即时进判定表。"""

    def test_defaults_and_custom_cmd_bindings(self):
        from core.hook_macos import MacKeyboardHook

        noop = lambda: None
        hook = MacKeyboardHook(
            on_triple_space=noop,
            on_selection_translate=noop,
            on_screenshot_translate=noop,
            on_voice_input=noop,
            on_open_main=noop,
        )
        actions = {a: (mods, key) for a, mods, key in hook._actions_from_hotkeys(None)}
        self.assertEqual(actions["selection"], (frozenset({"Cmd", "Shift"}), "E"))
        self.assertEqual(actions["screenshot"], (frozenset({"Cmd", "Shift"}), "X"))
        self.assertEqual(actions["workbench"], (frozenset({"Cmd", "Shift"}), "M"))
        self.assertEqual(actions["voice"], (frozenset({"Cmd", "Shift"}), "L"))
        # 没接回调的动作不进判定表，组合键放行
        partial = MacKeyboardHook(on_selection_translate=noop)
        self.assertNotIn("workbench",
                         {a for a, _m, _k in partial._actions_from_hotkeys(None)})

        hook.update_hotkeys({**DEFAULT_HOTKEYS_MAC, "selection": "Command+Shift+Y"})
        actions = {action: (mods, key) for mods, key, action in hook._engine._table}
        self.assertEqual(actions["selection"], (frozenset({"Cmd", "Shift"}), "Y"))
        self.assertEqual(hook._engine.handle_key_down("Y", frozenset({"Cmd", "Shift"})),
                         ("selection", True))
        # 系统保留组合在钩子里也会被拒绝并回退到默认值
        hook.update_hotkeys({**DEFAULT_HOTKEYS_MAC, "selection": "Cmd+Q"})
        actions = {action: (mods, key) for mods, key, action in hook._engine._table}
        self.assertEqual(actions["selection"], (frozenset({"Cmd", "Shift"}), "E"))


if __name__ == "__main__":
    unittest.main()
