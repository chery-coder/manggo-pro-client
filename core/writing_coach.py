"""C 写作教练：润色提示词 / 修改点 JSON 容错 / 本地词级 diff（架构 §2.1 N12）。

修改点位置由本地 ``difflib.SequenceMatcher`` 计算，**不依赖模型自报位置**；
讲解文本写入 ``history.note``，事后可查（C 验收）。
"""
from __future__ import annotations

import difflib
import json
import re

from core import languages

_TOKEN_RE = re.compile(r"\S+|\s+")


def build_polish_prompt(text: str, lang: str) -> str:
    """拼装润色提示词，要求返回润色文本 + 修改点 JSON 列表。"""
    language_name = languages.prompt_name(lang)
    return (
        f"你是{language_name}写作教练。请润色下面这段文本，只返回一个 JSON 对象："
        '{"polished": "润色后的完整文本", '
        '"edits": [{"old": "原词", "new": "新词", "reason": "一句理由"}]}。'
        "不要输出 JSON 以外的文字。\n\n原文：\n" + (text or "")
    )


def _extract_json(raw: str) -> object | None:
    """从可能带代码块 / 前后废话的文本里截出一段 JSON（对象或数组）。"""
    text = (raw or "").strip()
    if not text:
        return None
    if "```" in text:
        parts = text.split("```")
        if len(parts) >= 3:
            inner = parts[1]
            if inner.lower().startswith("json"):
                inner = inner[4:]
            text = inner.strip()
    # 先看整段能否直接解析：数组 / 对象都支持。
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        pass
    # 再按「首个非空字符」决定截取数组还是对象；否则 ``[{...}]`` 会被
    # 误截成内部第一个对象，导致列表解析结果为空。
    opener, closer = ("[", "]") if text.lstrip().startswith("[") else ("{", "}")
    start = text.find(opener)
    end = text.rfind(closer)
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except (ValueError, TypeError):
            return None
    return None


def parse_edits(raw: str) -> list[dict]:
    """解析修改点列表；非 JSON / 缺字段一律容错，返回尽可能多的合法项。

    每项恒含 ``old`` / ``new`` / ``reason`` 三个字符串键。
    """
    data = _extract_json(raw)
    if isinstance(data, dict):
        data = data.get("edits", data.get("items", []))
    if not isinstance(data, list):
        return []
    edits: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        edits.append(
            {
                "old": str(item.get("old") or ""),
                "new": str(item.get("new") or ""),
                "reason": str(item.get("reason") or ""),
            }
        )
    return edits


def word_diff(before: str, after: str) -> list[tuple[str, str]]:
    """本地词级 diff，返回 ``[(opcode, 片段), ...]``。

    ``opcode`` ∈ ``equal`` / ``replace`` / ``delete`` / ``insert``；
    片段取「变化后的文本」（``delete`` 取变化前），由 UI 做高亮。
    """
    before_tokens = _TOKEN_RE.findall(before or "")
    after_tokens = _TOKEN_RE.findall(after or "")
    matcher = difflib.SequenceMatcher(None, before_tokens, after_tokens)
    result: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            fragment = "".join(after_tokens[j1:j2])
        else:
            fragment = "".join(before_tokens[i1:i2])
        if fragment:
            result.append((tag, fragment))
    return result


def explain_note(edits: list[dict]) -> str:
    """把修改点拼成可读讲解（写入 ``history.note``）；无修改点返回空串。"""
    lines: list[str] = []
    for index, edit in enumerate(edits or [], start=1):
        if not isinstance(edit, dict):
            continue
        old = str(edit.get("old") or "")
        new = str(edit.get("new") or "")
        reason = str(edit.get("reason") or "")
        line = f"{index}. {old} → {new}"
        if reason:
            line += f"：{reason}"
        lines.append(line)
    return "\n".join(lines)
