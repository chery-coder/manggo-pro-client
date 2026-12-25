"""自定义全局热键：组合键解析、校验、平台默认与展示。

组合键格式：修饰键 + 主键，用 "+" 连接，例如 "Cmd+Shift+E"、"Alt+Q"。

跨平台口径（设置页录制与配置加载共用同一套校验）：
- **macOS 遵循 Apple 人机界面指南**：Command 作为自定义快捷键的主修饰键，
  Shift 作辅助，避免 Control 与裸 Option 组合（⌥Q/⌥W 等会在输入框里产出
  œ/∑ 等字符）；避开系统标准快捷键（⌘Q/W/M/Space、⇧⌘3/4/5、⌥⌘D 等），
  也不占用裸 ⌘+字母（属于系统与当前 App 的菜单快捷键）。修饰键规范顺序为
  ⌃ Ctrl、⌥ Option(Alt)、⇧ Shift、⌘ Command；展示用 Mac 符号（⇧⌘E）。
- **Windows / Linux 沿用既有默认**：Alt+Q / Alt+W / Alt+M / Alt+Space；
  Win 键不支持录入（系统占用多，钩子抢不到）。
- 必须带至少一个修饰键；主键只允许字母 A-Z、数字 0-9、F1-F12、Space。
- 4 个动作的组合键不得重复；非法或重复的配置在加载时回退到当前平台默认值，
  在设置页保存时直接拒绝保存并提示。

修饰键别名：Command/Cmd → Cmd，Option/Opt/Alt → Alt，Control/Ctrl → Ctrl，
Shift → Shift。内部统一保留 'Alt' 指代 Option，后端按平台翻译。
"""

import sys
from typing import Dict, FrozenSet, Optional, Tuple

IS_MAC = sys.platform == "darwin"

# 动作 key -> 说明（设置页按这个顺序展示）
ACTION_ORDER = ("selection", "screenshot", "workbench", "voice")
ACTION_NAMES = {
    "selection": "划选文本悬浮翻译",
    "screenshot": "全屏截图 OCR 翻译",
    "workbench": "呼出桌面翻译工作台",
    "voice": "语音输入与实时听写",
}

# Windows / Linux 历史默认（老用户配置、托盘/稿面契约均沿用）
DEFAULT_HOTKEYS_WINDOWS: Dict[str, str] = {
    "selection": "Alt+Q",
    "screenshot": "Alt+W",
    "workbench": "Alt+M",
    "voice": "Alt+Space",
}

# macOS 默认：遵循 Apple HIG，以 Command 为主修饰键并搭配 Shift，
# 不使用裸 Option 组合（⌥Q 等会键入 œ 等字符）、不使用裸 ⌘+字母
# （那是系统/当前 App 的菜单快捷键），并避开 Apple 官方文档列出的
# 全部系统组合（如 ⇧⌘3/4/5 截屏、⌥⌘D 程序坞、⇧⌘R 隔空投送）。
# 菜单按 Apple HIG 顺序（⌃⌥⇧⌘）显示为 ⇧⌘E / ⇧⌘X / ⇧⌘M / ⇧⌘L。
# - Cmd+Shift+E  划选翻译
# - Cmd+Shift+X  截图 OCR（X = 裁剪截屏）
# - Cmd+Shift+M  呼出工作台（M = Manggo）
# - Cmd+Shift+L  语音听写（L = Listen）
DEFAULT_HOTKEYS_MAC: Dict[str, str] = {
    "selection": "Cmd+Shift+E",
    "screenshot": "Cmd+Shift+X",
    "workbench": "Cmd+Shift+M",
    "voice": "Cmd+Shift+L",
}

DEFAULT_HOTKEYS: Dict[str, str] = (
    dict(DEFAULT_HOTKEYS_MAC) if IS_MAC else dict(DEFAULT_HOTKEYS_WINDOWS)
)

# 修饰键规范顺序：Apple HIG 的 Control, Option, Shift, Command；
# 对 Windows 而言 Ctrl 在 Alt 前也符合常见书写习惯。
_MODIFIERS = ("Ctrl", "Alt", "Shift", "Cmd")
_MODIFIER_ALIAS = {
    "alt": "Alt", "option": "Alt", "opt": "Alt",
    "ctrl": "Ctrl", "control": "Ctrl",
    "shift": "Shift",
    "cmd": "Cmd", "command": "Cmd",
}
_MODIFIER_VK = {"Alt": 0x12, "Ctrl": 0x11, "Shift": 0x10}

# macOS 系统级保留组合：全局钩子绝不能吞掉，否则会影响退出、复制粘贴、
# 聚焦搜索、系统截屏、程序坞/访达等基础操作。以规范化键名（⌃⌥⇧⌘）列出。
# 裸 ⌘+字母/空格属于系统与当前 App 的菜单快捷键，整体保留；自定义全局
# 快捷键应至少再组合 ⇧ / ⌥ / ⌃ 之一（Apple HIG 的推荐做法）。
MAC_RESERVED_SHORTCUTS = frozenset(
    [f"Cmd+{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"] + ["Cmd+Space"] + [
        "Shift+Cmd+Q", "Shift+Cmd+H", "Shift+Cmd+I", "Shift+Cmd+K",
        "Shift+Cmd+N", "Shift+Cmd+O", "Shift+Cmd+P", "Shift+Cmd+R",
        "Shift+Cmd+T", "Shift+Cmd+C", "Shift+Cmd+D", "Shift+Cmd+F",
        "Shift+Cmd+G", "Shift+Cmd+U", "Shift+Cmd+Z",
        "Shift+Cmd+3", "Shift+Cmd+4", "Shift+Cmd+5",
        "Alt+Cmd+H", "Alt+Cmd+L", "Alt+Cmd+M", "Alt+Cmd+W",
        "Alt+Cmd+D", "Alt+Cmd+P", "Alt+Cmd+S", "Alt+Cmd+T",
        "Alt+Cmd+R", "Alt+Cmd+C", "Alt+Cmd+V", "Alt+Cmd+Y",
        "Alt+Cmd+I", "Alt+Cmd+O", "Alt+Cmd+N", "Alt+Cmd+E",
        "Alt+Cmd+Space",
        "Ctrl+Cmd+Q", "Ctrl+Cmd+Space", "Ctrl+Cmd+D", "Ctrl+Cmd+F",
        "Ctrl+Cmd+T", "Ctrl+Cmd+N",
    ]
)

_MAIN_KEY_VK = {"Space": 0x20}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    _MAIN_KEY_VK[_c] = ord(_c)
for _i in range(1, 13):
    _MAIN_KEY_VK[f"F{_i}"] = 0x6F + _i

_MAC_MODIFIER_SYMBOL = {"Ctrl": "⌃", "Alt": "⌥", "Shift": "⇧", "Cmd": "⌘"}


def default_hotkeys(is_mac: Optional[bool] = None) -> Dict[str, str]:
    """返回当前（或指定）平台的默认组合键副本。"""
    mac = IS_MAC if is_mac is None else is_mac
    return dict(DEFAULT_HOTKEYS_MAC if mac else DEFAULT_HOTKEYS_WINDOWS)


def _parse_hotkey_syntax(
    text: str, allow_cmd: bool
) -> Optional[Tuple[FrozenSet[str], int, str]]:
    """纯语法解析，不检查 macOS 系统保留组合（供保留组合提示使用）。"""
    if not isinstance(text, str):
        return None
    parts = [p.strip() for p in text.split("+")]
    if len(parts) < 2 or any(not p for p in parts):
        return None
    mods = set()
    for part in parts[:-1]:
        name = _MODIFIER_ALIAS.get(part.lower())
        if name is None:
            return None
        mods.add(name)
    if "Cmd" in mods and not allow_cmd:
        return None
    main = parts[-1].upper()
    if main == "SPACE":
        main = "Space"
    vk = _MAIN_KEY_VK.get(main)
    if vk is None or not mods:
        return None
    ordered = [m for m in _MODIFIERS if m in mods]
    return (frozenset(mods), vk, "+".join(ordered + [main]))


def is_reserved_mac_hotkey(text: str) -> bool:
    """判断组合键是否命中 macOS 系统保留快捷键（用于给出明确提示）。"""
    parsed = _parse_hotkey_syntax(text, allow_cmd=True)
    return parsed is not None and parsed[2] in MAC_RESERVED_SHORTCUTS


def parse_hotkey(
    text: str, allow_cmd: Optional[bool] = None
) -> Optional[Tuple[FrozenSet[str], int, str]]:
    """解析组合键字符串。

    返回 (修饰键集合, 主键虚拟键码, 规范化字符串)，非法返回 None。
    规范化：修饰键按 Apple HIG 的 Ctrl、Alt、Shift、Cmd 顺序，主键大写，如
    "Shift+Cmd+e" -> "Shift+Cmd+E"；"Command+Shift+Space" -> "Shift+Cmd+Space"。
    Cmd 仅在 macOS（allow_cmd=True）下允许录入；macOS 系统保留组合一并拒绝。
    """
    parsed = _parse_hotkey_syntax(text, IS_MAC if allow_cmd is None else allow_cmd)
    if parsed is None:
        return None
    mods, _vk, label = parsed
    if "Cmd" in mods and label in MAC_RESERVED_SHORTCUTS:
        return None
    return parsed


def modifier_vks(mods: FrozenSet[str]) -> FrozenSet[int]:
    return frozenset(_MODIFIER_VK[m] for m in mods)


def format_hotkey(combo: str, mac_style: Optional[bool] = None) -> str:
    """展示层格式化：macOS 用 Apple 符号（Cmd+Shift+E -> ⇧⌘E），
    其他平台保留既有空格排版（Alt+M -> Alt M）。

    非法字符串直接做简单替换兜底，不抛异常。
    """
    mac = IS_MAC if mac_style is None else mac_style
    if not mac:
        return combo.replace("+", " ")
    parsed = parse_hotkey(combo, allow_cmd=True)
    if parsed is None:
        return combo.replace("+", " ")
    parts = parsed[2].split("+")
    return "".join(_MAC_MODIFIER_SYMBOL.get(p, p) for p in parts[:-1]) + parts[-1]


def normalize_hotkeys(raw, is_mac: Optional[bool] = None) -> Dict[str, str]:
    """把配置里的 hotkeys 规整成 4 个动作的完整映射。

    缺失、类型不对、非法、重复的项一律回退：先回退到该动作在当前平台的默认值，
    默认值也被占了就找一个还没被用的默认值顶上。保证钩子永远有一套
    4 个互不重复、能用的组合键；回退后的结果会在设置页如实显示出来。
    """
    mac = IS_MAC if is_mac is None else is_mac
    defaults = default_hotkeys(mac)
    result: Dict[str, str] = {}
    seen = set()
    defaults_pool = [defaults[a] for a in ACTION_ORDER]
    for action in ACTION_ORDER:
        candidate = None
        if isinstance(raw, dict):
            parsed = parse_hotkey(raw.get(action, ""), allow_cmd=mac)
            if parsed is not None:
                candidate = parsed[2]
        if candidate is None or candidate in seen:
            candidate = defaults[action]
        if candidate in seen:
            for d in defaults_pool:
                if d not in seen:
                    candidate = d
                    break
            else:
                candidate = defaults[action]  # 理论上到不了：4 动作、4 默认值
        seen.add(candidate)
        result[action] = candidate
    return result


def validate_hotkeys(raw, is_mac: Optional[bool] = None) -> Optional[str]:
    """校验一套待保存的组合键，返回错误文案，无错误返回 None。"""
    mac = IS_MAC if is_mac is None else is_mac
    if not isinstance(raw, dict):
        return "热键配置格式不正确"
    seen = {}
    hint = (
        "请用 ⌘ Command / ⌥ Option / ⇧ Shift / ⌃ Control + 字母、数字、F1-F12 或 Space"
        "（⌘ 需再搭配 ⇧ / ⌥ / ⌃，并避开系统快捷键）"
        if mac else
        "请用 Alt / Ctrl / Shift + 字母、数字、F1-F12 或 Space"
    )
    for action in ACTION_ORDER:
        text = raw.get(action, "")
        parsed = parse_hotkey(text, allow_cmd=mac)
        if parsed is None:
            if mac and is_reserved_mac_hotkey(text):
                return f"“{ACTION_NAMES[action]}”的组合键与 macOS 系统快捷键冲突，请换一个"
            return f"“{ACTION_NAMES[action]}”的组合键“{text}”无效，{hint}"
        if parsed[2] in seen:
            return f"“{ACTION_NAMES[action]}”与“{ACTION_NAMES[seen[parsed[2]]]}”的组合键重复（{parsed[2]}），请换一个"
        seen[parsed[2]] = action
    return None
