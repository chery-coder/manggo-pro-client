"""
现代化划词 / 截图翻译悬浮结果卡片。

2026-11 改版（保持对外契约不变）：
- 组织方式贴近设计稿：标题行（品牌圆点 + 标题 + 来源徽标 + 星标 / 关闭）
  → 原文次级卡（灰底）→ 译文主卡（绿描边 + 浅绿标题条）→ 右下缩放手柄。
- 颜色与圆角全部来自 ui.theme 的令牌 / 样式函数，本文件不再出现十六进制；
  卡片底层用 QFrame.FloatCard 类选择器，避免描边漏继承给子标签。
- 对外仍只有 display() 一个主入口（main.py 的划词 / OCR 两处在用），
  另补 show_loading() / show_error() 给异步链路用。
"""
from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QPushButton, QGraphicsDropShadowEffect, QSizeGrip
)
from PySide6.QtGui import (
    QCursor, QGuiApplication, QTextCursor, QTextBlockFormat,
)
import math

import pyperclip

from ui import theme
from ui import components
from core.logging import debug as _log_debug

from core.tts import tts_player
from core.database import db

# 悬浮卡片文本框的纵向滚动条：自绘，不用原生样式。
# 原因（2026-10-28，用户截图）：无边框半透明 Tool 窗口里，原生滚动条
# 渲染出来是一条带上下小箭头的细条，滑块看不清、看着像坏了。
# 2026-11 精修（主理人看图反馈）：原来 10px 宽 + SECONDARY 深灰滑块太重，
# 抢了正文视线。现与 SETTINGS_STYLESHEET 的滚动条对齐语言——细、常驻、
# 无箭头、圆角小：8px 宽 / 圆角 4px / 浅中性 SCROLLBAR_HANDLE，
# 悬停与按下走本窗口的主色芒果绿（PRIMARY / PRIMARY_DEEP），不再用橙。
FLOAT_TEXTEDIT_SCROLLBAR = f"""
    QScrollBar:vertical {{
        border: none;
        background: transparent;
        width: 8px;
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background: {theme.SCROLLBAR_HANDLE};
        min-height: 24px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {theme.PRIMARY};
    }}
    QScrollBar::handle:vertical:pressed {{
        background: {theme.PRIMARY_DEEP};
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


# 收录之后切换来源徽标用到的默认来源类型（与 display() 的默认值保持一致）。
DEFAULT_SOURCE_TYPE = "selection"

# 标题品牌前缀：main.py 传的是不带前缀的 "划词翻译" / "截图 OCR 翻译"，
# 这里补齐；已带前缀的调用方不再重复拼（QA 建议 2）。
BRAND_PREFIX = "Manggo"

# 原文框最少 2 行、最多 5 行：短句不空出大片留白，长 OCR 文本 5 行封顶后滚动。
# 行数按 QTextLayout 的真实行盒累加（见 _rows_bottom），不再用像素上限——像素
# 上限跟行距无关，底部正好压在一行中间，就是这次要修的"半个字形"。
SOURCE_MIN_ROWS = 2
SOURCE_MAX_ROWS = 5

# 缩放手柄尺寸上限：手柄浮在看板右下角（不占布局行），尺寸越小越不容易压到
# 译文卡的最后一行；Qt 默认 17px 偏高，这里压到 14px 并贴合卡片内容区右下角。
GRIP_MAX_SIZE = 14

# 整行对齐最多补算几轮：高度变化会牵动上层布局再分配，预算算法本身与本次设定
# 无关（见 _source_budget），实测一轮即稳，这里留几轮兜底并防抖。
ROWS_SYNC_MAX_PASSES = 4


class FloatResultWindow(QWidget):
    """划词 / 截图翻译的结果浮窗。

    契约（外部依赖，勿删）：
    - display(title, source_text, target_text, source_type="selection")
    - 属性 current_source_text / current_target_text / current_record_id / is_starred
    - _refresh_star() / _toggle_star()
    """

    # 译文正文行高：QSS 的 line-height 对 QTextEdit 无效，只能用
    # QTextBlockFormat.ProportionalHeight 按百分比设置（145% ≈ 设计稿 1.45）。
    TARGET_LINE_HEIGHT_PERCENT = 145

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        # 无边框窗口没有系统缩放边，右下角放 QSizeGrip 让用户自己拉大
        # （OCR 长文本尤其需要）；外圈 12px 边距留给投影。
        self.resize(440, 360)
        # 最小高度取 320：低于这个高度时「标题行 + 原文卡（最少 2 行）+ 译文卡」
        # 三块的固有最小需求已经排不下（实测卡片自身 minHint≈298，加上窗口外圈
        # 边距就是 322），Qt 只能把某一块挤出卡外——那正是"文字被裁"的来源。
        # 与其靠裁剪兜底，不如在最矮处就把尺寸钉住。
        self.setMinimumSize(340, 320)
        self._drag_pos = None

        self.current_source_text = ""
        self.current_target_text = ""
        self.current_record_id = -1
        self.is_starred = False
        self._source_type = "selection"

        # 译文只有一个状态变量：错误态的文字色（回到正常态时由 display /
        # show_loading 重置为空串）。样式统一由 _apply_target_style 按它重建。
        self._target_color = ""
        # 同一帧内合并多次重排请求（见 _request_rows_sync）。
        self._rows_sync_pending = False

        self._init_ui()

    # ---- 构建界面 ----
    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)

        self.card = components.make_float_card(self)
        # 阴影只由 effect 画，QSS 里不再重复绘制，避免 WA_TranslucentBackground
        # 下出现双层阴影 / 描边锯齿。
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(22)
        shadow.setColor(components.token_color(theme.INK, 60))
        shadow.setOffset(0, 4)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(12)

        card_layout.addLayout(self._build_title_row())

        # 2. 原文次级卡：灰底 + 发丝边，"被引用"的次级信息。
        self.src_card = components.make_float_sub_card("source", self.card)
        src_layout = QVBoxLayout(self.src_card)
        src_layout.setContentsMargins(12, 8, 12, 10)
        src_layout.setSpacing(6)

        src_header = QHBoxLayout()
        src_header.setContentsMargins(0, 0, 0, 0)
        src_header.setSpacing(6)
        src_header.addWidget(components.make_inline_label(
            "原文", size=12, weight=500, color=theme.SECONDARY, parent=self.src_card))
        src_header.addStretch(1)
        src_header.addWidget(self._make_mini_button(
            self.src_card, "朗读", lambda: tts_player.speak(self.current_source_text)))
        src_header.addWidget(self._make_mini_button(
            self.src_card, "复制", lambda: pyperclip.copy(self.current_source_text)))
        src_layout.addLayout(src_header)

        self.txt_source = QTextEdit(self.src_card)
        self.txt_source.setReadOnly(True)
        self.txt_source.setStyleSheet(self._edit_style("source"))
        # 高度与视口相位都跟着行走（_sync_rows）：内容行数变化、或窗口变宽变窄
        # 导致换行数变化、或窗口变高变矮导致预算变化，都要重算，否则又会露出半个
        # 字形 / 把文字挤出灰卡。
        self.txt_source.document().contentsChanged.connect(self._request_rows_sync)
        self.txt_source.installEventFilter(self)
        src_layout.addWidget(self.txt_source)
        card_layout.addWidget(self.src_card)

        # 3. 译文主卡：白底 + 浅绿描边 + 浅绿标题条，页面主信息。
        self.tgt_card = components.make_float_sub_card("target", self.card)
        # 次级卡自己不留边距：标题条要贴着卡的左右边，正文另用一层容器缩进。
        tgt_layout = QVBoxLayout(self.tgt_card)
        tgt_layout.setContentsMargins(0, 0, 0, 0)
        tgt_layout.setSpacing(0)

        tgt_header = components.make_float_card_header("target", self.tgt_card)
        tgt_header_layout = QHBoxLayout(tgt_header)
        tgt_header_layout.setContentsMargins(12, 6, 12, 6)
        tgt_header_layout.setSpacing(6)
        tgt_header_layout.addWidget(components.make_inline_label(
            "译文", size=12, weight=600, color=theme.PRIMARY_TEXT, parent=tgt_header))
        tgt_header_layout.addStretch(1)
        tgt_header_layout.addWidget(self._make_mini_button(
            tgt_header, "朗读", lambda: tts_player.speak(self.current_target_text)))
        tgt_header_layout.addWidget(self._make_mini_button(
            tgt_header, "复制", lambda: pyperclip.copy(self.current_target_text)))
        self.btn_fav = self._make_mini_button(tgt_header, "收藏", self._toggle_star, width=56)
        tgt_header_layout.addWidget(self.btn_fav)
        tgt_layout.addWidget(tgt_header)

        tgt_body = QWidget(self.tgt_card)
        tgt_body.setStyleSheet("QWidget { background: transparent; border: none; }")
        tgt_body_layout = QVBoxLayout(tgt_body)
        tgt_body_layout.setContentsMargins(12, 8, 12, 12)
        tgt_body_layout.setSpacing(0)

        self.txt_target = QTextEdit(tgt_body)
        self.txt_target.setReadOnly(True)
        self.txt_target.setStyleSheet(self._edit_style("target"))
        # 译文框高度随窗口伸缩，视口下沿不一定落在行边界上；伸缩结束后把余数
        # 吸收进 viewport 底边距（见 _sync_target_rows）。
        self.txt_target.document().contentsChanged.connect(self._request_rows_sync)
        self.txt_target.installEventFilter(self)
        tgt_body_layout.addWidget(self.txt_target)
        tgt_layout.addWidget(tgt_body, 1)

        card_layout.addWidget(self.tgt_card, 1)

        # 右下角缩放手柄：无边框窗口靠它改变大小。不放进布局——布局行要吃掉
        # 17px 高 + 12px 间距，原文框能用的高度就少 29px（约两行原文）；改成浮在
        # 卡片右下角，位置与原布局行重合，纵向空间全留给两张文本卡。
        self.grip = QSizeGrip(self.card)
        self.grip.raise_()

        root_layout.addWidget(self.card)
        # 星标与"收藏"按钮的初始文案统一到这里刷新（晚于按钮创建）。
        self._refresh_star()

    def _build_title_row(self) -> QHBoxLayout:
        """标题行：品牌圆点 + 标题 13px/600 + 来源徽标 chip + 星标 / 关闭。"""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        # 品牌圆点：芒果绿 → 芒果橙渐变，只做 10px 点，不抢标题的视觉重量。
        self.dot = QLabel(self.card)
        self.dot.setFixedSize(10, 10)
        self.dot.setStyleSheet(
            f"QLabel {{ border: none; border-radius: 5px; "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            f"stop:0 {theme.PRIMARY}, stop:1 {theme.ACCENT}); }}"
        )
        row.addWidget(self.dot, 0, Qt.AlignVCenter)

        self.lbl_title = components.make_inline_label(
            "Manggo 快捷翻译", size=13, weight=600, color=theme.INK, parent=self.card
        )
        row.addWidget(self.lbl_title)

        self.badge_source = components.make_source_badge(self._source_type, self.card)
        row.addWidget(self.badge_source, 0, Qt.AlignVCenter)

        row.addStretch(1)

        self.btn_star = components.make_icon_button("☆", "收藏到生词本", 26, self.card)
        self.btn_star.clicked.connect(self._toggle_star)
        row.addWidget(self.btn_star)

        self.btn_close = components.make_icon_button("✕", "关闭", 26, self.card)
        self.btn_close.clicked.connect(self.hide)
        row.addWidget(self.btn_close)
        return row

    def _make_mini_button(self, parent, text: str, callback, width: int = 60) -> QPushButton:
        """卡片标题行里的 60x20 文字小按钮（朗读 / 复制 / 收藏）。"""
        button = components.make_small_button(text, parent)
        button.setFixedSize(width, 20)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    # ---- 对外入口 ----
    def display(self, title: str, source_text: str, target_text: str, source_type: str = "selection"):
        """展示一次翻译结果，并入库一条历史记录。"""
        self.lbl_title.setText(self._format_title(title))
        self._set_source_type(source_type)

        self.current_source_text = source_text
        self.current_target_text = target_text
        self.is_starred = False
        self._refresh_star()

        self.txt_source.setPlainText(source_text)
        self._target_color = ""
        self._apply_target_style()
        self.txt_target.setPlainText(target_text)
        self._apply_target_line_height()

        # 记录到 SQLite 数据库
        self.current_record_id = db.add_record(source_text, target_text, source_type=source_type)

        self._place_near_cursor_and_show()

    def show_loading(self, title: str, source_text: str):
        """先把卡片摆出来等翻译结果（异步链路用，不入库、不可收藏）。

        来源徽标一律重置为默认档 selection：这两个入口拿不到来源类型，
        沿用上一次的 _source_type 会在切换链路后残留上一张卡的来源
        （例如刚 display 过 ocr，loading 卡顶着橙色「截图 OCR」徽标）。
        """
        self.lbl_title.setText(self._format_title(title))
        self._set_source_type(DEFAULT_SOURCE_TYPE)

        self.current_source_text = source_text
        self.current_target_text = ""
        self.current_record_id = -1
        self.is_starred = False
        self._refresh_star()

        self.txt_source.setPlainText(source_text)
        self._target_color = ""
        self._apply_target_style()
        self.txt_target.setPlainText("正在翻译…")
        self._apply_target_line_height()

        self._place_near_cursor_and_show()

    def show_error(self, title: str, msg: str):
        """翻译失败时的终态：保留原文，译文区显示红色原因，同样不入库。

        来源徽标同样重置为默认档 selection（理由见 show_loading）。
        """
        self.lbl_title.setText(self._format_title(title))
        self._set_source_type(DEFAULT_SOURCE_TYPE)

        self.current_target_text = ""
        self.current_record_id = -1
        self.is_starred = False
        self._refresh_star()

        self._target_color = theme.ERROR_TEXT
        self._apply_target_style()
        self.txt_target.setPlainText(msg)
        self._apply_target_line_height()

        self._place_near_cursor_and_show()

    # ---- 样式：颜色单独存状态，切状态时整套重建，不会被彼此覆盖 ----
    def _edit_style(self, kind: str, color: str = "") -> str:
        """悬浮卡文本框样式（source / target 共用）；color 非空时覆盖正文色。

        只管静态外观：「整行对齐」要压掉的那一截不入 QSS，改走 viewport 底边距
        （见 _row_phase_margin）——加 QSS padding 会把 minimumSizeHint 一起抬高
        （实测 84 → 108），反过来挤压上下两张卡的布局预算，形成来回抖的循环。
        """
        style = theme.float_text_edit_stylesheet(kind)
        if color:
            style += f"QTextEdit {{ color: {color}; }}"
        return style + FLOAT_TEXTEDIT_SCROLLBAR

    def _apply_target_style(self):
        """按当前颜色重建译文框样式（错误态走 ERROR_TEXT）。"""
        self.txt_target.setStyleSheet(
            self._edit_style("target", color=self._target_color)
        )

    # ---- 整行对齐：把视图下沿钉到「第 N 行行盒下沿」 ----
    def _layout_rows(self, edit: QTextEdit) -> list:
        """读出 edit 文档里每条「视觉行」的 (top, height)，坐标是文档坐标。

        不用 QFontMetrics.lineSpacing() x 行数估算：中英混排时真实行距会被字体
        回退撑大（实测同一段里中文行比纯英文行高 1-2px，145% 行高下更明显），
        按倍数算出来的高度仍会把最后一行切掉半个字形。这里读 QTextLayout 每条
        line 的真实几何，得到的才是真正该对齐的像素边界。
        """
        doc = edit.document()
        # 先按当前可视宽度强制排版：没排过版的文档只有 1 条 line，读到的行数是
        # 「未换行」的估计值（中文 OCR 四行会被误判成两行）。QTextEdit 自己也会
        # 把 document 的 textWidth 设成 viewport 宽度，这里设同值不会打架。
        width = max(1, edit.viewport().width())
        if doc.textWidth() != width:
            doc.setTextWidth(width)
        doc.documentLayout().documentSize()

        rows = []
        block = doc.begin()
        while block.isValid():
            layout = block.layout()
            if layout is not None:
                # line.rect() 是「块内相对」坐标（每个块都从 y=0 起），必须叠加
                # 该块在文档里的位置，才能得到贯穿全文的行序列。
                base = layout.position().y()
                for index in range(layout.lineCount()):
                    rect = layout.lineAt(index).rect()
                    rows.append((base + rect.top(), rect.height()))
            block = block.next()
        return rows

    @staticmethod
    def _rows_bottom(rows: list, count: int) -> int:
        """前 count 条视觉行占掉的文档高度（含文档自身 4px 上边距）。

        行数不足 count 时按最后一条的行高补齐：原文至少留 SOURCE_MIN_ROWS 行，
        只有一行的短句也要按两行的高度给。
        """
        if not rows:
            return 0
        index = min(count, len(rows)) - 1
        top, height = rows[index]
        return int(round(top + height + max(0, count - len(rows)) * height))

    def _row_phase_margin(self, edit: QTextEdit) -> int:
        """返回要额外压掉的 viewport 底边距（px），让净视口下沿落在整行边界。

        净视口 = 控件高度 - QSS 上下 padding - viewport 底边距；把底边距加厚
        (可用高度 - 前 N 行的行盒下沿) 这一截，视图就正好在第 N 行的下沿收尾。
        字形墨迹只占行盒的 +2..+14（16px 行盒实测）：第 N 行的墨迹下沿在这条线
        上方约 2px（完整显示），第 N+1 行的墨迹要从这条线再往下约 2px 才开始，
        两边都不会吃到半个字形。内容本来就全部可见时，把文档自身 4px 下边距也
        让进视口——否则滚动条会在「其实没得滚」的时候空转一条。
        """
        available = edit.height() - 2 * theme.FLOAT_TEXT_PADDING_Y
        if available <= 0:
            return 0
        rows = self._layout_rows(edit)
        count = 0
        while count < len(rows) and self._rows_bottom(rows, count + 1) <= available:
            count += 1
        if count <= 0:
            # 连一行都放不下（窗口被拖到极矮）：不再压，交给滚动条。
            return 0
        bottom = self._rows_bottom(rows, count)
        if count >= len(rows):
            # 内容全部可见：视口直接取文档自然高度（已含上下 4px 文档边距与
            # 145% 行高的行尾 leading），滚动条就不会在「其实没得滚」的时候
            # 空转一条；文档自然高度装不下时，退回「行盒下沿 + 文档边距」，
            # 再不行就严格卡在行盒下沿。
            doc_height = int(math.ceil(edit.document().size().height()))
            if doc_height >= bottom and doc_height <= available:
                bottom = doc_height
            elif bottom + edit.document().documentMargin() <= available:
                bottom = bottom + edit.document().documentMargin()
        return max(0, available - bottom)

    def _apply_row_phase(self, edit: QTextEdit):
        """只改底边距，保留 scroll area 自身设过的左 / 上 / 右。"""
        margin = self._row_phase_margin(edit)
        current = edit.viewportMargins()
        if current.bottom() != margin:
            edit.setViewportMargins(
                current.left(), current.top(), current.right(), margin)

    def _source_budget(self) -> int:
        """当前布局能给原文编辑框的最大高度（px）。

        刻意不读「原文卡现在被分到多高」：那个值本身取决于本次要设的高度，是循环
        依赖，实测会在两个高度之间来回抖。改成自上而下倒算——卡片高度减去除原文
        这条链路外所有兄弟项的最小需求（含各级 margins / spacing），结果与本次
        设定无关，所以下一轮就收敛。倒算出来的预算若小于内容想要的行数，就少显示
        几行（其余靠滚动），也绝不越过预算——越过预算就是「文字溢出灰卡」的来源。
        """
        card_layout = self.card.layout()
        src_layout = self.src_card.layout()
        card_margins = card_layout.contentsMargins()
        src_margins = src_layout.contentsMargins()

        budget = self.card.height() - card_margins.top() - card_margins.bottom()
        budget -= card_layout.spacing() * max(0, card_layout.count() - 1)
        for index in range(card_layout.count()):
            item = card_layout.itemAt(index)
            if item.widget() is self.src_card:
                continue
            budget -= item.minimumSize().height()

        # 再扣掉原文卡自身的固定开销：标题行 + 卡的上下边距 / 间距。
        budget -= src_margins.top() + src_margins.bottom()
        budget -= src_layout.spacing() * max(0, src_layout.count() - 1)
        for index in range(src_layout.count()):
            item = src_layout.itemAt(index)
            if item.widget() is self.txt_source:
                continue
            budget -= item.minimumSize().height()
        return max(0, budget)

    def _request_rows_sync(self):
        """请求一次重排（内容变了 / 控件被 resize / 窗口尺寸变了都走这里）。

        用 singleShot 延后：这些信号到达时文档 / 布局都还没排完，此刻量出来的
        行数和控件高度都是上一帧的（实测首帧量少一行）。同一帧内的多次请求合并
        成一次，避免重复计算。
        """
        if self._rows_sync_pending:
            return
        self._rows_sync_pending = True
        QTimer.singleShot(0, self._run_rows_sync)

    def _run_rows_sync(self):
        self._rows_sync_pending = False
        self._sync_rows(1)

    def _sync_rows(self, passes: int = 1):
        """一次完整的整行对齐：先定原文高度，再把两个视图的下沿抹成整行。"""
        changed = self._sync_source_height()
        self._sync_target_rows()
        self._place_grip()
        if changed and passes < ROWS_SYNC_MAX_PASSES:
            QTimer.singleShot(0, lambda: self._sync_rows(passes + 1))

    def eventFilter(self, obj, event):
        """两个文本框被 resize 时立刻补一次相位。

        整行相位是按「控件当前高度」算的，而布局给它们的新高度要到 resize 之后
        才生效；只靠 contentsChanged 会停在旧高度上（实测译文视口差 6-73px，
        底部仍留出半行）。这里补上 resize 这个触发点，保证相位永远跟着真实
        高度走。btn / card 的 resize 不关心，直接放行。
        """
        if event.type() == QEvent.Type.Resize and obj in (self.txt_source, self.txt_target):
            self._request_rows_sync()
        return super().eventFilter(obj, event)

    def _sync_source_height(self) -> bool:
        """原文框高度 = 行数(2-5) x 真实行距 + 上下内边距；返回高度是否变化。

        窗口被拖矮时会撞到预算上限，此时按预算收缩，余数交给 _apply_row_phase
        抹平，保证「少一行可以，半行不行」。
        """
        rows = self._layout_rows(self.txt_source)
        wanted = max(SOURCE_MIN_ROWS, min(SOURCE_MAX_ROWS, max(1, len(rows))))
        chrome = 2 * theme.FLOAT_TEXT_PADDING_Y
        budget = self._source_budget()

        count = wanted
        if budget > 0:
            while count > SOURCE_MIN_ROWS and self._rows_bottom(rows, count) + chrome > budget:
                count -= 1
        bottom = self._rows_bottom(rows, count)
        if count >= len(rows):
            # 内容全部可见：高度直接取文档自然高度（含文档边距与行尾 leading），
            # 滚动条就不会在「其实没得滚」时空转；装不下预算时逐级退回。
            doc_height = int(math.ceil(self.txt_source.document().size().height()))
            if doc_height >= bottom and (budget <= 0 or doc_height + chrome <= budget):
                bottom = doc_height
            elif budget <= 0 or bottom + self.txt_source.document().documentMargin() + chrome <= budget:
                bottom = bottom + self.txt_source.document().documentMargin()
        if budget > 0:
            height = max(min(bottom + chrome, budget), min(chrome, budget))
        else:
            # 首帧卡片还没布局，拿不到高度；保持原样，下一轮 _sync_rows 会补。
            height = bottom + chrome
        if height <= 0:
            return False

        changed = False
        if self.txt_source.height() != height:
            self.txt_source.setFixedHeight(height)
            changed = True
        self._apply_row_phase(self.txt_source)
        return changed

    def _sync_target_rows(self):
        """译文框是 stretch 填充的，高度由布局说了算，这里把下沿补成整行。

        余数（不足一行的那截）用 viewport 底边距吸收：净视口高度正好是「前 N 行
        行盒下沿」，第 N 行完整、第 N+1 行一个像素不露。更早的版本按 145% 行高
        估算行距，遇到中英混排估不准；这里改用与原文同一个真实行几何算法。
        """
        if self.txt_target.height() <= 0:
            return
        self._apply_row_phase(self.txt_target)

    def _place_grip(self):
        """缩放手柄贴在卡片内容区的右下角（不占布局行，见 _init_ui 注释）。

        只压 QSizeGrip 的大小并把它对齐到内容区右下角，避免手柄越过原文/译文卡
        的最后一格留白去压字。
        """
        hint = self.grip.sizeHint()
        width = max(1, min(hint.width(), GRIP_MAX_SIZE))
        height = max(1, min(hint.height(), GRIP_MAX_SIZE))
        margins = self.card.layout().contentsMargins()
        self.grip.setGeometry(
            self.card.width() - margins.right() - width,
            self.card.height() - margins.bottom() - height,
            width, height,
        )

    def showEvent(self, event):
        # 首次 show 之后卡片才真正布局（才有可信的高度预算），延后一轮再算整行。
        super().showEvent(event)
        self._request_rows_sync()

    def _apply_target_line_height(self):
        """给整篇译文套 145% 行高（见 TARGET_LINE_HEIGHT_PERCENT 注释）。"""
        cursor = self.txt_target.textCursor()
        cursor.select(QTextCursor.Document)
        block_format = QTextBlockFormat()
        # PySide6 这里只认 (float, int) 签名，枚举要取 .value 才能通过类型检查。
        block_format.setLineHeight(
            float(self.TARGET_LINE_HEIGHT_PERCENT),
            QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
        )
        cursor.mergeBlockFormat(block_format)
        cursor.clearSelection()
        self.txt_target.setTextCursor(cursor)
        self.txt_target.moveCursor(QTextCursor.Start)

    def _format_title(self, title: str) -> str:
        """标题统一带 Manggo 品牌前缀，已带前缀时不重复拼。

        main.py 传的都是不带前缀的短名（"划词翻译" / "截图 OCR 翻译"）；
        若调用方直接传了 "Manggo xxx"，这里照原样返回，避免出现
        「Manggo Manggo xxx」。
        """
        text = (title or "").strip()
        if text.lower().startswith(BRAND_PREFIX.lower()):
            return text
        return f"{BRAND_PREFIX} {text}".rstrip()

    def _set_source_type(self, source_type: str):
        """记录来源类型并刷新对应徽标 chip。"""
        self._source_type = source_type
        self._refresh_source_badge(source_type)

    def _refresh_source_badge(self, source_type: str):
        kind = "ocr" if source_type == "ocr" else "selection"
        self.badge_source.setText("截图 OCR" if kind == "ocr" else "划词选取")
        self.badge_source.setStyleSheet(theme.source_badge_stylesheet(kind))

    def _place_near_cursor_and_show(self):
        """跟随鼠标弹出 + Windows 置顶（非 Windows 走异常分支，保持跨平台）。"""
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

    def resizeEvent(self, event):
        # 宽度变化 → 换行行数变化 → 原文框整行高度重算；高度变化 → 两张卡的可用
        # 预算与译文视口相位都要重算（QSizeGrip 缩放时）。_sync_rows 里只 set
        # 已有控件的几何 / 样式，不会再改窗口自身尺寸，无递归风险。
        super().resizeEvent(event)
        self._request_rows_sync()

    # ---- 无边框窗口拖动 ----
    # 按住标题行或卡片空白处拖动；点在文本框（要选文字）和按钮上不触发，
    # 避免跟选词、复制抢鼠标。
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

    def _refresh_star(self):
        """星标：已收藏取主题橙，未收藏取浅灰（方案 A 星标规则）。

        这里不用 ghost_icon_button_stylesheet：它的 hover 会把字色刷成
        ACCENT，星标必须在 hover 下仍保持自己的状态色，所以同形状另写
        一段把颜色钉死，并同步译文卡上的"收藏"按钮文案。
        """
        color = theme.STAR if self.is_starred else theme.STAR_INACTIVE
        radius = max(4, self.btn_star.width() // 2)
        self.btn_star.setText("★" if self.is_starred else "☆")
        self.btn_star.setStyleSheet(
            f"QPushButton {{ border: none; background-color: transparent; "
            f"border-radius: {radius}px; color: {color}; font-size: 15px; padding: 0px; }}\n"
            f"QPushButton:hover {{ background-color: {theme.SURFACE_MUTED}; color: {color}; }}\n"
            f"QPushButton:pressed {{ background-color: {theme.ACCENT_PALE}; color: {color}; }}"
        )
        self.btn_fav.setText("已收藏" if self.is_starred else "收藏")

    def _toggle_star(self):
        if self.current_record_id > 0:
            self.is_starred = db.toggle_star(self.current_record_id)
            self._refresh_star()
