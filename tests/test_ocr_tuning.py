# -*- coding: utf-8 -*-
"""OCR 提速的守卫测试（1.0.48）：预热 + 关分类器 + 检测封顶。

沙箱基准（1680x1050、14 行文本）：默认配置热态约 3.7-4.2s，
关 cls 约 3.2s，再加检测封顶约 2.9s；冷启动首跑约 7.8s——
预热就是把这笔账挪到启动后台付掉。
"""
import os
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class OcrTuningTest(unittest.TestCase):
    SRC = _read("core", "ocr.py")

    def test_engine_tuning_kwargs(self):
        self.assertIn("use_cls=False", self.SRC)
        self.assertIn("det_limit_side_len=960", self.SRC)
        self.assertIn('det_limit_type="max"', self.SRC)
        self.assertIn("max_side_len=1600", self.SRC)

    def test_warm_up_exists_and_is_guarded(self):
        self.assertIn("def warm_up(self)", self.SRC)
        self.assertIn("warm-up failed", self.SRC)
        # 引擎创建必须带锁（预热线程与截图线程会并发首触发）
        self.assertIn("threading.Lock", self.SRC)

    def test_main_schedules_warm_up(self):
        main = _read("main.py")
        self.assertIn("ocr_engine.warm_up()", main)
        self.assertIn("_warm_ocr_later", main)


if __name__ == "__main__":
    unittest.main()
