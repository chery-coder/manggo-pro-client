#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
离屏渲染 + 冒烟回归脚本（ManggoProClient 桌面端 UI）。

用途：
1. 在 QT_QPA_PLATFORM=offscreen 下把「划词 / OCR 结果浮窗」与「截图遮罩」
   渲染成 PNG，落 docs/ui-preview/，供人肉评审视觉规范（不依赖真实屏幕、
   鼠标、剪贴板，CI 可跑）。
2. 顺带跑一遍旧 API 契约回归、样式规范静态检查、py_compile、main.py 未改动
   检查以及 history.sqlite3 脏数据复核。

设计约束：
- 不真启动 main.py 的 App，只实例化被测控件；
- 默认把 float_window 的 db 换成内存桩，避免渲染演示往真实历史库里写脏数据
  （要验真实入库链路时加 --real-db）；
- 不 pip install 任何东西，只用 PySide6 + Pillow；
- 全程捕获 Qt 日志（含 QSS 解析告警），有告警会打印出来。

用法示例：
    python tools/preview_ui.py                       # 渲染 + 全量检查
    python tools/preview_ui.py --only render         # 只出图
    python tools/preview_ui.py --only checks         # 只跑回归检查
    python tools/preview_ui.py --out-dir docs/ui-preview --width 1280 --height 800
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import os
import py_compile
import re
import sqlite3
import subprocess
import sys
import traceback
from pathlib import Path

# ---- 1. 先把 Qt 平台钉死成 offscreen，再 import PySide6 ----
# offscreen 平台没有真实屏幕，grabWindow 抓不到内容；因此截图遮罩的演示底图由
# Pillow 合成后直接塞给 SnippingWidget.full_screen_pixmap（见 render_snipping_mask）。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# offscreen 用的是 "basic" 字体数据库，默认只会去 PySide6/lib/fonts 找字体
# （该目录已不存在），结果所有中文都渲染成豆腐块 □。指向系统字体目录即可。
_WIN_FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
if os.name == "nt" and _WIN_FONT_DIR.is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", str(_WIN_FONT_DIR))

# 仓库根目录：tools/preview_ui.py 的上一级。
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from PySide6.QtCore import Qt, QPoint, QRect, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor, QFont, QFontDatabase, QImage, QPainter, QPixmap,
)
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

# 被检查 / 被渲染的四个源文件（本次改动范围）。
SOURCE_FILES = ["ui/theme.py", "ui/components.py", "ui/float_window.py", "ui/snipping.py"]


# ---------------------------------------------------------------------------
# Qt 日志收集：QSS 解析失败、样式告警都走 QtWarningMsg，必须抓出来
# ---------------------------------------------------------------------------
class QtLogCollector:
    """收集 Qt 日志（warning 及以上），供报告打印。"""

    LEVELS = {0: "DEBUG", 1: "WARN", 2: "CRITICAL", 3: "FATAL", 4: "INFO"}

    def __init__(self):
        self.records: list[str] = []

    def __call__(self, mode, context, message):  # qInstallMessageHandler 回调签名
        level = self.LEVELS.get(mode, str(mode))
        if level in ("WARN", "CRITICAL", "FATAL"):
            where = ""
            if context is not None:
                try:
                    where = f" [{context.file}:{context.line}]"
                except Exception:
                    where = ""
            self.records.append(f"{level}{where}: {message}")


QT_LOGS = QtLogCollector()
qInstallMessageHandler(QT_LOGS)


# ---------------------------------------------------------------------------
# 结果收集
# ---------------------------------------------------------------------------
class Report:
    """PASS / FAIL / WARN 收集器，最后统一打印。"""

    def __init__(self):
        self.items: list[tuple[str, str, str]] = []  # (级别, 名称, 详情)

    def add(self, level: str, name: str, detail: str = ""):
        self.items.append((level, name, detail))
        flag = {"PASS": "  [PASS]", "FAIL": "  [FAIL]", "WARN": "  [WARN]", "INFO": "  [INFO]"}[level]
        print(f"{flag} {name}" + (f" — {detail}" if detail else ""))

    def check(self, ok: bool, name: str, detail: str = ""):
        self.add("PASS" if ok else "FAIL", name, detail)
        return ok

    def warn(self, name: str, detail: str = ""):
        self.add("WARN", name, detail)

    def info(self, name: str, detail: str = ""):
        self.add("INFO", name, detail)

    @property
    def failed(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "FAIL")

    @property
    def warned(self) -> int:
        return sum(1 for lv, _, _ in self.items if lv == "WARN")


# ---------------------------------------------------------------------------
# 数据库桩：默认不碰真实 history.sqlite3
# ---------------------------------------------------------------------------
class FakeHistoryDB:
    """core.database.HistoryDB 的内存替身，只记录调用，不落盘。"""

    def __init__(self, start_id: int = 900001):
        self.next_id = start_id
        self.add_calls: list[tuple] = []
        self.toggle_calls: list[int] = []
        self.starred: set[int] = set()

    def add_record(self, source_text: str, target_text: str, source_type: str = "manual",
                   source_lang: str = "auto", target_lang: str = "en") -> int:
        self.add_calls.append((source_text, target_text, source_type))
        if not (source_text or "").strip() or not (target_text or "").strip():
            return -1  # 与真实实现一致：空原文/译文不入库
        record_id = self.next_id
        self.next_id += 1
        return record_id

    def toggle_star(self, record_id: int) -> bool:
        self.toggle_calls.append(record_id)
        if record_id in self.starred:
            self.starred.discard(record_id)
            return False
        self.starred.add(record_id)
        return True


# ---------------------------------------------------------------------------
# 渲染小工具
# ---------------------------------------------------------------------------
def pump(app: QApplication, times: int = 6):
    """offscreen 下必须手动泵事件循环，控件才算真正布局 / 绘制完成。"""
    for _ in range(times):
        app.processEvents()
        app.sendPostedEvents()


def grab_to_canvas(widget, pad: int = 24, bg: str = "#FFFFFF") -> QPixmap:
    """grab 一个控件，并合成到纯色画布上（半透明窗口否则看不清边界）。

    pad：外圈留白，让投影 / 圆角完整可见；截图遮罩这类全屏图传 pad=0。
    """
    pm = widget.grab()
    if pm.isNull():
        raise RuntimeError("grab() 返回空 pixmap")
    canvas = QPixmap(pm.width() + pad * 2, pm.height() + pad * 2)
    canvas.fill(QColor(bg))
    painter = QPainter(canvas)
    painter.drawPixmap(pad, pad, pm)
    painter.end()
    return canvas


def save_png(pm: QPixmap, path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok = pm.save(str(path), "PNG")
    if not ok:
        return False
    return path.exists() and path.stat().st_size > 0


def make_fake_screen(width: int, height: int) -> QPixmap:
    """用 Pillow 合成一张"屏幕截图"当遮罩底图（中文标题 + 正文 + 色块）。

    不走 primaryScreen().grabWindow()：offscreen 平台抓下来是纯黑，
    既看不出遮罩对比度，也会触发 _grab_is_blank 的失败分支。
    """
    from PIL import Image, ImageDraw, ImageFont

    def load_font(size: int, bold: bool = False):
        candidates = [
            "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/msyh.ttc",
        ]
        for path in candidates:
            if os.path.exists(path):
                try:
                    return ImageFont.truetype(path, size)
                except Exception:
                    continue
        return ImageFont.load_default()

    img = Image.new("RGB", (width, height), "#F4F6F9")
    draw = ImageDraw.Draw(img)

    # 桌面底部：一道浅色渐变，让半透明遮罩的覆盖效果肉眼可辨。
    for y in range(height):
        t = y / max(1, height - 1)
        draw.line(
            [(0, y), (width, y)],
            fill=(int(244 - 30 * t), int(246 - 26 * t), int(249 - 18 * t)),
        )

    # 顶部任务栏
    draw.rectangle([0, 0, width, 40], fill="#FFFFFF")
    draw.line([(0, 40), (width, 40)], fill="#E3E6EC", width=1)
    draw.text((24, 12), "Manggo Pro  ·  项目看板", font=load_font(18, True), fill="#232120")

    # 一个仿应用窗口（白卡），里面放中文正文，供框选区域展示"挖空高亮"
    win = [180, 110, width - 180, height - 130]
    draw.rounded_rectangle(win, radius=14, fill="#FFFFFF", outline="#E3E6EC", width=1)
    draw.rectangle([win[0], win[1], win[2], win[1] + 44], fill="#FFFFFF")
    draw.line([(win[0], win[1] + 44), (win[2], win[1] + 44)], fill="#ECECEE", width=1)
    draw.text((win[0] + 20, win[1] + 13), "季度复盘 · 待办清单", font=load_font(20, True), fill="#232120")

    body_font = load_font(17)
    lines = [
        "1. 划词翻译：选中任意文本后按热键，结果浮窗跟随鼠标弹出。",
        "2. 截图 OCR：框选屏幕区域，自动识别文字并翻译成目标语言。",
        "3. 生词本：结果卡右上角星标可收藏，历史窗口内可检索回看。",
        "4. 离线兜底：网络不可用时使用本地词库，保证最短可用路径。",
    ]
    y = win[1] + 74
    for line in lines:
        draw.text((win[0] + 20, y), line, font=body_font, fill="#3B3A38")
        y += 38

    # 右侧一块品牌绿与橙的图表色块，验证遮罩对不同底色的覆盖一致性
    chart = [width - 520, win[1] + 74, width - 220, win[1] + 250]
    draw.rounded_rectangle(chart, radius=12, fill="#EAFBF0", outline="#A7E8C4", width=1)
    draw.rectangle([chart[0] + 24, chart[3] - 60, chart[0] + 74, chart[3] - 24], fill="#2ECC71")
    draw.rectangle([chart[0] + 94, chart[3] - 100, chart[0] + 144, chart[3] - 24], fill="#27AE60")
    draw.rectangle([chart[0] + 164, chart[3] - 130, chart[0] + 214, chart[3] - 24], fill="#EA580C")
    draw.text((chart[0] + 24, chart[1] + 18), "本周翻译量", font=load_font(15, True), fill="#0E3A24")

    rgba = img.convert("RGBA")
    data = rgba.tobytes()
    qimg = QImage(data, rgba.width, rgba.height, QImage.Format.Format_RGBA8888).copy()
    pm = QPixmap.fromImage(qimg)
    pm.setDevicePixelRatio(1.0)
    return pm


# ---------------------------------------------------------------------------
# 渲染用例
# ---------------------------------------------------------------------------
SELECTION_SOURCE = (
    "The quick brown fox jumps over the lazy dog. Manggo Pro is a desktop "
    "translation assistant that keeps your reading flow intact — select any "
    "text, press the hotkey, and the result card follows your cursor."
)
SELECTION_TARGET = (
    "那只敏捷的棕色狐狸跃过了懒狗。Manggo Pro 是一款桌面翻译助手，"
    "它能保住你的阅读节奏——选中任意文本、按下热键，结果卡片就跟着鼠标弹出来。"
)

OCR_SOURCE = (
    "季度复盘 · 待办清单\n"
    "1. 划词翻译：选中任意文本后按热键，结果浮窗跟随鼠标弹出。\n"
    "2. 截图 OCR：框选屏幕区域，自动识别文字并翻译成目标语言。\n"
    "3. 生词本：结果卡右上角星标可收藏，历史窗口内可检索回看。"
)
OCR_TARGET = (
    "Quarterly Review · Todo List\n"
    "1. Selection translate: select any text and press the hotkey; the result "
    "card pops up next to your cursor.\n"
    "2. Screenshot OCR: drag a region, the text is recognized and translated "
    "automatically.\n"
    "3. Word book: star a result to save it, and review it later in History."
)

LOADING_SOURCE = "Rendering an offscreen preview of the float result window…"
ERROR_MESSAGE = "翻译失败：网络连接超时，请检查网络后重试。（错误码 ETIMEDOUT）"


def render_float_cases(app: QApplication, out_dir: Path, report: Report) -> list[Path]:
    """渲染浮窗四种状态：划词结果 / OCR 结果 / 加载中 / 失败。

    注意：四个状态共用同一个窗口实例，必须在每次状态切换后立刻 grab，
    不能先把 (名字, 窗口) 收集起来最后统一截——那样四张图都会是最后
    一个状态（脚本自身曾经的 Bug，md5 四张完全一致就是这么来的）。
    """
    from ui.float_window import FloatResultWindow

    produced: list[Path] = []
    win = FloatResultWindow()
    pump(app)

    def shoot(state_name: str):
        path = out_dir / f"float_{state_name}.png"
        try:
            canvas = grab_to_canvas(win, pad=24)
            ok = save_png(canvas, path)
        except Exception as exc:  # 渲染异常要暴露出来，不吞
            report.check(False, f"渲染 {path.name}", f"{type(exc).__name__}: {exc}")
            print(traceback.format_exc())
            return
        report.check(ok, f"渲染 {path.name}",
                     f"{path.stat().st_size} bytes, {canvas.width()}x{canvas.height()}")
        produced.append(path)

    # display() 内部会自动补 "Manggo " 品牌前缀（main.py 传的也是不带前缀的
    # "划词翻译" / "截图 OCR 翻译"），这里与 main.py 的调用保持一致。
    win.display("划词翻译", SELECTION_SOURCE, SELECTION_TARGET, source_type="selection")
    pump(app)
    shoot("selection")

    win.display("截图 OCR 翻译", OCR_SOURCE, OCR_TARGET, source_type="ocr")
    pump(app)
    shoot("ocr")

    win.show_loading("快捷翻译", LOADING_SOURCE)
    pump(app)
    shoot("loading")

    win.show_error("快捷翻译", ERROR_MESSAGE)
    pump(app)
    shoot("error")

    # 四张图必须互不相同，否则说明 grab 时机又错了。
    digests = {p: hashlib.md5(p.read_bytes()).hexdigest() for p in produced if p.exists()}
    report.check(len(set(digests.values())) == len(digests),
                 "四张浮窗 PNG 内容互不相同",
                 f"{len(digests)} 张 / {len(set(digests.values()))} 个不同指纹")

    win.close()
    return produced


def render_snipping_mask(app: QApplication, out_dir: Path, report: Report,
                         width: int, height: int) -> list[Path]:
    """渲染截图遮罩：底图 + 半透明墨罩 + 绿框 + 四角把手 + 尺寸 chip + 底部提示条。"""
    from ui.snipping import SnippingWidget

    widget = SnippingWidget()
    screen = make_fake_screen(width, height)
    # 直接喂底图，绝不调 primaryScreen().grabWindow()（offscreen 抓不到内容）。
    widget.full_screen_pixmap = screen
    widget.setGeometry(0, 0, width, height)

    # 模拟"正在框选"：左上 → 右下的拖拽中状态。
    widget.begin_point = QPoint(300, 200)
    widget.end_point = QPoint(width - 340, height - 260)
    widget.is_snipping = True

    widget.show()
    pump(app)

    # offscreen 的虚拟屏是 800x800，而画布是 1280x800；_place_hint_label 按主屏
    # 宽度居中会偏左。这里保持调用（验证它不越界），再按实际窗口宽度重新居中，
    # 仅为让出图与真机一致，不改变被测代码。
    widget._place_hint_label()
    hint = widget.lbl_hint
    hint.move(max(0, (width - hint.width()) // 2), max(0, height - 56 - hint.height()))
    pump(app)

    path = out_dir / "snipping_mask.png"
    ok = False
    try:
        canvas = grab_to_canvas(widget, pad=0)
        ok = save_png(canvas, path)
    except Exception as exc:
        report.check(False, "渲染 snipping_mask.png", f"{type(exc).__name__}: {exc}")
        print(traceback.format_exc())
        return []
    report.check(ok and path.stat().st_size > 0, "渲染 snipping_mask.png",
                 f"{path.stat().st_size} bytes, {canvas.width()}x{canvas.height()}")
    if ok:
        check_snipping_render(canvas, widget.begin_point, widget.end_point, report)
    widget.close()
    return [path] if ok else []


# ---------------------------------------------------------------------------
# 回归检查 1：旧 API 契约
# ---------------------------------------------------------------------------
def check_snipping_render(canvas: QPixmap, begin: QPoint, end: QPoint, report: Report):
    """对渲染出的遮罩图做像素级校验：遮罩 / 绿框 / 四角把手 / 尺寸 chip / 提示条。

    纯图像断言，不依赖人眼——「把手画得跟 2px 边框完全重合所以看不见」这种
    问题就靠第 4 项抓（见 ui/snipping.py:_draw_selection_frame）。
    """
    from ui import components as comp
    from ui import theme as _theme

    primary = comp.token_color(_theme.PRIMARY).getRgb()[:3]
    img = canvas.toImage()
    sel = QRect(begin, end).normalized()

    def rgb(x: int, y: int):
        if not (0 <= x < img.width() and 0 <= y < img.height()):
            return None
        c = img.pixelColor(x, y)
        return (c.red(), c.green(), c.blue())

    def is_primary(x: int, y: int) -> bool:
        return rgb(x, y) == primary

    def brightness(x: int, y: int) -> int:
        c = rgb(x, y) or (0, 0, 0)
        return sum(c) // 3

    # 1. 半透明墨罩：选框外明显比选框内（挖空回原图）暗
    out_b = brightness(sel.left() // 2, sel.center().y())
    in_b = brightness(sel.center().x(), sel.center().y())
    report.check(in_b - out_b > 20, "遮罩生效（选框内挖空回原图，框外压暗）",
                 f"框内亮度={in_b} 框外亮度={out_b}")

    # 2. 品牌绿实线：四条边都能扫到 PRIMARY
    edges = {
        "上": [(x, sel.top()) for x in range(sel.left() + 40, sel.right() - 40, 17)],
        "下": [(x, sel.bottom()) for x in range(sel.left() + 40, sel.right() - 40, 17)],
        "左": [(sel.left(), y) for y in range(sel.top() + 40, sel.bottom() - 40, 17)],
        "右": [(sel.right(), y) for y in range(sel.top() + 40, sel.bottom() - 40, 17)],
    }
    missing = [name for name, pts in edges.items()
               if sum(1 for p in pts if is_primary(*p)) < len(pts) // 2]
    report.check(not missing, "选框四周是 PRIMARY 绿实线",
                 f"缺失边={missing or '无'}")

    # 3. 尺寸 chip：选框正上方有一块高度 > 12px 的绿底（纯 2px 线不可能这么高）。
    # chip 里会画白字，逐列取最大连续绿块，避开字形把绿块切碎的影响。
    best = 0
    for chip_col in range(sel.left() + 1, sel.left() + 7):
        run = 0
        for y in range(max(0, sel.top() - 60), sel.top()):
            run = run + 1 if is_primary(chip_col, y) else 0
            best = max(best, run)
    report.check(best > 12, "尺寸 chip 存在（绿底 chip 在选框上方）",
                 f"绿块高度={best}px")

    # 4. 四角把手：把手应比普通边框更粗，否则说明它跟 2px 边框完全重合（看不见）
    def thickness_at(x: int) -> int:
        return sum(1 for y in range(sel.top() - 3, sel.top() + 4) if is_primary(x, y))

    corner_t = thickness_at(sel.left() + 4)
    mid_t = thickness_at(sel.center().x())
    report.check(corner_t > mid_t, "四角把手可见（角上线条比边框粗）",
                 f"角落粗={corner_t}px 边中粗={mid_t}px")

    # 5. 底部提示条：屏幕下方居中存在一块深色 pill。
    # 提示条位置是 HINT_BOTTOM_MARGIN(56) + 自身高度，实际落在底部 55–90px 区间，
    # 这里扫一整条带子找最暗的那一行，避免写死单行 y 而漏判。
    best_row, best_dark = None, 0
    for y in range(img.height() - 120, img.height() - 20):
        dark = sum(1 for x in range(img.width() // 2 - 150, img.width() // 2 + 150, 4)
                   if brightness(x, y) < 90)
        if dark > best_dark:
            best_row, best_dark = y, dark
    report.check(best_dark > 15, "底部提示条已渲染（深色 pill）",
                 f"y={best_row} 处 {best_dark}/75 采样点为深色")


# ---------------------------------------------------------------------------
# 回归检查 1：旧 API 契约
# ---------------------------------------------------------------------------
def check_contracts(app: QApplication, report: Report, real_db: bool):
    import inspect

    import ui.float_window as fw
    import ui.snipping as sn

    # --- 数据库：默认换成内存桩，避免演示渲染写脏真实历史库 ---
    if not real_db:
        fw.db = FakeHistoryDB()

    # --- FloatResultWindow.display 签名与默认参数 ---
    sig = inspect.signature(fw.FloatResultWindow.display)
    want = ["self", "title", "source_text", "target_text", "source_type"]
    report.check(list(sig.parameters) == want,
                 "display() 签名", f"{sig}")
    report.check(sig.parameters["source_type"].default == "selection",
                 "display() source_type 默认值",
                 f"{sig.parameters['source_type'].default!r}")

    # --- show_loading / show_error 签名 ---
    sig_load = inspect.signature(fw.FloatResultWindow.show_loading)
    sig_err = inspect.signature(fw.FloatResultWindow.show_error)
    report.check(list(sig_load.parameters) == ["self", "title", "source_text"],
                 "show_loading() 签名", f"{sig_load}")
    report.check(list(sig_err.parameters) == ["self", "title", "msg"],
                 "show_error() 签名", f"{sig_err}")

    win = fw.FloatResultWindow()

    # --- 初始状态属性 ---
    report.check(
        win.current_source_text == "" and win.current_target_text == ""
        and win.current_record_id == -1 and win.is_starred is False,
        "初始属性 current_* / is_starred",
        f"src={win.current_source_text!r} tgt={win.current_target_text!r} "
        f"rid={win.current_record_id} star={win.is_starred}",
    )

    # --- display() 后的契约状态 ---
    win.display("划词翻译", SELECTION_SOURCE, SELECTION_TARGET, source_type="selection")
    pump(app)
    got_id = win.current_record_id
    report.check(win.current_source_text == SELECTION_SOURCE,
                 "display() 后 current_source_text")
    report.check(win.current_target_text == SELECTION_TARGET,
                 "display() 后 current_target_text")
    report.check(isinstance(got_id, int) and got_id > 0,
                 "display() 写入历史并取得 record_id", f"id={got_id}")
    report.check(win.is_starred is False, "display() 重置 is_starred")
    report.check(win.lbl_title.text() == "Manggo 划词翻译",
                 "标题前缀 'Manggo '", win.lbl_title.text())
    report.check(win.badge_source.text() == "划词选取", "selection 徽标文案",
                 win.badge_source.text())

    win.display("截图 OCR 翻译", OCR_SOURCE, OCR_TARGET, source_type="ocr")
    pump(app)
    report.check(win.badge_source.text() == "截图 OCR", "ocr 徽标文案",
                 win.badge_source.text())
    report.check(win.txt_source.toPlainText() == OCR_SOURCE,
                 "OCR 多行原文进原文框")
    report.check(win.txt_target.toPlainText() == OCR_TARGET,
                 "OCR 译文进译文框")

    # --- 星标：_refresh_star / _toggle_star ---
    win.is_starred = False
    win._refresh_star()
    report.check(win.btn_star.text() == "☆" and win.btn_fav.text() == "收藏",
                 "_refresh_star() 未收藏态",
                 f"star={win.btn_star.text()} fav={win.btn_fav.text()}")
    win.is_starred = True
    win._refresh_star()
    report.check(win.btn_star.text() == "★" and win.btn_fav.text() == "已收藏",
                 "_refresh_star() 已收藏态",
                 f"star={win.btn_star.text()} fav={win.btn_fav.text()}")

    # _toggle_star 有记录 id 时：调 db.toggle_star 并回写 is_starred
    is_fake = isinstance(fw.db, FakeHistoryDB)
    before_calls = len(fw.db.toggle_calls) if is_fake else -1
    win.is_starred = False
    win._refresh_star()
    win._toggle_star()
    after_calls = len(fw.db.toggle_calls) if is_fake else 0
    report.check(win.is_starred is True
                 and (not is_fake or after_calls == before_calls + 1),
                 "_toggle_star() 走 db.toggle_star 并置为已收藏",
                 f"is_starred={win.is_starred}")
    win._toggle_star()
    report.check(win.is_starred is False, "_toggle_star() 二次点击取消收藏")

    # --- show_loading：不入库、不可收藏 ---
    win.show_loading("快捷翻译", LOADING_SOURCE)
    pump(app)
    report.check(win.current_record_id == -1 and win.current_target_text == "",
                 "show_loading() 不入库",
                 f"rid={win.current_record_id} tgt={win.current_target_text!r}")
    report.check(win.txt_target.toPlainText() == "正在翻译…",
                 "show_loading() 译文区占位文案", win.txt_target.toPlainText())
    calls_before = len(fw.db.toggle_calls) if is_fake else 0
    win._toggle_star()
    report.check(win.is_starred is False
                 and (not is_fake or len(fw.db.toggle_calls) == calls_before),
                 "show_loading() 态下 _toggle_star 是空操作（无 record id）")

    # --- show_error：不入库、译文走错误色 ---
    win.show_error("快捷翻译", ERROR_MESSAGE)
    pump(app)
    report.check(win.current_record_id == -1, "show_error() 不入库",
                 f"rid={win.current_record_id}")
    report.check(win.txt_target.toPlainText() == ERROR_MESSAGE,
                 "show_error() 文案进译文区")
    from ui import theme as _theme
    report.check(_theme.ERROR_TEXT in win.txt_target.styleSheet(),
                 "show_error() 译文区使用 ERROR_TEXT 令牌",
                 _theme.ERROR_TEXT)
    win.close()

    # --- SnippingWidget 信号契约 ---
    report.check(isinstance(sn.SnippingWidget.screenshot_captured, type(sn.Signal(object))),
                 "SnippingWidget.screenshot_captured 是 Signal")
    report.check(isinstance(sn.SnippingWidget.snipping_failed, type(sn.Signal(str))),
                 "SnippingWidget.snipping_failed 是 Signal")

    snip = sn.SnippingWidget()
    captured: list = []
    failures: list = []
    snip.screenshot_captured.connect(lambda img: captured.append(img))
    snip.snipping_failed.connect(lambda msg: failures.append(msg))

    # --- _to_device_rect：dpr=2 的逻辑→设备像素换算 ---
    pm = QPixmap(100, 100)
    pm.setDevicePixelRatio(2.0)
    snip.full_screen_pixmap = pm
    got = snip._to_device_rect(QRect(10, 20, 30, 40))
    exp = QRect(20, 40, 60, 80)
    report.check(got == exp, "_to_device_rect(dpr=2) 换算", f"got={got} exp={exp}")
    pm1 = QPixmap(100, 100)
    pm1.setDevicePixelRatio(1.0)
    snip.full_screen_pixmap = pm1
    got1 = snip._to_device_rect(QRect(10, 20, 30, 40))
    report.check(got1 == QRect(10, 20, 30, 40), "_to_device_rect(dpr=1) 恒等",
                 f"got={got1}")

    # --- _grab_is_blank：空图 / 全黑 / 有内容 ---
    snip.full_screen_pixmap = None
    report.check(snip._grab_is_blank() is True, "_grab_is_blank(None) → True")

    black = QPixmap(200, 200)
    black.fill(Qt.black)
    snip.full_screen_pixmap = black
    report.check(snip._grab_is_blank() is True, "_grab_is_blank(全黑) → True")

    white = QPixmap(200, 200)
    white.fill(Qt.white)
    snip.full_screen_pixmap = white
    report.check(snip._grab_is_blank() is False, "_grab_is_blank(白图) → False")

    # --- start_snipping：offscreen 抓不到内容 → 走 snipping_failed 而不是弹黑罩 ---
    snip.full_screen_pixmap = None
    snip.start_snipping()
    pump(app)
    report.check(bool(failures), "start_snipping() 空抓屏时发射 snipping_failed",
                 (failures[0][:32] + "…") if failures else "未发射")
    report.check(not snip.isVisible(), "start_snipping() 失败时不弹遮罩",
                 f"visible={snip.isVisible()}")
    snip.close()


# ---------------------------------------------------------------------------
# 回归检查 2：样式规范（裸色值 / QSS 裸属性混写）
# ---------------------------------------------------------------------------
HEX_RE = re.compile(r"(?<![0-9A-Za-z_])#[0-9A-Fa-f]{8}(?![0-9A-Fa-f])"
                    r"|(?<![0-9A-Za-z_])#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])"
                    r"|(?<![0-9A-Za-z_])#[0-9A-Fa-f]{3}(?![0-9A-Fa-f])")


def _token_region_end(source: str) -> int:
    """theme.py 令牌定义区的结束行号（第一个顶层 def/class 之前）。"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return 0
    first = None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.lineno
            break
    return (first - 1) if first else 0


def check_hex_literals(report: Report):
    """四个文件除 theme.py 令牌定义区外不得出现裸十六进制色值。"""
    for rel in SOURCE_FILES:
        path = REPO_ROOT / rel
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        exempt_until = _token_region_end(text) if rel.endswith("theme.py") else 0
        hits = []
        for idx, line in enumerate(lines, start=1):
            if idx <= exempt_until:
                continue
            for m in HEX_RE.finditer(line):
                # 排除 QSS 对象名选择器（QWidget#SettingsWindow、#NavList 等）
                start = m.start()
                if start > 0 and (line[start - 1].isalnum() or line[start - 1] in "_."):
                    continue
                hits.append((idx, line.strip()[:90]))
                break
        if rel.endswith("theme.py"):
            detail = f"豁免令牌区 1–{exempt_until} 行"
        else:
            detail = "整文件扫描"
        report.check(not hits, f"无裸十六进制色值 · {rel}", detail)
        for line_no, snippet in hits:
            report.add("FAIL", f"  裸色值 {rel}:{line_no}", snippet)

    # 额外提示（不阻断）：rgb/rgba 十进制字面量也应尽量收敛到令牌
    for rel in SOURCE_FILES:
        path = REPO_ROOT / rel
        text = path.read_text(encoding="utf-8")
        for idx, line in enumerate(text.splitlines(), start=1):
            if re.search(r"rgba?\(\s*\d+\s*,", line):
                report.warn(f"  rgba 十进制字面量 {rel}:{idx}", line.strip()[:90])


def _qss_bare_property_mixed(qss: str) -> bool:
    """QSS 是否"裸属性与选择器混写"。

    判据：剥掉注释后，大括号深度为 0 处出现 ';' —— 说明有属性写在所有选择器
    块之外，而同一段里又存在 '{ }' 选择器块。二者一旦混写，Qt 会把整段样式判为
    解析失败（theme.float_text_edit_stylesheet 的注释里记的就是这个坑）。
    纯裸属性（无选择器，如 small_action_stylesheet）是 Qt 允许的，不算混写。
    """
    depth = 0
    text = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
    has_block = "{" in text
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            return has_block
    return False


def check_qss_structure(report: Report):
    """theme 样式函数 + 运行时实际挂到控件上的 QSS 都不能混写。"""
    from ui import theme

    bad: list[str] = []
    samples: list[tuple[str, str]] = []
    for name in dir(theme):
        if not name.endswith("_stylesheet"):
            continue
        fn = getattr(theme, name)
        if not callable(fn):
            continue
        # 有些函数必须带参数（badge_stylesheet / toast_stylesheet 等），
        # 先用无参试，再逐个探针参数补上，否则这两段会漏检。
        for probe in ((), (True,), ("source",), ("ocr",), ("target",),
                      ("translating",), ("success",)):
            try:
                qss = fn(*probe)
            except Exception:
                continue
            if isinstance(qss, str):
                label = f"theme.{name}({', '.join(map(repr, probe))})" if probe else f"theme.{name}()"
                if (label, qss) not in samples:
                    samples.append((label, qss))
            break
    for const in ("TRAY_MENU_STYLESHEET", "WINDOW_STYLESHEET", "SETTINGS_STYLESHEET"):
        value = getattr(theme, const, None)
        if isinstance(value, str):
            samples.append((f"theme.{const}", value))

    for name, qss in samples:
        if _qss_bare_property_mixed(qss):
            bad.append(name)
    report.check(not bad, "QSS 无「裸属性与选择器混写」· theme",
                 f"检查 {len(samples)} 段")
    for name in bad:
        report.add("FAIL", f"  混写样式 {name}")


def check_runtime_qss(app: QApplication, report: Report, real_db: bool = False):
    """把浮窗 / 遮罩真实挂上的 QSS 也过一遍混写检查（覆盖文件内拼的字符串）。"""
    import ui.float_window as fw
    import ui.snipping as sn

    if not real_db:
        fw.db = FakeHistoryDB()
    win = fw.FloatResultWindow()
    win.display("划词翻译", SELECTION_SOURCE, SELECTION_TARGET, source_type="selection")
    win.show_error("快捷翻译", ERROR_MESSAGE)
    pump(app)

    widgets = [win] + [w for w in win.findChildren(QWidget)]
    snip = sn.SnippingWidget()
    widgets += [snip] + [w for w in snip.findChildren(QWidget)]

    checked = 0
    bad = []
    for w in widgets:
        try:
            qss = w.styleSheet()
        except Exception:
            continue
        if not qss:
            continue
        checked += 1
        if _qss_bare_property_mixed(qss):
            bad.append(type(w).__name__)
    report.check(not bad, "QSS 无「裸属性与选择器混写」· 运行时控件",
                 f"检查 {checked} 个控件上的样式")
    for name in bad:
        report.add("FAIL", f"  混写控件 {name}")
    win.close()
    snip.close()


# ---------------------------------------------------------------------------
# 回归检查：渲染前置条件（字体 / Qt 日志）
# ---------------------------------------------------------------------------
def check_fonts(app: QApplication, report: Report, loaded: list[str]):
    """offscreen 若没有中文字体，预览图全是豆腐块 □，必须显式确认。"""
    from PySide6.QtGui import QFontMetrics

    families = set(QFontDatabase.families())
    report.check(bool(loaded) or "Microsoft YaHei" in families,
                 "已注册中文字体", f"{len(loaded)} 个字体族, 共 {len(families)} 个可用")
    metrics = QFontMetrics(app.font())
    report.check(metrics.inFont("译") and metrics.inFont("芒"),
                 "当前界面字体含中文字形（防豆腐块）",
                 f"family={app.font().family()} 中文宽度={metrics.horizontalAdvance('译')}px")


def check_qt_logs(report: Report):
    """Qt 日志分类：QSS 解析类告警算 FAIL，离屏环境噪音只做说明。"""
    noise_keys = ("does not support raise()", "Cannot find font directory",
                  "This plugin does not support")
    qss_keys = ("stylesheet", "Could not parse", "QSS", "Unknown property")
    qss_warns = [r for r in QT_LOGS.records if any(k in r for k in qss_keys)]
    others = [r for r in QT_LOGS.records
              if not any(k in r for k in qss_keys) and not any(k in r for k in noise_keys)]
    noise = [r for r in QT_LOGS.records if any(k in r for k in noise_keys)]

    report.check(not qss_warns, "无 QSS 解析告警", f"{len(qss_warns)} 条")
    for rec in qss_warns:
        report.add("FAIL", "  QSS 告警", rec[:160])
    report.check(not others, "无其它 Qt warning", f"{len(others)} 条")
    for rec in others:
        report.add("FAIL", "  Qt 告警", rec[:160])
    for rec in dict.fromkeys(noise):
        report.info("离屏环境噪音（可忽略）", rec.splitlines()[0][:120])


# ---------------------------------------------------------------------------
# 回归检查 3：语法编译 + main.py 未被改动
# ---------------------------------------------------------------------------
def check_compile(report: Report):
    for rel in SOURCE_FILES:
        path = REPO_ROOT / rel
        try:
            # 不传 cfile：让它落到 __pycache__/，别在源码旁边丢一堆 .pyc。
            py_compile.compile(str(path), doraise=True)
            ok, detail = True, "语法 OK"
        except py_compile.PyCompileError as exc:
            ok, detail = False, str(exc).splitlines()[-1][:120]
        report.check(ok, f"py_compile · {rel}", detail)
    report.info("py_compile 产物", "落在 ui/__pycache__/（已纳入 .gitignore）")


def check_main_untouched(report: Report):
    """main.py 必须未被本次改动，且两条 import 静态可解析。"""
    try:
        out = subprocess.run(
            ["git", "status", "--porcelain", "main.py"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=30,
        )
        dirty = out.stdout.strip()
    except Exception as exc:
        dirty = ""
        report.warn("git status 不可用", str(exc))
    report.check(dirty == "", "main.py 未被改动（git status）",
                 dirty or "工作树干净")

    main_path = REPO_ROOT / "main.py"
    try:
        py_compile.compile(str(main_path), doraise=True)
        report.check(True, "py_compile · main.py", "语法 OK")
    except py_compile.PyCompileError as exc:
        report.check(False, "py_compile · main.py", str(exc).splitlines()[-1][:120])

    tree = ast.parse(main_path.read_text(encoding="utf-8"))
    wanted = {
        ("ui.float_window", "FloatResultWindow"),
        ("ui.snipping", "SnippingWidget"),
    }
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                found.add((node.module, alias.name))
    for pair in wanted:
        report.check(pair in found, f"AST 静态检查 from {pair[0]} import {pair[1]}")

    # 调用点参数名与契约一致（source_type 关键字）
    src = main_path.read_text(encoding="utf-8")
    report.check('source_type="selection"' in src and 'source_type="ocr"' in src,
                 "main.py 两处 display() 仍按关键字传 source_type")


# ---------------------------------------------------------------------------
# 回归检查 4：history.sqlite3 脏数据复核（只读，不删数据）
# ---------------------------------------------------------------------------
def check_database(report: Report):
    db_path = REPO_ROOT / "history.sqlite3"
    if not db_path.exists():
        report.warn("history.sqlite3", "文件不存在，跳过")
        return
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), MAX(id), MIN(id) FROM history")
        count, max_id, min_id = cur.fetchone()
        cur.execute("SELECT seq FROM sqlite_sequence WHERE name='history'")
        row = cur.fetchone()
        seq = row[0] if row else None
        cur.execute("SELECT COUNT(*) FROM history WHERE created_at >= date('now','-2 day')")
        recent = cur.fetchone()[0]
        conn.close()
    except Exception as exc:
        report.warn("history.sqlite3 读取失败", str(exc))
        return

    report.info("history.sqlite3",
                f"条数={count} min_id={min_id} max_id={max_id} AUTOINCREMENT={seq} 近2天新增={recent}")
    # 判据：AUTOINCREMENT 计数与 max_id 的差 = 已删除行数；差值很小且无近期新增，
    # 说明渲染/联调产生的记录已被清理，未留脏数据。
    gap = (seq or max_id) - max_id
    report.check(recent == 0, "无近 2 天新增记录（本次改动未留脏数据）",
                 f"recent={recent}")
    report.check(gap <= 8, "AUTOINCREMENT 与 max_id 差值合理（已清理）",
                 f"gap={gap}")
    if recent:
        report.warn("存在近期记录", "如为本次联调产生请由工程师确认后清理，脚本不删数据")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def install_fake_db(real_db: bool) -> FakeHistoryDB | None:
    """渲染前把 float_window 的 db 换成内存桩，避免演示渲染写脏真实历史库。

    必须在任何 display() 之前调用：display() 内部会调 db.add_record()。
    """
    import ui.float_window as fw

    if real_db:
        return None
    fake = FakeHistoryDB()
    fw.db = fake
    return fake


def register_preview_fonts() -> list[str]:
    """给 offscreen 注册真实中文字体，保证预览图不是豆腐块。

    QT_QPA_FONTDIR 里 Qt 的 basic 字体库会跳过 .ttc 集合文件，微软雅黑
    （msyh.ttc）注册不上，这里显式 addApplicationFont 补进来；顺带补
    Segoe UI Emoji/Symbol，让 ☆ ★ ✕ 这些符号也有字形。
    """
    if os.name != "nt" or not _WIN_FONT_DIR.is_dir():
        return []
    loaded: list[str] = []
    for filename in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "seguiemj.ttf", "seguisym.ttf"):
        path = _WIN_FONT_DIR / filename
        if not path.exists():
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id != -1:
            loaded.extend(QFontDatabase.applicationFontFamilies(font_id))
    return loaded


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ManggoProClient UI 离屏渲染 + 冒烟回归脚本",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--out-dir", default="docs/ui-preview",
                        help="PNG 输出目录（相对仓库根或绝对路径）")
    parser.add_argument("--width", type=int, default=1280, help="截图遮罩合成底图宽度")
    parser.add_argument("--height", type=int, default=800, help="截图遮罩合成底图高度")
    parser.add_argument("--only", choices=["all", "render", "checks"], default="all",
                        help="只渲染 / 只检查 / 都跑")
    parser.add_argument("--real-db", action="store_true",
                        help="允许渲染时真实写入 history.sqlite3（默认用内存桩）")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir

    report = Report()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("ManggoProClient-UI-Preview")
    loaded_fonts = register_preview_fonts()
    # 中文字体：先按 theme 里声明的首选族走，再退到系统里真实存在的黑体。
    for family in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC"):
        if family in set(QFontDatabase.families()):
            app.setFont(QFont(family, 12))
            break
    pump(app)

    produced: list[Path] = []
    try:
        fake_db = install_fake_db(args.real_db)
        if fake_db is not None:
            report.info("数据库", "已替换为内存桩（--real-db 可切回真实库）")
        if args.only in ("all", "render"):
            print("== 渲染 ==")
            check_fonts(app, report, loaded_fonts)
            produced += render_float_cases(app, out_dir, report)
            produced += render_snipping_mask(app, out_dir, report, args.width, args.height)
        if args.only in ("all", "checks"):
            print("\n== 旧 API 契约回归 ==")
            check_contracts(app, report, args.real_db)
            print("\n== 样式规范 ==")
            check_hex_literals(report)
            check_qss_structure(report)
            check_runtime_qss(app, report, args.real_db)
            print("\n== 语法与依赖 ==")
            check_compile(report)
            check_main_untouched(report)
            print("\n== 数据库 ==")
            check_database(report)
    finally:
        app.processEvents()

    check_qt_logs(report)

    print("\n== Qt 日志（warning 及以上） ==")
    if QT_LOGS.records:
        for rec in dict.fromkeys(QT_LOGS.records):
            print("  " + rec)
    else:
        print("  无告警")

    print("\n== PNG 清单 ==")
    for p in produced:
        print(f"  {p}  ({p.stat().st_size} bytes)")
    if not produced and args.only in ("all", "render"):
        print("  （本次未产出 PNG）")

    print(f"\n== 汇总 ==\n  PASS/INFO 项正常，FAIL={report.failed}，WARN={report.warned}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
