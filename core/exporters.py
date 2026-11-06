"""D 的 CSV 稳定列名导出 + 可插拔导出器注册表（架构 §3.8 / A4）。

``.apkg`` 需要 ``genanki`` 或自行打包 sqlite + media，与 NFR-7「不引入
新重依赖」冲突，因此本批以 **Anki / Excel 可直接导入的 CSV** 为替代
交付物；``Exporter`` 注册表为后续接 ``.apkg`` 预留插槽，接的时候**不需要
改数据层**。

导出内容只取 ``history`` 的记录字段，不含缓存表 / 术语表 / 日志 / API Key
（NFR-3）。写文件时请用 ``encoding="utf-8-sig"`` 加 BOM（常量
``UTF8_BOM``），保证 Excel 中文不乱码；返回值本身是纯 CSV 文本，以便
``csv.reader`` 精确解析冻结列名。
"""
from __future__ import annotations

import csv
import io

# 冻结列名：Front / Back 是 Anki 原生默认列名，可直接导入。
CSV_COLUMNS: tuple[str, ...] = (
    "Front",
    "Back",
    "Kind",
    "Phonetic",
    "POS",
    "Example",
    "Note",
    "CreatedAt",
    "ReviewStage",
    "ReviewDue",
)

# 写文件用（返回文本里不含 BOM，避免污染 csv.reader 的表头比对）。
UTF8_BOM: str = "\ufeff"

# 列名 → 记录字段名。
_FIELD_MAP: tuple[tuple[str, str], ...] = (
    ("Front", "source_text"),
    ("Back", "target_text"),
    ("Kind", "kind"),
    ("Phonetic", "phonetic"),
    ("POS", "pos"),
    ("Example", "example"),
    ("Note", "note"),
    ("CreatedAt", "created_at"),
    ("ReviewStage", "review_stage"),
    ("ReviewDue", "review_due"),
)


class Exporter:
    """导出器接口：子类给出 ``name`` / ``extension`` 并实现 ``export``。"""

    name: str = ""
    extension: str = ""

    def export(self, records: list[dict]) -> str:
        """把记录导出为文本；基类不提供实现，绝不返回原文冒充成功。"""
        raise NotImplementedError("Exporter.export 必须由子类实现")


class CSVExporter(Exporter):
    """冻结列名的 CSV 导出器（标准库 ``csv``，``newline=""``）。"""

    name: str = "csv"
    extension: str = ".csv"

    def export(self, records: list[dict]) -> str:
        """导出 CSV 文本；无记录时只输出表头。"""
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(list(CSV_COLUMNS))
        for record in records or []:
            row = []
            for _column, field in _FIELD_MAP:
                value = record.get(field, "") if isinstance(record, dict) else ""
                row.append("" if value is None else value)
            writer.writerow(row)
        return buffer.getvalue()


_EXPORTERS: dict[str, Exporter] = {}


def register_exporter(exporter: Exporter) -> None:
    """注册（或按同名覆盖）一个导出器。"""
    if not exporter or not getattr(exporter, "name", ""):
        raise ValueError("导出器必须提供非空的 name")
    _EXPORTERS[exporter.name] = exporter


def export(records: list[dict], name: str = "csv") -> str:
    """按名字调用导出器；未注册的名字抛 ``KeyError``（不静默降级）。"""
    exporter = _EXPORTERS.get(name)
    if exporter is None:
        raise KeyError(f"未注册的导出器：{name}")
    return exporter.export(records)


# 默认注册 CSV，保证开箱可用。
register_exporter(CSVExporter())
