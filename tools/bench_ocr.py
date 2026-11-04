"""
OCR 耗时基准：定位「截图翻译 OCR 慢」的真实瓶颈并验证优化幅度。

两个必须遵守的实验纪律（第一版脚本就是违反了这两条，得出过错误结论）：
1. **一次进程只测一个配置**。RapidOCR 构造后常驻内存（3 个 ONNX 会话 + ORT 线程池），
   同进程轮测会互相污染：后跑的配置替前面的付了一次性初始化成本，看上去谁都没变快。
2. **必须验证参数真的生效**。rapidocr 的 UpdateParameters 用「前缀路由」识别参数：
   `det_*`→Det、`cls_*`→Cls、`rec_*`→Rec、其余→Global。写成 "Det.limit_side_len"
   会被当成 Global 参数静默吞掉。另外传 det_*/cls_*/rec_* 时**必须同时给出
   *_model_path**（源码里直接下标访问，缺了就 KeyError），且要是绝对路径
   —— concat_model_path 已经把 yaml 里的相对路径改写成了绝对路径，传相对路径会把它覆盖坏。
   所以每个配置都打印内部字段自证。

用法：
    python tools/bench_ocr.py --prepare
    python tools/bench_ocr.py --preset default [--warmup] [--repeat 3]
"""
import argparse
import os
import statistics
import time
from pathlib import Path

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def pick_font(size: int):
    from PIL import ImageFont

    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def make_shot(width: int, height: int, path: Path):
    """合成「软件界面截图」：顶栏 + 多段中英混排正文，行数接近真实一屏文档。"""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (width, height), "#FFFFFF")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 44], fill="#F5F5F5")
    d.text((16, 14), "Manggo Pro - Workspace", font=pick_font(15), fill="#333333")

    cn = [
        "截图翻译支持划词、截图 OCR 与快捷翻译三种入口，识别结果会直接进入译文区。",
        "本项目使用本地离线 OCR 引擎，无需联网即可完成文字识别，保护数据隐私。",
        "识别耗时由文字检测、方向分类与文字识别三个阶段构成，可做针对性优化。",
        "用户可以自定义热键组合，也可以把常用语言钉在语言条上减少重复选择。",
        "历史记录与生词本保存在本地 SQLite 数据库中，默认不跨端同步上传。",
    ]
    en = [
        "Screenshot OCR needs three stages: detection, classification and recognition.",
        "Tuning the recognizer batch size is usually the biggest single win here.",
        "Angle classification rarely helps for screenshots, since text is upright.",
    ]
    y, i = 70, 0
    while y < height - 24:
        pool = cn if (i % 4 != 3) else en
        line = pool[(i // 4 + i % 4) % len(pool)]
        d.text((20, y), line, font=pick_font(18), fill="#1A1A1A")
        if i % 5 == 2:
            y += 22
            d.text((20, y), "sub line caption", font=pick_font(13), fill="#8A857C")
        y += 34
        d.line([(20, y - 8), (width - 20, y - 8)], fill="#EEEEEE", width=1)
        i += 1
    img.save(path)
    return path


def _model_paths():
    """包内模型绝对路径。Updater 要求传参时一并给出，缺了 KeyError。"""
    try:
        from rapidocr_onnxruntime.utils import root_dir
    except Exception:
        return {}
    root = Path(root_dir)
    return {
        "det_model_path": str(root / "models" / "ch_PP-OCRv3_det_infer.onnx"),
        "cls_model_path": str(root / "models" / "ch_ppocr_mobile_v2.0_cls_infer.onnx"),
        "rec_model_path": str(root / "models" / "ch_PP-OCRv3_rec_infer.onnx"),
    }


def build_presets():
    mp = _model_paths()
    return {
        "default": ({}, 0),
        "no_cls": ({"use_angle_cls": False}, 0),
        "det_max960": (
            {"det_limit_type": "max", "det_limit_side_len": 960, "det_model_path": mp.get("det_model_path")},
            0,
        ),
        "det_max1152": (
            {"det_limit_type": "max", "det_limit_side_len": 1152, "det_model_path": mp.get("det_model_path")},
            0,
        ),
        "det_max1280": (
            {"det_limit_type": "max", "det_limit_side_len": 1280, "det_model_path": mp.get("det_model_path")},
            0,
        ),
        "det_max1472": (
            {"det_limit_type": "max", "det_limit_side_len": 1472, "det_model_path": mp.get("det_model_path")},
            0,
        ),
        "rec_batch16": ({"rec_batch_num": 16, "rec_model_path": mp.get("rec_model_path")}, 0),
        "det_max1280_box60": (
            {
                "det_limit_type": "max",
                "det_limit_side_len": 1280,
                "det_box_thresh": 0.6,
                "det_model_path": mp.get("det_model_path"),
            },
            0,
        ),
        "no_cls_max1280": (
            {
                "use_angle_cls": False,
                "det_limit_type": "max",
                "det_limit_side_len": 1280,
                "det_model_path": mp.get("det_model_path"),
            },
            0,
        ),
        "prescale1600": ({}, 1600),
        "no_cls_prescale1600": ({"use_angle_cls": False}, 1600),
        "tuned": (
            {
                "use_angle_cls": False,
                "det_limit_type": "max",
                "det_limit_side_len": 960,
                "det_model_path": mp.get("det_model_path"),
                "rec_batch_num": 16,
                "rec_model_path": mp.get("rec_model_path"),
            },
            1600,
        ),
    }


def ensure_shots(out: Path):
    targets = {
        "shot_1920_full.png": (1920, 1080),
        "shot_900_mid.png": (900, 620),
        "shot_360_single.png": (360, 110),
    }
    shots = []
    for name, (w, h) in targets.items():
        p = out / name
        if not p.exists():
            make_shot(w, h, p)
        shots.append(p)
    return shots


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="default")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--warmup", action="store_true", help="构造后先跑一张图预热，验证首帧惩罚可被消除")
    ap.add_argument("--warmup-size", default="1280x720", help="预热图尺寸，建议与真实截图尺寸相仿")
    ap.add_argument("--show-text", action="store_true", help="打印识别文本，用于对比是否产生碎片框/漏行")
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--out-dir", default=str(Path(__file__).resolve().parents[1] / "docs" / "ocr-bench"))
    args = ap.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    shots = ensure_shots(out)
    if args.prepare:
        for s in shots:
            print(f"sample ready: {s}")
        return

    import numpy as np

    cold = {}
    t = time.perf_counter()
    import cv2  # noqa: F401

    cold["cv2"] = round((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    import onnxruntime  # noqa: F401

    cold["ort"] = round((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    from rapidocr_onnxruntime import RapidOCR

    cold["rapidocr"] = round((time.perf_counter() - t) * 1000)

    presets = build_presets()
    if args.preset not in presets:
        raise SystemExit(f"unknown preset: {args.preset}, choices={list(presets)}")
    kwargs, prescale = presets[args.preset]
    # 注意别写成 `if v`：False 是合法参数值（如 use_angle_cls=False），
    # 用真值过滤会把它静默丢掉，参数从不生效却测不出来（第一版就栽在这）。
    kwargs = {k: v for k, v in kwargs.items() if v is not None and v != ""}

    t = time.perf_counter()
    engine = RapidOCR(**kwargs)
    cold["build_engine"] = round((time.perf_counter() - t) * 1000)

    # --- 自证参数生效：不验证的话，参数被静默吞掉也测不出来 ---
    applied = {
        "use_angle_cls": getattr(engine, "use_angle_cls", None),
        "det_limit_type": getattr(engine.text_detector.preprocess_op[0], "limit_type", None),
        "det_limit_side_len": getattr(engine.text_detector.preprocess_op[0], "limit_side_len", None),
        "rec_batch_num": getattr(engine.text_recognizer, "rec_batch_num", None),
    }

    from PIL import Image

    def load_arr(shot):
        img = Image.open(shot).convert("RGB")
        if prescale and max(img.size) > prescale:
            r = prescale / float(max(img.size))
            img = img.resize((max(1, int(img.width * r)), max(1, int(img.height * r))), Image.LANCZOS)
        return np.array(img), img.size

    # 预热图尺寸很关键：ORT 对不同输入 shape 有各自的 memory plan 与 kernel 选择，
    # 拿小图预热去跑大图，首帧惩罚消不掉（实测 small warmup 后首帧仍 5.7s）。
    warm_arr = None
    warm_ms = 0
    if args.warmup:
        from PIL import Image as _PI

        w, h = (int(x) for x in args.warmup_size.split("x"))
        from PIL import ImageDraw as _ImageDraw

        wimg = _PI.new("RGB", (w, h), "#FFFFFF")
        PIL_draw = _ImageDraw.Draw(wimg)
        PIL_draw.text((16, 16), "预热 warmup OCR 引擎 ABC 123", font=pick_font(20), fill="#111111")
        PIL_draw.text((16, 48), "第二行文本 second line text", font=pick_font(20), fill="#111111")
        warm_arr = np.array(wimg)
        t = time.perf_counter()
        engine(warm_arr)
        warm_ms = round((time.perf_counter() - t) * 1000)

    print(
        f"=== preset={args.preset} prescale={prescale or '-'} warmup={args.warmup} "
        f"(threads: OMP={os.environ.get('OMP_NUM_THREADS','')} ORT={os.environ.get('ORT_NUM_THREADS','')}) ==="
    )
    print(f"  cold(ms): {cold}   warmup_ms={warm_ms}")
    print(f"  applied: {applied}")

    for shot in shots:
        arr, size = load_arr(shot)
        totals, dets, clss, recs = [], [], [], []
        lines = 0
        for _ in range(args.repeat):
            t0 = time.perf_counter()
            result, elapse = engine(arr)
            totals.append((time.perf_counter() - t0) * 1000)
            if elapse:
                dets.append(elapse[0] * 1000)
                clss.append(elapse[1] * 1000)
                recs.append(elapse[2] * 1000)
            lines = len(result) if result else 0
        med = lambda xs: round(statistics.median(xs), 1) if xs else 0.0
        print(
            f"  {shot.name:<20} {str(size[0]) + 'x' + str(size[1]):<11} lines={lines:<3} "
            f"first={totals[0]:7.1f}ms median={med(totals):7.1f}ms "
            f"(det {med(dets):.0f} / cls {med(clss):.0f} / rec {med(recs):.0f})"
        )
        # 行数多少不等于质量好坏：'min' 模式把小图放大到短边 736 后，同一行文字常被
        # 切成多个碎片框，行数看着多、识别出来的却是一堆断句。所以必须打印文本对照。
        if args.show_text:
            result, _ = engine(arr)
            texts = [r[1] for r in result] if result else []
            print(f"      text[{len(texts)}]: {texts[:8]}")


if __name__ == "__main__":
    main()
