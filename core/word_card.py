"""B 的词卡提示词拼装 + JSON 容错解析（架构 §2.1 N11）。

大模型返回非 JSON / 多余文字 / 缺字段时**退化成纯文本显示，不报错**
（PRD 第 5 节 B 验收 / 架构 §6.3 的唯一例外）。退化时仍返回完整的
``WORD_CARD_FIELDS`` 键（值为空），让 UI 可以直接索引而不崩溃，其中
``definitions`` 固定为 ``[原文]``。
"""
from __future__ import annotations

import json

from core import languages

WORD_CARD_FIELDS: tuple[str, ...] = (
    "word",
    "phonetic",
    "pos",
    "definitions",
    "example",
    "example_translation",
)


def build_word_prompt(word: str, lang: str) -> str:
    """拼装查词提示词，要求模型只返回指定字段的 JSON。"""
    language_name = languages.prompt_name(lang)
    fields = ", ".join(WORD_CARD_FIELDS)
    return (
        f"你是{language_name}词典助手。请为单词「{word}」生成一张词卡，"
        f"只返回一个 JSON 对象，字段为：{fields}。"
        "definitions 必须是字符串数组；没有音标 / 词性 / 例句时用空字符串或空数组。"
        "不要输出 JSON 以外的任何解释文字。"
    )


def _extract_json_object(raw: str) -> dict | None:
    """从可能带代码块 / 前后废话的文本里截出第一个 JSON 对象。"""
    text = (raw or "").strip()
    if not text:
        return None
    # 去掉 markdown 代码围栏（```json ... ```）。
    if "```" in text:
        parts = text.split("```")
        if len(parts) >= 3:
            inner = parts[1]
            if inner.lower().startswith("json"):
                inner = inner[4:]
            text = inner.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _fallback(raw: str) -> dict:
    """非 JSON 时的退化词卡：definitions 放原文，其余字段为空。"""
    card: dict = {field: "" for field in WORD_CARD_FIELDS}
    card["definitions"] = [raw]
    return card


def parse_word_card(raw: str) -> dict:
    """解析词卡 JSON，任何异常都退化为纯文本词卡（不抛异常）。

    Returns:
        含 ``word`` / ``phonetic`` / ``pos`` / ``definitions`` / ``example`` /
        ``example_translation`` 六个键的字典；``definitions`` 恒为字符串列表。
    """
    original = (raw or "").strip()
    data = _extract_json_object(original)
    if data is None:
        return _fallback(original)

    card: dict = {}
    for field in WORD_CARD_FIELDS:
        if field == "definitions":
            continue
        value = data.get(field, "")
        card[field] = "" if value is None else str(value)

    definitions = data.get("definitions")
    if isinstance(definitions, str):
        definitions = [definitions]
    elif isinstance(definitions, (list, tuple)):
        definitions = [str(item) for item in definitions if item is not None]
    else:
        definitions = []
    if not definitions:
        # 缺字段 / 空数组：退化，至少把原文显示出来。
        definitions = [original] if original else []
    card["definitions"] = definitions
    return card
