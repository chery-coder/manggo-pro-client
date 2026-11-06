"""屏幕原位覆盖层（FR-3 / M11 配套，架构 §3.4）。

只负责「画」：段落合并 / 坐标换算 / 字号估算 / 换行全部调
``core.overlay_layout`` 的纯函数，本窗口不重写任何几何算法（NFR-4）。

行为约定：
- ``show_segments(segments, geometry, translations)`` 把 OCR 段落贴回原处；
- Esc / 单击关闭并 emit ``closed``，按住鼠标左键临时看原文；
- 段落底色取框周围像素均值，字号按框高估算；
- Linux X11 无合成器时不启用半透明，改用不透明黑底回退卡片（§6.8）。

隐私：截图内容与像素采样结果一律不写日志（NFR-3）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from PySide6.QtCore import Qt, QRect, QRectF, Signal
from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen

from core import overlay_layout
from core.logging import debug as _log_debug
from core.platform import IS_LINUX


@dataclass(frozen=True)
class ScreenGeometry:
    """一次截图的几何纯数据（不携带任何图像内容）。

    Attributes:
        crop_origin: 裁剪图左上角在虚拟桌面中的逻辑坐标。
        dpr: 设备像素比（100% = 1.0，150% = 1.5，200% = 2.0）。
        screen_origin: 虚拟桌面原点，多屏负坐标时用。
    """

    crop_origin: tuple[float, float]
    dpr: float
    screen_origin: tuple[float, float] = (0.0, 0.0)


@dataclass
class _OverlayBlock:
    """一块已排好版的覆盖区域（屏幕逻辑坐标）。"""

    rect: tuple[float, float, float, float]
    original: str
    translation: str = ""
    bg: QColor = field(default_factory=lambda: QColor(28, 32, 40, 235))
    font_px: int = 14


class OverlayWindow(QWidget):
    """无边框置顶覆盖窗口；``closed`` 供入口在关闭后补显示结果卡片。"""

    closed = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setFocusPolicy(Qt.StrongFocus)
        self._blocks: list[_OverlayBlock] = []
        self._show_original = False
        self._press_at = 0.0
        # Linux X11 无合成器时 WA_TranslucentBackground 会落成黑底，
        # 干脆主动用不透明黑底卡片，文字对比度可控。
        if not IS_LINUX:
            self.setAttribute(Qt.WA_TranslucentBackground, True)

    # ---- 几何：全部委托给 core 纯函数 ----
    @staticmethod
    def _virtual_rect() -> QRect:
        """所有屏幕的并集（虚拟桌面矩形，可能含负原点）。"""
        total = QRect()
        for screen in QGuiApplication.screens():
            total = total.united(screen.geometry())
        return total

    def _geometry_parts(self, geometry: Any) -> tuple[tuple[float, float], float, tuple[float, float]]:
        """兼容 ``ScreenGeometry`` / dict / None 三种调用方输入。"""
        if geometry is None:
            return (0.0, 0.0), 1.0, (0.0, 0.0)
        if isinstance(geometry, dict):
            crop = geometry.get("crop_origin") or (0.0, 0.0)
            origin = geometry.get("screen_origin") or (0.0, 0.0)
            dpr = geometry.get("dpr") or 1.0
        else:
            crop = getattr(geometry, "crop_origin", (0.0, 0.0)) or (0.0, 0.0)
            origin = getattr(geometry, "screen_origin", (0.0, 0.0)) or (0.0, 0.0)
            dpr = getattr(geometry, "dpr", 1.0) or 1.0
        return (float(crop[0]), float(crop[1])), float(dpr), (float(origin[0]), float(origin[1]))

    @staticmethod
    def _as_translations(translations: Any) -> list[str]:
        """译文支持「按段落 index 的序列」或「段落文本 → 译文」字典。"""
        if isinstance(translations, dict):
            return [str(value or "") for value in translations.values()]
        if isinstance(translations, (list, tuple)):
            return [str(value or "") for value in translations]
        return []

    def show_segments(
        self,
        segments: Sequence[Any],
        geometry: Any,
        translations: Any = None,
    ) -> None:
        """把 ``merge_lines()`` 的段落按原坐标贴回屏幕并显示。

        Args:
            segments: ``overlay_layout.merge_lines`` 输出的段落列表
                （dict 含 ``box`` / ``text``），或 ``[box, text, score]`` 行。
            geometry: ``ScreenGeometry`` 纯数据（或等价 dict）。
            translations: 与段落等序的译文列表；为空时暂显原文。
        """
        crop, dpr, origin = self._geometry_parts(geometry)
        trans = self._as_translations(translations)
        blocks: list[_OverlayBlock] = []
        for index, segment in enumerate(segments or []):
            if isinstance(segment, dict):
                box = segment.get("box") or []
                original = str(segment.get("text") or "")
            elif isinstance(segment, (list, tuple)) and segment:
                box = segment[0]
                original = str(segment[1]) if len(segment) > 1 else ""
            else:
                continue
            if not box:
                continue
            x, y, w, h = overlay_layout.box_to_screen_rect(box, crop, dpr, origin)
            if w <= 0 or h <= 0:
                continue
            blocks.append(_OverlayBlock(
                rect=(x, y, w, h),
                original=original,
                translation=trans[index] if index < len(trans) else "",
                bg=self._sample_bg(x, y, w, h),
                font_px=overlay_layout.estimate_font_size(h),
            ))
        self._blocks = blocks
        self._show_original = False
        self.setGeometry(self._virtual_rect())
        self.show()
        self.raise_()
        self.activateWindow()
        self.update()

    def set_translations(self, translations: Any) -> None:
        """翻译完成后按段落 index 回填译文（不重算坐标）。"""
        trans = self._as_translations(translations)
        for index, block in enumerate(self._blocks):
            if index < len(trans) and trans[index]:
                block.translation = trans[index]
        self.update()

    def close_overlay(self) -> None:
        """关闭覆盖层；入口收到 ``closed`` 后仍可显示卡片 / 查历史。"""
        self._show_original = False
        self.hide()
        self.closed.emit()

    def set_original_visible(self, visible: bool) -> None:
        """按住鼠标时临时看原文，松开恢复译文。"""
        self._show_original = bool(visible)
        self.update()

    # ---- 绘制 ----
    def _sample_bg(self, x: float, y: float, w: float, h: float) -> QColor:
        """取框四周像素均值作为底色；抓屏失败回退深灰（不写像素内容）。"""
        fallback = QColor(28, 32, 40, 235)
        try:
            screen = QGuiApplication.primaryScreen()
            if screen is None:
                return fallback
            pixmap = screen.grabWindow(
                0, int(x), int(y), max(1, int(w)), max(1, int(h))
            )
            image = pixmap.toImage()
            if image.isNull():
                return fallback
            points = (
                (0, 0), (image.width() - 1, 0),
                (0, image.height() - 1), (image.width() - 1, image.height() - 1),
            )
            red = green = blue = 0
            for px, py in points:
                color = image.pixelColor(max(0, px), max(0, py))
                red += color.red()
                green += color.green()
                blue += color.blue()
            count = len(points)
            return QColor(red // count, green // count, blue // count, 235)
        except Exception as e:
            _log_debug("OVERLAY", f"背景采样失败，使用默认底色：{e}")
            return fallback

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if IS_LINUX:
            # 无合成器：不透明黑底回退卡片，避免半透明失效成全黑屏。
            painter.fillRect(self.rect(), QColor(16, 18, 22, 255))
        else:
            painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        gx, gy = self.geometry().x(), self.geometry().y()
        for block in self._blocks:
            x, y, w, h = block.rect
            rect = QRectF(x - gx, y - gy, w, h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(block.bg)
            painter.drawRoundedRect(rect, 4.0, 4.0)
            text = block.original if self._show_original else (block.translation or block.original)
            font = QFont("Microsoft YaHei", block.font_px)
            painter.setFont(font)
            metrics = QFontMetrics(font)
            lines = overlay_layout.wrap_text(
                text, max(1.0, w - 8),
                lambda value, m=metrics: float(m.horizontalAdvance(value)),
            )
            ink = QColor(255, 255, 255) if block.bg.lightness() < 128 else QColor(18, 20, 24)
            painter.setPen(QPen(ink))
            max_lines = max(1, int(h // max(1, metrics.height())))
            text_y = rect.top() + metrics.ascent() + 2
            for line in lines[:max_lines]:
                painter.drawText(rect.left() + 4, text_y, line)
                text_y += metrics.height()
        painter.end()

    # ---- 交互 ----
    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_overlay()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._press_at = time.monotonic()
            self.set_original_visible(True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self.set_original_visible(False)
        # 短按 = 单击关闭；长按只用于临时对照原文，不关窗。
        if event.button() == Qt.LeftButton and time.monotonic() - self._press_at < 0.35:
            self.close_overlay()
            return
        super().mouseReleaseEvent(event)
