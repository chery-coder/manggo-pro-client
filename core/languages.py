"""8 语言表：内部码 / 显示名 / 提示词名 / 各通道语言码的**单一数据源**。

架构 §3.1 / §6.2：内部码沿用既有 ``zh-CN`` / ``en``（DB 与 translator
映射零迁移），新增 6 种用 ISO 639-1 小写；``auto`` = 自动、``und`` =
不可判定。任何模块都不得自行硬编码语言码字符串，一律走本表的函数。

本模块属于 core 纯函数层：不 import Qt、不读写配置 / 数据库 / 网络。
"""
from __future__ import annotations

from dataclasses import dataclass

# 哨兵码（不是表内语言，只用于「自动」与「不可判定」）。
AUTO: str = "auto"
UND: str = "und"


@dataclass(frozen=True)
class Language:
    """一种受支持语言的全部通道口径。

    Attributes:
        code: 内部码，如 ``zh-CN`` / ``en`` / ``ja``。
        name_zh: 下拉框显示名。
        prompt_name: LLM 提示词里的人话名（``Japanese`` 等）。
        youdao: 有道通道码；有道是 ``Auto→Auto`` 无法指定方向，故一律 ``None``。
        google: Google gtx ``sl`` / ``tl`` 码。
        mymemory: MyMemory ``langpair`` 码。
        tts: SAPI / say / espeak 语言码。
        ocr_model: OCR 权重键（默认中英 / 日 / 韩）。
        has_spaces: 是否有空格分词（B 取词：有空格语言支持自动取词）。
    """

    code: str
    name_zh: str
    prompt_name: str
    youdao: str | None
    google: str
    mymemory: str
    tts: str
    ocr_model: str
    has_spaces: bool


LANGUAGES: tuple[Language, ...] = (
    Language("zh-CN", "中文 (简体)", "Simplified Chinese", None, "zh-CN", "zh", "zh", "zh_en", False),
    Language("en", "English", "English", None, "en", "en", "en", "zh_en", True),
    Language("ja", "日本語", "Japanese", None, "ja", "ja", "ja", "ja", False),
    Language("ko", "한국어", "Korean", None, "ko", "ko", "ko", "ko", True),
    Language("fr", "Français", "French", None, "fr", "fr", "fr", "zh_en", True),
    Language("de", "Deutsch", "German", None, "de", "de", "de", "zh_en", True),
    Language("es", "Español", "Spanish", None, "es", "es", "es", "zh_en", True),
    Language("ru", "Русский", "Russian", None, "ru", "ru", "ru", "zh_en", True),
)

_CODE_INDEX: dict[str, Language] = {lang.code: lang for lang in LANGUAGES}
_DEFAULT_OCR_MODEL: str = LANGUAGES[0].ocr_model  # zh_en：老用户零感知


def by_code(code: str) -> Language | None:
    """按内部码取语言条目；未知码 / 哨兵码返回 ``None``。"""
    return _CODE_INDEX.get(code or "")


def all_codes() -> list[str]:
    """返回全部 8 个内部码（顺序与 ``LANGUAGES`` 一致）。"""
    return [lang.code for lang in LANGUAGES]


def display_names() -> list[str]:
    """返回全部显示名，供 UI 下拉框使用。"""
    return [lang.name_zh for lang in LANGUAGES]


def channel_code(code: str, channel: str) -> str | None:
    """取指定通道的语言码；不支持该通道 / 未知语言返回 ``None``。

    ``auto`` 对 Google / MyMemory 仍返回 ``auto``（它们支持自动检测源语言），
    对有道返回 ``None``（有道无法指定目标语言，见架构 D-4）。
    """
    if code == AUTO:
        return None if channel == "youdao" else AUTO
    if code == UND:
        return None
    lang = by_code(code)
    if lang is None:
        return None
    if channel == "youdao":
        return lang.youdao
    if channel == "google":
        return lang.google
    if channel == "mymemory":
        return lang.mymemory
    return None


def prompt_name(code: str) -> str:
    """LLM 提示词里的人话语言名；未知码原样返回（不冒充已支持语言）。"""
    lang = by_code(code)
    if lang is None:
        return code or AUTO
    return lang.prompt_name


def tts_code(code: str) -> str:
    """TTS 语言码；未知码原样返回，由 TTS 层决定显式提示缺声音。"""
    lang = by_code(code)
    if lang is None:
        return code or AUTO
    return lang.tts


def ocr_model_key(code: str) -> str:
    """OCR 模型键；未知语言回落到默认中英模型（G：老用户零感知）。"""
    lang = by_code(code)
    if lang is None:
        return _DEFAULT_OCR_MODEL
    return lang.ocr_model


def has_spaces(code: str) -> bool:
    """该语言是否有空格分词（B 取词范围：有空格语言 + 任意选中文本）。"""
    lang = by_code(code)
    if lang is None:
        return True
    return lang.has_spaces
