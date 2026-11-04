"""
本地 OCR 识别引擎：基于 RapidOCR (PaddleOCR 算法与权重)

速度（1.0.48，用户反馈截图翻译太慢后实测调优，沙箱同图基准）：
- 首次调用原本要现付三笔冷启动账：导入 onnxruntime、建模型
  会话、首次推理的图优化，合计可达热态单次推理的 2 倍以上。
  现在应用启动后由后台线程 warm_up() 先付掉（见 main.py）。
- 关掉方向分类器（use_cls=False）：截图文字永远是正向的，
  分类器纯属白跑——多一个模型、每行多一次推理。实测同图
  输出逐字一致，总耗时降约 15%。
- 检测边长封顶：det_limit_side_len=960（max 型）+ 全图
  max_side_len=1600（原默认 2000），4K 截图不再按大边缩放
  整图再检测，实测再降约 10%；代价是极个别字的识别抖动
  （大小写/末字），与默认配置之间的差异同量级。
"""
import threading

from PIL import Image
from typing import Optional, List

from core.logging import error as _log_error


class OCREngine:
    def __init__(self):
        self._engine = None
        self._lock = threading.Lock()

    def _ensure_engine(self):
        # 双重检查锁：预热线程与截图线程可能同时首触发，只建一个。
        if self._engine is None:
            with self._lock:
                if self._engine is None:
                    from rapidocr_onnxruntime import RapidOCR

                    self._engine = RapidOCR(
                        use_cls=False,
                        det_limit_side_len=960,
                        det_limit_type="max",
                        max_side_len=1600,
                    )
        return self._engine

    def warm_up(self):
        """后台预热：建引擎并跑一张带字小图，把冷启动付清。

        全程吞异常只记日志：OCR 组件损坏（numpy/onnxruntime）
        只能坏 OCR 本身，绝不能拖累应用启动——所以导入也全部
        发生在这里（调用方是后台线程），不在启动路径上。
        """
        try:
            engine = self._ensure_engine()
            import numpy as np
            from PIL import ImageDraw, ImageFont

            img = Image.new("RGB", (720, 200), "white")
            draw = ImageDraw.Draw(img)
            try:
                font = ImageFont.load_default(size=44)
            except Exception:
                font = ImageFont.load_default()
            draw.text((16, 24), "Warm up OCR 1234567890", fill="black", font=font)
            draw.text((16, 110), "Screenshot text line two", fill="black", font=font)
            engine(np.array(img))
        except Exception as e:
            _log_error("OCR", f"warm-up failed: {e}")

    def recognize_image(self, pil_image: Image.Image) -> str:
        """从 PIL Image 中提取文字"""
        engine = self._ensure_engine()
        # numpy 懒加载：启动时 main.py 会 import ocr_engine，顶层导 numpy
        # 会让一次 numpy 损坏（如 macOS 12 上 Accelerate 缺符号）直接杀掉
        # 整个启动；OCR 真用时才导，坏也只坏 OCR，不坏启动。
        import numpy as np

        # 转换为 numpy 数组
        img_np = np.array(pil_image.convert("RGB"))
        result, _ = engine(img_np)
        if not result:
            return ""

        # result 格式为 [[box, text, score], ...]
        lines = [item[1].strip() for item in result if item and len(item) >= 2 and item[1].strip()]
        return "\n".join(lines)


ocr_engine = OCREngine()
