# -*- coding: utf-8 -*-
"""CSV 冻结列名导出 + 可插拔导出器注册表（架构 §3.8，零 Qt）。

跑法（仓库根目录）：python tests/test_exporters.py
"""
import csv
import io
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import exporters


class CsvExporterTest(unittest.TestCase):
    def test_columns_are_frozen(self):
        self.assertEqual(
            exporters.CSV_COLUMNS,
            (
                "Front", "Back", "Kind", "Phonetic", "POS", "Example",
                "Note", "CreatedAt", "ReviewStage", "ReviewDue",
            ),
        )

    def test_export_header_and_row_mapping(self):
        records = [
            {
                "source_text": "modularity",
                "target_text": "模块性",
                "kind": "word",
                "phonetic": "/ˌmɒdʒʊˈlærɪti/",
                "pos": "n.",
                "example": "The modularity is excellent.",
                "note": "词根 module",
                "created_at": "2026-11-06 10:00:00",
                "review_stage": 2,
                "review_due": "2026-11-10",
            }
        ]
        text = exporters.export(records)
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0], list(exporters.CSV_COLUMNS))
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            rows[1],
            [
                "modularity", "模块性", "word", "/ˌmɒdʒʊˈlærɪti/", "n.",
                "The modularity is excellent.", "词根 module",
                "2026-11-06 10:00:00", "2", "2026-11-10",
            ],
        )

    def test_empty_records_only_header(self):
        rows = list(csv.reader(io.StringIO(exporters.export([]))))
        self.assertEqual(rows, [list(exporters.CSV_COLUMNS)])

    def test_missing_fields_become_empty_cells(self):
        text = exporters.export([{"source_text": "a", "target_text": "b"}])
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[1][0], "a")
        self.assertEqual(rows[1][2], "")
        self.assertEqual(len(rows[1]), len(exporters.CSV_COLUMNS))

    def test_sensitive_fields_are_not_exported(self):
        text = exporters.export(
            [{"source_text": "a", "target_text": "b", "llm_api_key": "SECRET-KEY", "cache_key": "abc"}]
        )
        self.assertNotIn("SECRET-KEY", text)
        self.assertNotIn("cache_key", text)

    def test_utf8_bom_constant_exists_but_text_is_clean(self):
        self.assertEqual(exporters.UTF8_BOM, "\ufeff")
        self.assertFalse(exporters.export([]).startswith("\ufeff"))


class ExporterRegistryTest(unittest.TestCase):
    def test_register_and_dispatch(self):
        class DummyExporter(exporters.Exporter):
            name = "dummy-for-test"
            extension = ".txt"

            def export(self, records):
                return "dummy:" + str(len(records))

        ex = DummyExporter()
        exporters.register_exporter(ex)
        self.assertEqual(exporters.export([{"a": 1}], "dummy-for-test"), "dummy:1")
        self.assertIn(ex, exporters._EXPORTERS.values())

    def test_unknown_name_is_explicit_error(self):
        with self.assertRaises(KeyError):
            exporters.export([], "definitely-not-registered")

    def test_base_exporter_does_not_fake_success(self):
        with self.assertRaises(NotImplementedError):
            exporters.Exporter().export([])

    def test_register_requires_name(self):
        with self.assertRaises(ValueError):
            exporters.register_exporter(exporters.Exporter())


if __name__ == "__main__":
    unittest.main()
