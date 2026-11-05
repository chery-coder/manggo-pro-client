# -*- coding: utf-8 -*-
"""OCR 提速的守卫测试：预热接口 + 关分类器 + 检测封顶。

沙箱基准（1680x1050、14 行文本）：默认配置热态约 3.7-4.2s，关 cls 约 3.2s，
再加检测封顶约 2.9s；冷启动首跑约 7.8s——预热就是把这笔账挪到启动后台付掉。
2026-11-04 的 OCR 重写把稳态压到约 1.6s，接口从 warm_up() 换成 preload_async()，
检测侧改用 DET_LIMIT_SIDE_LEN=1280 + DET_LIMIT_TYPE="max"，本测试随之对齐。
"""
import os
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


class OcrTuningTest(unittest.TestCase):
    SRC = _read("core", "ocr.py")

    def test_engine_tuning_kwargs(self):
        # 1) 关角度分类器：截图不会倒置，Cls 只认 0/180，开着是白发一次前向
        self.assertIn("USE_ANGLE_CLS = False", self.SRC)
        # 2) 检测封顶：库默认 'min' 会把小图放大到短边 736，360x110 的选区
        #    被放大成 2409x736；改 'max' + 1280 后小选区 1152ms -> 179ms
        self.assertIn('DET_LIMIT_TYPE = "max"', self.SRC)
        self.assertIn("DET_LIMIT_SIDE_LEN = 1280", self.SRC)

    def test_preload_exists_and_is_guarded(self):
        self.assertIn("def preload_async(self)", self.SRC)
        # 幂等：截图入口可能重复触发，靠 _preload_started 双检拦截
        self.assertIn("_preload_started", self.SRC)
        # 引擎创建必须带锁（预热线程与截图线程会并发首触发）；
        # 用 RLock 是因为 preload 路径会嵌套获取同一把锁
        self.assertIn("threading.RLock", self.SRC)
        # 预热失败不能影响正常识别路径
        self.assertIn("preload failed", self.SRC)

    def test_main_schedules_preload(self):
        main = _read("main.py")
        self.assertIn("ocr_engine.preload_async()", main)
        # 预热要延后到启动完成后，别和界面初始化抢 CPU
        self.assertIn("_warm_ocr_later", main)


if __name__ == "__main__":
    unittest.main()
