"""
截图提取遮罩模块：全屏十字光标框选截图并自动调用 OCR 识别与翻译。

2026-11 视觉改版（抓取逻辑与对外信号一律未动）：
- 遮罩由纯黑改为 INK 令牌 + alpha 的暖墨半透明，颜色不再裸写。
- 选框由白色虚线改为品牌绿 PRIMARY 实线 + 四角把手；
- 尺寸标签改成自绘绿底 chip（PRIMARY / 白字 / 圆角 6），上方空间不足时落内侧；
- 底部居中提示条走 theme.snip_hint_stylesheet()。
跨平台要求不变：绘制只用 Qt API，不新增第三方依赖；Windows 置顶那段
ctypes 保留原有 try/except（非 Windows 上抛 AttributeError 被吞掉，
与改动前行为一致）。
"""
from PIL import Image
from PySide6.QtCore import Qt, QRect, QPoint, QRectF, Signal
from PySide6.QtWidgets import QWidget, QLabel
from PySide6.QtGui import (
    QPainter, QPen, QBrush, QFont, QFontDatabase,
    QGuiApplication, QFontMetrics,
)

from ui import theme
from ui import components
from core.logging import debug as _log_debug
from core.platform import IS_MAC
from core.ocr import ocr_engine

# 提示条距离屏幕底部的距离（设计稿 48–60px，取中值偏下一点）。
HINT_BOTTOM_MARGIN = 56

# 自绘 chip 的画布留白与圆角（设计稿：padding 6x4、圆角 6）。
CHIP_PADDING_X = 6
CHIP_PADDING_Y = 4
CHIP_RADIUS = 6

# 选框边框线宽（细实线）。
FRAME_PEN_WIDTH = 2

# 四角把手：每角两根短线，长度约 12px。
# 线宽必须明显大于边框（QA #1）：把手与 2px 边框同宽时，两根短线跟矩形四
# 条边完全共线重叠，角落厚度与边中一致，肉眼与像素都看不出把手存在。
HANDLE_LENGTH = 12
HANDLE_PEN_WIDTH = 4


def _resolve_font_family() -> str:
    """挑一个当前系统里真实存在的中文字体族，找不到就交给 Qt 默认。

    Windows 上是 Microsoft YaHei，macOS 是 PingFang SC，Linux 常见
    Noto Sans CJK / WenQuanYi；写死某一个在非 Windows 上会掉进难看的
    回退字体（还得靠 Qt 兜一层）。
    """
    try:
        available = set(QFontDatabase.families())
    except Exception as e:
        _log_debug("SNIPPING", f"font families unavailable: {e}")
        return ""
    for family in (
        "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC",
        "Noto Sans SC", "WenQuanYi Micro Hei", "DejaVu Sans",
    ):
        if family in available:
            return family
    return ""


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
        self._font_family = _resolve_font_family()

        # 底部操作提示：独立子控件（自绘遮罩不会盖住它）；
        # 设为不接收鼠标事件，保证框选、右键取消不受影响。
        self.lbl_hint = QLabel("拖动选择区域 · Esc 取消 · 右键退出", self)
        self.lbl_hint.setStyleSheet(theme.snip_hint_stylesheet())
        self.lbl_hint.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.lbl_hint.setAttribute(Qt.WA_ShowWithoutActivating, True)

    def start_snipping(self):
        # OCR 需要加载三个 ONNX 模型（约 0.5-1.5s），以前这笔钱是用户松手之后才开始付的，
        # 直观感受就是"截图翻译要卡好几秒"。这里趁遮罩刚弹出、用户还在拖框（通常 1-3 秒）
        # 就把引擎后台加载起来——等他松手时模型多半已经热了。幂等，重复调用无副作用。
        ocr_engine.preload_async()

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
        self._place_hint_label()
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

    # ---- 绘制 ----
    def paintEvent(self, event):
        if not self.full_screen_pixmap:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 1. 绘制底层屏幕截图
        painter.drawPixmap(0, 0, self.full_screen_pixmap)

        # 2. 全屏半透明遮罩：用 INK 令牌 + alpha（原来 pure black 偏冷，
        #    与 app 的暖墨文字不同色）。
        painter.fillRect(self.rect(), components.token_color(theme.INK, 104))

        # 3. 框选区域：挖空高亮原图 + 品牌绿实线 + 四角把手 + 尺寸 chip。
        if self.is_snipping:
            select_rect = QRect(self.begin_point, self.end_point).normalized()
            if not select_rect.isEmpty():
                painter.drawPixmap(select_rect, self.full_screen_pixmap, self._to_device_rect(select_rect))
                self._draw_selection_frame(painter, select_rect)
                self._draw_size_chip(painter, select_rect)

    def _draw_selection_frame(self, painter: QPainter, rect: QRect):
        """选框边框（PRIMARY 实线）+ 四角把手（每角两根 12px 短线）。"""
        pen = QPen(components.token_color(theme.PRIMARY), FRAME_PEN_WIDTH, Qt.SolidLine)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(rect)

        # 把手换一支更粗的笔单独画：4px + FlatCap，让它比 2px 边框厚一圈，
        # 四个角自然显形（不依赖颜色差异，仍是品牌绿）。
        handle_pen = QPen(components.token_color(theme.PRIMARY), HANDLE_PEN_WIDTH, Qt.SolidLine)
        handle_pen.setCapStyle(Qt.FlatCap)
        handle_pen.setJoinStyle(Qt.MiterJoin)
        painter.setPen(handle_pen)

        corners = (
            (rect.topLeft(), 1, 1),
            (rect.topRight(), -1, 1),
            (rect.bottomLeft(), 1, -1),
            (rect.bottomRight(), -1, -1),
        )
        for origin, dx, dy in corners:
            painter.drawLine(
                origin.x(), origin.y(),
                origin.x() + dx * HANDLE_LENGTH, origin.y(),
            )
            painter.drawLine(
                origin.x(), origin.y(),
                origin.x(), origin.y() + dy * HANDLE_LENGTH,
            )

    def _draw_size_chip(self, painter: QPainter, rect: QRect):
        """尺寸标签 chip：绿底白字、圆角 6、padding 6x4，优先放在选框上方 8px。"""
        text = f"{rect.width()} × {rect.height()}"
        font = QFont(self._font_family, 11)
        metrics = QFontMetrics(font)
        chip_w = metrics.horizontalAdvance(text) + CHIP_PADDING_X * 2
        chip_h = metrics.height() + CHIP_PADDING_Y * 2

        x = max(0, min(rect.x(), self.width() - chip_w))
        above_y = rect.y() - 8 - chip_h
        # 顶部空间不足（贴到屏幕顶）时落进选框内侧，避免被裁掉。
        y = above_y if above_y >= 0 else rect.y() + 8

        chip_rect = QRectF(x, y, chip_w, chip_h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(components.token_color(theme.PRIMARY)))
        painter.drawRoundedRect(chip_rect, CHIP_RADIUS, CHIP_RADIUS)

        painter.setPen(components.token_color(theme.SURFACE))
        painter.setFont(font)
        painter.drawText(chip_rect, Qt.AlignCenter, text)

    # ---- 提示条定位 ----
    def _place_hint_label(self):
        """把底部提示条摆到主屏底部居中（虚拟桌面可能比主屏大）。"""
        self.lbl_hint.adjustSize()
        hint_w = self.lbl_hint.width()
        hint_h = self.lbl_hint.height()
        try:
            screen_geometry = QGuiApplication.primaryScreen().geometry()
            offset_x = screen_geometry.x() - self.geometry().x()
            offset_y = screen_geometry.y() - self.geometry().y()
            area_w = screen_geometry.width()
            area_h = screen_geometry.height()
        except Exception as e:
            _log_debug("SNIPPING", f"primary screen unavailable: {e}")
            offset_x = offset_y = 0
            area_w = max(1, self.width())
            area_h = max(1, self.height())

        x = offset_x + max(0, (area_w - hint_w) // 2)
        y = offset_y + max(0, area_h - HINT_BOTTOM_MARGIN - hint_h)
        self.lbl_hint.move(x, y)
        self.lbl_hint.raise_()

    def resizeEvent(self, event):
        # 全屏状态切换 / 多屏几何变化后，提示条要重新贴回底部居中。
        super().resizeEvent(event)
        self._place_hint_label()

    # ---- 交互 ----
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
