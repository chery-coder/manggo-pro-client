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

5) det_box_thresh 保持库默认 0.5、rec_batch_num 保持默认 6，都不额外传参覆盖
   det_box_thresh 改动会直接改变检测框数量，进而改变 recognize_boxes() 的行框契约；
   rec_batch_num 的第 2 条实测已说明调大反而更慢。这两项连同上面 4 条一起逐字冻结，
   供 tests/test_ocr_tuning.py 与 tests/test_guards.py 做源码守卫。

6) use_cls 才是 RapidOCR 的真参数名（2026-12-25 复核）
   旧代码传 use_angle_cls=False 会被 UpdateParameters 塞进 Global 段后忽略，实测
   Global.use_cls 仍为 True、每帧白跑分类器 35~40ms；现同时传 use_cls（新）与
   use_angle_cls（老版本兼容），实测 cls=0ms 且行数不变。另：overlay 模式本就先跑
   recognize_boxes()，main.py 直接 text_from_rows(rows) 复用行文本，省掉第二次完整
   OCR（900x620 实测 810ms -> 复用 0ms，输出逐字一致）。
"""
import json
import os
import threading

from PIL import Image

from core.languages import ocr_model_key
from core.offline_backend import ModelNotInstalledError
from core.paths import data_file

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

# 仓库根：config.json 与手动放置的权重都在 paths.data_file() 的同级目录。
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 默认语言沿用既有中英模型键，老用户零感知（架构 §6.2 / §6.6）。
_DEFAULT_OCR_LANG = "zh-CN"
_ZH_EN_MODEL_KEY = "zh_en"

# 语言模型键 → 识别权重文件名。权重**不进包**（NFR-7 / 假设 A2），
# 由用户下载或手动放到 paths.data_file() 目录；检测模型仍是包内自带的通用 det。
_LANGUAGE_REC_FILES: dict[str, str] = {
    "ja": "ja_PP-OCRv3_rec_infer.onnx",
    "ko": "ko_PP-OCRv3_rec_infer.onnx",
}
_LANGUAGE_LABELS: dict[str, str] = {"ja": "日语", "ko": "韩语"}


class OCREngine:
    def __init__(self, data_dir: str | None = None):
        self._engine = None
        # 枚举构造与识别：preload_async 在后台线程加载，用户此时取消不了拉框的念头，
        # 松手就调用识别，两个线程撞在一起必须串行，否则极可能重复构造两个会话。
        self._lock = threading.RLock()
        self._preload_started = False
        self._kwargs_cache = None
        self._kwargs_resolved = False
        self._active_model_key: str | None = None
        # 用户已经在等结果了就别再预热：识别线程此时也在要 CPU，后台那张暖机图
        # 跑的不是用户的任务，晚一点跑完没人察觉，抢 CPU 却会让用户实打实变慢。
        self._skip_warmup = False
        # G：运行期配置由 main.py::_on_config_changed 注入；不注入时惰性读 config.json。
        self._config: dict | None = None
        self._data_dir: str | None = data_dir

    # ------------------------------------------------------------------ 配置
    def set_config(self, config: dict | None) -> None:
        """注入运行期配置；切换 ``ocr_model_lang`` 时让引擎参数失效并重建。

        不注入也能工作：``_runtime_config()`` 会惰性读 ``config.json``，
        缺省 ``ocr_model_lang`` 仍为 ``zh-CN``（中英模型），老用户零感知。
        """
        previous = str(
            (self._runtime_config() or {}).get("ocr_model_lang", _DEFAULT_OCR_LANG)
            or _DEFAULT_OCR_LANG
        )
        current = str((config or {}).get("ocr_model_lang", _DEFAULT_OCR_LANG) or _DEFAULT_OCR_LANG)
        self._config = dict(config or {}) if config is not None else None
        if current != previous or self._config is None:
            with self._lock:
                self._kwargs_cache = None
                self._kwargs_resolved = False
                self._active_model_key = None
                self._engine = None

    def _runtime_config(self) -> dict:
        """取配置：优先注入值，否则零 Qt 地读 ``config.json``（失败返回空字典）。"""
        if self._config is not None:
            return self._config
        try:
            path = data_file(os.path.join(_REPO_ROOT, "config.json"))
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _model_dir(self) -> str:
        """权重目录：注入的 ``data_dir`` 优先，否则 ``paths.data_file()`` 所在目录。"""
        if self._data_dir:
            return self._data_dir
        try:
            return os.path.dirname(data_file(os.path.join(_REPO_ROOT, "config.json")))
        except Exception:
            return _REPO_ROOT

    def _model_key(self) -> str:
        """按 ``ocr_model_lang`` 从语言表取模型键（禁止硬编码语言码）。"""
        lang = str(
            self._runtime_config().get("ocr_model_lang", _DEFAULT_OCR_LANG) or _DEFAULT_OCR_LANG
        )
        return ocr_model_key(lang)

    def _language_rec_path(self, model_key: str) -> str:
        """日 / 韩识别权重的绝对路径；未知键按约定文件名推导。"""
        filename = _LANGUAGE_REC_FILES.get(model_key, f"{model_key}_PP-OCRv3_rec_infer.onnx")
        return os.path.join(self._model_dir(), filename)

    @staticmethod
    def _missing_model_message(model_key: str, path: str) -> str:
        """未安装语言模型的可读提示（§6.4 固定文案 + 手动放置位置）。"""
        label = _LANGUAGE_LABELS.get(model_key, model_key)
        return f"未安装{label} OCR 模型，请前往设置下载；或手动放置权重到 {path}"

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

        G：``ocr_model_lang`` 经 ``languages.ocr_model_key()`` 映射成模型键；
        默认 ``zh_en`` 只走包内自带权重（与改造前逐字一致）；日 / 韩需要额外
        识别权重，缺失时**显式抛 ModelNotInstalledError**，绝不静默用中英模型凑数。
        """
        model_key = self._model_key()
        if self._kwargs_resolved and self._active_model_key == model_key:
            return self._kwargs_cache or {}
        if self._kwargs_resolved and self._active_model_key != model_key:
            # 运行期切换了语言（set_config 或用户刚保存 config.json）：
            # 让旧引擎与参数缓存失效，下一次构造按新模型键取权重。
            with self._lock:
                self._kwargs_cache = None
                self._kwargs_resolved = False
                self._active_model_key = None
                self._engine = None

        # RapidOCR 的 Global 段实际读取 use_cls；旧名 use_angle_cls 会被
        # UpdateParameters 静默塞进 Global 后忽略（实测 use_cls 仍为 True、
        # 分类器每帧白跑 35~40ms）。两个键同时给：新版本认 use_cls，
        # 老版本认 use_angle_cls；都属 Global 段，不需要 *_model_path。
        kwargs = {"use_cls": USE_ANGLE_CLS, "use_angle_cls": USE_ANGLE_CLS}
        # det_* 那几个依赖模型绝对路径，取不到就只保留上面两项。
        try:
            from pathlib import Path
            import rapidocr_onnxruntime

            base_dir = Path(rapidocr_onnxruntime.__file__).resolve().parent
            candidates = [
                base_dir / "models" / "ch_PP-OCRv4_det_infer.onnx",
                base_dir / "models" / "ch_PP-OCRv3_det_infer.onnx",
            ]
            det_model = next((p for p in candidates if p.exists()), None)
            if det_model is not None:
                kwargs.update(
                    {
                        "det_limit_type": DET_LIMIT_TYPE,
                        "det_limit_side_len": DET_LIMIT_SIDE_LEN,
                        "det_model_path": str(det_model),
                    }
                )
            else:
                self._log_debug(f"det model not found under {base_dir / 'models'}, use default det params")
        except Exception as e:
            # 取不到模型路径（包结构变了 / 换了轻量版）就用库默认配置，宁慢勿崩。
            self._log_debug(f"fallback to default det params: {e}")

        if model_key != _ZH_EN_MODEL_KEY:
            rec_path = self._language_rec_path(model_key)
            if not os.path.isfile(rec_path):
                # 不缓存结果：用户下载 / 手动放置后下一次构造即可生效。
                raise ModelNotInstalledError(self._missing_model_message(model_key, rec_path))
            kwargs["rec_model_path"] = rec_path

        self._kwargs_cache = kwargs
        self._kwargs_resolved = True
        self._active_model_key = model_key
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

    def _prepare_image(self, pil_image: Image.Image) -> tuple[object, float]:
        """复用既有预处理，返回 ``(img_np, scale)``（架构 §3.4 / D-6）。

        ``img_np`` = downscale（仅 4K+）后的 RGB ``numpy.ndarray``，与改造前
        送入引擎的入参逐字一致；``scale`` = 送入引擎图像宽度 / 原图宽度，
        未缩放为 1.0，触发 downscale 时小于 1。``recognize_boxes()`` 把 box
        除以它映射回**原始 pil_image 像素**，覆盖层定位才不会整体偏移。
        """
        import numpy as np

        img = self._maybe_downscale(pil_image)
        original_width = pil_image.size[0] if pil_image.size else 0
        scale = (float(img.size[0]) / float(original_width)) if original_width > 0 else 1.0
        if scale <= 0:
            scale = 1.0
        return np.array(img.convert("RGB")), scale

    @staticmethod
    def _normalize_box(box: object, scale: float) -> list[list[float]]:
        """把引擎返回的 4 点多边形统一成原图像素坐标的 ``list[list[float]]``。

        兼容 numpy 数组（``tolist()``）与嵌套 list / tuple；畸形点跳过，
        绝不因为一个坏点让整次 OCR 崩掉。
        """
        points = box.tolist() if hasattr(box, "tolist") else (box or [])
        normalized: list[list[float]] = []
        for point in points:
            try:
                x = float(point[0]) / scale
                y = float(point[1]) / scale
            except (TypeError, ValueError, IndexError, KeyError):
                continue
            normalized.append([x, y])
        return normalized

    def recognize_boxes(self, pil_image: Image.Image) -> list[list]:
        """识别并返回行框列表 ``[[box, text, score], ...]``（FR-3 / G 契约）。

        - ``box``：4 点多边形 ``[[x1,y1],...,[x4,y4]]``，坐标单位 = **原始
          ``pil_image`` 像素**，原点 = 裁剪图左上角；发生 downscale 时已除以
          ``scale`` 映射回去（§3.4）。
        - ``text`` / ``score``：原样取自引擎结果，不改写文本，保证
          ``recognize_image()`` 的拼接输出与改造前逐字一致。
        - 换语言 / 换模型后结构不变（G 验收）。
        """
        # 用户在这等结果：通知后台预热线程让路（幂等，设置一次即可）。
        self._skip_warmup = True
        engine = self._ensure_engine()
        # numpy 懒加载：启动时 main.py 会 import ocr_engine，顶层导 numpy
        # 会让一次 numpy 损坏（如 macOS 12 上 Accelerate 缺符号）直接杀掉
        # 整个启动；OCR 真用时才导，坏也只坏 OCR，不坏启动。
        img_np, scale = self._prepare_image(pil_image)

        with self._lock:
            result, elapse = engine(img_np)

        if elapse:
            # 各分段耗时落日志：下次再有人说"OCR 慢"，第一手就能看出是 det 还是 rec 的锅
            height = int(img_np.shape[0])
            width = int(img_np.shape[1])
            self._log_info(
                f"{width}x{height} lines={len(result) if result else 0} "
                f"det={elapse[0] * 1000:.0f}ms cls={elapse[1] * 1000:.0f}ms rec={elapse[2] * 1000:.0f}ms"
            )

        if not result:
            return []

        # result 格式为 [[box, text, score], ...]；过滤口径与改造前完全一致：
        # 空文本行不进结果，recognize_image() 也只读 text。
        rows: list[list] = []
        for item in result:
            if not item or len(item) < 2:
                continue
            text = item[1]
            if not text.strip():
                continue
            box = self._normalize_box(item[0], scale)
            try:
                score = float(item[2]) if len(item) > 2 else 0.0
            except (TypeError, ValueError):
                score = 0.0
            rows.append([box, text, score])
        return rows

    @staticmethod
    def text_from_rows(rows: list[list]) -> str:
        """从 ``recognize_boxes()`` 的行框结果拼接文本，输出与改造前逐字一致。

        overlay 模式下调用方已经跑过一次 ``recognize_boxes()``，直接复用
        它的 rows 拼文本，省掉第二次完整 OCR（1920x1080 实测 ~1.5s）。
        """
        lines = [row[1].strip() for row in rows if row and len(row) >= 2 and row[1].strip()]
        return "\n".join(lines)

    def recognize_image(self, pil_image: Image.Image) -> str:
        """从 PIL Image 中提取文字（在 ``recognize_boxes()`` 上拼接，输出逐字不变）。"""
        return self.text_from_rows(self.recognize_boxes(pil_image))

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
