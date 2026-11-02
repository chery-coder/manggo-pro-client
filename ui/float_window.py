"""
现代化划词/截图翻译悬浮结果卡片
"""
from PySide6.QtCore import Qt, QPoint, QTimer, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QPushButton, QFrame, QGraphicsDropShadowEffect, QSizeGrip
)
from PySide6.QtGui import QFont, QColor, QCursor, QGuiApplication
import pyperclip

from ui import theme
from core.logging import debug as _log_debug, error as _log_error

from core.tts import tts_player
from core.database import db

# 悬浮卡片文本框的纵向滚动条：自绘，不用原生样式。
# 原因（2026-10-28，用户截图）：无边框半透明 Tool 窗口里，原生滚动条
# 渲染出来是一条带上下小箭头的细条，滑块看不清、看着像坏了；
# 自绘后滑块常驻可见、悬停变橙，与卡片风格一致，且各平台渲染一致。
FLOAT_TEXTEDIT_SCROLLBAR = f"""
    QScrollBar:vertical {{
        border: none;
        background: transparent;
        width: 10px;
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {theme.SECONDARY};
        min-height: 24px;
        border-radius: 5px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {theme.ACCENT};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
    }}
    QScrollBar::up-arrow:vertical, QScrollBar::down-arrow:vertical {{
        height: 0px;
    }}
"""

class FloatResultWindow(QWidget):
    _speak_done = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        # 默认比原来大一圈；无边框窗口没有系统缩放边，所以右下角
        # 另放一个 QSizeGrip 让用户自己拉大（OCR 长文本尤其需要）。
        self.resize(460, 380)
        self.setMinimumSize(340, 260)
        self._drag_pos = None

        self.current_source_text = ""
        self.current_target_text = ""
        self.current_record_id = -1
        self.is_starred = False
        # 按钮反馈状态：复制闪字计时器与当前朗读按钮（见 _on_copy /
        # _on_speak）。按钮的常态文字不变，恢复时按 _orig_text 还原。
        self._flash_timers = {}
        self._speaking_btn = None
        self._speak_done.connect(self._on_speak_done)

        self._init_ui()

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)

        self.card = QFrame(self)
        self.card.setStyleSheet(f"""
            QFrame {{
                background-color: {theme.SURFACE};
                border-radius: 12px;
                border: 1px solid {theme.BORDER};
            }}
        """)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(12)
        shadow.setColor(QColor(0, 0, 0, 30))
        shadow.setOffset(0, 2)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)

        # 1. 顶栏
        top_bar = QHBoxLayout()
        self.lbl_title = QLabel("Manggo 快捷翻译", self.card)
        self.lbl_title.setFont(QFont("Microsoft YaHei", 9, QFont.Bold))
        self.lbl_title.setStyleSheet(f"color: {theme.INK}; border: none;")
        top_bar.addWidget(self.lbl_title)

        top_bar.addStretch()

        self.btn_star = QPushButton("☆", self.card)
        self.btn_star.setToolTip("收藏到生词本")
        self.btn_star.setFixedSize(24, 24)
        self._refresh_star()
        self.btn_star.clicked.connect(self._toggle_star)
        top_bar.addWidget(self.btn_star)

        btn_close = QPushButton("✕", self.card)
        btn_close.setToolTip("关闭")
        btn_close.setFixedSize(24, 24)
        btn_close.setStyleSheet(f"border: none; font-size: 13px; color: {theme.TEXT_FAINT}; cursor: pointer;")
        btn_close.clicked.connect(self.hide)
        top_bar.addWidget(btn_close)
        card_layout.addLayout(top_bar)

        # 2. 原文展示与操作
        h_src_bar = QHBoxLayout()
        lbl_src_tag = QLabel("原文:", self.card)
        lbl_src_tag.setStyleSheet(f"color: {theme.INK};")
        h_src_bar.addWidget(lbl_src_tag)
        h_src_bar.addStretch()
        self.btn_speak_src = QPushButton("朗读", self.card)
        self.btn_speak_src.setFixedSize(60, 20)
        self.btn_speak_src.setStyleSheet(theme.small_action_stylesheet())
        self.btn_speak_src.clicked.connect(
            lambda: self._on_speak(self.btn_speak_src, self.current_source_text))
        h_src_bar.addWidget(self.btn_speak_src)

        self.btn_copy_src = QPushButton("复制", self.card)
        self.btn_copy_src.setFixedSize(60, 20)
        self.btn_copy_src.setStyleSheet(theme.small_action_stylesheet())
        self.btn_copy_src.clicked.connect(
            lambda: self._on_copy(self.btn_copy_src, self.current_source_text))
        h_src_bar.addWidget(self.btn_copy_src)
        card_layout.addLayout(h_src_bar)

        self.txt_source = QTextEdit(self.card)
        self.txt_source.setReadOnly(True)
        self.txt_source.setFixedHeight(80)
        # 注意：基础属性必须包在 QTextEdit { } 里。裸属性 + 带选择器的规则混写时，
        # Qt 会把裸属性吞进选择器位置导致整段解析失败（实测）；包起来后解析通过，
        # 顺带修了裸样式漏给子控件（滚动条）的问题。
        self.txt_source.setStyleSheet(f"QTextEdit {{border: 1px solid {theme.BORDER}; border-radius: 6px; background: {theme.SURFACE_MUTED}; font-size: 12px; padding: 4px;}}" + FLOAT_TEXTEDIT_SCROLLBAR)
        card_layout.addWidget(self.txt_source)

        # 3. 译文展示与操作
        h_tgt_bar = QHBoxLayout()
        lbl_trans_tag = QLabel("译文:", self.card)
        lbl_trans_tag.setStyleSheet(f"font-weight: bold; color: {theme.INK};")
        h_tgt_bar.addWidget(lbl_trans_tag)
        h_tgt_bar.addStretch()

        self.btn_speak_tgt = QPushButton("朗读", self.card)
        self.btn_speak_tgt.setFixedSize(60, 20)
        self.btn_speak_tgt.setStyleSheet(theme.small_action_stylesheet())
        self.btn_speak_tgt.clicked.connect(
            lambda: self._on_speak(self.btn_speak_tgt, self.current_target_text))
        h_tgt_bar.addWidget(self.btn_speak_tgt)

        self.btn_copy_tgt = QPushButton("复制", self.card)
        self.btn_copy_tgt.setFixedSize(60, 20)
        self.btn_copy_tgt.setStyleSheet(theme.small_action_stylesheet())
        self.btn_copy_tgt.clicked.connect(
            lambda: self._on_copy(self.btn_copy_tgt, self.current_target_text))
        h_tgt_bar.addWidget(self.btn_copy_tgt)
        card_layout.addLayout(h_tgt_bar)

        self.txt_target = QTextEdit(self.card)
        self.txt_target.setReadOnly(True)
        self.txt_target.setStyleSheet(f"QTextEdit {{border: 1px solid {theme.BORDER_STRONG}; border-radius: 6px; background: {theme.SURFACE}; font-size: 13px; font-weight: 500; color: {theme.TEXT_PRIMARY}; padding: 4px;}}" + FLOAT_TEXTEDIT_SCROLLBAR)
        card_layout.addWidget(self.txt_target, 1)

        # 右下角缩放手柄：无边框窗口靠它改变大小。
        h_grip = QHBoxLayout()
        h_grip.addStretch()
        h_grip.addWidget(QSizeGrip(self.card))
        card_layout.addLayout(h_grip)

        root_layout.addWidget(self.card)

    # ---- 按钮反馈：复制要有“已复制”，朗读要有进行态 ----
    # 此前四个小按钮点了之后界面毫无变化（样式无 :hover/:pressed、
    # 复制静默执行、朗读无任何状态），用户看不出触发没有（实测
    # 反馈“按钮都没触发反馈”）。按压态在 theme 里补齐，这里补
    # 动作完成型反馈。
    def _flash_button(self, btn, text, ms=1200):
        """按钮临时换字（如“已复制 ✓”），到点恢复常态文字。"""
        timer = self._flash_timers.get(btn)
        if timer is not None:
            timer.stop()
        else:
            btn.setProperty("_orig_text", btn.text())
        btn.setText(text)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._unflash(btn))
        self._flash_timers[btn] = timer
        timer.start(ms)

    def _unflash(self, btn):
        self._flash_timers.pop(btn, None)
        orig = btn.property("_orig_text")
        if orig:
            btn.setText(orig)

    def _on_copy(self, btn, text):
        try:
            pyperclip.copy(text or "")
            self._flash_button(btn, "已复制 ✓")
        except Exception as e:
            _log_error("FLOAT", f"copy failed: {e}")
            self._flash_button(btn, "复制失败")

    def _on_speak(self, btn, text):
        # 已有朗读在进行时忽略新的朗读点击（SAPI/say 都是串行
        # 播放，排队只会让状态更乱）；进行中的按钮自带状态字。
        if self._speaking_btn is not None or not (text or "").strip():
            return
        self._speaking_btn = btn
        btn.setProperty("_orig_text", btn.text())
        btn.setText("朗读中…")
        tts_player.speak(text, on_done=lambda: self._speak_done.emit())

    def _on_speak_done(self):
        btn, self._speaking_btn = self._speaking_btn, None
        if btn is not None:
            orig = btn.property("_orig_text")
            if orig:
                btn.setText(orig)

    # 无边框窗口的拖动：按住标题行或卡片空白处拖动；点在文本框
    # （要选文字）和按钮上不触发拖动，避免跟选词、复制抢鼠标。
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            inner = self.card.mapFrom(self, event.pos())
            child = self.card.childAt(inner)
            if not isinstance(child, (QTextEdit, QPushButton)):
                self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def display(self, title: str, source_text: str, target_text: str, source_type: str = "selection"):
        self.lbl_title.setText(f"Manggo {title}")
        self.current_source_text = source_text
        self.current_target_text = target_text
        self.is_starred = False
        self._refresh_star()

        self.txt_source.setPlainText(source_text)
        self.txt_target.setPlainText(target_text)

        # 记录到 SQLite 数据库
        self.current_record_id = db.add_record(source_text, target_text, source_type=source_type)

        # 智能跟随鼠标光标位置弹出
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        screen_rect = screen.geometry()

        x = cursor_pos.x() + 15
        y = cursor_pos.y() + 15

        # 避免超出屏幕边界
        if x + self.width() > screen_rect.right():
            x = cursor_pos.x() - self.width() - 10
        if y + self.height() > screen_rect.bottom():
            y = cursor_pos.y() - self.height() - 10

        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        try:
            import ctypes
            hwnd = int(self.winId())
            ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception as e:
            _log_debug("FLOAT", f"SetWindowPos/SetForegroundWindow failed: {e}")

    def _refresh_star(self):
        """星标：已收藏取主题橙，未收藏取浅灰（方案 A 星标规则）。"""
        color = theme.STAR if self.is_starred else theme.STAR_INACTIVE
        self.btn_star.setText("★" if self.is_starred else "☆")
        self.btn_star.setStyleSheet(
            f"border: none; font-size: 15px; color: {color}; cursor: pointer;"
        )

    def _toggle_star(self):
        if self.current_record_id > 0:
            self.is_starred = db.toggle_star(self.current_record_id)
            self._refresh_star()
