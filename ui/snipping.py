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
from core.overlay_layout import to_device_rect
from ui.overlay_window import ScreenGeometry

# 待确认态选区拖拽：把手命中容差（px）与最小选区（px，与旧释放判定一致）。
_HANDLE_MARGIN = 6
_MIN_SELECT_SIZE = 10
# 命中区 → 光标形状：内部整体拖动用四向箭头，角沿对角缩放，边沿单向缩放。
_ZONE_CURSORS = {
    "move": Qt.SizeAllCursor,
    "tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor,
    "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
    "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
    "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
}

class SnippingWidget(QWidget):
    screenshot_captured = Signal(object)  # 发射 PIL Image（载荷与下游链路不变）
    snipping_failed = Signal(str)  # 抓屏失败原因（接 toast，不弹遮罩）
    # FR-3：同一次截图附带的几何纯数据（原点 / dpr / 多屏偏移）。
    screenshot_geometry = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool
        )
        self.setCursor(Qt.CrossCursor)
        # Qt 默认 mouseTracking=False：只有鼠标按键按下时才派发 mouseMoveEvent。
        # 框选时左键按着能收到，但一松开进入「待确认」态就再也收不到，
        # mouseMoveEvent 里那套「命中胶囊切手型」的逻辑会变成死代码，
        # 鼠标压在「识别并翻译 / 取消」上仍是十字。开启 tracking 是前提。
        self.setMouseTracking(True)
        # 接收 Enter / Esc：无边框置顶窗需要显式焦点策略，否则按键收不到。
        self.setFocusPolicy(Qt.StrongFocus)
        self.begin_point = QPoint()
        self.end_point = QPoint()
        self.is_snipping = False
        self.full_screen_pixmap = None
        # K01：鼠标释放后锁定的待确认选区 + 两枚胶囊按钮的命中矩形。
        # 二者都在 paintEvent 里计算，坐标与 mousePressEvent 同为窗口逻辑坐标。
        self._pending_rect = QRect()
        self._action_rects = {}
        # 自绘胶囊不是 QWidget，无法各自 setCursor；由窗口级 mouseMoveEvent
        # 依据命中矩形在「框选十字 / 按钮手型」之间切换，并驱动 hover 高亮。
        self._hover_action = ""
        # 待确认态的选区拖动 / 缩放（2026-11-13 用户反馈：画好选区后无法再调整）。
        # _drag_mode: "" | "move" | "tl"/"tr"/"bl"/"br"/"l"/"r"/"t"/"b"。
        # 拖动以起点-原矩形差值推算，避免鼠标抖动导致的累积漂移。
        self._drag_mode = ""
        self._drag_start_pos = QPoint()
        self._drag_orig_rect = QRect()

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
        self._pending_rect = QRect()
        self._action_rects.clear()
        # 每次进入遮罩都复位：上一次若停在按钮上收的手型不能残留。
        self._hover_action = ""
        self._drag_mode = ""
        self.setCursor(Qt.CrossCursor)

        # 虚拟桌面多屏全覆盖：无边框置顶窗口（Frameless + TopMost + Tool）。
        # 绝不使用 Qt.WindowFullScreen：操作系统原生全屏机制会强行把窗口收缩并锚定到单个物理屏幕，
        # 导致双屏/多屏环境下首次截图遮罩只覆盖主屏幕。
        self.setWindowState(Qt.WindowNoState)
        self.setGeometry(total_rect)
        self.show()
        self.setGeometry(total_rect)
        self.raise_()
        self.activateWindow()
        if IS_WINDOWS:
            try:
                import ctypes
                hwnd = int(self.winId())
                # 显式向 Windows 锁定虚拟桌面总尺寸与全屏置顶，双屏 100% 同步完全覆盖
                ctypes.windll.user32.SetWindowPos(
                    hwnd, -1,
                    total_rect.x(), total_rect.y(),
                    total_rect.width(), total_rect.height(),
                    0x0040  # SWP_SHOWWINDOW
                )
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
        """逻辑坐标矩形 → 设备像素矩形（方法名保留，算法下沉到 core）。

        鼠标事件给的是逻辑坐标，但 QPixmap.copy 与 drawPixmap 的源矩形
        要的是设备像素；125%–200% 缩放下不换算，截到的就是错位区域
        （2026-10-28 review 小问题）。离屏 dpr=1 验不出，须真机验。
        多屏 DPI 不一致时以主屏 dpr 为准，是近似值。
        T04：换算本身统一走 ``core.overlay_layout.to_device_rect``，
        与覆盖层的坐标契约共用同一份纯函数，不再各自维护一份乘法。
        """
        dpr = self.full_screen_pixmap.devicePixelRatio()
        x, y, w, h = to_device_rect(
            (logical_rect.x(), logical_rect.y(),
             logical_rect.width(), logical_rect.height()),
            dpr,
        )
        return QRect(x, y, w, h)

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

        # 4. 框选中或「已框选待确认」都重新高亮选区（画回原图）。
        #    K01：释放鼠标后不再立即隐藏，而是保留选区等 Enter / 按钮确认。
        if self.is_snipping:
            select_rect = QRect(self.begin_point, self.end_point).normalized()
        elif not self._pending_rect.isEmpty():
            select_rect = self._pending_rect
        else:
            select_rect = QRect()
        if not select_rect.isEmpty():
            # 挖空高亮原图（保留现有逻辑，一行未改）
            painter.drawPixmap(select_rect, self.full_screen_pixmap, self._to_device_rect(select_rect))

            # 2px 绿实线框 + 8 个绿圆点把手
            self._draw_selection(painter, select_rect)
            # 深色圆角尺寸 chip（随框选实时更新）
            self._draw_size_chip(painter, select_rect)
            # 底部白色胶囊操作条：自绘，但命中矩形可供鼠标点击确认/取消
            self._draw_action_bar(painter, select_rect)

    # ------------------------------------------------------------------
    # 以下 4 个私有方法只做 QPainter 视觉自绘，不创建任何 QWidget。
    # K01 收口：用户要求按设计稿一比一，操作条改为「可确认」——自绘时记下
    # 两枚胶囊的命中矩形，由 mousePressEvent / keyPressEvent 触发同一个
    # screenshot_captured 信号。下游 main.py -> OCR 链路一字未改。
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
        """深色圆角尺寸 chip「632 x 68」，置于选区左上角上方（K10：稿面用字母 x）。"""
        text = f"{rect.width()} x {rect.height()}"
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

        K01：仍然是纯 QPainter 自绘（不创建 QWidget），但把两枚胶囊的
        命中矩形记到 ``self._action_rects``，鼠标点击即可确认 / 取消；
        同时 Enter / Esc 也能触发（见 keyPressEvent）。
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
        # 左胶囊：白底细边灰字；hover 时转浅绿底 + 绿边 + 深绿字。
        hover_cancel = self._hover_action == "cancel"
        painter.setBrush(QColor(theme.BRAND_GREEN_SOFT if hover_cancel else "#FFFFFF"))
        edge = QPen(QColor(theme.BRAND_GREEN_BORDER if hover_cancel else theme.BORDER),
                    1, Qt.SolidLine)
        painter.setPen(edge)
        painter.drawRoundedRect(lx, ly, left_w, pill_h,
                                pill_h / 2.0, pill_h / 2.0)
        painter.setPen(QColor(theme.BRAND_GREEN_DEEP if hover_cancel else theme.SECONDARY))
        painter.setFont(font)
        painter.drawText(QRect(lx, ly, left_w, pill_h), Qt.AlignCenter, left_text)

        # 右胶囊：BRAND_GREEN_DEEP 实底白字；hover 时提亮一档，形成按压前的反馈。
        hover_confirm = self._hover_action == "confirm"
        rx = lx + left_w + gap
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(
            theme.BRAND_GREEN_DARK if hover_confirm else theme.BRAND_GREEN_DEEP
        ))
        painter.drawRoundedRect(rx, ly, right_w, pill_h,
                                pill_h / 2.0, pill_h / 2.0)
        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(right_font)
        painter.drawText(QRect(rx, ly, right_w, pill_h), Qt.AlignCenter, right_text)
        painter.restore()

        # 命中矩形与绘制坐标同源（窗口逻辑坐标），供 mousePressEvent 判定。
        self._action_rects = {
            "cancel": QRect(lx, ly, left_w, pill_h),
            "confirm": QRect(rx, ly, right_w, pill_h),
        }

    def _hit_action(self, pos: QPoint) -> str:
        """命中底部胶囊：``cancel`` / ``confirm``，未命中返回空串。"""
        for key, hit in self._action_rects.items():
            if hit.contains(pos):
                return key
        return ""

    def _hit_zone(self, pos: QPoint) -> str:
        """待确认态的选区拖拽命中：``""`` / ``move`` / 角边组合（``tl``…``b``）。

        判定顺序：角（矩形外沿 ± 容差）→ 边 → 内部整体拖动。
        胶囊命中（confirm / cancel）由调用方先判，优先级高于拖拽。
        """
        if self._pending_rect.isEmpty():
            return ""
        r = self._pending_rect
        m = _HANDLE_MARGIN
        near_l = r.left() - m <= pos.x() <= r.left() + m
        near_r = r.right() - m <= pos.x() <= r.right() + m
        near_t = r.top() - m <= pos.y() <= r.top() + m
        near_b = r.bottom() - m <= pos.y() <= r.bottom() + m
        if near_l and near_t:
            return "tl"
        if near_r and near_t:
            return "tr"
        if near_l and near_b:
            return "bl"
        if near_r and near_b:
            return "br"
        inside_x = r.left() + m < pos.x() < r.right() - m
        inside_y = r.top() + m < pos.y() < r.bottom() - m
        if near_l and inside_y:
            return "l"
        if near_r and inside_y:
            return "r"
        if near_t and inside_x:
            return "t"
        if near_b and inside_x:
            return "b"
        if r.contains(pos):
            return "move"
        return ""

    def _clamp_rect(self, rect: QRect) -> QRect:
        """把选区钳回遮罩（虚拟桌面）范围内，拖出屏幕没有意义。"""
        bounds = self.rect()
        if rect.left() < bounds.left():
            rect.moveLeft(bounds.left())
        if rect.top() < bounds.top():
            rect.moveTop(bounds.top())
        if rect.right() > bounds.right():
            rect.moveRight(bounds.right())
        if rect.bottom() > bounds.bottom():
            rect.moveBottom(bounds.bottom())
        return rect

    def _sync_cursor_for(self, pos: QPoint) -> None:
        """按鼠标位置同步 hover 与光标：命中胶囊手型，选区边角缩放光标，其余十字。

        ``mouseMoveEvent`` 与 ``mouseReleaseEvent`` 共用。松开左键进入待确认态时
        也要立刻按当前位置刷新，否则要等用户再动一下鼠标才变手型。
        """
        hit = self._hit_action(pos) if not self._pending_rect.isEmpty() else ""
        if hit != self._hover_action:
            self._hover_action = hit
            self.update()  # 重绘操作条，让 hover 高亮跟随鼠标
        if hit:
            want = Qt.PointingHandCursor
        else:
            # 待确认态：选区内部四向箭头、角边缩放光标，其余维持框选十字。
            want = _ZONE_CURSORS.get(self._hit_zone(pos), Qt.CrossCursor)
        if self.cursor().shape() != want:
            self.setCursor(want)

    def _reset_cursor(self) -> None:
        """退出本次截图时复位 hover 与光标，避免手型残留到下一次框选。"""
        self._hover_action = ""
        self.setCursor(Qt.CrossCursor)

    def _cancel_snipping(self) -> None:
        """取消：清状态并隐藏，不发射信号（与旧右键 / Esc 行为一致）。"""
        self.is_snipping = False
        self._pending_rect = QRect()
        self._action_rects.clear()
        self._drag_mode = ""
        self._reset_cursor()
        self.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.pos()
            if not self._pending_rect.isEmpty():
                hit = self._hit_action(pos)
                if hit == "confirm":
                    self._commit_selection()
                    return
                if hit == "cancel":
                    self._cancel_snipping()
                    return
                # 选区内整体拖动 / 角边缩放：记下起点与原矩形，
                # mouseMoveEvent 按 _drag_mode 增量改 _pending_rect。
                zone = self._hit_zone(pos)
                if zone:
                    self._drag_mode = zone
                    self._drag_start_pos = QPoint(pos)
                    self._drag_orig_rect = QRect(self._pending_rect)
                    return
                # 点在其他位置 = 放弃本次选区，重新框选
                self._pending_rect = QRect()
                self._action_rects.clear()
            self.begin_point = pos
            self.end_point = pos
            self.is_snipping = True
            self.update()
        elif event.button() == Qt.RightButton:
            # 右键取消截图
            self._cancel_snipping()

    def mouseMoveEvent(self, event):
        pos = event.pos()
        if self._drag_mode:
            # 拖动 / 缩放进行中：增量改待确认选区。光标形状由按下时的
            # 模式决定，中途不再切换（松开后再按位置同步）。
            dx = pos.x() - self._drag_start_pos.x()
            dy = pos.y() - self._drag_start_pos.y()
            rect = QRect(self._drag_orig_rect)
            if self._drag_mode == "move":
                rect.translate(dx, dy)
            else:
                edge = self._drag_mode
                if "l" in edge:
                    rect.setLeft(min(rect.left() + dx, rect.right() - _MIN_SELECT_SIZE))
                if "r" in edge:
                    rect.setRight(max(rect.right() + dx, rect.left() + _MIN_SELECT_SIZE))
                if "t" in edge:
                    rect.setTop(min(rect.top() + dy, rect.bottom() - _MIN_SELECT_SIZE))
                if "b" in edge:
                    rect.setBottom(max(rect.bottom() + dy, rect.top() + _MIN_SELECT_SIZE))
            self._pending_rect = self._clamp_rect(rect)
            self.update()
            return
        # 待确认态下两枚胶囊是纯自绘矩形，不是 QWidget，Qt 不会自动给它们
        # 切光标，由窗口级判定接管。注意依赖 __init__ 里的
        # setMouseTracking(True)：不开的话松开左键后就收不到本事件。
        self._sync_cursor_for(pos)
        if self.is_snipping:
            self.end_point = pos
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag_mode:
            # 拖动 / 缩放结束：选区仍是待确认态，操作条随新位置重绘。
            self._drag_mode = ""
            self._sync_cursor_for(event.pos())
            self.setFocus()
            return
        if event.button() == Qt.LeftButton and self.is_snipping:
            self.is_snipping = False
            self.end_point = event.pos()
            select_rect = QRect(self.begin_point, self.end_point).normalized()
            if select_rect.width() > 10 and select_rect.height() > 10:
                # K01：释放后进入「待确认」态，保留选区与操作条，
                # 等 Enter 或点击「识别并翻译」才真正截图。
                self._pending_rect = select_rect
                self.update()
                # 松开瞬间就按当前位置同步一次，避免「停在按钮上仍是十字」。
                self._sync_cursor_for(event.pos())
                self.setFocus()
            else:
                # 选区过小：与旧行为一致，直接隐藏且不发射信号。
                self._reset_cursor()
                self.hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._cancel_snipping()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if not self._pending_rect.isEmpty():
                self._commit_selection()
        else:
            super().keyPressEvent(event)

    def _commit_selection(self) -> None:
        """确认：截取待确认选区，发出同一个 ``screenshot_captured`` 信号。

        信号名、载荷（PIL Image）与下游 ``main.py`` -> OCR 链路一字未改，
        只是把触发时机从「鼠标释放」移到「Enter / 点击确认」。
        """
        select_rect = self._pending_rect
        self._pending_rect = QRect()
        self._action_rects.clear()
        self._drag_mode = ""
        self._reset_cursor()
        self.hide()

        if select_rect.width() <= 10 or select_rect.height() <= 10:
            return
        # 截取框选部分转为 PIL Image（转换逻辑一字未改）
        cropped_pixmap = self.full_screen_pixmap.copy(self._to_device_rect(select_rect))
        image = cropped_pixmap.toImage()

        buf = image.bits().tobytes()
        pil_img = Image.frombuffer(
            "RGBA", (image.width(), image.height()), buf, "raw", "BGRA", 0, 1
        ).convert("RGB")

        # FR-3：几何纯数据与图像一起发出，供覆盖层把译文贴回原位。
        # 只含原点 / dpr / 多屏偏移，不含任何截图内容（NFR-3）。
        total = QRect()
        for screen in QGuiApplication.screens():
            total = total.united(screen.geometry())
        dpr = self.full_screen_pixmap.devicePixelRatio() or 1.0
        geometry = ScreenGeometry(
            crop_origin=(total.x() + select_rect.x(), total.y() + select_rect.y()),
            dpr=float(dpr),
            screen_origin=(float(total.x()), float(total.y())),
        )
        self.screenshot_geometry.emit(geometry)
        self.screenshot_captured.emit(pil_img)
