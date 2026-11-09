"""生成插件 PNG 图标（纯标准库，不需要 Pillow / 任何第三方包）。

图案：芒果绿圆角方块 + 白色 M 折线 + 芒果橙小点，与桌面端设计令牌一致。
运行：python extension/tools/make_icons.py
"""

from __future__ import annotations

import math
import os
import struct
import zlib

GREEN = (46, 204, 113)
GREEN_DARK = (39, 174, 96)
ORANGE = (234, 88, 12)
WHITE = (255, 255, 255)


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _mix(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(int(round(a[i] * (1 - t) + b[i] * t)) for i in range(3))


def _rounded_cover(x: float, y: float, size: int, radius: float) -> bool:
    """点是否落在圆角矩形内。"""
    if x < 0 or y < 0 or x > size or y > size:
        return False
    cx = min(max(x, radius), size - radius)
    cy = min(max(y, radius), size - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def _segment_distance(px: float, py: float, x0: float, y0: float,
                      x1: float, y1: float) -> float:
    dx, dy = x1 - x0, y1 - y0
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / length_sq))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def render(size: int) -> list:
    radius = size * 0.22
    stroke = max(1.0, size * 0.115)
    left, right = size * 0.27, size * 0.73
    top, bottom = size * 0.27, size * 0.73
    mid = size * 0.5
    # M 的四段折线（下-上-中-上-下）
    segments = [
        (left, bottom, left, top),
        (left, top, mid, size * 0.53),
        (mid, size * 0.53, right, top),
        (right, top, right, bottom),
    ]
    dot_center = (size * 0.79, size * 0.21)
    dot_radius = size * 0.085
    samples = 3  # 3x3 超采样做抗锯齿
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            r = g = b = a = 0.0
            for sy in range(samples):
                for sx in range(samples):
                    x = px + (sx + 0.5) / samples
                    y = py + (sy + 0.5) / samples
                    if not _rounded_cover(x, y, size, radius):
                        continue
                    base = _mix(GREEN, GREEN_DARK, (y / size) * 0.45)
                    on_m = False
                    for (x0, y0, x1, y1) in segments:
                        if _segment_distance(x, y, x0, y0, x1, y1) <= stroke / 2:
                            on_m = True
                            break
                    if on_m:
                        base = WHITE
                    if math.hypot(x - dot_center[0], y - dot_center[1]) <= dot_radius:
                        base = ORANGE
                    r += base[0]
                    g += base[1]
                    b += base[2]
                    a += 255
            count = samples * samples
            row += bytes((int(r / count), int(g / count), int(b / count), int(a / count)))
        rows.append(bytes(row))
    return rows


def write_png(path: str, size: int) -> None:
    rows = render(size)
    raw = b"".join(b"\x00" + row for row in rows)
    payload = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw, 9))
        + _chunk(b"IEND", b"")
    )
    with open(path, "wb") as handle:
        handle.write(payload)


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    icons_dir = os.path.join(os.path.dirname(here), "src", "icons")
    os.makedirs(icons_dir, exist_ok=True)
    for size in (16, 32, 48, 128):
        path = os.path.join(icons_dir, f"{size}.png")
        write_png(path, size)
        print(f"{path} ({os.path.getsize(path)} bytes)")


if __name__ == "__main__":
    main()
