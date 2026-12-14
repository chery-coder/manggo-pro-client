# -*- coding: utf-8 -*-
"""FR-3 / G 的 ``recognize_boxes()`` 行框契约（架构 §3.4 / D-6），零 Qt。

覆盖：``[box, text, score]`` 结构、box 为 4 点多边形、坐标为原始图像素；
4K+ 触发 downscale 时除以 scale 映射回原图；``recognize_image()`` 与改造前
同一份 mock 结果**逐字一致**；换语言后契约不变；未安装日 / 韩权重显式报错。

跑法（仓库根目录）：python tests/test_ocr_boxes.py
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    import numpy as np
    from PIL import Image
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"OCR test dependency unavailable: {exc}")

from core import ocr
from core.offline_backend import ModelNotInstalledError

# 同一份 mock 引擎结果，供「改造前逐字一致」与换语言契约共用。
_MOCK_RESULT = [
    ([[10, 20], [110, 20], [110, 50], [10, 50]], "  Hello 世界  ", 0.98),
    (np.array([[0, 60], [80, 60], [80, 90], [0, 90]], dtype=float), "第二行 text", 0.91),
    ([[0, 100], [10, 100], [10, 120], [0, 120]], "   ", 0.42),  # 空文本行：改造前被过滤
    ([[0, 130], [60, 130], [60, 160], [0, 160]], "Third", 0.85),
]
# 改造前 recognize_image() 的拼接口径（逐字照抄，作为回归基准）。
_LEGACY_TEXT = "\n".join(
    item[1].strip() for item in _MOCK_RESULT if item and len(item) >= 2 and item[1].strip()
)
_EXPECTED_TEXT = "Hello 世界\n第二行 text\nThird"


class _FakeEngine:
    """替代 RapidOCR：只记录送入的图像形状并返回固定结果，不加载任何权重。"""

    def __init__(self, result, elapse=None):
        self.result = result
        self.elapse = elapse
        self.shapes = []

    def __call__(self, img_np):
        self.shapes.append(tuple(img_np.shape))
        return self.result, self.elapse


class OcrBoxesTest(unittest.TestCase):
    def setUp(self):
        # 屏蔽日志落盘：单测不应在仓库里写 debug_app.log。
        for name in ("_log_debug", "_log_info"):
            patcher = mock.patch.object(ocr.OCREngine, name, return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def _engine(result=_MOCK_RESULT):
        engine = ocr.OCREngine()
        engine._engine = _FakeEngine(result)
        return engine

    def test_recognize_boxes_structure_and_original_pixel_coords(self):
        image = Image.new("RGB", (1920, 1080), "white")  # 不触发 downscale
        rows = self._engine().recognize_boxes(image)

        self.assertEqual(len(rows), 3)  # 空文本行不进结果
        for row in rows:
            self.assertEqual(len(row), 3)
            self.assertIsInstance(row[0], list)
            self.assertEqual(len(row[0]), 4)  # 4 点多边形
            for point in row[0]:
                self.assertEqual(len(point), 2)
                self.assertTrue(all(isinstance(value, float) for value in point))
            self.assertIsInstance(row[1], str)
            self.assertIsInstance(row[2], float)

        self.assertEqual(
            rows[0][0], [[10.0, 20.0], [110.0, 20.0], [110.0, 50.0], [10.0, 50.0]]
        )
        self.assertEqual(rows[0][1], "  Hello 世界  ")
        self.assertEqual(rows[0][2], 0.98)
        # numpy 数组 box 也能归一化成普通 list。
        self.assertEqual(
            rows[1][0], [[0.0, 60.0], [80.0, 60.0], [80.0, 90.0], [0.0, 90.0]]
        )

    def test_downscale_maps_boxes_back_to_original_pixels(self):
        # 3840x1080 → 长边超过 MAX_INPUT_SIDE=2560，ratio=2/3 → 2560x720（整除）。
        image = Image.new("RGB", (3840, 1080), "white")
        result = [([[10, 20], [110, 20], [110, 50], [10, 50]], "Line", 0.9)]
        engine = self._engine(result)

        rows = engine.recognize_boxes(image)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0][0], [[15.0, 30.0], [165.0, 30.0], [165.0, 75.0], [15.0, 75.0]]
        )
        self.assertEqual(rows[0][1], "Line")
        # 引擎实际收到的是缩放后的 720x2560x3。
        self.assertEqual(engine._engine.shapes, [(720, 2560, 3)])

    def test_recognize_image_output_is_byte_identical_to_pre_change(self):
        image = Image.new("RGB", (1920, 1080), "white")
        engine = self._engine()
        text = engine.recognize_image(image)

        self.assertEqual(text, _EXPECTED_TEXT)
        self.assertEqual(text, _LEGACY_TEXT)
        # 缩放路径同样逐字一致（recognize_image 只读 text）。
        big = Image.new("RGB", (3840, 1080), "white")
        self.assertEqual(self._engine().recognize_image(big), _LEGACY_TEXT)

    def test_empty_result_returns_empty_rows_and_empty_text(self):
        engine = self._engine([])
        image = Image.new("RGB", (640, 160), "white")
        self.assertEqual(engine.recognize_boxes(image), [])
        self.assertEqual(engine.recognize_image(image), "")

    def test_language_switch_keeps_boxes_contract(self):
        for lang, model_key in (("ja", "ja"), ("ko", "ko"), ("zh-CN", "zh_en")):
            with self.subTest(lang=lang):
                engine = ocr.OCREngine()
                engine.set_config({"ocr_model_lang": lang})
                self.assertEqual(engine._model_key(), model_key)
                engine._engine = _FakeEngine(_MOCK_RESULT)
                rows = engine.recognize_boxes(Image.new("RGB", (1920, 1080), "white"))
                self.assertEqual(len(rows), 3)
                self.assertEqual([row[1] for row in rows], ["  Hello 世界  ", "第二行 text", "Third"])
                self.assertEqual(rows[0][0][0], [10.0, 20.0])
                self.assertEqual(engine.recognize_image(Image.new("RGB", (640, 160), "white")), _EXPECTED_TEXT)

    def test_default_language_keeps_builtin_zh_en_kwargs(self):
        engine = ocr.OCREngine(data_dir=self._tmp_dir())
        engine.set_config({"ocr_model_lang": "zh-CN"})
        kwargs = engine._engine_kwargs()
        self.assertIs(kwargs["use_angle_cls"], False)
        self.assertNotIn("rec_model_path", kwargs)  # 老用户零感知：不换模型

    def test_missing_language_model_raises_instead_of_falling_back(self):
        tmp = self._tmp_dir()
        for lang, label in (("ja", "日语"), ("ko", "韩语")):
            with self.subTest(lang=lang):
                engine = ocr.OCREngine(data_dir=tmp)
                engine.set_config({"ocr_model_lang": lang})
                with self.assertRaises(ModelNotInstalledError) as ctx:
                    engine._engine_kwargs()
                self.assertIn(f"未安装{label} OCR 模型，请前往设置下载", str(ctx.exception))
                self.assertNotIn("rec_model_path", engine._kwargs_cache or {})

    def test_manually_placed_language_weight_is_used(self):
        tmp = self._tmp_dir()
        weight = os.path.join(tmp, "ja_PP-OCRv3_rec_infer.onnx")
        with open(weight, "wb") as handle:
            handle.write(b"weights")
        engine = ocr.OCREngine(data_dir=tmp)
        engine.set_config({"ocr_model_lang": "ja"})
        kwargs = engine._engine_kwargs()
        self.assertEqual(kwargs["rec_model_path"], weight)

    def _tmp_dir(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        return tmp.name


if __name__ == "__main__":
    unittest.main()
