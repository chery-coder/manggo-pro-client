"""屏幕原位覆盖翻译的全部布局纯函数（FR-3，架构 §3.4 / NFR-4）。

行合并 / 字号估算 / 换行 / DPI 与坐标换算全部是零 Qt 的纯函数；
``wrap_text`` 的字体度量由调用方以 ``measure(text) -> float`` 注入，
本模块**零 Qt 依赖**（可表驱动覆盖 100% / 150% /
200% 与多屏原点偏移）。

``ui/snipping.py::_to_device_rect()`` 保留方法名转调 ``to_device_rect``；
``ui/overlay_window.py`` 用 ``merge_lines`` / ``box_to_screen_rect`` 绘制。
"""
from __future__ import annotations

from typing import Callable

# OCR 一行：[box, text, score]；box 为 4 点多边形，单位 = 原图像素。
OcrRow = tuple[list[list[float]], str, float]
# 一段：{"rows": list[OcrRow], "box": 4 点框, "text": str, "score": float}
Paragraph = dict


def _box_bounds(box: list[list[float]]) -> tuple[float, float, float, float]:
    """返回 4 点框的 ``(min_x, min_y, max_x, max_y)``；空框返回全 0。"""
    if not box:
        return (0.0, 0.0, 0.0, 0.0)
    xs = [float(point[0]) for point in box if len(point) >= 2]
    ys = [float(point[1]) for point in box if len(point) >= 2]
    if not xs or not ys:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _row_metrics(row: OcrRow) -> tuple[float, float, float, float, float]:
    """返回 ``(min_x, min_y, max_x, max_y, 行高)``，行高至少 1 防除零。"""
    box = row[0] if row else []
    x1, y1, x2, y2 = _box_bounds(box)
    return (x1, y1, x2, y2, max(1.0, y2 - y1))


def _make_paragraph(
    rows: list[OcrRow],
    bounds: tuple[float, float, float, float],
) -> Paragraph:
    """把一组行打包成段落数据。"""
    x1, y1, x2, y2 = bounds
    texts: list[str] = []
    scores: list[float] = []
    for row in rows:
        if len(row) > 1:
            text = str(row[1]).strip()
            if text:
                texts.append(text)
        if len(row) > 2:
            try:
                scores.append(float(row[2]))
            except (TypeError, ValueError):
                pass
    return {
        "rows": list(rows),
        "box": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]],
        "text": " ".join(texts),
        "score": (sum(scores) / len(scores)) if scores else 0.0,
    }


def merge_lines(
    rows: list[OcrRow],
    line_gap_ratio: float = 1.5,
    left_tolerance: float = 12.0,
) -> list[Paragraph]:
    """把相邻行合并成段落。

    归段条件（架构 §3.4）：垂直间距 ``< line_gap_ratio × 行高`` 且
    左边缘差 ``<= left_tolerance``。行先按 ``(min_y, min_x)`` 排序，
    因此不依赖 OCR 引擎的返回顺序。
    """
    if not rows:
        return []
    ordered = sorted(rows, key=lambda row: (_row_metrics(row)[1], _row_metrics(row)[0]))
    paragraphs: list[Paragraph] = []
    group: list[OcrRow] = [ordered[0]]
    gx1, gy1, gx2, gy2, gheight = _row_metrics(ordered[0])
    for row in ordered[1:]:
        x1, y1, x2, y2, height = _row_metrics(row)
        gap = y1 - gy2
        if abs(x1 - gx1) <= left_tolerance and gap < line_gap_ratio * gheight:
            group.append(row)
            gx1 = min(gx1, x1)
            gy1 = min(gy1, y1)
            gx2 = max(gx2, x2)
            gy2 = max(gy2, y2)
            gheight = max(gheight, height)
        else:
            paragraphs.append(_make_paragraph(group, (gx1, gy1, gx2, gy2)))
            group = [row]
            gx1, gy1, gx2, gy2, gheight = x1, y1, x2, y2, height
    paragraphs.append(_make_paragraph(group, (gx1, gy1, gx2, gy2)))
    return paragraphs


def estimate_font_size(box_h: float, min_px: int = 10, max_px: int = 48) -> int:
    """按框高估算字号（约 0.8 倍），并夹在 ``[min_px, max_px]``。"""
    size = int(float(box_h) * 0.8)
    return max(int(min_px), min(int(max_px), size))


def wrap_text(
    text: str,
    max_width: float,
    measure: Callable[[str], float],
) -> list[str]:
    """按显示宽度贪心换行，字体度量由 ``measure`` 注入（不 import Qt）。

    逐字符累加保证中英文都不溢出；遇到空格时优先在空格前断行。
    空文本返回 ``[]``；``max_width <= 0`` 时原文作为单行返回。
    """
    if not text:
        return []
    if max_width <= 0:
        return [text]
    lines: list[str] = []
    current = ""
    for ch in text:
        candidate = current + ch
        if current and measure(candidate) > max_width:
            lines.append(current.rstrip())
            current = "" if ch.isspace() else ch
        else:
            current = candidate
    if current.strip():
        lines.append(current.rstrip())
    return [line for line in lines if line]


def to_device_rect(
    logical_rect: tuple[int, int, int, int],
    dpr: float,
) -> tuple[int, int, int, int]:
    """逻辑像素 ``(x, y, w, h)`` → 设备像素（100% / 150% / 200% 通用）。"""
    x, y, width, height = logical_rect
    scale = float(dpr) if dpr and dpr > 0 else 1.0
    return (
        int(x * scale),
        int(y * scale),
        int(width * scale),
        int(height * scale),
    )


def box_to_screen_rect(
    box: list[list[float]],
    crop_origin: tuple[float, float],
    dpr: float,
    screen_origin: tuple[float, float] = (0, 0),
) -> tuple[float, float, float, float]:
    """OCR 框（原图像素）→ 屏幕逻辑坐标，含多屏原点偏移。

    公式（架构 §3.4）：

    ``screen_x = screen_origin.x + crop_origin.x + box_min_x / dpr``
    ``screen_w = (box_max_x - box_min_x) / dpr``，y / h 同理。

    Returns:
        ``(screen_x, screen_y, screen_w, screen_h)``，全部为逻辑像素。
    """
    scale = float(dpr) if dpr and dpr > 0 else 1.0
    min_x, min_y, max_x, max_y = _box_bounds(box)
    origin_x = float(crop_origin[0]) if crop_origin else 0.0
    origin_y = float(crop_origin[1]) if crop_origin else 0.0
    screen_x0 = float(screen_origin[0]) if screen_origin else 0.0
    screen_y0 = float(screen_origin[1]) if screen_origin else 0.0
    return (
        screen_x0 + origin_x + min_x / scale,
        screen_y0 + origin_y + min_y / scale,
        (max_x - min_x) / scale,
        (max_y - min_y) / scale,
    )
