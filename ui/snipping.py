"""
截图提取遮罩模块：全屏十字光标框选截图并自动调用 OCR 识别与翻译
"""
import io
from PIL import Image
from PySide6.QtCore import Qt, QRect, QPoint, Signal
from PySide6.QtWidgets import QWidget, QApplication
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QPixmap, QCursor, QFont, QGuiApplication

from ui import theme
from core.logging import debug as _log_debug
from core.platform import IS_MAC

class SnippingWidget(QWidget):
    screenshot_captured = Signal(object)  # 发射 PIL Image
    snipping_failed = Signal(str)  # 抓屏失败原因（接 toast，不弹遮罩）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool
        )
        self.setCursor(Qt.CrossCursor)
        self.begin_point = QPoint()
        self.end_point = QPoint()
        self.is_snipping = False
        self.full_screen_pixmap = None

    def start_snipping(self):
        # 获取覆盖所有屏幕的整体虚拟矩形
        screens = QGuiApplication.screens()
        total_rect = QRect()
        for s in screens:
            total_rect = total_rect.united(s.geometry())

        self.setGeometry(total_rect)

        # 捕获主屏幕与全屏快照
        primary = QGuiApplication.primaryScreen()
        self.full_screen_pixmap = primary.grabWindow(0, total_rect.x(), total_rect.y(), total_rect.width(), total_rect.height())

        # macOS 未给“屏幕录制”权限时 grabWindow 只返回黑图（或空图）：
        # 原来会直接弹一个全屏黑遮罩，用户看到的就是“黑屏”，还继续跑 OCR。
        # 这里先验：空图或 5x5 采样全黑 → 不弹遮罩，直接报权限原因。
        if self._grab_is_blank():
            self.snipping_failed.emit(
                "截图失败：未能获取屏幕内容。请在系统设置 → 隐私与安全性 → "
                "屏幕录制中允许 ManggoProClient，然后重试。"
            )
            return

        self.begin_point = QPoint()
        self.end_point = QPoint()
        self.is_snipping = False

        if IS_MAC:
            # 不用原生全屏：它会新建 Space，遮罩关闭后应用会被留在
            # 空黑 Space 里（实测 OCR 完成后关掉结果窗、应用黑屏）。
            # 无边框置顶窗 + 已设好的全屏几何足够铺满屏幕。
            self.setWindowState(Qt.WindowNoState)
        else:
            self.setWindowState(Qt.WindowFullScreen)
        self.show()
        self.raise_()
        self.activateWindow()
        try:
            import ctypes
            hwnd = int(self.winId())
            ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception as e:
            _log_debug("SNIPPING", f"SetWindowPos/SetForegroundWindow failed: {e}")

    def _grab_is_blank(self):
        """抓到的图是否为空/全黑（macOS 无屏幕录制权限时的典型产物）。"""
        pm = self.full_screen_pixmap
        if pm is None or pm.isNull():
            return True
        img = pm.toImage()
        w, h = img.width(), img.height()
        if w == 0 or h == 0:
            return True
        for gx in range(5):
            for gy in range(5):
                x = min(w - 1, int((gx + 0.5) * w / 5))
                y = min(h - 1, int((gy + 0.5) * h / 5))
                if img.pixelColor(x, y).rgb() & 0xFFFFFF != 0:
                    return False
        return True

    def _to_device_rect(self, logical_rect):
        """逻辑坐标矩形 → 设备像素矩形。

        鼠标事件给的是逻辑坐标，但 QPixmap.copy 与 drawPixmap 的源矩形
        要的是设备像素；125%–200% 缩放下不换算，截到的就是错位区域
        （2026-10-28 review 小问题）。离屏 dpr=1 验不出，须真机验。
        多屏 DPI 不一致时以主屏 dpr 为准，是近似值。
        """
        dpr = self.full_screen_pixmap.devicePixelRatio()
        return QRect(
            int(logical_rect.x() * dpr),
            int(logical_rect.y() * dpr),
            int(logical_rect.width() * dpr),
            int(logical_rect.height() * dpr),
        )

    def paintEvent(self, event):
        if not self.full_screen_pixmap:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # 1. 绘制底层屏幕截图
        painter.drawPixmap(0, 0, self.full_screen_pixmap)

        # 2. 灰蓝半透明遮罩（设计稿 rgba(91,100,114,.7) ≈ alpha 178）
        painter.fillRect(self.rect(), QColor(91, 100, 114, 178))

        # 3. 顶部居中墨色圆角提示条（纯 QPainter 自绘，不接任何信号）
        self._draw_hint_bar(painter)

        # 4. 如果正在框选，将框选区域重新高亮（画回原图）
        if self.is_snipping:
            select_rect = QRect(self.begin_point, self.end_point).normalized()
            if not select_rect.isEmpty():
                # 挖空高亮原图（保留现有逻辑，一行未改）
                painter.drawPixmap(select_rect, self.full_screen_pixmap, self._to_device_rect(select_rect))

                # 2px 绿实线框 + 8 个绿圆点把手
                self._draw_selection(painter, select_rect)
                # 深色圆角尺寸 chip（随框选实时更新）
                self._draw_size_chip(painter, select_rect)
                # 底部白色胶囊操作条（纯视觉占位，不创建可点 QWidget）
                self._draw_action_bar(painter, select_rect)

    # ------------------------------------------------------------------
    # T04-S5：以下 4 个私有方法只做 QPainter 视觉自绘。
    # §1.6 裁定：「Enter 两步确认」越界，维持 mouseReleaseEvent 释放即截图；
    # 不创建任何可点击 QWidget、不接任何信号、不改鼠标/键盘事件。
    # ------------------------------------------------------------------

    def _draw_hint_bar(self, painter: QPainter) -> None:
        """顶部居中墨色圆角提示条 + crop 四角图标 + 白字。

        文案逐字为「拖拽框选要识别的区域 · 右键或 Esc 取消」；稿面
        「⌗」按 §6.4 用 QPainter 画四角裁剪框代替（微软雅黑缺该字形）。
        """
        text = "拖拽框选要识别的区域 · 右键或 Esc 取消"
        painter.save()
        font = QFont("Microsoft YaHei", 11)
        painter.setFont(font)
        fm = painter.fontMetrics()
        text_w = fm.horizontalAdvance(text)
        text_h = fm.height()
        pad_x, pad_y = 18, 10
        icon_size, icon_gap, arm = 14, 10, 5
        bar_w = pad_x * 2 + icon_size + icon_gap + text_w
        bar_h = text_h + pad_y * 2
        bar_x = max(8, (self.width() - bar_w) // 2)
        bar_y = 24

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.DARK_HINT_BAR))
        painter.drawRoundedRect(bar_x, bar_y, bar_w, bar_h,
                                bar_h / 2.0, bar_h / 2.0)

        # crop 四角裁剪框图标（代替缺字形的 ⌗）
        pen = QPen(QColor("#FFFFFF"))
        pen.setWidthF(1.6)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        ix = bar_x + pad_x
        iy = bar_y + (bar_h - icon_size) // 2
        # 左上
        painter.drawLine(ix, iy + arm, ix, iy)
        painter.drawLine(ix, iy, ix + arm, iy)
        # 右上
        painter.drawLine(ix + icon_size - arm, iy, ix + icon_size, iy)
        painter.drawLine(ix + icon_size, iy, ix + icon_size, iy + arm)
        # 左下
        painter.drawLine(ix, iy + icon_size - arm, ix, iy + icon_size)
        painter.drawLine(ix, iy + icon_size, ix + arm, iy + icon_size)
        # 右下
        painter.drawLine(ix + icon_size - arm, iy + icon_size,
                         ix + icon_size, iy + icon_size)
        painter.drawLine(ix + icon_size, iy + icon_size,
                         ix + icon_size, iy + icon_size - arm)

        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(bar_x + pad_x + icon_size + icon_gap,
                         bar_y + pad_y + fm.ascent(), text)
        painter.restore()

    def _draw_selection(self, painter: QPainter, rect: QRect) -> None:
        """2px 绿实线框 + 四角/四边中点共 8 个绿圆点把手（Ø8）。"""
        painter.save()
        pen = QPen(QColor(theme.BRAND_GREEN), 2, Qt.SolidLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(rect)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.BRAND_GREEN))
        cx, cy = rect.center().x(), rect.center().y()
        handles = (
            (rect.left(), rect.top()),
            (cx, rect.top()),
            (rect.right(), rect.top()),
            (rect.right(), cy),
            (rect.right(), rect.bottom()),
            (cx, rect.bottom()),
            (rect.left(), rect.bottom()),
            (rect.left(), cy),
        )
        for hx, hy in handles:
            painter.drawEllipse(QPoint(int(hx), int(hy)), 4, 4)
        painter.restore()

    def _draw_size_chip(self, painter: QPainter, rect: QRect) -> None:
        """深色圆角尺寸 chip「632 × 68」，置于选区左上角上方。"""
        text = f"{rect.width()} × {rect.height()}"
        painter.save()
        font = QFont("Microsoft YaHei", 10)
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()
        chip_w = fm.horizontalAdvance(text) + 20
        chip_h = fm.height() + 10
        chip_x = rect.left()
        chip_y = rect.top() - chip_h - 8
        if chip_y < 8:
            # 贴近屏幕上沿时改落在选区内部，避免出屏
            chip_y = rect.top() + 8

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.DARK_CHIP))
        painter.drawRoundedRect(chip_x, chip_y, chip_w, chip_h, 6.0, 6.0)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(chip_x + 10, chip_y + 5 + fm.ascent(), text)
        painter.restore()

    def _draw_action_bar(self, painter: QPainter, rect: QRect) -> None:
        """底部白色胶囊操作条：左「取消 Esc」白底灰字 / 右「识别并翻译 Enter」深绿实底白字。

        纯 QPainter 视觉呈现：不创建可点击 QWidget、不接信号。
        「识别并翻译 Enter」为视觉占位，实际识别仍由 mouseReleaseEvent
        释放鼠标触发（screenshot_captured.emit 一行未改）。
        """
        left_text = "取消  Esc"
        right_text = "识别并翻译  Enter"
        painter.save()
        font = QFont("Microsoft YaHei", 11)
        painter.setFont(font)
        fm = painter.fontMetrics()
        pad_x, pad_y = 18, 9
        left_w = fm.horizontalAdvance(left_text) + pad_x * 2
        left_h = fm.height() + pad_y * 2
        right_font = QFont(font)
        right_font.setBold(True)
        painter.setFont(right_font)
        rfm = painter.fontMetrics()
        right_w = rfm.horizontalAdvance(right_text) + pad_x * 2
        right_h = rfm.height() + pad_y * 2

        pill_h = max(left_h, right_h)
        gap, outer_pad = 8, 6
        bar_w = outer_pad * 2 + left_w + gap + right_w
        bar_h = outer_pad * 2 + pill_h
        bar_x = rect.center().x() - bar_w // 2
        bar_y = rect.bottom() + 18
        if bar_y + bar_h > self.height() - 8:
            bar_y = rect.top() - bar_h - 18
        bar_x = max(8, min(bar_x, self.width() - bar_w - 8))
        bar_y = max(8, min(bar_y, self.height() - bar_h - 8))

        # 柔和投影
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 45))
        painter.drawRoundedRect(bar_x + 2, bar_y + 4, bar_w, bar_h,
                                bar_h / 2.0, bar_h / 2.0)
        # 白色圆角容器
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawRoundedRect(bar_x, bar_y, bar_w, bar_h,
                                bar_h / 2.0, bar_h / 2.0)

        lx, ly = bar_x + outer_pad, bar_y + outer_pad
        # 左胶囊：白底细边灰字
        painter.setBrush(QColor("#FFFFFF"))
        edge = QPen(QColor(theme.BORDER), 1, Qt.SolidLine)
        painter.setPen(edge)
        painter.drawRoundedRect(lx, ly, left_w, pill_h,
                                pill_h / 2.0, pill_h / 2.0)
        painter.setPen(QColor(theme.SECONDARY))
        painter.setFont(font)
        painter.drawText(QRect(lx, ly, left_w, pill_h), Qt.AlignCenter, left_text)

        # 右胶囊：BRAND_GREEN_DEEP 实底白字
        rx = lx + left_w + gap
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.BRAND_GREEN_DEEP))
        painter.drawRoundedRect(rx, ly, right_w, pill_h,
                                pill_h / 2.0, pill_h / 2.0)
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(right_font)
        painter.drawText(QRect(rx, ly, right_w, pill_h), Qt.AlignCenter, right_text)
        painter.restore()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.begin_point = event.pos()
            self.end_point = event.pos()
            self.is_snipping = True
            self.update()
        elif event.button() == Qt.RightButton:
            # 右键取消截图
            self.hide()

    def mouseMoveEvent(self, event):
        if self.is_snipping:
            self.end_point = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.is_snipping:
            self.is_snipping = False
            self.end_point = event.pos()
            select_rect = QRect(self.begin_point, self.end_point).normalized()
            self.hide()

            if select_rect.width() > 10 and select_rect.height() > 10:
                # 截取框选部分转为 PIL Image
                cropped_pixmap = self.full_screen_pixmap.copy(self._to_device_rect(select_rect))
                image = cropped_pixmap.toImage()

                # 将 QImage 转换为 PIL Image
                buf = image.bits().tobytes()
                pil_img = Image.frombuffer(
                    "RGBA", (image.width(), image.height()), buf, "raw", "BGRA", 0, 1
                ).convert("RGB")

                self.screenshot_captured.emit(pil_img)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
