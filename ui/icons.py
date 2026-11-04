"""
应用图标：原 ui/tray.py 里的 create_mango_icon / get_app_icon 原样迁移。

托盘与主窗口共用同一份图标来源，不再由托盘模块兼管图标绘制。
"""
import os
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont

ICON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "app.ico")


def create_mango_icon() -> QIcon:
    if os.path.exists(ICON_PATH):
        return QIcon(ICON_PATH)

    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)

    # 芒果金黄主体
    painter.setBrush(QColor(255, 165, 0))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(4, 6, 24, 22)

    # 嫩绿叶片
    painter.setBrush(QColor(46, 204, 113))
    painter.drawEllipse(16, 2, 8, 6)

    # 标识字符 M
    painter.setPen(QColor(255, 255, 255))
    painter.setFont(QFont("Arial", 11, QFont.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "M")

    painter.end()
    return QIcon(pixmap)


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
