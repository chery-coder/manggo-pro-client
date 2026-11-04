"""
本地 OCR 识别引擎：基于 RapidOCR (PaddleOCR 算法与权重)

性能优化（2026-11-01，全部结论来自 tools/bench_ocr.py 的实测，不是拍脑袋调参）：

1) det 缩放策略 min → max（本轮最大的一笔收益）
   库默认 limit_type='min'：只要短边小于 736 就**放大**到 736。于是 360x110 的一小块
   选区会被放大成 2409x736 才送去检测，白白多算十几倍像素。改成 'max'+1280 后同一张图
   1152ms → 190ms（约 5 倍）；1920x1080 整屏 3080ms → 2514ms 且识别行数不减。
   更关键的是质量也变好了：放大出来的图会把同一行顶栏切成「文件(F) / 编辑(E) / 视图」
   三个碎片框，'max' 下是完整的一行。所以这不是「用精度换速度」，是双赢。

2) rec_batch_num 保持默认 6，不要调大
   实测调到 16 反而更慢：1920x1080 从 3080ms 恶化到 3730ms（ORT 在大 batch 下这套 CPU
   上不如小 batch 划算）。这条特意写在这里，免得以后有人再"顺手优化"一次。

3) 首帧惩罚客观存在，预热只能摊掉一部分
   同一张 1920 图：进程内首次 ~6.0s、之后稳态 ~3.3s，多出来的约 2.7s 是首次推理的
   ORT 图执行计划、线程池与内存的一次性开销，且**开着哪个尺寸的图预热就去不掉哪个尺寸的
   惩罚**（用同尺寸图预热后首帧仍是 6.0s）。所以预热的目标不是消灭它，而是把「加载模型 +
   import cv2/onnxruntime + 构造引擎」这 ~0.5-1.5s 提前到用户拉框的时候付掉，
   别让他松手之后才发现要排队。

4) 为什么不在起来就无脑常驻加载
   引擎常驻会占几百 MB 内存，而相当一部分用户压根不用截图翻译。折中做法：截图遮罩弹起
   时（preload_async）才开始加载——从热键按下到用户拖完框通常有 1-3 秒，刚好够加载完。
"""
import threading

from PIL import Image

# det 送入网络的尺寸上限（limit_type='max'：原图长边超过它才缩，短图不放大）
DET_LIMIT_SIDE_LEN = 1280
DET_LIMIT_TYPE = "max"

# 方向分类器：只认 0/180 度（Cls.label_list=['0','180']），对 90° 竖排本来就没用。
# 桌面端 OCR 的输入是**屏幕截图**，不存在上下颠倒的拍摄场景，这一路纯属白跑：
# 1920x1080 截图 cls 约 65-145ms，关掉后连同它带来的 crop 形态变化，稳态总耗时
# 3080ms → 1889ms（-39%，行数不变）。若以后接入拍照/扫描件 OCR，把它改回 True。
USE_ANGLE_CLS = False

# 极端保护：超过这个长边才做预缩放。日常 1080p/1440p 不受影响，
# 但 4K/5K 屏整屏截图（长边 3840+）不缩的话，裁剪与后处理会拖到十几秒。
MAX_INPUT_SIDE = 2560

# 预热图：够触发 det→rec 全链路即可，不要大。
# 大图预热有两个坏处：本身要跑 1.5s 上下，用户万一这时候正好松手，后台预热就在跟真正的
# 识别抢 CPU，实测会把首个结果从 2.1s 拖到 2.7s——优化反倒拖慢了用户，见 2026-11-01 冒烟。
WARMUP_IMAGE_SIZE = (640, 160)


class OCREngine:
    def __init__(self):
        self._engine = None
        # 枚举构造与识别：preload_async 在后台线程加载，用户此时取消不了拉框的念头，
        # 松手就调用识别，两个线程撞在一起必须串行，否则极可能重复构造两个会话。
        self._lock = threading.RLock()
        self._preload_started = False
        self._kwargs_cache = None
        self._kwargs_resolved = False
        # 用户已经在等结果了就别再预热：识别线程此时也在要 CPU，后台那张暖机图
        # 跑的不是用户的任务，晚一点跑完没人察觉，抢 CPU 却会让用户实打实变慢。
        self._skip_warmup = False

    # ------------------------------------------------------------------ 构造参数
    def _engine_kwargs(self) -> dict:
        """按库的前缀路由拼参数，取不到绝对路径时退回默认配置。

        rapidocr 的 UpdateParameters 有两个坑（源码逐行确认过）：
        - 参数靠**前缀**路由：det_*→Det、cls_*→Cls、rec_*→Rec，其余→Global。
          写成 "Det.limit_side_len" 会被当成 Global 参数静默丢弃。
        - 一旦传了 det_*/cls_*/rec_*，就**必须同时给 *_model_path**，源码里是直接
          下标访问 new_cls_dict['model_path']，缺了直接 KeyError；而且得是绝对路径，
          因为 yaml 里的相对路径早在构造前就被 concat_model_path 改写成了绝对路径，
          传相对路径等于把绝对路径覆盖坏了。
        """
        if self._kwargs_resolved:
            return self._kwargs_cache or {}

        # use_angle_cls 属于 Global 段，不需要 *_model_path，总是能生效；
        # det_* 那几个依赖模型绝对路径，取不到就只保留这一项。
        kwargs = {"use_angle_cls": USE_ANGLE_CLS}
        try:
            from pathlib import Path

            from rapidocr_onnxruntime.utils import root_dir

            det_model = Path(root_dir) / "models" / "ch_PP-OCRv3_det_infer.onnx"
            if det_model.exists():
                kwargs.update(
                    {
                        "det_limit_type": DET_LIMIT_TYPE,
                        "det_limit_side_len": DET_LIMIT_SIDE_LEN,
                        "det_model_path": str(det_model),
                    }
                )
            else:
                self._log_debug(f"det model not found at {det_model}, use default det params")
        except Exception as e:
            # 取不到模型路径（包结构变了 / 换了轻量版）就用库默认配置，宁慢勿崩。
            self._log_debug(f"fallback to default det params: {e}")

        self._kwargs_cache = kwargs
        self._kwargs_resolved = True
        return kwargs

    def _ensure_engine(self):
        if self._engine is not None:
            return self._engine
        with self._lock:
            if self._engine is not None:
                return self._engine

            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR(**self._engine_kwargs())
            return self._engine

    # ------------------------------------------------------------------ 预热
    def preload_async(self):
        """后台加载并预热引擎，幂等。任何截图入口都可以放心调。

        设计意图：利用「用户按下热键 → 遮罩弹出 → 拖框 → 松手」这段人类反应时间，
        把模型加载 + 首次推理的成本提前付掉。失败不影响正常路径（识别时会再构造）。
        """
        if self._preload_started:
            return
        with self._lock:
            if self._preload_started:
                return
            self._preload_started = True
        threading.Thread(target=self._preload_worker, daemon=True).start()

    def _preload_worker(self):
        try:
            self._ensure_engine()
            # 模型加载这段是纯收益（用户迟早要付），但暖机推理一旦撞上用户正在等
            # 结果就得让位。判断放在加载之后：加载期间用户多半还在拖框。
            if self._skip_warmup:
                self._log_debug("warmup skipped: user is waiting for recognition")
                return
            self._warmup_once()
        except Exception as e:
            self._log_debug(f"preload failed: {e}")

    def _warmup_once(self):
        """用一张合成图跑通 det→rec 全链路，触发 ORT 的一次性初始化。

        图里必须有字：空图会让 det 直接返回 None，识别分支根本不会跑到，预热就白做了。
        """
        import numpy as np

        warmup_img = self._build_warmup_image()
        if warmup_img is None:
            return
        try:
            self._engine(np.array(warmup_img))
        except Exception as e:
            self._log_debug(f"warmup inference failed: {e}")

    @staticmethod
    def _build_warmup_image():
        """画一张「够脏」的预热图：有中文、有英文、有深色小字，尽量贴近真实截图分布。"""
        try:
            from PIL import ImageDraw, ImageFont

            w, h = WARMUP_IMAGE_SIZE
            img = Image.new("RGB", (w, h), "#FFFFFF")
            draw = ImageDraw.Draw(img)
            fonts = [
                r"C:\Windows\Fonts\msyh.ttc",
                r"C:\Windows\Fonts\simhei.ttf",
                "/System/Library/Fonts/PingFang.ttc",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ]
            font = None
            for p in fonts:
                try:
                    import os

                    if os.path.exists(p):
                        font = ImageFont.truetype(p, 20)
                        break
                except Exception:
                    continue
            draw.text((16, 16), "预热 OCR 引擎 warmup engine", font=font, fill="#111111")
            draw.text((16, 52), "第二行：中英混排 ABC-123 识别测试", font=font, fill="#333333")
            return img
        except Exception:
            return None

    # ------------------------------------------------------------------ 识别
    def _maybe_downscale(self, pil_image: Image.Image) -> Image.Image:
        """极端大图的保护性缩放：只砍 4K+ 整屏，日常尺寸原样送，不为速度牺牲常见精度。"""
        w, h = pil_image.size
        longest = max(w, h)
        if longest <= MAX_INPUT_SIDE:
            return pil_image
        ratio = MAX_INPUT_SIDE / float(longest)
        new_size = (max(1, int(w * ratio)), max(1, int(h * ratio)))
        self._log_debug(f"downscale {w}x{h} -> {new_size[0]}x{new_size[1]}")
        return pil_image.resize(new_size, Image.LANCZOS)

    def recognize_image(self, pil_image: Image.Image) -> str:
        """从 PIL Image 中提取文字"""
        # 用户在这等结果：通知后台预热线程让路（幂等，设置一次即可）。
        self._skip_warmup = True
        engine = self._ensure_engine()
        # numpy 懒加载：启动时 main.py 会 import ocr_engine，顶层导 numpy
        # 会让一次 numpy 损坏（如 macOS 12 上 Accelerate 缺符号）直接杀掉
        # 整个启动；OCR 真用时才导，坏也只坏 OCR，不坏启动。
        import numpy as np

        img = self._maybe_downscale(pil_image)
        img_np = np.array(img.convert("RGB"))

        with self._lock:
            result, elapse = engine(img_np)

        if elapse:
            # 各分段耗时落日志：下次再有人说"OCR 慢"，第一手就能看出是 det 还是 rec 的锅
            self._log_info(
                f"{img.width}x{img.height} lines={len(result) if result else 0} "
                f"det={elapse[0] * 1000:.0f}ms cls={elapse[1] * 1000:.0f}ms rec={elapse[2] * 1000:.0f}ms"
            )

        if not result:
            return ""

        # result 格式为 [[box, text, score], ...]
        lines = [item[1].strip() for item in result if item and len(item) >= 2 and item[1].strip()]
        return "\n".join(lines)

    # ------------------------------------------------------------------ 日志
    @staticmethod
    def _log_debug(msg: str):
        try:
            from core.logging import debug

            debug("OCR", msg)
        except Exception:
            pass

    @staticmethod
    def _log_info(msg: str):
        try:
            from core.logging import info

            info("OCR", msg)
        except Exception:
            pass


ocr_engine = OCREngine()
