"""
语音输入与实时听写悬浮卡片 (Voice Input / Dictation)
对标原版 Manggo 的 Alt+Space 语音输入特性，支持一键语音转文字并就地输入。

展示层改造（设计稿页 8 右下语音浮层）：白圆角卡 + 左侧深绿圆麦 +
「正在聆听输入…」/「说完后自动上屏 · 再按 Alt Space」双行文案 +
绿色高低竖条声波。**``start_listening`` / ``hideEvent`` / ``_update_pulse`` /
``anim_timer`` / ``_auto_hide_timer`` / 非 Windows 提示分支 / 自动隐藏行为
全部零改动**，只换外观与文案；``lbl_icon`` / ``lbl_title`` / ``lbl_hint``
三个实例名保留（``_update_pulse`` 与非 Windows 分支仍会 setText）。
"""
import time
import threading
import ctypes
from PySide6.QtCore import Qt, Signal, QTimer, QPoint, QSize
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame
from PySide6.QtGui import QFont, QColor, QPainter, QBrush, QPen
import pyperclip

from ui import theme
from ui.icons import create_line_icon
from core.platform import IS_WINDOWS, IS_MAC
from core.hotkeys import DEFAULT_HOTKEYS, format_hotkey

# Windows 模拟按键
VK_LWIN = 0x5B
VK_H = 0x48
KEYEVENTF_KEYUP = 0x0002


def _trigger_windows_dictation():
    """触发 Windows 原生全局听写引擎 (Win + H)"""
    user32 = ctypes.windll.user32
    user32.keybd_event(VK_LWIN, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_H, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_H, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)


class VoiceInputWindow(QWidget):
    dictation_finished = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.SubWindow)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(380, 150)

        self.pulse_phase = 0
        self.is_recording = False

        self._init_ui()

        # 呼吸波形定时器
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._update_pulse)

        # 自动隐藏定时器（单例、可重入）：重复唤出时重新计时，不会被
        # 上一次的 singleShot 提前隐藏。
        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self.hide)

    def hideEvent(self, event):
        # 卡片一隐藏就停掉呼吸动画：以前 hide 后计时器还在跑，
        # “正在聆听”名义上永远不结束（2026-10-28 review 小问题）。
        self.anim_timer.stop()
        self.is_recording = False
        super().hideEvent(event)

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)

        self.card = QFrame(self)
        self.card.setObjectName("VoiceCard")
        self.card.setStyleSheet(f"""
            QFrame#VoiceCard {{
                background-color: {theme.SURFACE};
                border-radius: {theme.RADIUS_CARD_LARGE}px;
                border: {theme.HAIRLINE_WIDTH}px solid {theme.BORDER};
            }}
            QFrame#VoiceBar {{
                background-color: {theme.BRAND_GREEN};
                border-radius: 2px;
                border: none;
            }}
            QLabel#VoiceIcon {{
                background-color: {theme.BRAND_GREEN_DEEP};
                border: 2px solid {theme.BRAND_GREEN_BORDER};
                border-radius: 20px;
            }}
            QLabel#VoiceTitle {{
                color: {theme.INK};
                font-size: {theme.FS_HEAD}px;
                font-weight: 700;
                background: transparent;
            }}
            QLabel#VoiceHint {{
                color: {theme.SECONDARY};
                font-size: {theme.FS_AUX}px;
                background: transparent;
            }}
            QPushButton#VoiceClose {{
                border: none;
                background: transparent;
                border-radius: 13px;
            }}
            QPushButton#VoiceClose:hover {{
                background-color: {theme.SURFACE_MUTED};
            }}
        """)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)

        # 左侧深绿圆形麦克风（QPainter 现画白色 mic 线性图标）
        self.lbl_icon = QLabel(self.card)
        self.lbl_icon.setObjectName("VoiceIcon")
        self.lbl_icon.setFixedSize(40, 40)
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        self.lbl_icon.setPixmap(
            create_line_icon("mic", "#FFFFFF", 20).pixmap(QSize(20, 20))
        )
        top.addWidget(self.lbl_icon)

        # 双行文案：lbl_title / lbl_hint 实例保留，_update_pulse 与非
        # Windows 提示分支仍会往 lbl_hint 写文字，行为零改动。
        v_info = QVBoxLayout()
        v_info.setSpacing(4)
        self.lbl_title = QLabel("正在聆听输入…", self.card)
        self.lbl_title.setObjectName("VoiceTitle")
        v_info.addWidget(self.lbl_title)

        _voice_hk = format_hotkey(DEFAULT_HOTKEYS["voice"], mac_style=IS_MAC)
        self.lbl_hint = QLabel(f"说完后自动上屏 · 再按 {_voice_hk}", self.card)
        self.lbl_hint.setObjectName("VoiceHint")
        self.lbl_hint.setWordWrap(True)
        v_info.addWidget(self.lbl_hint)
        top.addLayout(v_info, 1)

        btn_close = QPushButton(self.card)
        btn_close.setObjectName("VoiceClose")
        btn_close.setIcon(create_line_icon("close", theme.SECONDARY, 12))
        btn_close.setIconSize(QSize(12, 12))
        btn_close.setFixedSize(26, 26)
        btn_close.setToolTip("关闭")
        btn_close.clicked.connect(self.hide)
        top.addWidget(btn_close)
        root.addLayout(top)

        # 绿色高低竖条声波：静态展示条，一组 objectName 限定的 QFrame，
        # 不新增定时器、不接信号、不改 _update_pulse。
        bars = QHBoxLayout()
        bars.setSpacing(4)
        bars.addStretch(1)
        for height in (10, 18, 26, 16, 30, 20, 12, 24, 14):
            bar = QFrame(self.card)
            bar.setObjectName("VoiceBar")
            bar.setFixedSize(4, height)
            bars.addWidget(bar, alignment=Qt.AlignBottom)
        bars.addStretch(1)
        root.addLayout(bars)

        layout.addWidget(self.card)

    def _update_pulse(self):
        self.pulse_phase = (self.pulse_phase + 1) % 4
        dots = "." * (self.pulse_phase + 1)
        self.lbl_hint.setText(f"正在聆听输入{dots}")

    def start_listening(self):
        """唤出语音输入并唤起 Windows 系统原生高精度听写引擎"""
        if not IS_WINDOWS:
            # macOS / Linux 没有 Win+H 系统听写：只显示提示卡片，不启动听写线程。
            self.lbl_hint.setText(
                f"语音听写暂未接入本机系统听写 · 当前热键 {_voice_hk}（可在设置中修改）"
                if IS_MAC else "语音听写仅支持 Windows（Win+H）"
            )
            self.show()
            self.raise_()
            # 不 activate：Win+H 是往当前焦点应用里听写，抢了焦点就
            # 听写到自己卡片里去了（2026-10-28 review 小问题）。
            self._auto_hide_timer.start(3000)
            return
        # 居中偏下显示
        screen = self.screen().geometry()
        x = screen.x() + (screen.width() - self.width()) // 2
        y = screen.y() + screen.height() - self.height() - 100
        self.move(x, y)

        self.show()
        self.raise_()
        # 不 activate：同上，焦点必须留在用户原来的应用里。

        self.is_recording = True
        self.anim_timer.start(350)

        # 异步调用 Win+H 调出听写
        threading.Thread(target=self._invoke_dictation, daemon=True).start()

        # 4.5 秒后自动隐藏提示卡片（不影响正在听写的系统输入）
        self._auto_hide_timer.start(4500)

    def _invoke_dictation(self):
        time.sleep(0.1)
        _trigger_windows_dictation()
