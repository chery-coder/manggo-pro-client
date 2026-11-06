"""术语表读写 / 命中 / CSV 往返 / 版本号（FR-2，架构 §2.1 N05）。

落盘位置由调用方给 ``path``（通常 ``paths.data_file("glossary.json")``）；
本模块的文件读写只发生在明确标注的 ``load_glossary`` / ``save_glossary``
两个服务函数里，其余全部是纯函数，零 Qt、零网络。

版本号口径（D-12）：每次写操作（增 / 删 / CSV 导入）``version += 1``，
保证「改术语表 → 缓存键必变」可测；不按内容 hash。
"""
from __future__ import annotations

import csv
import io
import json
import os
from dataclasses import dataclass, field
from typing import Iterable

_CSV_COLUMNS: tuple[str, ...] = ("source", "target", "case_sensitive")


@dataclass
class GlossaryEntry:
    """一条术语映射。"""

    source: str
    target: str
    case_sensitive: bool = False


@dataclass
class Glossary:
    """术语表整体；``version`` 参与缓存键计算。"""

    version: int = 0
    entries: list[GlossaryEntry] = field(default_factory=list)


def _as_bool(value: object) -> bool:
    """把 JSON / CSV 里的大小写标志统一成 bool。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def _copy_entry(entry: GlossaryEntry) -> GlossaryEntry:
    """返回条目的副本，避免调用方持有可变引用污染术语表。"""
    return GlossaryEntry(entry.source, entry.target, bool(entry.case_sensitive))


def load_glossary(path: str) -> Glossary:
    """从 JSON 文件读术语表；文件不存在 / 损坏时返回空表（安全默认）。

    JSON 结构：``{"version": int, "entries": [{source, target, case_sensitive}]}``。
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return Glossary()
    if not isinstance(data, dict):
        return Glossary()
    try:
        version = int(data.get("version", 0) or 0)
    except (TypeError, ValueError):
        version = 0
    entries: list[GlossaryEntry] = []
    raw_entries = data.get("entries") or []
    if isinstance(raw_entries, list):
        for item in raw_entries:
            if not isinstance(item, dict):
                continue
            source = str(item.get("source") or "").strip()
            if not source:
                continue
            entries.append(
                GlossaryEntry(source, str(item.get("target") or ""), _as_bool(item.get("case_sensitive")))
            )
    return Glossary(version, entries)


def save_glossary(path: str, glossary: Glossary) -> None:
    """把术语表原子地写回 JSON 文件（同目录临时文件 + os.replace）。"""
    payload = {
        "version": int(glossary.version),
        "entries": [
            {"source": e.source, "target": e.target, "case_sensitive": bool(e.case_sensitive)}
            for e in glossary.entries
        ],
    }
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def add_entry(
    glossary: Glossary,
    source: str,
    target: str,
    case_sensitive: bool = False,
) -> Glossary:
    """新增 / 替换一条术语，返回**新** ``Glossary``（``version += 1``）。

    同 source 的旧条目先移除（按新条目的大小写规则判定），避免重复命中；
    空 source 视为无效输入，原样返回副本且不递增版本。
    """
    src = (source or "").strip()
    if not src:
        return Glossary(glossary.version, [_copy_entry(e) for e in glossary.entries])
    entries = [
        _copy_entry(e)
        for e in glossary.entries
        if not _same_source(e.source, src, bool(case_sensitive))
    ]
    entries.append(GlossaryEntry(src, target or "", bool(case_sensitive)))
    return Glossary(glossary.version + 1, entries)


def remove_entry(glossary: Glossary, source: str, case_sensitive: bool | None = None) -> Glossary:
    """删除匹配 source 的条目，返回新 ``Glossary``。

    Args:
        glossary: 原术语表。
        source: 要删除的原文。
        case_sensitive: ``None`` 表示按各条目自身的大小写规则比较。

    Returns:
        有删除时 ``version += 1``；无匹配时返回同版本副本。
    """
    src = (source or "").strip()
    kept: list[GlossaryEntry] = []
    for entry in glossary.entries:
        sensitive = entry.case_sensitive if case_sensitive is None else bool(case_sensitive)
        if _same_source(entry.source, src, sensitive):
            continue
        kept.append(_copy_entry(entry))
    if len(kept) == len(glossary.entries):
        return Glossary(glossary.version, kept)
    return Glossary(glossary.version + 1, kept)


def _same_source(left: str, right: str, case_sensitive: bool) -> bool:
    """按大小写规则比较两个 source。"""
    if case_sensitive:
        return left == right
    return left.lower() == right.lower()


def match_entries(text: str, glossary: Glossary) -> list[GlossaryEntry]:
    """返回在 ``text`` 中命中的术语条目（保持术语表顺序，不重复）。"""
    if not text:
        return []
    matched: list[GlossaryEntry] = []
    for entry in glossary.entries:
        if not entry.source:
            continue
        haystack = text if entry.case_sensitive else text.lower()
        needle = entry.source if entry.case_sensitive else entry.source.lower()
        if needle and needle in haystack:
            matched.append(_copy_entry(entry))
    return matched


def build_glossary_prompt(matched: Iterable[GlossaryEntry]) -> str:
    """把**本次命中的**条目拼成 system prompt 片段；无命中返回空串。

    只拼传入的条目，绝不把整张术语表塞进请求（FR-2 验收）。
    """
    lines = ["术语表（请严格遵守以下译法，不要自行改写）："]
    for entry in matched:
        lines.append(f"{entry.source} -> {entry.target}")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


def to_csv(glossary: Glossary) -> str:
    """术语表 → CSV 文本（含表头，``csv`` 模块生成，``newline=""``）。"""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(list(_CSV_COLUMNS))
    for entry in glossary.entries:
        writer.writerow([entry.source, entry.target, "1" if entry.case_sensitive else "0"])
    return buffer.getvalue()


def from_csv(text: str, glossary: Glossary) -> Glossary:
    """CSV 文本 → 新 ``Glossary``（导入是写操作，``version += 1``）。

    缺列 / 空行 / 非法行一律跳过；解析失败不会抛异常，返回空条目新表。
    """
    entries: list[GlossaryEntry] = []
    try:
        reader = csv.DictReader(io.StringIO(text or ""))
        for row in reader:
            if not isinstance(row, dict):
                continue
            source = str(row.get("source") or "").strip()
            if not source:
                continue
            entries.append(
                GlossaryEntry(
                    source,
                    str(row.get("target") or ""),
                    _as_bool(row.get("case_sensitive")),
                )
            )
    except (csv.Error, TypeError, ValueError):
        entries = []
    return Glossary(glossary.version + 1, entries)
