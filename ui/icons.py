"""
应用图标与 16px 线性图标工厂。

规则（下游 T02–T05 请遵守）：
- 一律用 ``create_line_icon(kind, color, size)`` 取图标，**禁止**用 emoji /
  Unicode 字形当按钮文字或图标（微软雅黑缺 ``⇄`` ``⌗`` ``✦`` ``⧉`` ``🔊``
  等字形，实机字体回退会画成方块 / 两点）。
- 全部由 QPainter 在 QPixmap 上现画（沿用 ``create_swap_icon`` 的
  ``QPen`` + ``Antialiasing`` 经验），与字体无关，各平台长相一致。
- 三个旧函数 ``create_mango_icon`` / ``create_swap_icon`` / ``get_app_icon``
  与 ``ICON_PATH`` 保持签名和行为不变。
- kind 传入未知值时安全回退到 ``info`` 图形，不抛异常（便于下游增量接线）。
"""
import math
import os
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

ICON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "app.ico")


# ============================================================================
# 旧函数：签名与行为一字不改
# ============================================================================

def create_brand_mark_pixmap(size: int = 24, dark: bool = False) -> QPixmap:
    """绘制新版品牌标志（方案 A · 几何 M 徽章 + 芒果叶角），与移动端 100% 同源。

    坐标系对齐 24×24 设计稿：
    - 熟芒琥珀橙圆角方徽（浅色 #C84B09 / 深色 #E86B25）
    - 白色几何 M 折线（圆头圆角）
    - 右上角白色芒果叶角切形
    """
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)

    scale = size / 24.0
    accent = "#E86B25" if dark else "#C84B09"

    # 圆角方徽底板
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(accent))
    painter.drawRoundedRect(
        QRectF(1.5 * scale, 1.5 * scale, 21.0 * scale, 21.0 * scale),
        6.5 * scale,
        6.5 * scale,
    )

    # 白色几何 M
    m_path = QPainterPath()
    m_path.moveTo(6.8 * scale, 16.6 * scale)
    m_path.lineTo(6.8 * scale, 8.3 * scale)
    m_path.lineTo(12.0 * scale, 13.5 * scale)
    m_path.lineTo(17.2 * scale, 8.3 * scale)
    m_path.lineTo(17.2 * scale, 16.6 * scale)
    m_pen = QPen(QColor("#FFFFFF"))
    m_pen.setWidthF(max(1.4, 2.0 * scale))
    m_pen.setCapStyle(Qt.RoundCap)
    m_pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(m_pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(m_path)

    # 右上角白色芒果叶角
    leaf = QPainterPath()
    leaf.moveTo(15.8 * scale, 4.4 * scale)
    leaf.cubicTo(
        17.4 * scale, 4.2 * scale,
        18.8 * scale, 5.1 * scale,
        19.3 * scale, 6.5 * scale,
    )
    leaf.cubicTo(
        17.8 * scale, 6.8 * scale,
        16.4 * scale, 5.9 * scale,
        15.8 * scale, 4.4 * scale,
    )
    leaf.closeSubpath()
    painter.setPen(Qt.NoPen)
    leaf_color = QColor("#FFFFFF")
    leaf_color.setAlphaF(0.90)
    painter.setBrush(leaf_color)
    painter.drawPath(leaf)

    painter.end()
    return pixmap


def create_mango_icon() -> QIcon:
    if os.path.exists(ICON_PATH):
        return QIcon(ICON_PATH)
    return QIcon(create_brand_mark_pixmap(32, dark=False))


def create_swap_icon(color: str = "#78716C") -> QIcon:
    """语言交换图标：上下两支反向水平箭头，QPainter 现画。

    不用 "⇄" 字符当按钮文字：微软雅黑不含该字形，字体回退在
    实机上画成了两个点（用户实测“图标没展示”）。画出来的图标
    与字体无关，各平台长相一致。
    """
    from PySide6.QtGui import QPen
    from PySide6.QtCore import QPointF

    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(4.2)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    # 上箭头向右：横线 + 箭头
    painter.drawLine(QPointF(9, 18), QPointF(36, 18))
    painter.drawLine(QPointF(28, 10), QPointF(37, 18))
    painter.drawLine(QPointF(28, 26), QPointF(37, 18))
    # 下箭头向左
    painter.drawLine(QPointF(39, 30), QPointF(12, 30))
    painter.drawLine(QPointF(20, 22), QPointF(11, 30))
    painter.drawLine(QPointF(20, 38), QPointF(11, 30))
    painter.end()
    return QIcon(pixmap)


def get_app_icon() -> QIcon:
    return create_mango_icon()


# ============================================================================
# S4 · 线性图标库（QPainter 现画，坐标系为 0..1 归一化后乘画布边长）
# ============================================================================

def _line(p: QPainter, s: float, x1: float, y1: float, x2: float, y2: float) -> None:
    """画一条归一化坐标直线。"""
    p.drawLine(QPointF(s * x1, s * y1), QPointF(s * x2, s * y2))


def _poly(p: QPainter, s: float, points: list[tuple[float, float]], close: bool = False) -> None:
    """画归一化坐标折线 / 多边形。"""
    seq = [QPointF(s * x, s * y) for x, y in points]
    if close:
        seq.append(seq[0])
    p.drawPolyline(QPolygonF(seq))


def _rect(p: QPainter, s: float, x1: float, y1: float, x2: float, y2: float) -> None:
    """画归一化坐标矩形。"""
    p.drawRect(QRectF(s * x1, s * y1, s * (x2 - x1), s * (y2 - y1)))


def _circle(p: QPainter, s: float, cx: float, cy: float, r: float) -> None:
    """画归一化坐标圆。"""
    p.drawEllipse(QPointF(s * cx, s * cy), s * r, s * r)


def _fill_polygon(p: QPainter, s: float, points: list[tuple[float, float]]) -> None:
    """用当前画笔颜色填充多边形。"""
    p.setBrush(QBrush(p.pen().color()))
    p.drawPolygon(QPolygonF([QPointF(s * x, s * y) for x, y in points]))
    p.setBrush(Qt.NoBrush)


def _star_points(s: float) -> QPolygonF:
    """五角星 10 个顶点（外接 / 内接半径交替）。"""
    pts: list[QPointF] = []
    for i in range(10):
        radius = 0.36 if i % 2 == 0 else 0.16
        angle = math.radians(-90.0 + i * 36.0)
        pts.append(QPointF(s * (0.5 + radius * math.cos(angle)),
                           s * (0.5 + radius * math.sin(angle))))
    return QPolygonF(pts)


def _draw_globe(p: QPainter, s: float) -> None:
    _circle(p, s, 0.5, 0.5, 0.34)
    _line(p, s, 0.16, 0.5, 0.84, 0.5)
    p.drawEllipse(QRectF(s * 0.36, s * 0.16, s * 0.28, s * 0.68))
    _line(p, s, 0.24, 0.32, 0.76, 0.32)
    _line(p, s, 0.24, 0.68, 0.76, 0.68)


def _draw_translate(p: QPainter, s: float) -> None:
    # 双对话框 + 交换箭头：语言 / 文A 的线性抽象
    _rect(p, s, 0.08, 0.18, 0.56, 0.68)
    _line(p, s, 0.18, 0.34, 0.46, 0.34)
    _line(p, s, 0.18, 0.46, 0.4, 0.46)
    _poly(p, s, [(0.44, 0.28), (0.56, 0.28), (0.56, 0.14)])
    _poly(p, s, [(0.62, 0.72), (0.92, 0.72), (0.92, 0.42)])
    _line(p, s, 0.68, 0.56, 0.86, 0.56)
    _line(p, s, 0.68, 0.62, 0.8, 0.62)


def _draw_swap(p: QPainter, s: float) -> None:
    _line(p, s, 0.16, 0.36, 0.78, 0.36)
    _poly(p, s, [(0.64, 0.22), (0.78, 0.36), (0.64, 0.5)])
    _line(p, s, 0.84, 0.64, 0.22, 0.64)
    _poly(p, s, [(0.36, 0.5), (0.22, 0.64), (0.36, 0.78)])


def _draw_speaker(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.1, 0.4), (0.24, 0.4), (0.44, 0.22), (0.44, 0.78),
                 (0.24, 0.6), (0.1, 0.6), (0.1, 0.4)], close=True)
    _line(p, s, 0.58, 0.36, 0.68, 0.26)
    _line(p, s, 0.58, 0.64, 0.68, 0.74)
    _line(p, s, 0.62, 0.5, 0.82, 0.5)


def _draw_trash(p: QPainter, s: float) -> None:
    _line(p, s, 0.16, 0.24, 0.84, 0.24)
    _poly(p, s, [(0.38, 0.24), (0.38, 0.14), (0.62, 0.14), (0.62, 0.24)])
    _poly(p, s, [(0.24, 0.24), (0.3, 0.86), (0.7, 0.86), (0.76, 0.24)], close=True)
    _line(p, s, 0.42, 0.4, 0.44, 0.72)
    _line(p, s, 0.58, 0.4, 0.56, 0.72)


def _draw_copy(p: QPainter, s: float) -> None:
    _rect(p, s, 0.14, 0.14, 0.62, 0.62)
    _rect(p, s, 0.38, 0.38, 0.86, 0.86)


def _draw_star_filled(p: QPainter, s: float) -> None:
    p.setBrush(QBrush(p.pen().color()))
    p.drawPolygon(_star_points(s))
    p.setBrush(Qt.NoBrush)


def _draw_star_outline(p: QPainter, s: float) -> None:
    p.drawPolygon(_star_points(s))


def _draw_close(p: QPainter, s: float) -> None:
    _line(p, s, 0.28, 0.28, 0.72, 0.72)
    _line(p, s, 0.72, 0.28, 0.28, 0.72)


def _draw_minimize(p: QPainter, s: float) -> None:
    _line(p, s, 0.24, 0.5, 0.76, 0.5)


def _draw_maximize(p: QPainter, s: float) -> None:
    _rect(p, s, 0.24, 0.24, 0.76, 0.76)


def _draw_restore(p: QPainter, s: float) -> None:
    _rect(p, s, 0.16, 0.32, 0.64, 0.8)
    _poly(p, s, [(0.36, 0.32), (0.36, 0.18), (0.84, 0.18), (0.84, 0.66), (0.64, 0.66)])


def _draw_search(p: QPainter, s: float) -> None:
    _circle(p, s, 0.44, 0.44, 0.24)
    _line(p, s, 0.62, 0.62, 0.84, 0.84)


def _draw_check(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.18, 0.52), (0.42, 0.74), (0.82, 0.26)])


def _draw_bolt(p: QPainter, s: float) -> None:
    _fill_polygon(p, s, [(0.56, 0.08), (0.24, 0.54), (0.46, 0.54),
                         (0.38, 0.92), (0.78, 0.4), (0.54, 0.4), (0.66, 0.08)])


def _draw_diamond(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.5, 0.12), (0.88, 0.5), (0.5, 0.88), (0.12, 0.5)], close=True)


def _draw_sparkle(p: QPainter, s: float) -> None:
    # 四角星芒（✦ 润色）：长短半径交替的 8 点多边形
    pts: list[tuple[float, float]] = []
    for i in range(8):
        radius = 0.4 if i % 2 == 0 else 0.12
        angle = math.radians(-90.0 + i * 45.0)
        pts.append((0.5 + radius * math.cos(angle), 0.5 + radius * math.sin(angle)))
    _fill_polygon(p, s, pts)


def _draw_mic(p: QPainter, s: float) -> None:
    p.drawRoundedRect(QRectF(s * 0.38, s * 0.1, s * 0.24, s * 0.44), s * 0.12, s * 0.12)
    _poly(p, s, [(0.24, 0.44), (0.24, 0.6), (0.34, 0.72), (0.66, 0.72),
                 (0.76, 0.6), (0.76, 0.44)])
    _line(p, s, 0.5, 0.72, 0.5, 0.88)
    _line(p, s, 0.36, 0.88, 0.64, 0.88)


def _draw_keyboard(p: QPainter, s: float) -> None:
    p.drawRoundedRect(QRectF(s * 0.08, s * 0.26, s * 0.84, s * 0.48), s * 0.06, s * 0.06)
    for row in range(3):
        y = 0.38 + row * 0.12
        for col in range(4):
            x = 0.18 + col * 0.17
            _line(p, s, x, y, x + 0.09, y)


def _draw_frame(p: QPainter, s: float) -> None:
    # 截图框选：四角 L 形把手 + 中心准星
    for x, y, dx, dy in ((0.14, 0.14, 1, 1), (0.86, 0.14, -1, 1),
                         (0.14, 0.86, 1, -1), (0.86, 0.86, -1, -1)):
        _line(p, s, x, y + dy * 0.2, x, y)
        _line(p, s, x, y, x + dx * 0.2, y)
    _circle(p, s, 0.5, 0.5, 0.07)
    _line(p, s, 0.5, 0.34, 0.5, 0.4)
    _line(p, s, 0.5, 0.6, 0.5, 0.66)
    _line(p, s, 0.34, 0.5, 0.4, 0.5)
    _line(p, s, 0.6, 0.5, 0.66, 0.5)


def _draw_clock(p: QPainter, s: float) -> None:
    _circle(p, s, 0.5, 0.5, 0.34)
    _line(p, s, 0.5, 0.28, 0.5, 0.52)
    _line(p, s, 0.5, 0.52, 0.68, 0.62)


def _draw_settings(p: QPainter, s: float) -> None:
    _circle(p, s, 0.5, 0.5, 0.15)
    for i in range(8):
        angle = math.radians(i * 45.0)
        _line(p, s,
              0.5 + 0.28 * math.cos(angle), 0.5 + 0.28 * math.sin(angle),
              0.5 + 0.42 * math.cos(angle), 0.5 + 0.42 * math.sin(angle))


def _draw_chevron_down(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.28, 0.4), (0.5, 0.62), (0.72, 0.4)])


def _draw_chevron_up(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.28, 0.6), (0.5, 0.38), (0.72, 0.6)])


def _draw_chevron_left(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.6, 0.28), (0.38, 0.5), (0.6, 0.72)])


def _draw_chevron_right(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.4, 0.28), (0.62, 0.5), (0.4, 0.72)])


def _draw_info(p: QPainter, s: float) -> None:
    _circle(p, s, 0.5, 0.5, 0.34)
    _line(p, s, 0.5, 0.46, 0.5, 0.72)
    _circle(p, s, 0.5, 0.32, 0.025)


def _draw_warning(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.5, 0.12), (0.9, 0.84), (0.1, 0.84)], close=True)
    _line(p, s, 0.5, 0.38, 0.5, 0.62)
    _circle(p, s, 0.5, 0.72, 0.025)


def _draw_refresh(p: QPainter, s: float) -> None:
    p.drawArc(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), 40 * 16, 280 * 16)
    _poly(p, s, [(0.74, 0.2), (0.88, 0.34), (0.7, 0.42)], close=True)


def _draw_terminal(p: QPainter, s: float) -> None:
    p.drawRoundedRect(QRectF(s * 0.1, s * 0.18, s * 0.8, s * 0.64), s * 0.06, s * 0.06)
    _poly(p, s, [(0.24, 0.38), (0.36, 0.5), (0.24, 0.62)])
    _line(p, s, 0.46, 0.66, 0.74, 0.66)


def _draw_sliders(p: QPainter, s: float) -> None:
    for y, cx in ((0.3, 0.68), (0.5, 0.34), (0.7, 0.58)):
        _line(p, s, 0.14, y, 0.86, y)
        _circle(p, s, cx, y, 0.07)


def _draw_pause(p: QPainter, s: float) -> None:
    _line(p, s, 0.36, 0.24, 0.36, 0.76)
    _line(p, s, 0.64, 0.24, 0.64, 0.76)


def _draw_exit(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.5, 0.16), (0.22, 0.16), (0.22, 0.84), (0.5, 0.84)])
    _line(p, s, 0.44, 0.5, 0.84, 0.5)
    _poly(p, s, [(0.7, 0.36), (0.84, 0.5), (0.7, 0.64)])


def _draw_book(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.5, 0.24), (0.16, 0.16), (0.16, 0.82), (0.5, 0.88), (0.5, 0.24)])
    _poly(p, s, [(0.5, 0.24), (0.84, 0.16), (0.84, 0.82), (0.5, 0.88), (0.5, 0.24)])
    _line(p, s, 0.5, 0.24, 0.5, 0.88)


def _draw_shield(p: QPainter, s: float) -> None:
    _poly(p, s, [(0.5, 0.1), (0.82, 0.24), (0.82, 0.52),
                 (0.5, 0.9), (0.18, 0.52), (0.18, 0.24)], close=True)
    _poly(p, s, [(0.36, 0.5), (0.47, 0.61), (0.66, 0.38)])


def _draw_download(p: QPainter, s: float) -> None:
    _line(p, s, 0.5, 0.16, 0.5, 0.62)
    _poly(p, s, [(0.32, 0.48), (0.5, 0.66), (0.68, 0.48)])
    _line(p, s, 0.2, 0.82, 0.8, 0.82)


def _draw_play(p: QPainter, s: float) -> None:
    _fill_polygon(p, s, [(0.3, 0.18), (0.82, 0.5), (0.3, 0.82)])


def _draw_eye(p: QPainter, s: float) -> None:
    p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.36, s * 0.22)
    _circle(p, s, 0.5, 0.5, 0.1)


def _draw_link(p: QPainter, s: float) -> None:
    p.drawEllipse(QPointF(s * 0.32, s * 0.5), s * 0.16, s * 0.12)
    p.drawEllipse(QPointF(s * 0.68, s * 0.5), s * 0.16, s * 0.12)
    _line(p, s, 0.36, 0.5, 0.64, 0.5)


def _draw_plus(p: QPainter, s: float) -> None:
    _line(p, s, 0.5, 0.2, 0.5, 0.8)
    _line(p, s, 0.2, 0.5, 0.8, 0.5)


def _draw_pin(p: QPainter, s: float) -> None:
    """精密图钉：顶部圆帽 + 针脚。"""
    _line(p, s, 0.32, 0.22, 0.68, 0.22)
    _poly(p, s, [(0.4, 0.22), (0.44, 0.46), (0.34, 0.54), (0.66, 0.54), (0.56, 0.46), (0.6, 0.22)])
    _line(p, s, 0.5, 0.54, 0.5, 0.82)


def _draw_external_link(p: QPainter, s: float) -> None:
    """外部链接 ↗：窗口与斜箭头。"""
    _poly(p, s, [(0.46, 0.22), (0.22, 0.22), (0.22, 0.78), (0.78, 0.78), (0.78, 0.54)])
    _line(p, s, 0.48, 0.52, 0.78, 0.22)
    _poly(p, s, [(0.56, 0.22), (0.78, 0.22), (0.78, 0.44)])


def _draw_brand_deepseek(p: QPainter, s: float) -> None:
    """DeepSeek 智能流体几何晶体。"""
    _poly(p, s, [(0.2, 0.55), (0.35, 0.25), (0.65, 0.25), (0.8, 0.5), (0.6, 0.75), (0.35, 0.75)], close=True)
    _line(p, s, 0.42, 0.38, 0.42, 0.62)
    _line(p, s, 0.42, 0.5, 0.58, 0.5)


def _draw_brand_openai(p: QPainter, s: float) -> None:
    """OpenAI 几何六边形螺旋。"""
    _circle(p, s, 0.5, 0.5, 0.34)
    _circle(p, s, 0.5, 0.5, 0.16)
    for i in range(6):
        ang = math.radians(i * 60)
        _line(p, s, 0.5 + 0.16 * math.cos(ang), 0.5 + 0.16 * math.sin(ang),
              0.5 + 0.34 * math.cos(ang + 0.5), 0.5 + 0.34 * math.sin(ang + 0.5))


def _draw_brand_qwen(p: QPainter, s: float) -> None:
    """通义千问双星菱形晶格。"""
    _poly(p, s, [(0.5, 0.16), (0.84, 0.5), (0.5, 0.84), (0.16, 0.5)], close=True)
    _circle(p, s, 0.5, 0.5, 0.12)


def _draw_brand_ollama(p: QPainter, s: float) -> None:
    """本地离线/Ollama 智能芯片。"""
    _rect(p, s, 0.22, 0.28, 0.78, 0.72)
    _line(p, s, 0.36, 0.18, 0.36, 0.28)
    _line(p, s, 0.64, 0.18, 0.64, 0.28)
    _circle(p, s, 0.38, 0.46, 0.05)
    _circle(p, s, 0.62, 0.46, 0.05)
    _line(p, s, 0.42, 0.6, 0.58, 0.6)


_DRAWERS: dict[str, Callable[[QPainter, float], None]] = {
    "globe": _draw_globe,
    "language": _draw_globe,
    "translate": _draw_translate,
    "swap": _draw_swap,
    "speaker": _draw_speaker,
    "trash": _draw_trash,
    "copy": _draw_copy,
    "star_filled": _draw_star_filled,
    "star_outline": _draw_star_outline,
    "close": _draw_close,
    "minimize": _draw_minimize,
    "maximize": _draw_maximize,
    "restore": _draw_restore,
    "search": _draw_search,
    "check": _draw_check,
    "bolt": _draw_bolt,
    "diamond": _draw_diamond,
    "sparkle": _draw_sparkle,
    "mic": _draw_mic,
    "keyboard": _draw_keyboard,
    "frame": _draw_frame,
    "clock": _draw_clock,
    "history": _draw_clock,
    "settings": _draw_settings,
    "chevron_down": _draw_chevron_down,
    "chevron_up": _draw_chevron_up,
    "chevron_left": _draw_chevron_left,
    "chevron_right": _draw_chevron_right,
    "info": _draw_info,
    "warning": _draw_warning,
    "refresh": _draw_refresh,
    "terminal": _draw_terminal,
    "sliders": _draw_sliders,
    "pause": _draw_pause,
    "exit": _draw_exit,
    "book": _draw_book,
    "shield": _draw_shield,
    "download": _draw_download,
    "play": _draw_play,
    "eye": _draw_eye,
    "link": _draw_link,
    "plus": _draw_plus,
    "pin": _draw_pin,
    "external_link": _draw_external_link,
    "brand_deepseek": _draw_brand_deepseek,
    "brand_openai": _draw_brand_openai,
    "brand_qwen": _draw_brand_qwen,
    "brand_ollama": _draw_brand_ollama,
}

# 别名：兼容施工图与下游可能使用的同义 kind，避免 KeyError。
_ALIASES: dict[str, str] = {
    "star": "star_filled",
    "star_empty": "star_outline",
    "star_off": "star_outline",
    "pin_on": "pin",
    "pin_off": "pin",
    "external": "external_link",
    "deepseek": "brand_deepseek",
    "openai": "brand_openai",
    "qwen": "brand_qwen",
    "ollama": "brand_ollama",
    "recent": "clock",
    "time": "clock",
    "vocabulary": "book",
    "notebook": "book",
    "kbd": "keyboard",
    "camera": "frame",
    "screenshot": "frame",
    "crop": "frame",
    "select": "frame",
    "snipping": "frame",
    "chevron": "chevron_down",
    "arrow_down": "chevron_down",
    "arrow_up": "chevron_up",
    "arrow_left": "chevron_left",
    "arrow_right": "chevron_right",
    "alert": "warning",
    "info_circle": "info",
    "reload": "refresh",
    "rotate": "refresh",
    "sync": "refresh",
    "flash": "bolt",
    "lightning": "bolt",
    "polish": "sparkle",
    "ai": "sparkle",
    "microphone": "mic",
    "gear": "settings",
    "preferences": "settings",
    "console": "terminal",
    "code": "terminal",
    "tune": "sliders",
    "quit": "exit",
    "power": "exit",
    "volume": "speaker",
    "sound": "speaker",
    "delete": "trash",
    "clear": "trash",
    "duplicate": "copy",
    "tick": "check",
    "find": "search",
    "magnifier": "search",
    "exchange": "swap",
    "min": "minimize",
    "max": "maximize",
    "update": "download",
    "sha": "shield",
    "hotkey": "keyboard",
}


def _resolve_kind(kind: str) -> Callable[[QPainter, float], None]:
    """把 kind（含别名 / 大小写 / 连字符变体）解析为绘制函数。"""
    name = (kind or "").strip().lower().replace("-", "_").replace(" ", "_")
    name = _ALIASES.get(name, name)
    return _DRAWERS.get(name, _draw_info)


def create_line_icon(kind: str, color: str = "#8A857C", size: int = 16) -> QIcon:
    """生成一个 QPainter 现画的线性图标。

    Args:
        kind: 图标名，见 ``_DRAWERS`` / ``_ALIASES``（未知值回退 ``info``）。
        color: 线条 / 填充颜色（十六进制或 Qt 可识别的颜色字符串）。
        size: 逻辑尺寸（px）；实际画布为 ``size * 3`` 以获得平滑抗锯齿。

    Returns:
        QIcon：与字体无关、各平台长相一致的图标。
    """
    edge = max(8, int(size)) * 3
    pixmap = QPixmap(edge, edge)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(max(1.5, edge / 16.0))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    drawer = _resolve_kind(kind)
    try:
        drawer(painter, float(edge))
    finally:
        painter.end()
    return QIcon(pixmap)
