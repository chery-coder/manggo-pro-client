"""风格模板 / 提示词迁移表的**单一数据源**（架构 §1.1 / A12 / D-16）。

4 条模板文案与 5 条精确匹配迁移条目从 ``ui/settings_window.py:142-158``
**逐字下沉**：本批只做下沉，设置窗口里的旧定义先原样保留（T04 才改为
从本模块导入），避免与后续批次冲突。

``migrate_prompt()`` 只做「精确等值匹配 → 替换」，用户自己改过的提示词
一律原样返回（PRD 第 3 节 #5 / D-16）。

本模块属于 core 纯函数层：不 import Qt、不 import UI 模块（依赖方向铁律）。
"""
from __future__ import annotations

import os

# 4 个风格模板：键是设置页下拉框文案，值是写入 llm_prompt 的模板内容。
PROMPT_TEMPLATES: dict[str, str] = {
    "💼 职场商务 & 外企口语": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
    "🎓 学术论文 & 正式严谨": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
    "💬 社交日常 & 俚语口语": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
    "💻 极简代码注释 & 变量": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text."
}

# 2026-10-28：旧提示词把方向写死为「中文→英文」，与翻译器按输入自动
# 追加的方向冲突（英文输入时自相矛盾）。已保存的旧文案（默认/预设/
# 风格模板原文）精确匹配时迁移到中性版；用户自己改过的提示词一律不动。
PROMPT_MIGRATION: dict[str, str] = {
    "You are a professional translator. Translate the given Chinese text directly into idiomatic, natural English. Output ONLY the English translation without quotes or explanations.": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations.",
    "You are an expert bilingual business communicator. Translate the given Chinese text into natural, polite, and professional workplace English. Output ONLY the translated text.": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
    "You are an academic translation assistant. Translate the text into formal, precise academic English with rigorous terminology. Output ONLY the translation.": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
    "You are a native English speaker. Translate the text into casual, authentic, and modern spoken English. Output ONLY the translation.": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
    "You are a software engineer. Translate the text into concise, professional English code comment or commit message format. Output ONLY the translated text.": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text.",
}

# 风格键：``""`` 表示「用用户全局 llm_prompt」。style_process_map 的值
# 只能取这些键；模板名到风格键的映射在模块内闭环，UI 不重复维护。
STYLE_KEYS: tuple[str, ...] = ("", "business", "academic", "social", "code")

_STYLE_TEMPLATE_NAMES: dict[str, str] = {
    "business": "💼 职场商务 & 外企口语",
    "academic": "🎓 学术论文 & 正式严谨",
    "social": "💬 社交日常 & 俚语口语",
    "code": "💻 极简代码注释 & 变量",
}


def normalize_process_name(name: str) -> str:
    """进程名归一化：basename → 去 ``.exe`` → 小写。

    ``C:\\Program Files\\WeChat\\WeChat.exe`` 与 ``wechat.exe`` 都会得到
    ``"wechat"``；空串 / ``None`` 得到 ``""``。路径前缀由 ``basename`` 去掉，
    Windows 反斜杠先统一成正斜杠，避免跨平台走样。
    """
    base = os.path.basename((name or "").replace("\\", "/").strip())
    if base.lower().endswith(".exe"):
        base = base[:-4]
    return base.lower()


def resolve_style(process_name: str, config: dict) -> str:
    """把前台进程名换成一个风格键；查不到就用全局默认风格。

    查表前把 ``config["style_process_map"]`` 的**键也做同样归一化**，
    因此默认值里的 ``"wechat.exe"`` 与传入的 ``"WeChat.exe"`` 能正常命中。
    非 Windows 调用方传空串（架构 §6.8），直接返回 ``default_style``。

    Args:
        process_name: 前台进程名（只在本次函数栈内使用，绝不外泄）。
        config: 运行期配置字典。

    Returns:
        风格键（``STYLE_KEYS`` 之一），默认 ``""``。
    """
    cfg = config or {}
    default_style = cfg.get("default_style") or ""
    key = normalize_process_name(process_name)
    if not key:
        return default_style
    mapping = cfg.get("style_process_map") or {}
    normalized: dict[str, str] = {
        normalize_process_name(str(raw_key)): str(value)
        for raw_key, value in mapping.items()
    }
    return normalized.get(key, default_style)


def style_prompt(style_key: str) -> str:
    """风格键 → 模板文案；空键 / 未知键返回 ``""``（用用户全局提示词）。"""
    template_name = _STYLE_TEMPLATE_NAMES.get(style_key or "")
    if not template_name:
        return ""
    return PROMPT_TEMPLATES.get(template_name, "")


def migrate_prompt(text: str) -> str:
    """旧提示词精确匹配迁移；用户自定义文案原样返回（D-16）。"""
    return PROMPT_MIGRATION.get(text, text)
