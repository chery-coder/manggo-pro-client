"""更新发现弹窗：按设计稿页 8 左上角「更新弹窗」一比一还原。

替代设置窗口原来那个原生 QMessageBox：原生弹窗不走项目主题，且更新
日志里的 Markdown（**Full Changelog**）是原样显示的。本弹窗只改展示，
行为与原来一致：立即更新 → 接受，稍后 / 关闭 → 拒绝；调用方按返回值
走原有下载流程或写「已跳过」状态（``exec()`` 语义零变更）。

T03-S7 视觉改版要点（对齐 PRD §4.8 / fixture ``update``）：
- 橙圆 M 应用图标（QPainter 现画，色取 ``theme.WARM_ACCENT`` + 绿叶片），
  与托盘菜单头部、自绘标题栏的 app mark 同源；
- 标题「发现新版本」+ 简化版本行「1.0.49 → 1.0.50」灰字（去掉「当前」
  前缀与「新版本」badge）；
- 浅灰圆角说明块三条更新说明，仍走 ``updater.release_notes_to_html``
  渲染（真实 release body 有内容时原样展示，无内容时回落稿面三条）；
- 校验说明灰字「下载后会按 SHA256SUMS 校验…」；
- 「稍后」白底细边胶囊 + **保留「立即更新」绿主按钮**（PRD Q10：功能依赖
  ``accept()``，不因裁切删功能）。

样式规则（与 theme.py 一致）：
- 公共 QSS 内**不出现 ``#EA580C`` 字面量**；橙点缀只由 QPainter 提供；
- 所有容器边框 / 圆角 / padding 用 objectName 选择器挂样式，绝不用裸
  样式块（裸块会把 border/padding 漏给子控件，2026-10-28 实测教训）；
- 浅深同源：``build_window_stylesheet(mode)`` + 本窗口 objectName 规则，
  ``register_theme_window`` 后随全局主题切换；
- 有 QComboBox 样式接管，末尾统一拼 ``theme.combo_arrow_stylesheet()``。
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from core import updater
from ui import theme


# 稿面三条更新说明（fixture ``update.notes``）；真实 release body 为空时的回落。
_DEFAULT_NOTES_HTML = (
    "· 截图 OCR 识别后自动对照翻译<br>"
    "· 修复 macOS 缺少权限时无提示的问题<br>"
    "· 下载完成后按 SHA256 校验再安装"
)


def _make_app_mark(size: int = 40) -> QPixmap:
    """QPainter 现画橙圆 M（+ 绿叶片），色取 ``theme.WARM_ACCENT``。

    不用字体图标 / emoji：微软雅黑缺部分字形，实机会变方块。颜色来自
    theme 常量而非 QSS，故公共样式表内不含橙色字面量。
    """
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)

    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(theme.WARM_ACCENT))
    painter.drawEllipse(1, 2, size - 2, size - 4)

    # 芒果嫩叶：右上角一小片绿，与 icons.create_mango_icon 同源语义。
    leaf = max(6, int(size * 0.30))
    painter.setBrush(QColor(theme.BRAND_GREEN))
    painter.drawEllipse(size - leaf - 2, 0, leaf, int(leaf * 0.72))

    font = QFont("Arial", max(11, int(size * 0.52)))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "M")
    painter.end()
    return pixmap


class UpdateDialog(QDialog):
    """发现新版本弹窗。exec() 返回 Accepted=立即更新，Rejected=稍后/关闭。"""

    def __init__(self, parent, local_version, remote_version, notes, prepared=False):
        super().__init__(parent)
        self.setWindowTitle("发现新版本")
        self.setObjectName("UpdateDialog")
        self.setFixedWidth(420)

        self._apply_stylesheet(theme.current_mode())

        root = QVBoxLayout(self)
        root.setContentsMargins(theme.SPACE_CARD + 6, theme.SPACE_WIN,
                               theme.SPACE_CARD + 6, theme.SPACE_WIN)
        root.setSpacing(14)

        # 1. 头部：橙圆 M + 标题 + 版本行 + 关闭 ×
        head = QHBoxLayout()
        head.setSpacing(12)
        app_mark = QLabel(self)
        app_mark.setObjectName("AppMark")
        app_mark.setPixmap(_make_app_mark(40))
        app_mark.setFixedSize(40, 40)
        head.addWidget(app_mark, 0, Qt.AlignTop)

        head_text = QVBoxLayout()
        head_text.setSpacing(3)
        lbl_title = QLabel("发现新版本", self)
        lbl_title.setObjectName("UpdateTitle")
        head_text.addWidget(lbl_title)
        lbl_version = QLabel(f"{local_version} → {remote_version}", self)
        lbl_version.setObjectName("UpdateVersion")
        head_text.addWidget(lbl_version)
        head_text.addStretch(1)
        head.addLayout(head_text, 1)

        btn_close = QPushButton("×", self)
        btn_close.setObjectName("UpdateClose")
        btn_close.setFixedSize(24, 24)
        btn_close.clicked.connect(self.reject)
        head.addWidget(btn_close, 0, Qt.AlignTop)
        root.addLayout(head)

        # 2. 浅灰圆角说明块：三条更新说明（真实 notes 仍走既有转换）。
        #    objectName 沿用 §6.2 的 ChangelogBrowser / DialogDivider（不得改名），
        #    只把样式改成稿面的浅灰圆角块 + 细分隔线。
        notes_html = updater.release_notes_to_html(notes)
        browser = QTextBrowser(self)
        browser.setObjectName("ChangelogBrowser")
        browser.setOpenExternalLinks(True)
        browser.setHtml(notes_html.strip() or _DEFAULT_NOTES_HTML)
        browser.setMaximumHeight(160)
        browser.document().setDocumentMargin(0)
        pal = browser.palette()
        pal.setColor(QPalette.Link, QColor(theme.ACCENT))
        browser.setPalette(pal)
        root.addWidget(browser)

        divider = QFrame(self)
        divider.setObjectName("DialogDivider")
        divider.setFixedHeight(1)
        root.addWidget(divider)

        # 3. 校验说明灰字
        lbl_sha = QLabel(
            "下载后会按 SHA256SUMS 校验，不一致将自动重新下载。", self
        )
        lbl_sha.setObjectName("UpdateShaHint")
        lbl_sha.setWordWrap(True)
        root.addWidget(lbl_sha)

        # 静默备包模式：包已经下载校验完毕，弹窗出现即代表可装。
        # 把「一键静默安装」的后果一次说清，代替旧流程下载完之后
        # 的二次确认弹窗（用户要求点立即更新就直接装）。
        if prepared:
            lbl_ready = QLabel(
                "更新包已下载完成。点击「立即更新」将退出程序、静默完成安装"
                "并自动重新打开；历史记录和配置不受影响。",
                self,
            )
            lbl_ready.setObjectName("UpdateShaHint")
            lbl_ready.setWordWrap(True)
            root.addWidget(lbl_ready)

        # 4. 底部按钮：稍后（白底细边胶囊）+ 立即更新（绿主按钮）
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch(1)
        btn_later = QPushButton("稍后", self)
        btn_later.setObjectName("LaterBtn")
        btn_later.clicked.connect(self.reject)
        btn_update = QPushButton("立即更新", self)
        btn_update.setProperty("class", "PrimaryBtn")
        btn_update.clicked.connect(self.accept)
        btn_row.addWidget(btn_later)
        btn_row.addWidget(btn_update)
        root.addLayout(btn_row)

        theme.register_theme_window(self)

    # ------------------------------------------------------------------
    # 样式：公共骨架 + 本窗口独有的 objectName 规则（浅深同源）
    # ------------------------------------------------------------------

    @staticmethod
    def _extra_stylesheet(mode: str) -> str:
        """全部用 objectName 限定；公共 QSS 内不含橙色字面量。"""
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        return f"""
QLabel#AppMark {{
    background: transparent;
    border: none;
}}
QLabel#UpdateTitle {{
    color: {P['ink']};
    font-size: {theme.FS_SECTION + 3}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#UpdateVersion {{
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QPushButton#UpdateClose {{
    border: none;
    background: transparent;
    color: {P['secondary']};
    border-radius: {theme.RADIUS_BTN}px;
    font-size: {theme.FS_SECTION}px;
}}
QPushButton#UpdateClose:hover {{
    background-color: {P['surface_muted']};
}}
QTextBrowser#ChangelogBrowser {{
    background-color: {P['surface_muted']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['card_border']};
    border-radius: {theme.RADIUS_CARD}px;
    padding: 10px 12px;
    color: {P['ink']};
    font-size: {theme.FS_AUX}px;
}}
QFrame#DialogDivider {{
    background-color: {P['border']};
    min-height: 1px;
    max-height: 1px;
    border: none;
}}
QLabel#UpdateShaHint {{
    color: {P['secondary']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
QPushButton#LaterBtn {{
    background-color: {P['surface']};
    color: {P['ink']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['card_border']};
    border-radius: {theme.RADIUS_PILL}px;
    padding: 7px 22px;
    font-size: {theme.FS_AUX}px;
    font-weight: 600;
}}
QPushButton#LaterBtn:hover {{
    background-color: {P['surface_muted']};
    border-color: {P['secondary']};
}}
"""

    def _apply_stylesheet(self, mode: str) -> None:
        """重设样式表；QComboBox 被接管后末尾必须拼下拉箭头规则。"""
        self.setStyleSheet(
            theme.build_window_stylesheet(mode)
            + self._extra_stylesheet(mode)
            + theme.combo_arrow_stylesheet()
        )

    def on_theme_changed(self, mode: str) -> None:
        """主题切换回调：只重设展示层样式表，不动 exec() 语义。"""
        resolved = mode if mode in theme.PALETTES else "light"
        self._apply_stylesheet(resolved)
        self.style().polish(self)
