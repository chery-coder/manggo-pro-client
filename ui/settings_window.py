"""
现代化偏好设置中心 (Manggo Pro Preferences)
采用 6 页切页 + 自绘标题栏 + 卡片化导航布局，具备绿主色 / 橙点缀视觉、
服务商卡片一键预设与状态监控。

设计要点（T03，下游 T04/T05 请按此约定接线）：
- ``QStackedWidget`` 6 页替换单页滚动；导航选中态由 ``NavItemWidget``
  自绘（``setItemWidget`` 后 ``::item:selected`` QSS 失效）。
- 所有业务方法与既有控件属性名保持不变：``_load_values`` /
  ``_gather_config`` / ``_connect_dirty_signals`` / ``_save_and_apply`` /
  在线更新方法组 / 热键编辑方法组全部零改动或仅视觉改写。
- 主题三选是纯展示层：只调 ``theme.apply_theme()``，不写 config、
  不 emit ``config_changed``、不接 ``_connect_dirty_signals``。
- 公共 QSS 内不出现橙色十六进制字面量，橙点缀一律走
  ``theme.WARM_ACCENT`` 常量（行内样式）或 QPainter。
"""
import os
import sys
import json
import subprocess
import tempfile
import time
import webbrowser
from typing import Callable
from PySide6.QtCore import Qt, Signal, Slot, QSize, QEvent, QThread, QTimer, QMetaObject, Q_ARG
from PySide6.QtWidgets import (
    QApplication, QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QComboBox, QSpinBox, QSlider, QPushButton, QCheckBox, QFrame,
    QTextEdit, QStackedWidget, QListWidget, QListWidgetItem,
    QGraphicsDropShadowEffect, QScrollArea, QSizePolicy, QListView, QLayout,
    QButtonGroup, QRadioButton, QTextBrowser,
)
from PySide6.QtGui import QFont, QIcon, QColor, QPainter, QPixmap
import pyperclip
from core.tts import tts_player
from core.hotkeys import (
    ACTION_NAMES,
    DEFAULT_HOTKEYS,
    format_hotkey,
    is_reserved_mac_hotkey,
    normalize_hotkeys,
    parse_hotkey,
    validate_hotkeys,
)
from core.platform import IS_WINDOWS, IS_MAC, IS_LINUX
from ui import theme
from ui import themed_dialog
from ui import icons
from ui.theme import SETTINGS_STYLESHEET
from ui.title_bar import CustomTitleBar
from ui.components import make_section_bar, make_provider_card
from ui.update_dialog import UpdateDialog
from core.logging import error as _log_error, info as _log_info, debug as _log_debug
from core.version import get_version, get_channel
from core import updater
from core.settings_search import section_matches
from core.styles import PROMPT_TEMPLATES, PROMPT_MIGRATION as _PROMPT_MIGRATION
# A12 / NFR-9 单一数据源：4 条模板与 5 条迁移条目只在 core/styles.py 定义一份，
# 本文件不再保留任何模块级字典字面量。``_PROMPT_MIGRATION`` 是
# PROMPT_MIGRATION 的 import 别名，供 load_config() 的
# ``if old_prompt in _PROMPT_MIGRATION:`` 继续使用；旧调用点
# ``_CORE_PROMPT_TEMPLATES.get(tpl_name)`` 已统一为
# ``PROMPT_TEMPLATES.get(tpl_name)``，两者原本就指向同一对象、不复制数据。
from core import languages
from core.glossary import (
    Glossary, GlossaryEntry, from_csv, load_glossary, save_glossary, to_csv,
)
from core.paths import data_file as _data_file
from PySide6.QtWidgets import (
    QTableWidget, QTableWidgetItem, QFileDialog, QHeaderView, QInputDialog,
    QProgressBar,
)


# ---------------------------------------------------------------------------
# T05：离线模型下载状态文案（架构 §3.6 / §6.4）。
# DownloadStatus.state 的 6 个状态与 progress 一律映射到中文标签 / 进度条，
# 不臆造状态、不把失败显示成就绪；core 模块仍在并行收口，读取全部容错。
# ---------------------------------------------------------------------------
_MODEL_STATE_LABELS = {
    "NOT_INSTALLED": "未安装离线模型", "not_installed": "未安装离线模型",
    "DOWNLOADING": "正在下载", "downloading": "正在下载",
    "VERIFYING": "正在校验 SHA-256", "verifying": "正在校验 SHA-256",
    "READY": "模型已就绪", "ready": "模型已就绪",
    "FAILED": "下载失败", "failed": "下载失败",
    "CANCELLED": "下载已取消", "cancelled": "下载已取消",
}


def _model_progress_percent(status) -> int:
    """把 DownloadStatus.progress（0~1）夹成 0~100 的进度条百分比。"""
    try:
        value = float(getattr(status, "progress", 0.0) or 0.0)
    except (TypeError, ValueError):
        value = 0.0
    return int(max(0.0, min(1.0, value)) * 100)


def _format_model_status(status) -> str:
    """把 DownloadStatus.state / progress / message 渲染成中文状态文案。"""
    raw = getattr(status, "state", "")
    name = str(getattr(raw, "name", "") or "")
    value = str(getattr(raw, "value", raw) or "")
    label = (_MODEL_STATE_LABELS.get(name)
             or _MODEL_STATE_LABELS.get(value)
             or "未安装离线模型")
    message = str(getattr(status, "message", "") or "").strip()
    parts = [f"{label}｜{_model_progress_percent(status)}%"]
    if message:
        parts.append(message)
    return "｜".join(parts)


def _refresh_model_progress(win, status) -> None:
    """把真实 DownloadStatus 同步到状态标签与进度条（只在 UI 线程调用）。"""
    label = getattr(win, "lbl_model_status", None)
    if label is not None:
        label.setText(_format_model_status(status))
    bar = getattr(win, "bar_model_download", None)
    if bar is not None:
        bar.setValue(_model_progress_percent(status))


def _display_hotkey(combo: str) -> str:
    """K05：展示层排版；macOS 按 Apple 规范显示 ⌃⌥⇧⌘ 符号，其他平台用空格版。

    数据层 ``DEFAULT_HOTKEYS`` / ``parse_hotkey`` / ``_hotkey_values`` 仍用
    ``Cmd+Shift+E`` / ``Alt+Q`` 这类带加号的原值，只有 QLabel 徽章与托盘菜单
    做展示转换；``HotkeyEdit`` 输入框继续显示原值，保证 Enter 确认能正常解析。
    """
    return format_hotkey(combo, mac_style=IS_MAC)


class _ModelDownloadWorker(QThread):
    """离线模型按需下载后台线程：网络与 SHA-256 校验不阻塞 Qt 主线程。

    progress 携带 DownloadStatus，统一在 UI 线程交给 _refresh_model_progress 渲染；
    finished_ok / failed 回传最终结果或可读错误文案。
    """

    progress = Signal(object)
    finished_ok = Signal(str)
    failed = Signal(str)

    def __init__(self, mgr, key, parent=None):
        super().__init__(parent)
        self.mgr = mgr
        self.key = key

    def run(self):
        try:
            path = self.mgr.download(self.key, self.progress.emit)
            self.finished_ok.emit(str(path))
        except Exception as e:
            self.failed.emit(str(e))


class _UpdateWorker(QThread):
    """在线更新的后台线程：网络活儿不在 UI 线程做，避免界面卡死。

    mode="check" 拉最新 Release；mode="prepare" 把指定的新版
    安装包静默备好（下载 + SHA256 校验 + 平台预处理）。
    done 统一发 dict：{"ok": True, ...} 或 {"ok": False, "error": ...}。
    """

    progress = Signal(int)
    done = Signal(dict)

    def __init__(self, mode, release=None, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.release = release

    def run(self):
        try:
            if self.mode == "check":
                release = updater.fetch_latest()
                self.done.emit({"ok": True, "release": release})
                return
            meta = updater.prepare_update(
                self.release or {}, progress_cb=self.progress.emit
            )
            self.done.emit({"ok": True, "meta": meta})
        except Exception as e:
            self.done.emit({"ok": False, "error": str(e)})

from core.paths import data_file as _data_file

CONFIG_FILE = _data_file(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.json"))

DEFAULT_CONFIG = {
    "engine": "free",  # "free" 或 "llm"
    "hotkeys": dict(DEFAULT_HOTKEYS),
    "triple_space_enabled": True,
    "auto_start": False,
    "max_interval_ms": 750,
    "llm_api_url": "https://api.deepseek.com/v1",
    "llm_api_key": "",
    "llm_model": "deepseek-chat",
    "llm_prompt": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations.",
    "allow_public_fallback": False,
    # ---- 波 1（T01）冻结：19 个新配置键，默认值唯一数据源 ----
    # dict / list 一律写字面量，便于 tests/test_config_roundtrip.py 用
    # ast.literal_eval 提取，不另存第二份默认值。
    "default_target_lang": "en",
    "other_lang_target": "zh-CN",
    "english_action": "translate_zh",
    "default_style": "",
    "style_process_map": {
        "wechat.exe": "social",
        "outlook.exe": "business",
        "winword.exe": "business",
        "msword.exe": "business",
        "code.exe": "code",
        "devenv.exe": "code",
    },
    "glossary_case_sensitive": False,
    "cache_enabled": True,
    "cache_max_chars": 1000,
    "cache_limit": 5000,
    "ocr_display": "card",
    "clipboard_watch_enabled": False,
    "clipboard_throttle_ms": 1200,
    "llm_stream_enabled": True,
    "tts_rate": "normal",
    "tts_lang": "auto",
    "offline_backend": "ollama",
    "model_download_base": "",
    "ocr_model_lang": "zh-CN",
    "review_stages": [1, 2, 4, 7, 15, 30],
}

# 常见 LLM 服务商快速预设
PRESETS = {
    "DeepSeek (官方)": {
        "url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "prompt": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations."
    },
    "DeepSeek-R1 (推理版)": {
        "url": "https://api.deepseek.com/v1",
        "model": "deepseek-reasoner",
        "prompt": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations."
    },
    "通义千问 (DashScope)": {
        "url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "prompt": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations."
    },
    "OpenAI (GPT-4o-mini)": {
        "url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "prompt": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations."
    },
    "本地 Ollama (Qwen2.5)": {
        "url": "http://localhost:11434/v1",
        "model": "qwen2.5:7b",
        "prompt": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations."
    }
}

# T05：风格模板与迁移表的**唯一数据源**是 core.styles（见文件头 import，
# _PROMPT_MIGRATION 只是别名）。这里不再保留任何字面量镜像——否则改了 core
# 忘了改镜像，业务与展示会悄悄分叉（PRD A12 / NFR-9）。
# 「下沉是否逐字一致」改由 tests/test_actions.py 直接读 core/styles.py 校验。


# ---------------------------------------------------------------------------
# T04 新增配置控件：集中成模块级构造器，避免在 tab 方法里堆 200 行。
# 所有实例名与 T01 骨架的 hasattr 保护一一对应；键集合一个不增不减。
# ---------------------------------------------------------------------------
_STYLE_CHOICES = (
    ("跟随全局提示词", ""),
    ("💼 职场商务 & 外企口语", "business"),
    ("🎓 学术论文 & 正式严谨", "academic"),
    ("💬 社交日常 & 俚语口语", "social"),
    ("💻 极简代码注释 & 变量", "code"),
)
_EN_ACTION_CHOICES = (
    ("翻译成中文（保持 1.0.50 行为）", "translate_zh"),
    ("英文润色（保持原语言）", "polish"),
    ("跳过英文文本", "skip"),
)
_TTS_RATE_CHOICES = (("慢速", "slow"), ("正常", "normal"), ("快速", "fast"))
_OCR_DISPLAY_CHOICES = (("悬浮卡片（默认）", "card"), ("原位置覆盖层", "overlay"))


def _fill_choices(combo, choices) -> None:
    """给下拉加「显示文案 / 内部码」两项，``currentData()`` 即配置值。"""
    for label, code in choices:
        combo.addItem(label, code)


def _select_code(combo, code, fallback: str = "") -> None:
    """按内部码选中下拉；未知码回退到 fallback，再回退 index 0。"""
    index = combo.findData(code)
    if index < 0:
        index = combo.findData(fallback)
    combo.setCurrentIndex(max(0, index))


def _lang_choices() -> tuple:
    """8 语言下拉项一律取自 core.languages，不硬编码语言码。"""
    return tuple((lang.name_zh, lang.code) for lang in languages.LANGUAGES)


def _glossary_path() -> str:
    """术语表落数据目录，与 TranslationManager._load_glossary 同口径。"""
    default_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "glossary.json"
    )
    return _data_file(default_path)


def _load_glossary_obj() -> Glossary:
    return load_glossary(_glossary_path())


def _refresh_glossary_table(win) -> None:
    """从磁盘回填术语表；cellChanged 回写用 _glossary_loading 防递归。"""
    table = win.tbl_glossary
    win._glossary_loading = True
    try:
        glossary = _load_glossary_obj()
        table.setRowCount(len(glossary.entries))
        for row, entry in enumerate(glossary.entries):
            table.setItem(row, 0, QTableWidgetItem(entry.source))
            table.setItem(row, 1, QTableWidgetItem(entry.target))
            table.setItem(row, 2, QTableWidgetItem("是" if entry.case_sensitive else "否"))
    finally:
        win._glossary_loading = False


def _save_glossary_table(win) -> None:
    """表格编辑落盘；条目内容绝不写日志（NFR-3）。"""
    if getattr(win, "_glossary_loading", False):
        return
    existing = _load_glossary_obj()
    glossary = Glossary(version=existing.version + 1, entries=[])
    table = win.tbl_glossary
    for row in range(table.rowCount()):
        items = [table.item(row, column) for column in range(3)]
        source = items[0].text().strip() if items[0] else ""
        if not source:
            continue
        glossary.entries.append(GlossaryEntry(
            source=source,
            target=items[1].text().strip() if items[1] else "",
            case_sensitive=(items[2].text().strip() in ("是", "1", "true", "True")) if items[2] else False,
        ))
    try:
        save_glossary(_glossary_path(), glossary)
    except OSError as e:
        _log_error("GLOSSARY", f"术语表保存失败：{e}")


def _on_glossary_add(win) -> None:
    glossary = _load_glossary_obj()
    glossary.version += 1
    glossary.entries.append(
        GlossaryEntry("新术语", "", win.chk_glossary_case.isChecked())
    )
    try:
        save_glossary(_glossary_path(), glossary)
    except OSError as e:
        _log_error("GLOSSARY", f"术语表新增失败：{e}")
    _refresh_glossary_table(win)
    win._mark_dirty()


def _on_glossary_remove(win) -> None:
    row = win.tbl_glossary.currentRow()
    if row < 0:
        return
    glossary = _load_glossary_obj()
    if row >= len(glossary.entries):
        return
    glossary.version += 1
    del glossary.entries[row]
    try:
        save_glossary(_glossary_path(), glossary)
    except OSError as e:
        _log_error("GLOSSARY", f"术语表删除失败：{e}")
    _refresh_glossary_table(win)
    win._mark_dirty()


def _on_glossary_import(win) -> None:
    path, _ = QFileDialog.getOpenFileName(
        win, "导入术语表 CSV", "", "CSV 文件 (*.csv);;所有文件 (*)"
    )
    if not path:
        return
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            glossary = from_csv(handle.read(), _load_glossary_obj())
        glossary.version += 1
        save_glossary(_glossary_path(), glossary)
    except (OSError, ValueError) as e:
        _log_error("GLOSSARY", f"术语表导入失败：{e}")
    _refresh_glossary_table(win)
    win._mark_dirty()


def _on_glossary_export(win) -> None:
    path, _ = QFileDialog.getSaveFileName(
        win, "导出术语表 CSV", "glossary.csv", "CSV 文件 (*.csv)"
    )
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8-sig", newline="") as handle:
            handle.write(to_csv(_load_glossary_obj()))
    except OSError as e:
        _log_error("GLOSSARY", f"术语表导出失败：{e}")


def _refresh_style_map(win) -> None:
    """进程名→风格表回填；进程名只存在 UI 表格与配置里，不写日志。"""
    table = win.tbl_style_map
    mapping = dict(getattr(win, "config", {}).get("style_process_map") or {})
    win._style_loading = True
    try:
        table.setRowCount(len(mapping))
        for row, (process, style) in enumerate(mapping.items()):
            table.setItem(row, 0, QTableWidgetItem(str(process)))
            table.setItem(row, 1, QTableWidgetItem(str(style)))
    finally:
        win._style_loading = False


def _read_style_map(win) -> dict:
    """从表格读回 ``style_process_map``（空行 / 空键跳过）。"""
    result: dict = {}
    table = getattr(win, "tbl_style_map", None)
    if table is None:
        return dict(getattr(win, "config", {}).get("style_process_map") or {})
    for row in range(table.rowCount()):
        key_item, value_item = table.item(row, 0), table.item(row, 1)
        key = key_item.text().strip() if key_item else ""
        if not key:
            continue
        result[key] = value_item.text().strip() if value_item else ""
    return result


def _on_style_add(win) -> None:
    row = win.tbl_style_map.rowCount()
    win.tbl_style_map.insertRow(row)
    win.tbl_style_map.setItem(row, 0, QTableWidgetItem("new.exe"))
    win.tbl_style_map.setItem(row, 1, QTableWidgetItem(""))
    win._mark_dirty()


def _on_style_remove(win) -> None:
    row = win.tbl_style_map.currentRow()
    if row >= 0:
        win.tbl_style_map.removeRow(row)
    win._mark_dirty()


def _on_clear_cache(win) -> None:
    try:
        from core.database import db as _db
        removed = _db.cache_clear()
        win.lbl_cache_count.setText(f"缓存条数：{_db.cache_count()}（已清空 {removed} 条）")
    except Exception as e:
        _log_error("CACHE", f"清空缓存失败：{e}")
        win.lbl_cache_count.setText("缓存条数：读取失败")
    win._mark_dirty()


def _build_feature_controls(win, parent) -> QWidget:
    """触发页扩展：多语言 / 英文处理 / 风格表 / 术语表 / 缓存 / 剪贴板 / 朗读。"""
    card = QFrame(parent)
    card.setObjectName("PlaceholderCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(8)

    def add_row(title, widget, desc=""):
        row = QHBoxLayout()
        label = QLabel(title, card)
        label.setObjectName("FieldTitle")
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(widget)
        layout.addLayout(row)
        if desc:
            note = QLabel(desc, card)
            note.setObjectName("FieldDesc")
            note.setWordWrap(True)
            layout.addWidget(note)
            win._inline_desc_labels.append(note)

    def add_table_buttons(table, on_add, on_remove):
        row = QHBoxLayout()
        btn_add = QPushButton("添加一行", card)
        btn_add.clicked.connect(lambda: on_add(win))
        btn_del = QPushButton("删除选中行", card)
        btn_del.clicked.connect(lambda: on_remove(win))
        row.addWidget(btn_add)
        row.addWidget(btn_del)
        row.addStretch(1)
        layout.addLayout(row)

    layout.addWidget(make_section_bar("多语言 · 动作 · 风格（FR-1）"))
    win.cmb_default_tgt = QComboBox(card)
    _fill_choices(win.cmb_default_tgt, _lang_choices())
    add_row("中文默认目标语言", win.cmb_default_tgt)

    win.cmb_other_tgt = QComboBox(card)
    _fill_choices(win.cmb_other_tgt, _lang_choices())
    add_row("其他语言默认目标语言", win.cmb_other_tgt)

    win.cmb_en_action = QComboBox(card)
    _fill_choices(win.cmb_en_action, _EN_ACTION_CHOICES)
    add_row("英文文本处理", win.cmb_en_action)

    win.cmb_default_style = QComboBox(card)
    _fill_choices(win.cmb_default_style, _STYLE_CHOICES)
    add_row("默认翻译风格", win.cmb_default_style)

    lbl_map = QLabel("按前台进程自动切风格（仅 Windows；进程名不会写入日志或历史）", card)
    lbl_map.setObjectName("FieldDesc")
    lbl_map.setWordWrap(True)
    layout.addWidget(lbl_map)
    win._inline_desc_labels.append(lbl_map)
    win.tbl_style_map = QTableWidget(0, 2, card)
    win.tbl_style_map.setHorizontalHeaderLabels(["进程名（如 wechat.exe）", "风格键"])
    win.tbl_style_map.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    layout.addWidget(win.tbl_style_map)
    add_table_buttons(win.tbl_style_map, _on_style_add, _on_style_remove)
    _refresh_style_map(win)

    layout.addWidget(make_section_bar("术语表子页（Glossary）"))
    win.chk_glossary_case = QCheckBox("术语匹配区分大小写", card)
    layout.addWidget(win.chk_glossary_case)
    win.tbl_glossary = QTableWidget(0, 3, card)
    win.tbl_glossary.setHorizontalHeaderLabels(["原文", "译文", "区分大小写"])
    win.tbl_glossary.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    win.tbl_glossary.cellChanged.connect(lambda *_: _save_glossary_table(win))
    win._glossary_loading = False
    layout.addWidget(win.tbl_glossary)
    glossary_buttons = QHBoxLayout()
    for text, handler in (
        ("新增术语", _on_glossary_add), ("删除术语", _on_glossary_remove),
        ("导入 CSV", _on_glossary_import), ("导出 CSV", _on_glossary_export),
    ):
        button = QPushButton(text, card)
        button.clicked.connect(lambda _checked=False, fn=handler: fn(win))
        glossary_buttons.addWidget(button)
    glossary_buttons.addStretch(1)
    layout.addLayout(glossary_buttons)
    _refresh_glossary_table(win)

    layout.addWidget(make_section_bar("翻译缓存（FR-2）"))
    win.chk_cache = QCheckBox("启用翻译缓存", card)
    layout.addWidget(win.chk_cache)
    win.spn_cache_max = QSpinBox(card)
    win.spn_cache_max.setRange(100, 10000)
    win.spn_cache_max.setSuffix(" 字")
    add_row("单句最大缓存字数", win.spn_cache_max)
    win.spn_cache_limit = QSpinBox(card)
    win.spn_cache_limit.setRange(100, 50000)
    add_row("缓存条数上限", win.spn_cache_limit)
    cache_row = QHBoxLayout()
    win.lbl_cache_count = QLabel("缓存条数：—", card)
    win.btn_clear_cache = QPushButton("一键清空缓存", card)
    win.btn_clear_cache.clicked.connect(lambda: _on_clear_cache(win))
    cache_row.addWidget(win.lbl_cache_count)
    cache_row.addStretch(1)
    cache_row.addWidget(win.btn_clear_cache)
    layout.addLayout(cache_row)
    try:
        from core.database import db as _db
        win.lbl_cache_count.setText(f"缓存条数：{_db.cache_count()}")
    except Exception:
        pass

    layout.addWidget(make_section_bar("剪贴板监听（P6）"))
    win.chk_clipboard = QCheckBox("开启剪贴板自动翻译（默认关闭）", card)
    layout.addWidget(win.chk_clipboard)
    privacy = QLabel(
        "隐私说明：开启后程序会定时读取系统剪贴板文本，仅用于语言判定与翻译；"
        "剪贴板正文不会写入日志、历史记录或导出文件。关闭时不会进行任何剪贴板轮询，"
        "重启后保持关闭。复制密码、验证码等敏感内容前请先暂停本功能。",
        card,
    )
    privacy.setObjectName("FieldDesc")
    privacy.setWordWrap(True)
    layout.addWidget(privacy)
    win._inline_desc_labels.append(privacy)
    win.spn_throttle = QSpinBox(card)
    win.spn_throttle.setRange(200, 10000)
    win.spn_throttle.setSuffix(" ms")
    add_row("最小触发间隔", win.spn_throttle)

    layout.addWidget(make_section_bar("流式输出与朗读"))
    win.chk_stream = QCheckBox("大模型通道启用流式输出", card)
    layout.addWidget(win.chk_stream)
    win.cmb_tts_rate = QComboBox(card)
    _fill_choices(win.cmb_tts_rate, _TTS_RATE_CHOICES)
    add_row("朗读语速", win.cmb_tts_rate)
    win.cmb_tts_lang = QComboBox(card)
    _fill_choices(win.cmb_tts_lang, (("自动", "auto"),) + _lang_choices())
    add_row("朗读语言", win.cmb_tts_lang)

    for combo in (
        win.cmb_default_tgt, win.cmb_other_tgt, win.cmb_en_action,
        win.cmb_default_style, win.cmb_tts_rate, win.cmb_tts_lang,
    ):
        combo.currentIndexChanged.connect(lambda *_: win._mark_dirty())
    return card


def _build_ocr_controls(win, parent) -> QWidget:
    """OCR 页扩展：展示方式 / 模型语言 / 离线后端 / 下载入口占位。"""
    card = QFrame(parent)
    card.setObjectName("PlaceholderCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(8)

    def add_row(title, widget, desc=""):
        row = QHBoxLayout()
        label = QLabel(title, card)
        label.setObjectName("FieldTitle")
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(widget)
        layout.addLayout(row)
        if desc:
            note = QLabel(desc, card)
            note.setObjectName("FieldDesc")
            note.setWordWrap(True)
            layout.addWidget(note)
            win._inline_desc_labels.append(note)

    layout.addWidget(make_section_bar("结果展示与模型"))
    win.cmb_ocr_display = QComboBox(card)
    _fill_choices(win.cmb_ocr_display, _OCR_DISPLAY_CHOICES)
    add_row("OCR 结果展示方式", win.cmb_ocr_display,
            "默认「悬浮卡片」，老配置无此键时行为与 1.0.50 完全一致；覆盖层关闭后结果仍会进历史。")

    win.cmb_ocr_lang = QComboBox(card)
    _fill_choices(win.cmb_ocr_lang, _lang_choices())
    add_row("OCR 识别语言", win.cmb_ocr_lang)

    win.cmb_offline_backend = QComboBox(card)
    _fill_choices(win.cmb_offline_backend, (("Ollama 本地", "ollama"),))
    add_row("离线翻译后端", win.cmb_offline_backend)

    win.txt_download_base = QLineEdit(card)
    win.txt_download_base.setPlaceholderText("模型下载源（留空则手动放置权重到数据目录）")
    add_row("模型下载源", win.txt_download_base)

    win.lbl_review_stages = QLabel("复习阶段：1 / 2 / 4 / 7 / 15 / 30 天", card)
    win.lbl_review_stages.setObjectName("FieldDesc")
    layout.addWidget(win.lbl_review_stages)
    win._inline_desc_labels.append(win.lbl_review_stages)

    win.lbl_model_status = QLabel("未安装离线模型：可填写下载源，或把权重手动放到数据目录", card)
    win.lbl_model_status.setObjectName("FieldDesc")
    win.lbl_model_status.setWordWrap(True)
    layout.addWidget(win.lbl_model_status)
    win._inline_desc_labels.append(win.lbl_model_status)

    # T05：DownloadStatus.progress 直接反映到进度条；state 显示到上方标签。
    win.bar_model_download = QProgressBar(card)
    win.bar_model_download.setRange(0, 100)
    win.bar_model_download.setValue(0)
    layout.addWidget(win.bar_model_download)

    btn_row = QHBoxLayout()
    btn_row.setSpacing(10)

    win.btn_model_download = QPushButton("检查 / 下载模型", card)
    win.btn_model_download.setProperty("class", "SecondaryBtn")
    win.btn_model_download.setToolTip(
        "按当前 OCR 语言检查模型状态；缺失时按下载源下载并做 SHA-256 校验"
    )
    win.btn_model_download.clicked.connect(lambda *_: win._on_model_download_clicked())
    btn_row.addWidget(win.btn_model_download)

    win.btn_learning_stats = QPushButton("学习统计", card)
    win.btn_learning_stats.setProperty("class", "SecondaryBtn")
    win.btn_learning_stats.setToolTip("每日新词 / 复习完成 / 连续天数（数据全部来自本机历史库）")
    win.btn_learning_stats.clicked.connect(lambda *_: win._on_learning_stats_clicked())
    btn_row.addWidget(win.btn_learning_stats)
    btn_row.addStretch(1)

    layout.addLayout(btn_row)

    for combo in (win.cmb_ocr_display, win.cmb_ocr_lang, win.cmb_offline_backend):
        combo.currentIndexChanged.connect(lambda *_: win._mark_dirty())
    return card


# 配置文件损坏时备份的路径（供启动时提示一次）；load_config 在损坏时设置，
# 成功时不碰它（同进程内两次加载也不会把已报过的损坏清掉）。
CONFIG_CORRUPT_BACKUP = None


def load_config() -> dict:
    # 波 1（T01）：用 core.config_schema.apply_defaults 做**深拷贝**合并，
    # 取代 DEFAULT_CONFIG.copy() 的浅拷贝。style_process_map / review_stages /
    # hotkeys 若与全局默认对象共享引用，UI 一改就污染默认值且「恢复默认」
    # 失效（架构 §4.2 / D-13）。_PROMPT_MIGRATION 的精确匹配逻辑原样保留。
    from core.config_schema import apply_defaults

    global CONFIG_CORRUPT_BACKUP
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                cfg = apply_defaults(data, DEFAULT_CONFIG)
                old_prompt = cfg.get("llm_prompt", "")
                if old_prompt in _PROMPT_MIGRATION:
                    cfg["llm_prompt"] = _PROMPT_MIGRATION[old_prompt]
                # DPAPI 解密：无前缀的旧明文原样返回；解不开返回 ""。
                from core.keystore import unprotect

                if cfg.get("llm_api_key"):
                    cfg["llm_api_key"] = unprotect(cfg["llm_api_key"])
                return cfg
        except Exception:
            # 损坏的配置文件绝不静默丢弃：备份后用默认值启动，
            # 备份路径记下来供启动提示（Key/热键可从备份找回）。
            try:
                import time

                backup = CONFIG_FILE + ".corrupt-" + time.strftime("%Y%m%d%H%M%S")
                os.replace(CONFIG_FILE, backup)
                CONFIG_CORRUPT_BACKUP = backup
                _log_error("CONFIG", f"config.json damaged, backed up to {backup}, defaults used")
            except Exception as e:
                # 以前这里无论备份成没成功都报“已备份”，备份失败时是谎报。
                _log_error("CONFIG", f"config.json damaged, backup failed ({e}), defaults used")
    return apply_defaults({}, DEFAULT_CONFIG)


def save_config(cfg: dict) -> bool:
    """原子保存：写同目录临时文件再 os.replace，失败返回 False。

    以前直接覆盖写、异常吞掉、界面仍报“保存成功”，且中途崩溃会留
    半个文件；现在写失败调用方必须报失败，不再假装成功。
    API Key 落盘前用 DPAPI 加密（Windows；已加密的值不重复加密，
    非 Windows 原样写）。内存里的配置仍是明文，只文件里是密文。
    """
    try:
        from core.keystore import protect

        to_save = dict(cfg)
        key = to_save.get("llm_api_key", "")
        if key and not key.startswith("DPAPI:"):
            to_save["llm_api_key"] = protect(key)
        # 唯一临时文件名，避免并发保存互相覆盖；异常时清理本次临时文件。
        fd, tmp = tempfile.mkstemp(prefix=".manggo-config-", suffix=".tmp",
                                   dir=os.path.dirname(CONFIG_FILE) or ".")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(to_save, f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, CONFIG_FILE)
        except Exception:
            try:
                os.remove(tmp)
            except Exception as e:
                _log_debug("CONFIG", f"tmp cleanup failed: {e}")
            raise
        return True
    except Exception as e:
        _log_error("CONFIG", f"Error saving config: {e}")
        return False


class TranslationTestDialog(QDialog):
    """
    对标原版 Manggo 软件视觉规范的翻译通道测试与诊断面板
    """
    def __init__(self, parent=None, is_success=True, source_text="", target_text="", mode_name="", elapsed_ms=0, error_msg=""):
        super().__init__(parent)
        self.setWindowTitle("Manggo 翻译通道测试与诊断")
        self.resize(540, 500)
        self.setMinimumSize(480, 440)
        self.source_text = source_text
        self.target_text = target_text

        self._init_ui(is_success, mode_name, elapsed_ms, error_msg)

    def _init_ui(self, is_success: bool, mode_name: str, elapsed_ms: int, error_msg: str):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # 1. 顶部 Header
        header = QHBoxLayout()
        lbl_title = QLabel("Manggo 通道测试诊断", self)
        lbl_title.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        lbl_title.setStyleSheet(f"color: {theme.ACCENT};")
        header.addWidget(lbl_title)

        header.addStretch()

        # 状态小胶囊
        lbl_badge = QLabel(f"● 连通正常 ({elapsed_ms}ms)" if is_success else "● 连接异常", self)
        if is_success:
            lbl_badge.setStyleSheet(theme.badge_stylesheet(True))
        else:
            lbl_badge.setStyleSheet(theme.badge_stylesheet(False))
        header.addWidget(lbl_badge)
        root.addLayout(header)

        # 通道模式与指标条
        metrics_bar = QFrame(self)
        metrics_bar.setStyleSheet(f"background: {theme.SURFACE_GRAY}; border-radius: 8px; padding: 4px 12px;")
        m_layout = QHBoxLayout(metrics_bar)
        m_layout.setContentsMargins(8, 6, 8, 6)

        lbl_mode = QLabel(f"🌐 激活通道: {mode_name}", metrics_bar)
        lbl_mode.setStyleSheet(f"color: {theme.TEXT_SECONDARY}; font-size: 12px; font-weight: 500;")
        m_layout.addWidget(lbl_mode)

        m_layout.addStretch()

        lbl_speed = QLabel(f"⏱️ 耗时: {elapsed_ms} ms" if is_success else "❌ 请求失败", metrics_bar)
        lbl_speed.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        m_layout.addWidget(lbl_speed)
        root.addWidget(metrics_bar)

        if is_success:
            # 2. 原文卡片
            card_src = QFrame(self)
            card_src.setStyleSheet(f"background: {theme.SURFACE}; border: 1px solid {theme.BORDER}; border-radius: 10px; padding: 10px;")
            cs_layout = QVBoxLayout(card_src)
            cs_layout.setSpacing(6)

            h_src_top = QHBoxLayout()
            lbl_src_tag = QLabel("🇨🇳 原文 (中文)", card_src)
            lbl_src_tag.setStyleSheet(f"color: {theme.TEXT_GRAY600}; font-size: 11px; font-weight: bold;")
            h_src_top.addWidget(lbl_src_tag)
            h_src_top.addStretch()

            btn_src_tts = QPushButton("朗读", card_src)
            btn_src_tts.setProperty("class", "SecondaryBtn")
            btn_src_tts.clicked.connect(lambda: tts_player.speak(self.source_text))
            h_src_top.addWidget(btn_src_tts)

            btn_src_copy = QPushButton("复制", card_src)
            btn_src_copy.setProperty("class", "SecondaryBtn")
            btn_src_copy.clicked.connect(lambda: pyperclip.copy(self.source_text))
            h_src_top.addWidget(btn_src_copy)
            cs_layout.addLayout(h_src_top)

            txt_src = QTextEdit(card_src)
            txt_src.setPlainText(self.source_text)
            txt_src.setReadOnly(True)
            txt_src.setFixedHeight(65)
            txt_src.setStyleSheet(f"background: {theme.SURFACE_MUTED}; border: 1px solid {theme.BORDER}; border-radius: 6px; padding: 6px; font-size: 12px; color: {theme.TEXT_PRIMARY};")
            cs_layout.addWidget(txt_src)
            root.addWidget(card_src)

            # 3. 译文卡片
            card_tgt = QFrame(self)
            card_tgt.setStyleSheet(f"background: {theme.SURFACE}; border: 1px solid {theme.ACCENT_SOFT_BORDER}; border-radius: 10px; padding: 10px;")
            ct_layout = QVBoxLayout(card_tgt)
            ct_layout.setSpacing(6)

            h_tgt_top = QHBoxLayout()
            lbl_tgt_tag = QLabel("🇬🇧 译文 (English)", card_tgt)
            lbl_tgt_tag.setStyleSheet(f"color: {theme.ACCENT}; font-size: 11px; font-weight: bold;")
            h_tgt_top.addWidget(lbl_tgt_tag)
            h_tgt_top.addStretch()

            btn_tgt_tts = QPushButton("朗读", card_tgt)
            btn_tgt_tts.setProperty("class", "SecondaryBtn")
            btn_tgt_tts.clicked.connect(lambda: tts_player.speak(self.target_text))
            h_tgt_top.addWidget(btn_tgt_tts)

            btn_tgt_copy = QPushButton("复制译文", card_tgt)
            btn_tgt_copy.setProperty("class", "SecondaryBtn")
            btn_tgt_copy.clicked.connect(lambda: pyperclip.copy(self.target_text))
            h_tgt_top.addWidget(btn_tgt_copy)
            ct_layout.addLayout(h_tgt_top)

            txt_tgt = QTextEdit(card_tgt)
            txt_tgt.setPlainText(self.target_text)
            txt_tgt.setReadOnly(True)
            txt_tgt.setFixedHeight(75)
            txt_tgt.setStyleSheet(f"background: {theme.ACCENT_BG}; border: 1.5px solid {theme.ACCENT}; border-radius: 6px; padding: 6px; font-size: 13px; font-weight: 500; color: {theme.TEXT};")
            ct_layout.addWidget(txt_tgt)
            root.addWidget(card_tgt)
        else:
            # 异常详情卡片
            card_err = QFrame(self)
            card_err.setStyleSheet(f"background: {theme.ERROR_BG_LIGHT}; border: 1.5px solid {theme.ERROR_BORDER}; border-radius: 10px; padding: 12px;")
            ce_layout = QVBoxLayout(card_err)
            ce_layout.setSpacing(8)

            lbl_err_title = QLabel("⚠️ 通道异常报错信息", card_err)
            lbl_err_title.setStyleSheet(f"color: {theme.ERROR_DARK}; font-weight: bold; font-size: 13px;")
            ce_layout.addWidget(lbl_err_title)

            txt_err = QTextEdit(card_err)
            txt_err.setPlainText(error_msg)
            txt_err.setReadOnly(True)
            txt_err.setFixedHeight(90)
            txt_err.setStyleSheet(f"background: {theme.SURFACE}; border: 1px solid {theme.ERROR_BORDER}; border-radius: 6px; padding: 6px; font-size: 11px; color: {theme.ERROR_TEXT_DARK};")
            ce_layout.addWidget(txt_err)

            lbl_err_hint = QLabel("排查建议：\n1. 若为大模型 Pro 通道，请确认 API Key 是否有效且账户有余额；\n2. 检查 Base URL 是否正确（官方 OpenAI/DeepSeek 需包含 /v1）；\n3. 确认网络连接或代理设置正常。", card_err)
            lbl_err_hint.setStyleSheet(f"color: {theme.ERROR_HINT_DARK}; font-size: 11px; line-height: 1.4;")
            ce_layout.addWidget(lbl_err_hint)
            root.addWidget(card_err)

        # 4. 底部操作栏
        footer = QHBoxLayout()
        _selection_hk = _display_hotkey(DEFAULT_HOTKEYS["selection"])
        lbl_foot_info = QLabel(
            f"通道就绪后，可在任意界面随时使用 3 次空格就地转译或 {_selection_hk} 划词翻译。"
            if is_success else "请修改参数后再次测试。", self)
        lbl_foot_info.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-size: 11px;")
        footer.addWidget(lbl_foot_info)

        footer.addStretch()

        if is_success:
            btn_copy_all = QPushButton("复制结果", self)
            btn_copy_all.setProperty("class", "SecondaryBtn")
            btn_copy_all.clicked.connect(lambda: pyperclip.copy(self.target_text))
            footer.addWidget(btn_copy_all)

        btn_confirm = QPushButton("确定", self)
        btn_confirm.setProperty("class", "PrimaryBtn")
        btn_confirm.setFixedWidth(80)
        btn_confirm.clicked.connect(self.accept)
        footer.addWidget(btn_confirm)
        root.addLayout(footer)


def _create_label(text: str, css_class: str = "", parent=None) -> QLabel:
    lbl = QLabel(text, parent)
    if css_class:
        lbl.setProperty("class", css_class)
    return lbl


def setup_modern_combobox(combo: QComboBox):
    """消除 QComboBox 在 Windows 上的黑色边框与暗黑容器背景，呈现柔和纯白现代弹层"""
    lv = QListView(combo)
    lv.setFrameShape(QFrame.NoFrame)
    lv.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    combo.setView(lv)
    popup = combo.view().window()
    if popup:
        popup.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        popup.setAttribute(Qt.WA_TranslucentBackground)


def _qt_key_name(key: int):
    """把 Qt 按键码转成热键主键名；不支持的键返回 None。"""
    if 0x41 <= key <= 0x5A or 0x30 <= key <= 0x39:
        return chr(key)
    if key == 0x20:
        return "Space"
    if 0x01000030 <= key <= 0x0100003B:  # F1-F12
        return f"F{key - 0x01000030 + 1}"
    return None


class ClickableLabel(QLabel):
    """可点的徽章：点按即进入热键编辑（仅 Windows 下创建）。"""
    clicked = Signal()

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class HotkeyEdit(QLineEdit):
    """热键编辑框：按键实时反填组合键，Enter 确认，Esc 取消，失焦取消。

    这里不调用父类 keyPressEvent，所以按键不会落成文本；
    修饰键单独按下时忽略，等主键；自动重复忽略。
    """
    confirmed = Signal()
    cancelled = Signal()
    invalid = Signal(str)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.confirmed.emit()
            return
        if key == Qt.Key.Key_Escape:
            self.cancelled.emit()
            return
        if event.isAutoRepeat():
            return
        if key in (Qt.Key.Key_Alt, Qt.Key.Key_Control, Qt.Key.Key_Shift,
                   Qt.Key.Key_Meta, Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock):
            return
        mods = []
        m = event.modifiers()
        if m & Qt.KeyboardModifier.ControlModifier:
            mods.append("Ctrl")
        if m & Qt.KeyboardModifier.AltModifier:
            mods.append("Alt")
        if m & Qt.KeyboardModifier.ShiftModifier:
            mods.append("Shift")
        if IS_MAC and m & Qt.KeyboardModifier.MetaModifier:
            mods.append("Cmd")
        main = _qt_key_name(key)
        if main is None:
            self.invalid.emit("该按键不支持作为热键主键，请用字母、数字、F1-F12 或 Space。")
            return
        if not mods:
            hint = (
                "请带上 ⌘ Command / ⌥ Option / ⇧ Shift / ⌃ Control 再按一次（单独按键不能做全局热键）。"
                if IS_MAC else
                "请带上 Alt / Ctrl / Shift 再按一次（单独按键不能做全局热键）。"
            )
            self.invalid.emit(hint)
            return
        combo = "+".join(mods + [main])
        if IS_MAC and is_reserved_mac_hotkey(combo):
            self.invalid.emit(f"“{combo}”是 macOS 系统保留快捷键，会与系统冲突，请换一个。")
            return
        parsed = parse_hotkey(combo, allow_cmd=IS_MAC)
        if parsed is None:
            self.invalid.emit(f"组合键“{combo}”无效，请换一个。")
            return
        self.setText(parsed[2])

    def focusOutEvent(self, event):
        # 失焦 = 放弃本次修改；Enter 确认后收起编辑态也会触发一次，
        # 但那时 _editing_action 已清零，父类的取消处理直接返回。
        self.cancelled.emit()
        super().focusOutEvent(event)


def _checked_indicator_stylesheet() -> str:
    """选中态 √ 图片规则：白 √（assets/check_white.png）画在橙底上。

    打包版走 _MEIPASS/assets，源码运行走仓库根目录 assets；spec 已把整个
    assets 目录打进包，无需额外 datas。注意：指示器一旦被样式接管就不再画
    原生 √，这张图必须能加载，否则选中态仍是纯橙方块。
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # Qt 样式表的 image: url() 不解析 file://，必须用裸路径；加引号防空格
    #（如 Program Files），反斜杠统一成正斜杠。
    path = os.path.join(base, "assets", "check_white.png").replace("\\", "/")
    return f"""
QCheckBox::indicator:checked {{
    image: url("{path}");
}}
"""


def _combo_arrow_stylesheet() -> str:
    """下拉箭头图片规则：QComboBox 一旦被样式表接管（::drop-down 写了
    规则），Qt 就不再画默认 ▼，必须显式给 ::down-arrow 配图，否则
    字段右侧只有一块空白（离屏复现已证实）。路径解析与 √ 规则同款：
    打包版 _MEIPASS/assets，源码版仓库根 assets；spec 已打包整个 assets。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "assets", "chevron_down.png").replace("\\", "/")
    return f"""
QComboBox::down-arrow {{
    image: url("{path}");
    width: 14px;
    height: 14px;
}}
"""


# ============================================================================
# T03 · 6 页切页常量与导航组件
# ============================================================================

_WINDOW_TITLE = "偏好设置 · Manggo Pro Preferences"

# 6 页 → section key 列表的 OR 映射（与下方 _NAV_ITEMS 的 6 个导航项
# **一一对应，页数量与索引不变**，见架构 D-18）。波 1（T01）只往现有页
# 里追加 glossary / privacy / models / learning 四个 section key，
# 同步登记在 core/settings_search.py::SECTION_KEYWORDS。
PAGE_SEARCH_KEYS: list[list[str]] = [
    ["general"],                                           # 0 常规偏好（外观主题 / 开机启动）
    ["hotkeys", "trigger"],                                # 1 快捷键管理（含触发特性）
    ["engine", "glossary"],                                # 2 AI 翻译通道（术语 / 缓存 / 流式）
    ["about", "hotkeys", "models", "privacy", "learning"], # 3 截图 & OCR（模型 / 隐私 / 学习）
    ["hotkeys", "about", "learning"],                      # 4 语音听写输入（语速 / 朗读 / 复习）
    ["about", "engine"],                                   # 5 关于与在线更新
]

_NAV_ITEMS: list[tuple[str, str, str, str]] = [
    ("sliders", "常规偏好", "开机启动 · 外观主题", theme.SECONDARY),
    ("keyboard", "快捷键管理", "3 连空格 · 全局热键", theme.SECONDARY),
    ("sparkle", "翻译通道", "DeepSeek · 通义 · 本地", theme.SECONDARY),
    ("frame", "截图与 OCR", "RapidOCR 本地离线引擎", theme.SECONDARY),
    ("mic", "语音听写", f'{_display_hotkey(DEFAULT_HOTKEYS["voice"])} 系统语音输入', theme.SECONDARY),
    ("info", "关于与更新", "SHA256 校验 · 在线更新", theme.SECONDARY),
]

_PROVIDERS: list[tuple[str, str, str, str, str]] = [
    ("DeepSeek V3 / R1", "高性价比，中文润色自然", "186 ms",
     "deepseek", "DeepSeek (官方)"),
    ("通义千问 (Qwen-Max)", "国内直连稳定，响应迅速", "145 ms",
     "qwen", "通义千问 (DashScope)"),
    ("本地 Ollama", "本地离线运行，数据不出设备", "12 ms",
     "ollama", "本地 Ollama (Qwen2.5)"),
    ("DeepSeek-R1 推理版", "深度推理，复杂长句翻译更稳", "—",
     "deepseek", "DeepSeek-R1 (推理版)"),
    ("OpenAI GPT-4o", "多语言均衡，长文质量稳定", "410 ms",
     "openai", "OpenAI (GPT-4o-mini)"),
]


class _HScrollArea(QScrollArea):
    """横向卡片滑动条：竖向滚轮转成横向滚动（触控板左右滑原样处理）。"""

    def wheelEvent(self, event):  # noqa: N802
        if event.angleDelta().x() == 0 and event.angleDelta().y() != 0:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - event.angleDelta().y())
            event.accept()
        else:
            super().wheelEvent(event)


class NavItemWidget(QWidget):
    """左侧导航的双行项：彩色线性图标 + 主标题 + 灰色副标题。

    ``QListWidget.setItemWidget()`` 后 ``::item:selected`` 的 QSS 不作用于
    itemWidget，选中态必须由本类 ``set_selected()`` 用属性选择器 + polish
    自绘（QSS 见 ``theme.build_settings_stylesheet`` 的
    ``QWidget#NavItemWidget[selected="true"]``）。
    """

    def __init__(self, icon_kind: str, title: str, subtitle: str,
                 icon_color: str, parent=None):
        super().__init__(parent)
        self.setObjectName("NavItemWidget")
        self.setProperty("selected", "false")
        self._icon_kind = icon_kind
        self._icon_color = icon_color
        self._selected = False

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 6, 8, 6)
        root.setSpacing(10)

        self._icon_box = QFrame(self)
        self._icon_box.setObjectName("NavItemIconBox")
        self._icon_box.setFixedSize(28, 28)
        ib_l = QHBoxLayout(self._icon_box)
        ib_l.setContentsMargins(0, 0, 0, 0)
        ib_l.setAlignment(Qt.AlignCenter)

        self._icon = QLabel(self._icon_box)
        self._icon.setObjectName("NavItemIcon")
        self._icon.setFixedSize(16, 16)
        self._icon.setScaledContents(True)
        ib_l.addWidget(self._icon)
        root.addWidget(self._icon_box, 0, Qt.AlignVCenter)

        text_box = QWidget(self)
        text_box.setObjectName("NavItemText")
        t_layout = QVBoxLayout(text_box)
        t_layout.setContentsMargins(0, 0, 0, 0)
        t_layout.setSpacing(1)

        self._title = QLabel(title, text_box)
        self._title.setObjectName("NavItemTitle")
        t_layout.addWidget(self._title)

        self._subtitle = QLabel(subtitle, text_box)
        self._subtitle.setObjectName("NavItemSubtitle")
        t_layout.addWidget(self._subtitle)

        root.addWidget(text_box, 1)
        self.apply_mode(theme.current_mode())

    # ------------------------------------------------------------------
    # 选中态 / 主题
    # ------------------------------------------------------------------
    def set_selected(self, on: bool) -> None:
        """设置选中态：统一静默中性表面抬升，仅当前激活图标取品牌强调色。"""
        self._selected = bool(on)
        self.setProperty("selected", "true" if self._selected else "false")
        P = theme.PALETTES.get(theme.current_mode(), theme.PALETTES["light"])
        color = P["ink"] if self._selected else P["secondary"]
        weight = 600 if self._selected else 500
        self._title.setStyleSheet(
            f"color: {color}; font-size: {theme.FS_HEAD}px; "
            f"font-weight: {weight}; background: transparent;"
        )
        icon_color = P["brand_green"] if self._selected else P["secondary"]
        self._icon.setPixmap(
            icons.create_line_icon(self._icon_kind, icon_color, 16)
            .pixmap(QSize(16, 16))
        )
        self.style().polish(self)

    def apply_mode(self, mode: str) -> None:
        """主题切换时刷新行内字色与统一单色线性图标（无彩色糖果方框）。"""
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        self._subtitle.setStyleSheet(
            f"color: {P['muted']}; font-size: {theme.FS_BADGE}px; "
            "background: transparent;"
        )
        self._icon_box.setStyleSheet("background: transparent; border: none;")
        icon_color = P["brand_green"] if self._selected else P["secondary"]
        self._icon.setPixmap(
            icons.create_line_icon(self._icon_kind, icon_color, 16)
            .pixmap(QSize(16, 16))
        )
        self.set_selected(self._selected)


class SettingsWindow(QWidget):
    config_changed = Signal(dict)
    open_main_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        if IS_MAC:
            # macOS：工具窗不需要全屏；全屏后原生标题栏隐藏，用户会觉得
            # “关不掉”（须悬停顶部或 Ctrl+Cmd+F 退出），故直接去掉全屏按钮。
            self.setWindowFlags(self.windowFlags() & ~Qt.WindowFullscreenButtonHint)
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
        self.setWindowTitle(_WINDOW_TITLE)
        self.setObjectName("SettingsWindow")
        self.resize(1120, 780)
        self.setMinimumWidth(900)
        self._mode = theme.current_mode()
        self.setStyleSheet(self._build_stylesheet(self._mode))

        self.config = load_config()
        # 后台翻译线程持有列表（见 ui/translate_worker.start_translate）。
        self._translate_workers = []
        # _load_values 期间的控件赋值不算“未保存更改”。
        self._loading = True

        # 展示层状态（不进 config、不 emit config_changed）。
        self._theme_ui_ready = False
        self._provider_cards: list[QFrame] = []
        self._nav_item_widgets: list[NavItemWidget] = []

        self.title_bar = CustomTitleBar(
            self, _WINDOW_TITLE,
            status_text="",
            dark=(self._mode == "dark"),
            window=self,
        )

        self._init_ui()
        self._load_values()
        self._loading = False
        self._theme_ui_ready = True

        theme.register_theme_window(self)
        theme.enable_window_shadow(self)

        # 在线更新状态（静默备包流程，见 _handle_release 起的方法组）。
        self._update_worker = None
        self._pending_version = ""
        self._prepared_meta = None
        # 开机静默检查一次：查到新版就后台备包，备好才弹窗。
        # 源码运行不查——那是开发环境，更新弹窗只会添乱。
        if get_channel() != "源码运行":
            QTimer.singleShot(6000, self._auto_check_update)

    # ------------------------------------------------------------------
    # 样式：公共骨架 + 本窗口独有 objectName 规则（浅深同源）
    # ------------------------------------------------------------------
    @staticmethod
    def _extra_stylesheet(mode: str) -> str:
        """设置窗口独有的 objectName 限定规则。

        所有容器 border / padding 都由 objectName 选择器限定，绝不裸写，
        避免漏给子控件（施工图 §6.6）。浅深用同一骨架 + PALETTES 注入。
        """
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        return f"""
QWidget#NavPaneHeader {{ background: transparent; border: none; }}
QLabel#NavVersion {{
    color: {P['secondary']};
    background-color: {P['surface_muted']};
    border: 1px solid {P['border']};
    border-radius: 10px;
    padding: 0px 8px;
    font-size: 11px;
    font-weight: 500;
}}
QFrame#NavHeaderDivider {{
    background-color: {P['border']};
    min-height: {theme.HAIRLINE_WIDTH}px;
    max-height: {theme.HAIRLINE_WIDTH}px;
}}
QWidget#NavItemText {{ background: transparent; border: none; }}
QLabel#NavItemIcon {{ background: transparent; border: none; }}
QFrame#GeneralCard, QFrame#ConnCard, QFrame#AboutCard,
QFrame#PlaceholderCard, QFrame#HotkeyCard, QFrame#TriggerCard,
QWidget#AdvancedPane {{
    background-color: transparent;
    border: none;
}}
QScrollArea#ProviderScroll {{ background: transparent; border: none; }}
QScrollArea#ProviderScroll QWidget#ProviderScrollContent {{ background: transparent; }}
QScrollArea#ProviderScroll QScrollBar:horizontal {{
    height: 8px;
    background: {P['surface_muted']};
    border-radius: 4px;
    /* 上边距拉开与卡片的竖向间隙；左右内缩，不让轨道贴到卡片边缘 */
    margin: 8px 6px 2px 6px;
}}
QScrollArea#ProviderScroll QScrollBar::handle:horizontal {{
    background: {theme.SECONDARY};
    border-radius: 4px;
    min-width: 40px;
}}
QScrollArea#ProviderScroll QScrollBar::add-page:horizontal,
QScrollArea#ProviderScroll QScrollBar::sub-page:horizontal {{
    background: transparent;
}}
QFrame#GeneralCard, QFrame#ConnCard, QFrame#AboutCard,
QFrame#PlaceholderCard, QFrame#HotkeyCard, QFrame#TriggerCard {{
    background-color: {P['card_bg']};
    border: {theme.HAIRLINE_WIDTH}px solid {P['card_border']};
    border-radius: {theme.RADIUS_CARD}px;
}}
QScrollArea#CardList {{
    background-color: {P['surface']};
    border: none;
}}
QScrollArea#CardList > QWidget > QWidget, QWidget#SettingsPageContent {{
    background-color: {P['surface']};
    border: none;
}}
QWidget#SettingsBody, QWidget#SettingsStack {{
    background-color: {P['surface']};
    border: none;
}}
QFrame#NotesBlock {{
    background-color: {P['surface_muted']};
    border-radius: {theme.RADIUS_INPUT}px;
}}
QLabel#WarnHint {{
    background-color: {theme.WARM_ACCENT_SOFT_BG};
    color: {theme.WARM_ACCENT};
    border: 1px solid {theme.WARM_ACCENT_BORDER};
    border-radius: {theme.RADIUS_BTN}px;
    padding: 4px {theme.SPACE_CTRL}px;
    font-size: {theme.FS_BADGE}px;
    font-weight: 600;
}}
QPushButton#AdvancedToggle {{
    background: transparent;
    border: none;
    color: {P['brand_green']};
    font-size: {theme.FS_AUX}px;
    font-weight: 600;
    text-align: left;
    padding: 6px 2px;
}}
QPushButton#AdvancedToggle:hover {{
    color: {P['brand_green_deep']};
    text-decoration: underline;
}}
QLabel#VersionLine {{
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QLabel#ShaHint {{
    color: {P['secondary']};
    font-size: {theme.FS_BADGE}px;
    background: transparent;
}}
QLabel#UpdateTitle {{
    color: {P['ink']};
    font-size: {theme.FS_TITLE}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#FieldTitle {{
    color: {P['ink']};
    font-size: {theme.FS_HEAD}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#FieldDesc, QLabel#RowDesc {{
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QLabel#HotkeyName {{
    color: {P['ink']};
    font-size: {theme.FS_HEAD}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#HotkeyBadge {{
    background-color: {P['kbd_bg']};
    border: 1px solid {P['kbd_border']};
    color: {P['secondary']};
    font-weight: 500;
    padding: 3px 9px;
    border-radius: {theme.RADIUS_KBD}px;
    font-size: {theme.FS_BADGE}px;
    font-family: {theme.FONT_MONO};
}}
QLabel#HotkeyHint {{
    color: {P['brand_green']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QLabel#AboutNote, QLabel#StatusKey {{
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
    background: transparent;
}}
QLabel#StatusVal {{
    color: {P['brand_green_deep']};
    font-size: {theme.FS_AUX}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#AppName {{
    color: {P['brand_green']};
    font-size: {theme.FS_TITLE}px;
    font-weight: 700;
    background: transparent;
}}
"""

    def _build_stylesheet(self, mode: str) -> str:
        """设置窗口样式表：公共骨架 + 独有规则 + 勾选框/下拉箭头 + 箭头兜底。"""
        return (
            theme.build_settings_stylesheet(mode)
            + self._extra_stylesheet(mode)
            + _checked_indicator_stylesheet()
            + _combo_arrow_stylesheet()
            + theme.combo_arrow_stylesheet()
        )

    # ------------------------------------------------------------------
    # 布局：CustomTitleBar + NavPane + QStackedWidget(6 页) + Footer
    # ------------------------------------------------------------------
    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(1, 1, 1, 1)
        root_layout.setSpacing(0)
        # 第 0 行：自绘标题栏（无边框窗口的拖拽 / 最小化 / 关闭）。
        root_layout.addWidget(self.title_bar, 0)

        body = QWidget(self)
        body.setObjectName("SettingsBody")
        b_layout = QHBoxLayout(body)
        b_layout.setContentsMargins(0, 0, 0, 0)
        b_layout.setSpacing(0)

        nav_pane = self._build_nav_pane(body)
        b_layout.addWidget(nav_pane)

        self.stack = QStackedWidget(body)
        self.stack.setObjectName("SettingsStack")
        b_layout.addWidget(self.stack, 1)

        # 6 页：每页用 QScrollArea 包裹一个内容 QWidget。
        builders = [
            ("general", self._build_general_tab),
            ("hotkeys", self._build_hotkeys_page),
            ("engine", self._build_engine_tab),
            ("ocr", self._build_ocr_tab),
            ("voice", self._build_voice_tab),
            ("about", self._build_about_tab),
        ]
        self._sections = []
        for index, (page_key, builder) in enumerate(builders):
            scroll = QScrollArea()
            scroll.setObjectName("CardList")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            content = builder()
            content.setObjectName("SettingsPageContent")
            scroll.setWidget(content)
            self.stack.addWidget(scroll)
            keys = PAGE_SEARCH_KEYS[index]
            nav_item = self._nav_item_widgets[index]
            self._sections.append((page_key, keys, scroll, nav_item))

        self._no_result = QLabel("没有找到相关设置，换个词试试。")
        self._no_result.setObjectName("NoResultHint")
        self._no_result.setStyleSheet(
            f"color: {theme.WARM_GRAY}; font-size: {theme.FS_BADGE}px; "
            "background: transparent; padding: 8px 12px;"
        )
        self._no_result.setWordWrap(True)
        self._no_result.setVisible(False)
        nav_pane.layout().addWidget(self._no_result)

        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        # QStackedWidget 切页后不再需要「滚动锚点反向高亮」：连接已删除，
        # _on_scroll_changed 保留空壳以免历史接线误接。
        self._navigating = False
        self.nav_list.setCurrentRow(0)
        self.stack.setCurrentIndex(0)
        self._sync_nav_selection(0)

        root_layout.addWidget(body, 1)

        # 底部操作栏：主按钮 PrimaryBtn 已随 token 自动变绿。
        footer = QFrame(self)
        footer.setFixedHeight(64)
        footer.setObjectName("SettingsFooter")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(24, 0, 24, 0)
        f_layout.setSpacing(12)

        self.lbl_status = QLabel("", footer)
        self.lbl_status.setStyleSheet(f"color: {theme.BRAND_GREEN_DEEP}; font-size: 12.5px; font-weight: 600;")
        f_layout.addWidget(self.lbl_status)

        f_layout.addStretch()

        self.lbl_dirty = QLabel("● 有未保存更改", footer)
        self.lbl_dirty.setStyleSheet(
            f"background-color: rgba(234, 88, 12, 0.12); color: {theme.WARM_ACCENT}; "
            f"border: 1px solid rgba(234, 88, 12, 0.25); border-radius: 11px; "
            f"padding: 2px 10px; font-size: 11.5px; font-weight: 600;"
        )
        self.lbl_dirty.setVisible(False)
        f_layout.addWidget(self.lbl_dirty)

        self.btn_test = QPushButton("测试当前翻译", footer)
        self.btn_test.setProperty("class", "SecondaryBtn")
        self.btn_test.setCursor(Qt.PointingHandCursor)
        self.btn_test.clicked.connect(self._test_translation)
        f_layout.addWidget(self.btn_test)

        self.btn_save = QPushButton("保存并应用", footer)
        self.btn_save.setProperty("class", "PrimaryBtn")
        self.btn_save.setCursor(Qt.PointingHandCursor)
        self.btn_save.clicked.connect(self._save_and_apply)
        f_layout.addWidget(self.btn_save)

        root_layout.addWidget(footer)
        self._connect_dirty_signals()

    def _build_nav_pane(self, parent: QWidget) -> QWidget:
        """左侧导航：头部「系统偏好配置 / V1.2」+ 6 项 NavItemWidget。"""
        nav_pane = QWidget(parent)
        nav_pane.setObjectName("NavPane")
        nav_pane.setFixedWidth(230)
        layout = QVBoxLayout(nav_pane)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(nav_pane)
        header.setObjectName("NavPaneHeader")
        header.setFixedHeight(52)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(20, 0, 20, 0)
        lbl_head = QLabel("系统偏好配置", header)
        lbl_head.setProperty("class", "SectionHead")
        h_layout.addWidget(lbl_head, 0, Qt.AlignVCenter)
        h_layout.addStretch(1)
        lbl_ver = QLabel(f"v{get_version()}", header)
        lbl_ver.setObjectName("NavVersion")
        lbl_ver.setFixedHeight(20)
        h_layout.addWidget(lbl_ver, 0, Qt.AlignVCenter)
        layout.addWidget(header)

        divider = QFrame(nav_pane)
        divider.setObjectName("NavHeaderDivider")
        divider.setFixedHeight(theme.HAIRLINE_WIDTH)
        layout.addWidget(divider)

        self.nav_list = QListWidget(nav_pane)
        self.nav_list.setObjectName("NavList")
        self.nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav_list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for icon_kind, title, subtitle, color in _NAV_ITEMS:
            item = QListWidgetItem()
            item.setSizeHint(QSize(206, 56))
            self.nav_list.addItem(item)
            widget = NavItemWidget(icon_kind, title, subtitle, color)
            self.nav_list.setItemWidget(item, widget)
            self._nav_item_widgets.append(widget)
        layout.addWidget(self.nav_list, 1)
        return nav_pane

    def _on_nav_changed(self, idx: int):
        """点左侧导航：切换 QStackedWidget 页 + 同步选中态。"""
        # 6 页和导航项都建好后才会触发；构造期的提前触发先放行。
        if not hasattr(self, "stack") or not hasattr(self, "_nav_item_widgets"):
            return
        if idx < 0 or idx >= self.stack.count():
            return
        self.stack.setCurrentIndex(idx)
        self._sync_nav_selection(idx)

    def _on_scroll_changed(self, value: int):
        """6 页切页模型下不再需要滚动锚点反向高亮；保留空壳。"""
        return

    def _sync_nav_selection(self, idx: int) -> None:
        """遍历 6 个 itemWidget，用 set_selected() 自绘选中态。"""
        for i, widget in enumerate(getattr(self, "_nav_item_widgets", [])):
            widget.set_selected(i == idx)

    def _apply_search(self, text: str):
        """6 页各映射到原 4 个 section key，命中取 OR；过滤导航项并切到首个命中页。"""
        visible_count = 0
        first_hit = -1
        for i, (_page_key, keys, _page, _nav_item) in enumerate(self._sections):
            visible = any(section_matches(k, text) for k in keys)
            self.nav_list.item(i).setHidden(not visible)
            if visible:
                visible_count += 1
                if first_hit < 0:
                    first_hit = i
        self._no_result.setVisible(bool(text.strip()) and visible_count == 0)
        if first_hit >= 0 and text.strip():
            self.nav_list.setCurrentRow(first_hit)

    def _mark_dirty(self):
        if not getattr(self, "_loading", False):
            self.lbl_dirty.setVisible(True)

    def _connect_dirty_signals(self):
        """值一改就亮底部“有未保存更改”；保存成功后熄灭。"""
        self.chk_triple_space.toggled.connect(lambda _: self._mark_dirty())
        self.slider_interval.valueChanged.connect(lambda _: self._mark_dirty())
        self.spn_interval.valueChanged.connect(lambda _: self._mark_dirty())
        self.cmb_engine.currentIndexChanged.connect(lambda _: self._mark_dirty())
        self.cmb_preset.currentIndexChanged.connect(lambda _: self._mark_dirty())
        self.cmb_prompt_tpl.currentIndexChanged.connect(lambda _: self._mark_dirty())
        self.txt_url.textChanged.connect(lambda _: self._mark_dirty())
        self.txt_key.textChanged.connect(lambda _: self._mark_dirty())
        self.txt_model.textChanged.connect(lambda _: self._mark_dirty())
        self.txt_prompt.textChanged.connect(lambda: self._mark_dirty())
        if hasattr(self, "chk_auto_start"):
            self.chk_auto_start.toggled.connect(lambda _: self._mark_dirty())

    def _set_update_dot(self, visible: bool):
        """关于项右上角的琥珀小圆点：只在检查到新版后出现，
        平时不亮——不做开机自动检查时，不知道有没有新版就不能无故亮点。"""
        item = self.nav_list.item(5)
        if visible:
            pixmap = QPixmap(16, 16)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor(theme.ACCENT))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(4, 4, 8, 8)
            painter.end()
            item.setIcon(QIcon(pixmap))
        else:
            item.setIcon(QIcon())

    # ------------------------------------------------------------------
    # 主题 / 应用状态回调（由 theme.apply_theme 遍历注册表触发）
    # ------------------------------------------------------------------
    def on_theme_changed(self, mode: str) -> None:
        """重设样式表 + 标题栏 + 导航项行内字色/图标 + polish。"""
        resolved = mode if mode in theme.PALETTES else "light"
        self._mode = resolved
        self.setStyleSheet(self._build_stylesheet(resolved))
        self.title_bar.set_dark(resolved == "dark")
        for widget in getattr(self, "_nav_item_widgets", []):
            widget.apply_mode(resolved)
        self._apply_inline_theme(resolved)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isMaximized():
            painter = QPainter(self)
            border_color = theme.window_border_color(getattr(self, "_mode", "light"))
            painter.setPen(border_color)
            painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

    def _apply_inline_theme(self, mode: str) -> None:
        """刷新窗口内少量行内样式的文字颜色（浅深都要可读）。"""
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        for label in getattr(self, "_inline_desc_labels", []):
            label.setStyleSheet(
                f"color: {P['secondary']}; font-size: {theme.FS_AUX}px; "
                "background: transparent;"
            )
        for label in getattr(self, "_inline_title_labels", []):
            label.setStyleSheet(
                f"color: {P['ink']}; font-size: {theme.FS_HEAD}px; "
                "font-weight: 600; background: transparent;"
            )

    def on_app_state_changed(self) -> None:
        """应用状态变化回调：引擎名由托盘转存后刷新标题栏状态胶囊。"""
        self.title_bar.refresh_status()

    def _on_theme_selected(self, mode: str) -> None:
        """主题三选：纯展示层，只调 apply_theme。不写 config、不 emit 业务信号。"""
        if not self._theme_ui_ready:
            return
        if mode == "system":
            resolved = "dark" if theme.system_prefers_dark() else "light"
        else:
            resolved = mode if mode in theme.PALETTES else "light"
        theme.apply_theme(resolved)

    # ------------------------------------------------------------------
    # 服务商卡 ↔ 既有取值链路（不破坏 _gather_config / _load_values）
    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        """服务商卡的点击：Qt 无 QFrame.clicked，用事件过滤器接。"""
        if event.type() == QEvent.Type.MouseButtonRelease:
            key = str(obj.property("preset_key") or "")
            if key:
                self._on_provider_selected(key)
                return True
        return super().eventFilter(obj, event)

    def _on_provider_selected(self, preset_key: str) -> None:
        """点卡片 → 反查 cmb_preset 索引 → 触发既有 _apply_preset() 填字段。"""
        idx = self.cmb_preset.findText(preset_key)
        if idx >= 0:
            self.cmb_preset.setCurrentIndex(idx)
            # 已是当前项时 setCurrentIndex 不发信号，手动补一次填值（幂等）。
            self._apply_preset(idx)
        # 点击大模型预设卡片，自动切换至大模型 Pro 通道模式并标记变动
        self.cmb_engine.setCurrentIndex(1)
        self._sync_provider_cards(preset_key)
        self._mark_dirty()

    def _sync_provider_cards(self, forced_key: str = "") -> None:
        """只读反推选中卡：默认按稿面选中第一张 DeepSeek 卡。"""
        key = forced_key or self.cmb_preset.currentText()
        if key not in PRESETS:
            key = "DeepSeek (官方)"
        for card in getattr(self, "_provider_cards", []):
            on = (str(card.property("preset_key") or "") == key)
            card.setProperty("selected", "true" if on else "false")
            card.style().polish(card)

    # ------------------------------------------------------------------
    # page[0] 常规偏好：搜索 / 主工作台 / 外观主题 / 开机自启
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(24, 20, 24, 20)
        l.setSpacing(14)

        # 顶部搜索框与主工作台按钮：从 64px SettingsHeader 移入本页，
        # 实例与信号接线一字不改（PRD Q2 / 页 3 验收）。
        top_row = QHBoxLayout()
        self._search = QLineEdit(container)
        self._search.setProperty("class", "SearchBox")
        self._search.setPlaceholderText("搜索设置")
        self._search.textChanged.connect(self._apply_search)
        top_row.addWidget(self._search, 1)

        _workbench_hk = normalize_hotkeys(self.config.get("hotkeys"))["workbench"]
        self.btn_go_main = QPushButton(
            f"打开主工作台 ({_display_hotkey(_workbench_hk)})", container
        )
        self.btn_go_main.setProperty("class", "SecondaryBtn")
        self.btn_go_main.clicked.connect(self.open_main_requested.emit)
        top_row.addWidget(self.btn_go_main)
        l.addLayout(top_row)

        # 主题三选
        l.addWidget(make_section_bar("外观主题"))
        theme_card = QFrame(container)
        theme_card.setObjectName("GeneralCard")
        tc_layout = QVBoxLayout(theme_card)
        tc_layout.setContentsMargins(20, 16, 20, 16)
        tc_layout.setSpacing(10)

        lbl_theme_title = QLabel("界面配色", theme_card)
        lbl_theme_title.setProperty("class", "FieldLabel")
        tc_layout.addWidget(lbl_theme_title)

        radio_row = QHBoxLayout()
        radio_row.setSpacing(18)
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)
        for index, (label, mode) in enumerate(
            (("浅色", "light"), ("深色", "dark"), ("跟随系统", "system"))
        ):
            radio = QRadioButton(label, theme_card)
            radio.toggled.connect(
                lambda checked, m=mode: self._on_theme_selected(m) if checked else None
            )
            self._theme_group.addButton(radio, index)
            radio_row.addWidget(radio)
        radio_row.addStretch(1)
        tc_layout.addLayout(radio_row)

        lbl_theme_hint = QLabel(
            "切换仅在当前会话生效，重启后回到「跟随系统」。此设置不写入配置文件。",
            theme_card,
        )
        lbl_theme_hint.setObjectName("FieldDesc")
        lbl_theme_hint.setWordWrap(True)
        tc_layout.addWidget(lbl_theme_hint)
        self._inline_desc_labels = [lbl_theme_hint]
        self._inline_title_labels = []
        l.addWidget(theme_card)

        # 默认「跟随系统」：构造期不触发 apply_theme（_theme_ui_ready 守卫）。
        system_radio = self._theme_group.button(2)
        if system_radio is not None:
            system_radio.blockSignals(True)
            system_radio.setChecked(True)
            system_radio.blockSignals(False)

        # 开机启动
        l.addWidget(make_section_bar("开机启动"))
        sys_card = QFrame(container)
        sys_card.setObjectName("GeneralCard")
        sc_layout = QVBoxLayout(sys_card)
        sc_layout.setContentsMargins(20, 16, 20, 16)
        sc_layout.setSpacing(12)

        # 开机自启：Windows 任务计划（登录时静默提权，不走注册表 Run——
        # 打包版带 manifest，Run 会在每次开机时弹 UAC）；macOS 用
        # LaunchAgent、Linux 用 XDG 自启（都是用户级，不提权）。
        # 初始勾选状态由 _load_values 按实际状态回填，这里只建控件。
        from core.platform import IS_MAC as _IS_MAC, IS_WINDOWS as _IS_WIN
        if _IS_WIN:
            _auto_desc = "登录时通过任务计划静默启动（最高权限，不弹 UAC）"
        elif _IS_MAC:
            _auto_desc = "登录时自动启动（LaunchAgent，用户级，无需管理员权限）"
        else:
            _auto_desc = "登录时自动启动（XDG 自启，用户级）"
        auto_row = QHBoxLayout()
        self.chk_auto_start = QCheckBox("开机自启", sys_card)
        auto_row.addWidget(self.chk_auto_start)
        lbl_auto_desc = QLabel(_auto_desc, sys_card)
        lbl_auto_desc.setObjectName("FieldDesc")
        lbl_auto_desc.setWordWrap(True)
        auto_row.addWidget(lbl_auto_desc, 1)
        sc_layout.addLayout(auto_row)
        self._inline_desc_labels.append(lbl_auto_desc)
        l.addWidget(sys_card)

        l.addStretch(1)
        return container

    # ------------------------------------------------------------------
    # page[1] 快捷键管理：_build_hotkeys_tab + _build_trigger_tab
    # （触发方式整组归入本页，一份实例只有一个 parent）
    # ------------------------------------------------------------------
    def _build_hotkeys_page(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        # K06：稿面页 4 只有「全局热键 4 行 + 触发特性 2 行」，一屏完整可见。
        # 旧 UI 的阈值滑块 / 修改方法 / 恢复默认按稿面收进默认折叠的高级区，
        # 实例、联动与信号全部保留（点「高级选项」或开始改热键时自动展开）。
        self._advanced_boxes = []
        l.addWidget(self._build_hotkeys_tab())
        l.addWidget(self._build_trigger_tab())
        l.addStretch(1)
        # 纯文字：箭头字形在部分字体下会渲染成方块，展开态靠下方内容呈现。
        self.btn_advanced = QPushButton("高级选项", container)
        self.btn_advanced.setObjectName("AdvancedToggle")
        self.btn_advanced.setCheckable(True)
        self.btn_advanced.setChecked(False)
        self.btn_advanced.setCursor(Qt.PointingHandCursor)
        self.btn_advanced.toggled.connect(self._sync_advanced_boxes)
        l.addWidget(self.btn_advanced, 0, Qt.AlignRight)
        return container

    def _register_advanced(self, widget: QWidget) -> None:
        """登记一个默认隐藏的高级区容器（控件实例与信号接线不变）。"""
        self._advanced_boxes.append(widget)
        widget.setVisible(False)

    def _sync_advanced_boxes(self, on: bool) -> None:
        for box in getattr(self, "_advanced_boxes", []):
            box.setVisible(on)

    def _build_hotkeys_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        # K06：压缩纵向留白，让全局热键 + 触发特性共 6 行落在 780 视口内。
        l.setContentsMargins(24, 14, 24, 6)
        l.setSpacing(8)

        l.addWidget(make_section_bar("全局热键"))
        card = QFrame(container)
        card.setObjectName("HotkeyCard")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 12, 20, 12)
        c_layout.setSpacing(6)

        # 待保存的组合键：点徽章改这里，点底部保存才写 config.json。
        # Windows / macOS 四项全可改（macOS 以 Command 为主修饰键、遵循 Apple
        # 规范）；Linux 钩子首批只接划选与截图，其余两项只作展示。
        # 主程序保存时对各平台钩子统一调 update_hotkeys，改完即时生效。
        self._hotkey_values = normalize_hotkeys(self.config.get("hotkeys"))
        self._hotkey_badges = {}
        self._hotkey_edits = {}
        self._hotkey_cancel_btns = {}
        self._hotkey_hints = {}
        self._editing_action = None

        # (动作 key, 徽章文字, 功能名, 说明)
        if IS_MAC:
            rows = [
                ("selection", None, "划选文本翻译", "选中文字后按下，弹出悬浮翻译卡片（默认 ⇧⌘E）"),
                ("screenshot", None, "截图 OCR 翻译", "框选屏幕区域，本地识别后翻译（默认 ⇧⌘X）"),
                ("workbench", None, "呼出翻译工作台", "切回桌面翻译工作台（默认 ⇧⌘M）"),
                ("voice", None, "语音听写", "启动语音输入与实时听写（默认 ⇧⌘L）"),
            ]
        else:
            rows = [
                ("selection", None, "划选文本翻译", "选中文字后按下，弹出悬浮翻译卡片"),
                ("screenshot", None, "截图 OCR 翻译", "框选屏幕区域，本地识别后翻译 · Enter 确认，Esc 取消"),
                ("workbench", None, "呼出翻译工作台", "仅 Windows；macOS / Linux 从托盘菜单打开"),
                ("voice", None, "语音听写", "仅 Windows，调用系统听写（Win + H）"),
            ]

        editable_actions = set()
        if IS_WINDOWS or IS_MAC:
            editable_actions = {a for a, *_ in rows if a is not None}
        elif IS_LINUX:
            editable_actions = {"selection", "screenshot"}

        for action, key_text, name, desc in rows:
            # 行：透明底 + 底部一根细分隔线（QSS 由 QFrame.HotkeyRow 限定）。
            row = QFrame()
            row.setProperty("class", "HotkeyRow")
            r_l = QVBoxLayout(row)
            r_l.setContentsMargins(2, 5, 2, 5)
            r_l.setSpacing(4)

            # 顶部行：功能名称 + 快捷键徽章
            h_top = QHBoxLayout()
            lbl_name = QLabel(name)
            lbl_name.setStyleSheet(f"font-weight: bold; color: {theme.TEXT_PRIMARY}; font-size: 13px;")
            h_top.addWidget(lbl_name)

            h_top.addStretch()

            badge_text = self._hotkey_values[action] if action is not None else key_text
            # 组合键徽章：浅灰底等宽文字；Windows 下可点，点击后变成输入框。
            # K05 只转展示文案，HotkeyEdit 仍用原始带加号值供 parse_hotkey。
            display_text = _display_hotkey(badge_text)
            if action in editable_actions:
                lbl_badge = ClickableLabel(display_text)
                lbl_badge.clicked.connect(lambda _=False, a=action: self._start_hotkey_edit(a))
            else:
                lbl_badge = QLabel(display_text)
            lbl_badge.setStyleSheet(f"background: {theme.INPUT_FILL}; color: {theme.TEXT_PRIMARY}; font-weight: 600; padding: 3px 10px; border-radius: 6px; font-size: 11px; font-family: {theme.FONT_MONO};")
            if action is not None:
                self._hotkey_badges[action] = lbl_badge
            h_top.addWidget(lbl_badge)

            if action in editable_actions:
                edit = HotkeyEdit()
                edit.setText(badge_text)
                edit.setFixedWidth(160)
                edit.setStyleSheet(f"font-size: 11px; font-family: {theme.FONT_MONO};")
                edit.confirmed.connect(self._confirm_hotkey_edit)
                edit.cancelled.connect(self._cancel_hotkey_edit)
                edit.invalid.connect(lambda msg: self.lbl_hotkey_status.setText(msg))
                edit.setVisible(False)
                self._hotkey_edits[action] = edit
                h_top.addWidget(edit)

                btn_cancel = QPushButton("取消")
                btn_cancel.setStyleSheet(f"background: transparent; border: none; color: {theme.TEXT_MUTED}; font-size: 12px; padding: 4px 8px;")
                btn_cancel.clicked.connect(self._cancel_hotkey_edit)
                btn_cancel.setVisible(False)
                self._hotkey_cancel_btns[action] = btn_cancel
                h_top.addWidget(btn_cancel)
            r_l.addLayout(h_top)

            # 次行：说明文本（自适应折行，杜绝截断）
            lbl_d = QLabel(desc)
            lbl_d.setObjectName("RowDesc")
            lbl_d.setWordWrap(True)
            r_l.addWidget(lbl_d)
            self._inline_desc_labels.append(lbl_d)

            # 截图 OCR 行内：浅绿底橙字警告块（HotkeyEdit.invalid 联动仍生效）。
            if action == "screenshot":
                warn = QLabel("需要至少一个修饰键，且不能与其他动作重复")
                warn.setObjectName("WarnHint")
                warn.setWordWrap(True)
                r_l.addWidget(warn)

            if action in editable_actions:
                lbl_hint = QLabel("正在监听按键… Enter 确认，Esc 取消。")
                lbl_hint.setStyleSheet(f"color: {theme.ACCENT}; font-size: 12px;")
                lbl_hint.setVisible(False)
                self._hotkey_hints[action] = lbl_hint
                r_l.addWidget(lbl_hint)

            c_layout.addWidget(row)

        # 修改方法说明 + 恢复默认：放在卡片底部，不随行循环重复。
        if IS_MAC:
            _hk_text = (
                "修改方法：点组合键变成输入框后直接按下新组合键，Enter 确认，Esc 取消。"
                "macOS 按 Apple 规范以 ⌘ Command 为主修饰键并搭配 ⇧ / ⌥ / ⌃；"
                "裸 ⌘+字母、⌘Space 及 ⇧⌘3/4/5、⌥⌘D 等系统快捷键不可占用。"
            )
        elif IS_WINDOWS:
            _hk_text = "修改方法：点组合键变成输入框后直接按下组合键（需带 Alt / Ctrl / Shift，Win 键不支持）；Enter 确认，Esc 取消。"
        elif IS_LINUX:
            _hk_text = "修改方法：点组合键变成输入框后直接按下组合键（需带 Alt / Ctrl / Shift）；Enter 确认，Esc 取消。工作台与语音输入暂仅 Windows / macOS 支持，其组合键在此只作展示。"
        else:
            _hk_text = "当前平台暂不支持全局热键；这里只展示默认组合键。"
        l.addWidget(card)

        # K06：修改方法 + 恢复默认收进默认折叠的高级区，实例与信号不变。
        advanced = QFrame(container)
        advanced.setObjectName("HotkeyAdvanced")
        a_layout = QVBoxLayout(advanced)
        a_layout.setContentsMargins(0, 6, 0, 0)
        a_layout.setSpacing(6)

        self.lbl_hotkey_status = QLabel(_hk_text)
        self._hotkey_method_text = self.lbl_hotkey_status.text()
        self.lbl_hotkey_status.setObjectName("RowDesc")
        self.lbl_hotkey_status.setWordWrap(True)
        a_layout.addWidget(self.lbl_hotkey_status)
        self._inline_desc_labels.append(self.lbl_hotkey_status)

        h_restore = QHBoxLayout()
        h_restore.addStretch()
        btn_restore = QPushButton("恢复默认")
        btn_restore.setProperty("class", "SecondaryBtn")
        btn_restore.setEnabled(bool(editable_actions))
        btn_restore.clicked.connect(self._restore_default_hotkeys)
        h_restore.addWidget(btn_restore)
        a_layout.addLayout(h_restore)

        l.addWidget(advanced)
        self._register_advanced(advanced)
        return container

    # ---------------- 分区：输入法就地转译触发特性 ----------------
    def _build_trigger_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(24, 10, 24, 6)
        l.setSpacing(8)

        l.addWidget(make_section_bar("输入法就地转译触发特性"))
        card = QFrame()
        card.setObjectName("TriggerCard")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 12, 20, 12)
        c_layout.setSpacing(8)

        # 行 1：三连空格开关（属性名 / 联动不改，仅文案与层级按稿）
        r1 = QFrame()
        r1.setProperty("class", "HotkeyRow")
        r1_l = QVBoxLayout(r1)
        r1_l.setContentsMargins(2, 4, 2, 6)
        r1_l.setSpacing(3)
        h1 = QHBoxLayout()
        self.chk_triple_space = QCheckBox("连接 3 次空格就地翻译")
        self.chk_triple_space.setFont(QFont("Microsoft YaHei", 10, QFont.Bold))
        h1.addWidget(self.chk_triple_space)
        h1.addStretch(1)
        r1_l.addLayout(h1)
        lbl_r1_desc = QLabel(
            "在微信、Word 或任意输入框连击 3 次空格，自动退格并原地翻译为目标语言",
            r1,
        )
        lbl_r1_desc.setObjectName("RowDesc")
        lbl_r1_desc.setWordWrap(True)
        r1_l.addWidget(lbl_r1_desc)
        self._inline_desc_labels.append(lbl_r1_desc)
        if not IS_WINDOWS and not IS_MAC and not IS_LINUX:
            lbl_platform = QLabel("当前平台暂不支持全局热键与三次空格转译（开发中）；这里的开关是你的偏好，功能上线后即按此生效，托盘因此显示“热键暂不可用”而非“已暂停”。")
            lbl_platform.setProperty("class", "SectionDesc")
            lbl_platform.setWordWrap(True)
            r1_l.addWidget(lbl_platform)
        c_layout.addWidget(r1)

        # 行 2：灵敏度（slider_interval / spn_interval 联动一字不改，
        # 「450 毫秒」只是稿面展示文案，不改真实 300–900ms 范围）
        r2 = QFrame()
        r2.setProperty("class", "HotkeyRow")
        r2_l = QVBoxLayout(r2)
        r2_l.setContentsMargins(2, 6, 2, 4)
        r2_l.setSpacing(3)
        lbl_r2_title = QLabel("连击灵敏度响应阈值", r2)
        lbl_r2_title.setObjectName("FieldTitle")
        r2_l.addWidget(lbl_r2_title)
        lbl_r2_desc = QLabel("判定时间窗口为 450 毫秒，防止打字误触", r2)
        lbl_r2_desc.setObjectName("RowDesc")
        lbl_r2_desc.setWordWrap(True)
        r2_l.addWidget(lbl_r2_desc)
        self._inline_desc_labels.append(lbl_r2_desc)

        # K06：稿面第 2 行只有标题 + 「判定时间窗口为 450 毫秒」说明，
        # 没有滑块。滑块与 spinbox 收进默认折叠的高级区，实例、联动、
        # _connect_dirty_signals / _gather_config 的读取全部保持原样。
        advanced = QFrame(container)
        advanced.setObjectName("TriggerAdvanced")
        h_slider = QHBoxLayout(advanced)
        h_slider.setContentsMargins(20, 6, 20, 0)
        self.slider_interval = QSlider(Qt.Horizontal)
        self.slider_interval.setRange(300, 900)
        self.slider_interval.setSingleStep(20)
        # 滑块本体离屏实测只有 15px 高，thumb 实绘 18px（16px + 1px 边框 x2），
        # 底边被裁；26px 高给 thumb 留足上下边距。
        self.slider_interval.setMinimumHeight(26)

        self.spn_interval = QSpinBox()
        self.spn_interval.setRange(300, 900)
        self.spn_interval.setSingleStep(20)
        self.spn_interval.setSuffix(" ms")
        self.spn_interval.setFixedWidth(110)

        # 联动
        self.slider_interval.valueChanged.connect(self.spn_interval.setValue)
        self.spn_interval.valueChanged.connect(self.slider_interval.setValue)

        h_slider.addWidget(self.slider_interval, 1)
        h_slider.addWidget(self.spn_interval)
        c_layout.addWidget(r2)

        l.addWidget(card)
        # T04：多语言 / 风格表 / 术语表 / 缓存 / 剪贴板 / 朗读控件。
        l.addWidget(_build_feature_controls(self, container))
        l.addWidget(advanced)
        self._register_advanced(advanced)
        return container

    # ---------------- 分区：AI 翻译通道 ----------------
    def _build_engine_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(24, 20, 24, 20)
        l.setSpacing(14)

        # 服务商卡片区：横向滑动条。卡片固定宽度，不挤压/截断，
        # 选项多于可视宽度时自动出现横向滚动条（鼠标滚轮亦可横向滑动）。
        l.addWidget(make_section_bar("预设 AI 翻译通道服务商"))
        provider_scroll = _HScrollArea(container)
        provider_scroll.setObjectName("ProviderScroll")
        provider_scroll.setWidgetResizable(True)
        provider_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        provider_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        provider_scroll.setFrameShape(QFrame.NoFrame)
        # 横向撑满父容器：min width 0 允许被父布局压到视口宽；竖向固定一卡高度，避免卡片被纵向裁切。
        provider_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        provider_scroll.setFixedHeight(128)
        provider_scroll.setMinimumWidth(0)

        scroll_content = QWidget(provider_scroll)
        scroll_content.setObjectName("ProviderScrollContent")
        scroll_layout = QHBoxLayout(scroll_content)
        # 左右 14px 内边距：首/末张卡片与滚动条左右两端不贴边；
        # 上下留白让卡片与底部滚动条之间有明显间隙。
        scroll_layout.setContentsMargins(14, 10, 14, 10)
        scroll_layout.setSpacing(12)

        self._provider_cards = []
        for title, subtitle, latency, icon_kind, preset_key in _PROVIDERS:
            card = make_provider_card(
                title, subtitle, latency,
                icon_kind=icon_kind, preset_key=preset_key, parent=scroll_content,
            )
            card.setFixedSize(265, 88)
            card.setCursor(Qt.PointingHandCursor)
            # 卡片内的 QLabel 对鼠标透明，让点击事件落到 card 上，
            # 再由 SettingsWindow.eventFilter 接住（QFrame 无 clicked 信号）。
            for child in card.findChildren(QWidget):
                child.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            card.installEventFilter(self)
            scroll_layout.addWidget(card)
            self._provider_cards.append(card)

        provider_scroll.setWidget(scroll_content)
        l.addWidget(provider_scroll)

        # cmb_engine / cmb_preset：实例与 addItems 内容一字不改，仅隐藏。
        # _load_values / _gather_config / _apply_preset 仍靠它们取值、填值。
        self.cmb_engine = QComboBox()
        setup_modern_combobox(self.cmb_engine)
        self.cmb_engine.addItems([
            "内置极速通道 (免 API Key，国内毫秒级响应，开箱即用)",
            "🧠 自定义大模型 Pro 通道 (DeepSeek / 通义千问 / OpenAI / 本地 Ollama)"
        ])
        self.cmb_engine.currentIndexChanged.connect(self._on_engine_mode_changed)
        self.cmb_engine.setVisible(False)
        l.addWidget(self.cmb_engine)

        self.cmb_preset = QComboBox()
        setup_modern_combobox(self.cmb_preset)
        self.cmb_preset.addItem("—— 请选择预设模板 ——")
        for name in PRESETS.keys():
            self.cmb_preset.addItem(name)
        self.cmb_preset.currentIndexChanged.connect(self._apply_preset)
        self.cmb_preset.setVisible(False)
        l.addWidget(self.cmb_preset)

        # card_llm：契约要求保留实例（_load_values / _on_engine_mode_changed
        # 会 setVisible）；本版连接参数独立成卡，故它作零高度隐藏占位。
        self.card_llm = QFrame(container)
        self.card_llm.setProperty("class", "CardFrame")
        self.card_llm.setFixedHeight(0)
        self.card_llm.setVisible(False)

        # 连接参数卡
        l.addWidget(make_section_bar("连接参数 · DeepSeek"))
        conn_card = QFrame(container)
        conn_card.setObjectName("ConnCard")
        cl_layout = QVBoxLayout(conn_card)
        cl_layout.setContentsMargins(20, 20, 20, 20)
        cl_layout.setSpacing(10)

        cl_layout.addWidget(_create_label("API 地址", "FieldLabel"))
        self.txt_url = QLineEdit()
        self.txt_url.setPlaceholderText("https://api.deepseek.com/v1")
        cl_layout.addWidget(self.txt_url)

        h_key_title = QHBoxLayout()
        # 稿面文案逐字对齐：标签只写「API Key」。DPAPI 加密存储的事实仍由
        # 掩码显示与「显示密钥」按钮体现，不再塞进标签的括号尾巴。
        # 只改展示文案；IS_WINDOWS 在本文件其它分支仍在使用。
        h_key_title.addWidget(_create_label("API Key", "FieldLabel"))
        h_key_title.addStretch()
        self.btn_toggle_key = QPushButton("显示密钥")
        self.btn_toggle_key.setProperty("class", "TextBtn")
        self.btn_toggle_key.clicked.connect(self._toggle_key_visibility)
        h_key_title.addWidget(self.btn_toggle_key)
        cl_layout.addLayout(h_key_title)

        self.txt_key = QLineEdit()
        self.txt_key.setEchoMode(QLineEdit.Password)
        self.txt_key.setPlaceholderText("••••••••••••••••")
        cl_layout.addWidget(self.txt_key)

        fb_frame = QFrame(conn_card)
        fb_frame.setObjectName("FallbackBox")
        fb_frame.setStyleSheet(
            f"QFrame#FallbackBox {{ background-color: {theme.SURFACE_MUTED}; border-radius: 8px; border: 1px solid {theme.BORDER}; }}"
        )
        fb_row = QHBoxLayout(fb_frame)
        fb_row.setContentsMargins(14, 10, 14, 10)
        fb_texts = QVBoxLayout()
        fb_texts.setSpacing(3)
        lbl_fallback = QLabel("失败时回退免费通道", fb_frame)
        lbl_fallback.setObjectName("FieldTitle")
        lbl_fallback.setStyleSheet(f"color: {theme.INK}; font-size: 13px; font-weight: 600; background: transparent;")
        lbl_fallback_desc = QLabel("关闭后文本不会发往公共翻译接口；开启后仅在异常或超时时回退", fb_frame)
        lbl_fallback_desc.setObjectName("FieldDesc")
        lbl_fallback_desc.setStyleSheet(f"color: {theme.SECONDARY}; font-size: 11.5px; background: transparent;")
        lbl_fallback_desc.setWordWrap(True)
        fb_texts.addWidget(lbl_fallback)
        fb_texts.addWidget(lbl_fallback_desc)
        fb_row.addLayout(fb_texts, 1)

        self.chk_public_fallback = QCheckBox("启用回退", fb_frame)
        self.chk_public_fallback.setCursor(Qt.PointingHandCursor)
        fb_row.addWidget(self.chk_public_fallback)
        cl_layout.addWidget(fb_frame)

        self._inline_desc_labels.append(lbl_fallback_desc)
        self._inline_title_labels.append(lbl_fallback)
        l.addWidget(conn_card)

        # 高级折叠区：txt_model / txt_prompt / cmb_prompt_tpl 不删功能，收纳于此。
        btn_advanced = QPushButton("▸ 高级设置（模型名称 · 提示词 · 风格模板）", container)
        btn_advanced.setObjectName("AdvancedToggle")
        btn_advanced.setCursor(Qt.PointingHandCursor)
        btn_advanced.setCheckable(True)
        btn_advanced.setChecked(False)
        l.addWidget(btn_advanced)

        advanced = QFrame(container)
        advanced.setObjectName("GeneralCard")
        adv_layout = QVBoxLayout(advanced)
        adv_layout.setContentsMargins(20, 18, 20, 18)
        adv_layout.setSpacing(12)

        adv_layout.addWidget(_create_label("Model 名称:", "FieldLabel"))
        self.txt_model = QLineEdit()
        self.txt_model.setPlaceholderText("deepseek-chat")
        adv_layout.addWidget(self.txt_model)

        h_prompt_hdr = QHBoxLayout()
        h_prompt_hdr.addWidget(_create_label("翻译 Prompt (风格定制):", "FieldLabel"))
        h_prompt_hdr.addStretch()
        self.cmb_prompt_tpl = QComboBox()
        setup_modern_combobox(self.cmb_prompt_tpl)
        self.cmb_prompt_tpl.addItem("—— 选用表达风格模板 ——")
        for tpl_name in PROMPT_TEMPLATES.keys():
            self.cmb_prompt_tpl.addItem(tpl_name)
        self.cmb_prompt_tpl.currentIndexChanged.connect(self._apply_prompt_template)
        h_prompt_hdr.addWidget(self.cmb_prompt_tpl)
        adv_layout.addLayout(h_prompt_hdr)

        self.txt_prompt = QTextEdit()
        self.txt_prompt.setFixedHeight(65)
        adv_layout.addWidget(self.txt_prompt)

        advanced.setVisible(False)
        def _toggle_adv(checked: bool):
            advanced.setVisible(checked)
            btn_advanced.setText(
                "▾ 收起高级设置（模型名称 · 提示词 · 风格模板）" if checked else
                "▸ 展开高级设置（模型名称 · 提示词 · 风格模板）"
            )
        btn_advanced.toggled.connect(_toggle_adv)
        l.addWidget(advanced)
        l.addStretch(1)
        return container

    # ---------------- 分区：截图 & OCR（P0 占位） ----------------
    def _build_ocr_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(24, 20, 24, 20)
        l.setSpacing(14)

        l.addWidget(make_section_bar("截图 & OCR"))
        card = QFrame(container)
        card.setObjectName("PlaceholderCard")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 20, 20, 20)
        c_layout.setSpacing(10)

        lbl_title = QLabel("离线文字识别引擎 (RapidOCR)", card)
        lbl_title.setObjectName("FieldTitle")
        c_layout.addWidget(lbl_title)
        lbl_status = QLabel("就绪 (支持中英混排离线识别)", card)
        lbl_status.setObjectName("FieldDesc")
        lbl_status.setWordWrap(True)
        c_layout.addWidget(lbl_status)
        self._inline_desc_labels.append(lbl_status)
        self._inline_title_labels.append(lbl_title)

        lbl_desc = QLabel(
            "框选屏幕区域，本地识别后自动翻译；识别与翻译均在本机完成，"
            "不上传任何截图。引擎参数与识别语言配置将在后续版本补充。",
            card,
        )
        lbl_desc.setObjectName("FieldDesc")
        lbl_desc.setWordWrap(True)
        c_layout.addWidget(lbl_desc)
        self._inline_desc_labels.append(lbl_desc)
        l.addWidget(card)
        # T04：展示方式（默认 card）/ 模型语言 / 下载入口占位。
        l.addWidget(_build_ocr_controls(self, container))
        l.addStretch(1)
        return container

    # ---------------- 分区：语音听写输入（P0 占位） ----------------
    def _build_voice_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(24, 20, 24, 20)
        l.setSpacing(14)

        l.addWidget(make_section_bar("语音听写输入"))
        card = QFrame(container)
        card.setObjectName("PlaceholderCard")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 20, 20, 20)
        c_layout.setSpacing(10)

        lbl_title = QLabel(f"{_display_hotkey(DEFAULT_HOTKEYS['voice'])} 实时灵动收音", card)
        lbl_title.setObjectName("FieldTitle")
        c_layout.addWidget(lbl_title)
        self._inline_title_labels.append(lbl_title)
        if IS_WINDOWS:
            _voice_desc = "调用系统听写（Win + H）"
        elif IS_MAC:
            _voice_desc = "快捷键遵循 macOS 规范，可在「快捷键管理」中修改"
        else:
            _voice_desc = "仅 Windows / macOS 支持语音听写"
        lbl_status = QLabel(_voice_desc, card)
        lbl_status.setObjectName("FieldDesc")
        lbl_status.setWordWrap(True)
        c_layout.addWidget(lbl_status)
        self._inline_desc_labels.append(lbl_status)

        lbl_desc = QLabel(
            "按下热键后进入灵动收音状态，说完后自动上屏，再按一次可停止。"
            "语音参数与麦克风选择将在后续版本补充。",
            card,
        )
        lbl_desc.setObjectName("FieldDesc")
        lbl_desc.setWordWrap(True)
        c_layout.addWidget(lbl_desc)
        self._inline_desc_labels.append(lbl_desc)
        l.addWidget(card)
        l.addStretch(1)
        return container

    # ---------------- 分区：关于与状态 ----------------
    def _build_about_tab(self) -> QWidget:
        container = QWidget()
        l = QVBoxLayout(container)
        l.setContentsMargins(24, 20, 24, 20)
        l.setSpacing(14)

        l.addWidget(make_section_bar("关于与在线更新"))
        card = QFrame(container)
        card.setObjectName("AboutCard")
        c_l = QVBoxLayout(card)
        c_l.setContentsMargins(20, 20, 20, 20)
        c_l.setSpacing(14)

        lbl_app_name = QLabel("Manggo Pro Client 桌面客户端", card)
        lbl_app_name.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        lbl_app_name.setStyleSheet(f"color: {theme.BRAND_GREEN_DEEP};")
        c_l.addWidget(lbl_app_name)

        lbl_ver = QLabel(
            f"版本号：v{get_version()}（{get_channel()}）| 纯本地运行", card
        )
        lbl_ver.setStyleSheet(f"color: {theme.TEXT_SECONDARY}; font-size: 12px;")
        c_l.addWidget(lbl_ver)

        # 在线检查与更新操作行
        update_row = QHBoxLayout()
        update_row.setSpacing(12)
        self.btn_check_update = QPushButton("检查更新", card)
        self.btn_check_update.setProperty("class", "SecondaryBtn")
        self.btn_check_update.setCursor(Qt.PointingHandCursor)
        self.btn_check_update.clicked.connect(self._on_check_update)
        update_row.addWidget(self.btn_check_update)

        self.lbl_update_status = QLabel("点击检查更新，查看是否有新版本。", card)
        self.lbl_update_status.setObjectName("FieldDesc")
        self.lbl_update_status.setStyleSheet(f"color: {theme.TEXT_SECONDARY}; font-size: 12px;")
        self.lbl_update_status.setWordWrap(True)
        update_row.addWidget(self.lbl_update_status, 1)
        c_l.addLayout(update_row)
        self._inline_desc_labels.append(self.lbl_update_status)

        notes = QFrame(card)
        notes.setObjectName("NotesBlock")
        n_layout = QVBoxLayout(notes)
        n_layout.setContentsMargins(14, 12, 14, 12)
        n_layout.setSpacing(6)
        for text in (
            "· 截图 OCR 识别后自动对照翻译",
            "· 修复 macOS 缺少权限时无提示的问题",
            "· 下载完成后按 SHA256 校验再安装",
        ):
            note = QLabel(text, notes)
            note.setStyleSheet(f"color: {theme.TEXT_SECONDARY}; font-size: 12px; background: transparent;")
            n_layout.addWidget(note)
        c_l.addWidget(notes)

        lbl_sha = QLabel("下载后会按 SHA256SUMS 校验，不一致将丢弃更新包。", card)
        lbl_sha.setObjectName("ShaHint")
        lbl_sha.setWordWrap(True)
        c_l.addWidget(lbl_sha)
        self._inline_desc_labels.append(lbl_sha)
        l.addWidget(card)

        # 运行状态卡片：与应用信息分开，状态一目了然。
        l.addWidget(make_section_bar("组件与运行状态"))
        card_status = QFrame(container)
        card_status.setObjectName("AboutCard")
        cs_l = QVBoxLayout(card_status)
        cs_l.setContentsMargins(20, 20, 20, 20)
        cs_l.setSpacing(12)

        # 状态指示：按平台标注真实机制。Mac/Linux 的热键钩子已分别在
        # 1.0.25/1.0.26 上线，这里此前还写着“仅 Windows”（用户截图可见），
        # 与事实不符，一并改正。
        from core.platform import IS_LINUX, IS_MAC, IS_WINDOWS
        if IS_WINDOWS:
            hook_label = "键盘底层钩子 (WH_KEYBOARD_LL):"
            hook_status = "● 正常监听中 (无需管理员权限)"
            tts_status = "就绪 (Windows 原生秒发音)"
        elif IS_MAC:
            hook_label = "全局热键钩子 (CGEventTap):"
            hook_status = "● 就绪 (需辅助功能授权，状态见托盘)"
            tts_status = "就绪 (macOS 系统 say)"
        else:
            hook_label = "全局热键钩子 (X11/XRecord):"
            hook_status = "● 就绪 (Wayland 环境不可用)"
            tts_status = "🟡 需安装 espeak-ng 后可用"
        status_items = [
            (hook_label, hook_status),
            ("本地历史记录数据库 (SQLite):", "已挂载 (history.sqlite3)"),
            ("离线文字识别引擎 (RapidOCR):", "就绪 (支持中英混排离线识别)"),
            ("语音合成朗读 (TTS):", tts_status)
        ]
        for title, val in status_items:
            h = QHBoxLayout()
            h.addWidget(QLabel(title, styleSheet=f"color: {theme.TEXT_SECONDARY}; font-weight: 500; font-size: 12px;"))
            h.addStretch()
            h.addWidget(QLabel(val, styleSheet=f"color: {theme.SUCCESS_DARK}; font-weight: bold; font-size: 12px;"))
            cs_l.addLayout(h)

        l.addWidget(card_status)
        l.addStretch(1)
        return container

    # ---------------- 热键点按修改 ----------------
    def _start_hotkey_edit(self, action: str):
        """点徽章 → 徽章变输入框，监听按键并实时反填。"""
        # 状态行与恢复默认在折叠的高级区里，开始编辑时自动展开，
        # 保证「修改方法 / 恢复默认」这些既有功能仍然可达。
        if hasattr(self, "btn_advanced") and not self.btn_advanced.isChecked():
            self.btn_advanced.setChecked(True)
        if self._editing_action is not None and self._editing_action != action:
            self._cancel_hotkey_edit()
        if self._editing_action == action:
            return
        self._editing_action = action
        self._hotkey_badges[action].setVisible(False)
        edit = self._hotkey_edits[action]
        edit.setText(self._hotkey_values[action])
        edit.setVisible(True)
        self._hotkey_cancel_btns[action].setVisible(True)
        self._hotkey_hints[action].setVisible(True)
        edit.setFocus()
        edit.selectAll()
        self.lbl_hotkey_status.setText(
            f"正在修改【{ACTION_NAMES[action]}】：直接按下新组合键，Enter 确认，Esc 取消。"
        )

    def _end_hotkey_edit(self):
        """收起编辑态（徽章回来，输入框/取消/提示隐藏），不改状态行。"""
        action = self._editing_action
        if action is None:
            return
        self._editing_action = None
        self._hotkey_edits[action].setVisible(False)
        self._hotkey_cancel_btns[action].setVisible(False)
        self._hotkey_hints[action].setVisible(False)
        self._hotkey_badges[action].setVisible(True)

    def _confirm_hotkey_edit(self):
        """Enter 确认：校验 → 查重 → 写待保存值，标记未保存。"""
        action = self._editing_action
        if action is None:
            return
        combo = self._hotkey_edits[action].text().strip()
        parsed = parse_hotkey(combo, allow_cmd=IS_MAC)
        if parsed is None:
            hint = (
                "需带 ⌘ Command / ⌥ Option / ⇧ Shift / ⌃ Control"
                if IS_MAC else "需带 Alt / Ctrl / Shift"
            )
            self.lbl_hotkey_status.setText(f"组合键无效：{hint}，主键用字母、数字、F1-F12 或 Space。")
            return
        combo = parsed[2]
        if combo == self._hotkey_values[action]:
            # 没改：直接收起，不标记未保存。
            self._end_hotkey_edit()
            self.lbl_hotkey_status.setText(self._hotkey_method_text)
            return
        for other, value in self._hotkey_values.items():
            if other != action and value == combo:
                themed_dialog.warning(self, "组合键重复", f"“{combo}”已用于【{ACTION_NAMES[other]}】，请换一个。")
                return
        self._hotkey_values[action] = combo
        self._hotkey_badges[action].setText(_display_hotkey(combo))
        self._end_hotkey_edit()
        self.lbl_hotkey_status.setText(
            f"已修改【{ACTION_NAMES[action]}】：{_display_hotkey(combo)}，点底部【保存并应用】后生效。"
        )
        self._mark_dirty()

    def _cancel_hotkey_edit(self):
        """Esc / 点取消 / 失焦：放弃本次修改，徽章值不动。"""
        action = self._editing_action
        if action is None:
            return
        self._end_hotkey_edit()
        self.lbl_hotkey_status.setText("已取消修改，组合键未改动。")

    def _restore_default_hotkeys(self):
        if self._editing_action is not None:
            self._cancel_hotkey_edit()
        self._hotkey_values = dict(DEFAULT_HOTKEYS)
        self._refresh_hotkey_rows()
        label = "macOS 默认组合键" if IS_MAC else "默认组合键"
        self.lbl_hotkey_status.setText(f"已恢复{label}，点底部【保存并应用】后生效。")
        self._mark_dirty()

    def _refresh_hotkey_rows(self):
        for action, badge in self._hotkey_badges.items():
            badge.setText(_display_hotkey(self._hotkey_values[action]))

    # ---------------- 在线更新 ----------------
    # ---------------- 在线更新（静默备包 + 一键静默安装） ----------------
    # 1.0.47 按用户要求改流程：检查到新版先在后台把包备好
    # （下载 + 校验 + 预处理），备好才弹“发现新版本”；点“立即
    # 更新”直接静默安装并重启——不再有点完才开始下载、下载完
    # 再二次确认的两段等待。点“稍后”的版本记进配置，本版本
    # 不再自动弹窗（检查更新时状态行会提示已就绪）。

    def _start_update_worker(self, mode, release=None):
        self._update_worker = _UpdateWorker(mode, release=release, parent=self)
        self._update_worker.done.connect(self._on_update_done)
        self._update_worker.progress.connect(self._on_download_progress)
        self._update_worker.start()

    def _update_busy(self):
        return self._update_worker is not None and self._update_worker.isRunning()

    def _on_check_update(self):
        if self._update_busy():
            return
        self.btn_check_update.setEnabled(False)
        self.lbl_update_status.setText("正在检查更新…")
        self._start_update_worker("check")

    def _auto_check_update(self):
        if not self._update_busy():
            self._start_update_worker("check")

    def _on_download_progress(self, percent):
        self.lbl_update_status.setText(
            f"发现新版本 {self._pending_version}，正在后台下载…{percent}%"
        )

    def _on_update_done(self, payload):
        worker = self._update_worker
        mode = worker.mode if worker is not None else ""
        self.btn_check_update.setEnabled(True)
        if not payload.get("ok"):
            self.lbl_update_status.setText(
                f"更新失败：{payload.get('error', '未知错误')}"
            )
            return
        if mode == "check":
            self._handle_release(payload["release"])
        elif mode == "prepare":
            self._on_prepared(payload["meta"])

    def _handle_release(self, release):
        local = get_version()
        remote = release.get("version", "")
        if not updater.is_newer(remote, local):
            self.lbl_update_status.setText(f"已是最新版本（{local}）。")
            self._set_update_dot(False)
            stale = updater.read_prepared()
            if stale and not updater.is_newer(stale.get("version", ""), local):
                updater.discard_prepared(stale)
            return
        self._pending_version = remote
        self._set_update_dot(True)
        prepared = updater.read_prepared()
        if prepared and prepared.get("version") == remote:
            self._maybe_prompt(prepared)
            return
        self.lbl_update_status.setText(f"发现新版本 {remote}，正在后台下载…")
        self._start_update_worker("prepare", release=release)

    def _on_prepared(self, meta):
        self._prepared_meta = meta
        self._maybe_prompt(meta)

    def _maybe_prompt(self, meta):
        version = meta.get("version", "")
        if self.config.get("update_deferred_version", "") == version:
            self.lbl_update_status.setText(
                f"新版本 {version} 已下载就绪，点击检查更新即可安装。"
            )
            return
        notes = (meta.get("body") or "").strip()
        dlg = UpdateDialog(self, get_version(), version, notes, prepared=True)
        if dlg.exec() != QDialog.Accepted:
            self.config["update_deferred_version"] = version
            save_config(self.config)
            self.lbl_update_status.setText(
                f"新版本 {version} 已下载就绪，点击检查更新即可安装。"
            )
            return
        if self.config.get("update_deferred_version"):
            self.config["update_deferred_version"] = ""
            save_config(self.config)
        self._install_prepared(meta)

    def _install_prepared(self, meta):
        # 安装前复验哈希：备包后文件被动过（占位替换/损坏）就
        # 删掉重来，绝不拿没校验过的包去执行。
        if not updater.verify_prepared(meta):
            updater.discard_prepared(meta)
            self.lbl_update_status.setText(
                "更新包校验未通过，已删除，请重新检查更新。"
            )
            return
        kind = meta.get("kind", "")
        work_dir = os.path.dirname(meta["path"])
        if kind == "mac_swap":
            # 交换脚本按当前 pid 现写：备包可能跨重启，旧 pid 已失效。
            script = updater.write_mac_swap_script(
                os.getpid(), meta["staged_app"], meta["bundle"], work_dir
            )
            subprocess.Popen(["/bin/bash", script], start_new_session=True)
        elif kind == "win_setup":
            # 静默安装全程留痕：安装器日志（setup-install.log）、
            # 退出码（install-status.txt）、脚本自身输出重定向落盘，
            # 之前"点了更新没反应"零日志的问题靠这三样闭环。
            script = updater.write_install_script(
                updater.build_windows_setup_script(
                    os.getpid(), meta["path"], sys.executable,
                    os.path.join(work_dir, "setup-install.log"),
                    os.path.join(work_dir, "install-status.txt"),
                ),
                work_dir, "install.ps1",
            )
            _log_info("APP", f"静默安装脚本已启动：{work_dir}")
            with open(os.path.join(work_dir, "apply-stdout.log"), "w") as out, \
                    open(os.path.join(work_dir, "apply-stderr.log"), "w") as err:
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", script],
                    stdout=out, stderr=err,
                    creationflags=(
                        getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) |
                        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                    ),
                )
        elif kind == "win_portable":
            script = updater.write_install_script(
                updater.build_windows_portable_script(
                    os.getpid(), meta["staged"],
                    os.path.dirname(sys.executable), sys.executable,
                ),
                work_dir, "install.ps1",
            )
            _log_info("APP", f"静默覆盖脚本已启动：{work_dir}")
            with open(os.path.join(work_dir, "apply-stdout.log"), "w") as out, \
                    open(os.path.join(work_dir, "apply-stderr.log"), "w") as err:
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", script],
                    stdout=out, stderr=err,
                    creationflags=(
                        getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) |
                        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                    ),
                )
        elif kind == "linux_deb":
            script = updater.write_install_script(
                updater.build_linux_install_script(
                    os.getpid(), meta["path"], sys.executable,
                    os.path.join(work_dir, "install.log"),
                ),
                work_dir, "install.sh",
            )
            subprocess.Popen(["/bin/bash", script], start_new_session=True)
        elif kind == "mac_dmg":
            # 只有在磁盘映像里运行时才走这条：映像只读，没法自替换。
            webbrowser.open(meta["path"])
            themed_dialog.info(
                self, "下载完成",
                "安装磁盘映像已打开，请把它拖到 Applications 覆盖旧版。",
            )
            self.lbl_update_status.setText(f"已下载到：{meta['path']}")
            return
        else:
            self.lbl_update_status.setText(f"已下载到：{meta['path']}")
            return
        self.lbl_update_status.setText("正在退出并完成更新…")
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # ---------------- 逻辑与事件绑定 ----------------
    def _on_engine_mode_changed(self, idx: int):
        self.card_llm.setVisible(idx == 1)

    def _toggle_key_visibility(self):
        if self.txt_key.echoMode() == QLineEdit.Password:
            self.txt_key.setEchoMode(QLineEdit.Normal)
            self.btn_toggle_key.setText("隐藏密钥")
        else:
            self.txt_key.setEchoMode(QLineEdit.Password)
            self.btn_toggle_key.setText("显示密钥")

    def _apply_preset(self, idx: int):
        if idx == 0:
            return
        name = self.cmb_preset.currentText()
        cfg = PRESETS.get(name)
        if cfg:
            self.txt_url.setText(cfg["url"])
            self.txt_model.setText(cfg["model"])
            if cfg.get("prompt"):
                self.txt_prompt.setPlainText(cfg["prompt"])
            self.lbl_status.setText(f"已填入 {name} 预设模板，请输入您的 API Key 后保存")

    def _on_model_download_clicked(self):
        """T05：P7 / G 共用的模型状态检查与按需下载入口。

        状态机、SHA-256 校验、重试与「未安装」显式提示全部由
        ``core.offline_backend.ModelManager`` 负责；这里只把进度显示到界面，
        不自行拼假 URL、不把校验失败当成成功。
        """
        def _say(text):
            lbl = getattr(self, "lbl_model_status", None)
            if lbl is not None:
                lbl.setText(text)

        try:
            from core.offline_backend import ModelManager, ModelSpec
        except ImportError:
            _say("未安装离线模型：模型下载模块不可用")
            return

        lang = str(self.config.get("ocr_model_lang", "zh-CN") or "zh-CN")
        base = str(self.config.get("model_download_base", "") or "").strip()
        key = f"ocr-{lang}"
        mgr = ModelManager(config=self.config)
        spec = ModelSpec(
            key=key,
            kind="ocr",
            url=f"{base.rstrip('/')}/{key}.onnx" if base else "",
            # 校验值由下载源配套提供；留空时 ModelManager 会明确拒绝下载，
            # 绝不做无校验的静默安装。
            sha256=str(self.config.get("model_sha256", "") or ""),
            filename=f"{key}.onnx",
        )
        try:
            mgr.register(spec)
            placed = mgr.manual_path(key)
            if placed:
                _say(f"模型已就绪（手动放置）：{placed}")
                return
            if not base:
                st = mgr.status(key)
                _refresh_model_progress(self, st)
                _say(
                    f"未安装离线模型（{_format_model_status(st)}）：请填写下载源，"
                    f"或把 {spec.filename} 放到数据目录"
                )
                return

            # 下载（含流式抓取、SHA-256 校验与重试）放到 QThread，避免冻结 UI；
            # 同一时刻只允许一个下载任务，进度与结果通过信号回主线程渲染。
            old = getattr(self, "_model_download_worker", None)
            if old is not None and old.isRunning():
                _say("模型正在下载中，请稍候…")
                return
            worker = _ModelDownloadWorker(mgr, key, self)
            self._model_download_worker = worker

            def _on_progress(st):
                # DownloadStatus.state / progress 一律交给统一渲染，
                # 六个状态与百分比同时落到标签和进度条（§3.6）。
                # 槽在 worker 线程触发，切换回主线程再操作 QWidget。
                QMetaObject.invokeMethod(self, "_on_model_download_progress",
                                         Qt.QueuedConnection, Q_ARG(object, st))

            def _on_done(path):
                _refresh_model_progress(self, mgr.status(key))
                _say(f"模型已就绪：{path}")
                self._model_download_worker = None
                worker.deleteLater()

            def _on_failed(err):
                # ModelNotInstalledError 自带可读指引，原样展示，不改成笼统报错。
                _say(f"未安装离线模型：{err}")
                try:
                    _refresh_model_progress(self, mgr.status(key))
                except Exception:
                    pass
                self._model_download_worker = None
                worker.deleteLater()

            worker.progress.connect(_on_progress)
            worker.finished_ok.connect(_on_done)
            worker.failed.connect(_on_failed)
            worker.start()
            _say("开始下载离线模型…")
        except Exception as e:
            # ModelNotInstalledError 自带可读指引，原样展示，不改成笼统报错。
            _say(f"未安装离线模型：{e}")

    @Slot(object)
    def _on_model_download_progress(self, status):
        """模型下载进度回到 Qt 主线程后再刷新标签与进度条。"""
        _refresh_model_progress(self, status)

    def _on_learning_stats_clicked(self):
        """T05：学习统计入口，数据全部来自本机历史库（无数据就是 0，不填充假值）。"""
        try:
            from datetime import date

            from core.database import db
            from ui.learning_dialog import LearningDialog

            stats = dict(db.stats_daily(date.today()))
            stats.setdefault("streak", db.stats_streak(date.today()))
            dlg = LearningDialog()
            dlg.show_stats(stats)
            dlg.show()
        except (ImportError, NotImplementedError, AttributeError, TypeError) as e:
            # 项目约定：所有对话框统一走 ui.themed_dialog，不用平台原生弹窗。
            themed_dialog.info(self, "学习统计", f"统计暂不可用：{e}")

    def _apply_prompt_template(self, idx: int):
        if idx == 0:
            return
        tpl_name = self.cmb_prompt_tpl.currentText()
        # T05：业务一律用 core.styles 的单一数据源（import 别名，无本地镜像）。
        content = PROMPT_TEMPLATES.get(tpl_name)
        if content:
            self.txt_prompt.setPlainText(content)

    def _load_values(self):
        # 热键行：配置里的非法/重复项在 normalize 里已回退，这里如实显示回退结果。
        self._hotkey_values = normalize_hotkeys(self.config.get("hotkeys"))
        if hasattr(self, "_hotkey_badges"):
            self._refresh_hotkey_rows()
        if hasattr(self, "btn_go_main"):
            self.btn_go_main.setText(
                f"打开主工作台 ({_display_hotkey(self._hotkey_values['workbench'])})"
            )
        self.chk_triple_space.setChecked(self.config.get("triple_space_enabled", True))
        inv = self.config.get("max_interval_ms", 750)
        self.spn_interval.setValue(inv)
        self.slider_interval.setValue(inv)

        is_llm = self.config.get("engine", "free") == "llm"
        self.cmb_engine.setCurrentIndex(1 if is_llm else 0)
        self.card_llm.setVisible(is_llm)

        self.txt_url.setText(self.config.get("llm_api_url", "https://api.deepseek.com/v1"))
        self.txt_key.setText(self.config.get("llm_api_key", ""))
        self.txt_model.setText(self.config.get("llm_model", "deepseek-chat"))
        self.txt_prompt.setPlainText(self.config.get("llm_prompt", DEFAULT_CONFIG["llm_prompt"]))
        if hasattr(self, "chk_public_fallback"):
            self.chk_public_fallback.setChecked(bool(self.config.get("allow_public_fallback", False)))

        # 开机自启以任务计划实际状态为准（任务可能在设置外被删），
        # 查不到时退回配置文件里的值。
        chk_auto = getattr(self, "chk_auto_start", None)
        if chk_auto is not None:
            try:
                from core.autostart import is_autostart_enabled
                chk_auto.setChecked(is_autostart_enabled())
            except Exception:
                chk_auto.setChecked(bool(self.config.get("auto_start", False)))
            # 禁用勾选的情形与 core/autostart 的守卫保持一致，避免用户
            # 勾上又被拒绝的困惑：Windows 便携版禁用（提权风险）；
            # macOS 在磁盘映像里运行时禁用（装到本地后路径才稳定）；
            # Linux 用户级自启无此问题，不禁用。
            from core.platform import IS_MAC as _IS_MAC2, IS_WINDOWS as _IS_WIN2
            if _IS_WIN2 and get_channel() != "安装版":
                chk_auto.setChecked(False)
                chk_auto.setEnabled(False)
                chk_auto.setToolTip("仅安装版支持开机自启：便携版位于用户可写目录，提权自启有风险")
            elif _IS_MAC2 and os.path.abspath(sys.executable).startswith("/Volumes/"):
                chk_auto.setChecked(False)
                chk_auto.setEnabled(False)
                chk_auto.setToolTip("正在磁盘映像中运行：请先把应用装到 Applications，开机自启才能生效")
        # ---- T04：19 个新键回填到真实控件（键名与数量一个不变）----
        # 仍保留 T01 的 hasattr 保护：任一控件缺席时该键继续由
        # _gather_config 的兜底读配置，绝不丢键（NFR-5）。
        self._loading = True
        try:
            if hasattr(self, "cmb_default_tgt"):
                _select_code(self.cmb_default_tgt,
                             self.config.get("default_target_lang", DEFAULT_CONFIG["default_target_lang"]), "en")
            if hasattr(self, "cmb_other_tgt"):
                _select_code(self.cmb_other_tgt,
                             self.config.get("other_lang_target", DEFAULT_CONFIG["other_lang_target"]), "zh-CN")
            if hasattr(self, "cmb_en_action"):
                _select_code(self.cmb_en_action,
                             self.config.get("english_action", DEFAULT_CONFIG["english_action"]), "translate_zh")
            if hasattr(self, "cmb_default_style"):
                _select_code(self.cmb_default_style,
                             self.config.get("default_style", DEFAULT_CONFIG["default_style"]), "")
            if hasattr(self, "tbl_style_map"):
                self._style_seed = dict(self.config.get("style_process_map", DEFAULT_CONFIG["style_process_map"]))
                _refresh_style_map(self)
            if hasattr(self, "chk_glossary_case"):
                self.chk_glossary_case.setChecked(bool(self.config.get(
                    "glossary_case_sensitive", DEFAULT_CONFIG["glossary_case_sensitive"])))
            if hasattr(self, "chk_cache"):
                self.chk_cache.setChecked(bool(self.config.get("cache_enabled", DEFAULT_CONFIG["cache_enabled"])))
            if hasattr(self, "spn_cache_max"):
                self.spn_cache_max.setValue(int(self.config.get("cache_max_chars", DEFAULT_CONFIG["cache_max_chars"])))
            if hasattr(self, "spn_cache_limit"):
                self.spn_cache_limit.setValue(int(self.config.get("cache_limit", DEFAULT_CONFIG["cache_limit"])))
            if hasattr(self, "cmb_ocr_display"):
                _select_code(self.cmb_ocr_display,
                             self.config.get("ocr_display", DEFAULT_CONFIG["ocr_display"]), "card")
            if hasattr(self, "chk_clipboard"):
                self.chk_clipboard.setChecked(bool(self.config.get(
                    "clipboard_watch_enabled", DEFAULT_CONFIG["clipboard_watch_enabled"])))
            if hasattr(self, "spn_throttle"):
                self.spn_throttle.setValue(int(self.config.get(
                    "clipboard_throttle_ms", DEFAULT_CONFIG["clipboard_throttle_ms"])))
            if hasattr(self, "chk_stream"):
                self.chk_stream.setChecked(bool(self.config.get(
                    "llm_stream_enabled", DEFAULT_CONFIG["llm_stream_enabled"])))
            if hasattr(self, "cmb_tts_rate"):
                _select_code(self.cmb_tts_rate,
                             self.config.get("tts_rate", DEFAULT_CONFIG["tts_rate"]), "normal")
            if hasattr(self, "cmb_tts_lang"):
                _select_code(self.cmb_tts_lang,
                             self.config.get("tts_lang", DEFAULT_CONFIG["tts_lang"]), "auto")
            if hasattr(self, "cmb_offline_backend"):
                _select_code(self.cmb_offline_backend,
                             self.config.get("offline_backend", DEFAULT_CONFIG["offline_backend"]), "ollama")
            if hasattr(self, "txt_download_base"):
                self.txt_download_base.setText(str(self.config.get(
                    "model_download_base", DEFAULT_CONFIG["model_download_base"])))
            if hasattr(self, "cmb_ocr_lang"):
                _select_code(self.cmb_ocr_lang,
                             self.config.get("ocr_model_lang", DEFAULT_CONFIG["ocr_model_lang"]), "zh-CN")
            if hasattr(self, "lbl_review_stages"):
                stages = self.config.get("review_stages", DEFAULT_CONFIG["review_stages"])
                self.lbl_review_stages.setText(
                    "复习阶段：" + " / ".join(str(stage) for stage in stages) + " 天")
        finally:
            self._loading = False
        self._sync_provider_cards()

    # ---- T04：控件读取的统一兜底；控件缺席时仍读配置，绝不丢键 ----
    def _cfg_combo(self, attr: str, key: str) -> str:
        combo = getattr(self, attr, None)
        if combo is None:
            return self.config.get(key, DEFAULT_CONFIG[key])
        value = combo.currentData()
        return str(value) if value is not None else self.config.get(key, DEFAULT_CONFIG[key])

    def _cfg_checked(self, attr: str, key: str) -> bool:
        widget = getattr(self, attr, None)
        if widget is None:
            return bool(self.config.get(key, DEFAULT_CONFIG[key]))
        return bool(widget.isChecked())

    def _cfg_spin(self, attr: str, key: str) -> int:
        widget = getattr(self, attr, None)
        if widget is None:
            return int(self.config.get(key, DEFAULT_CONFIG[key]))
        return int(widget.value())

    def _cfg_text(self, attr: str, key: str) -> str:
        widget = getattr(self, attr, None)
        if widget is None:
            return str(self.config.get(key, DEFAULT_CONFIG[key]))
        return widget.text().strip()

    def _gather_config(self) -> dict:
        return {
            "engine": "llm" if self.cmb_engine.currentIndex() == 1 else "free",
            "hotkeys": dict(getattr(self, "_hotkey_values", normalize_hotkeys(self.config.get("hotkeys")))),
            "triple_space_enabled": self.chk_triple_space.isChecked(),
            "auto_start": self.chk_auto_start.isChecked() if hasattr(self, "chk_auto_start") else bool(self.config.get("auto_start", False)),
            "max_interval_ms": self.spn_interval.value(),
            "llm_api_url": self.txt_url.text().strip(),
            "llm_api_key": self.txt_key.text().strip(),
            "llm_model": self.txt_model.text().strip(),
            "llm_prompt": self.txt_prompt.toPlainText().strip(),
            "allow_public_fallback": self.chk_public_fallback.isChecked() if hasattr(self, "chk_public_fallback") else bool(self.config.get("allow_public_fallback", False)),
            # ---- 波 1（T01）冻结：19 个键一个不增不减，透传已换成控件读取 ----
            "default_target_lang": self._cfg_combo("cmb_default_tgt", "default_target_lang"),
            "other_lang_target": self._cfg_combo("cmb_other_tgt", "other_lang_target"),
            "english_action": self._cfg_combo("cmb_en_action", "english_action"),
            "default_style": self._cfg_combo("cmb_default_style", "default_style"),
            "style_process_map": _read_style_map(self),
            "glossary_case_sensitive": self._cfg_checked("chk_glossary_case", "glossary_case_sensitive"),
            "cache_enabled": self._cfg_checked("chk_cache", "cache_enabled"),
            "cache_max_chars": self._cfg_spin("spn_cache_max", "cache_max_chars"),
            "cache_limit": self._cfg_spin("spn_cache_limit", "cache_limit"),
            "ocr_display": self._cfg_combo("cmb_ocr_display", "ocr_display"),
            "clipboard_watch_enabled": self._cfg_checked("chk_clipboard", "clipboard_watch_enabled"),
            "clipboard_throttle_ms": self._cfg_spin("spn_throttle", "clipboard_throttle_ms"),
            "llm_stream_enabled": self._cfg_checked("chk_stream", "llm_stream_enabled"),
            "tts_rate": self._cfg_combo("cmb_tts_rate", "tts_rate"),
            "tts_lang": self._cfg_combo("cmb_tts_lang", "tts_lang"),
            "offline_backend": self._cfg_combo("cmb_offline_backend", "offline_backend"),
            "model_download_base": self._cfg_text("txt_download_base", "model_download_base"),
            "ocr_model_lang": self._cfg_combo("cmb_ocr_lang", "ocr_model_lang"),
            "review_stages": list(self.config.get("review_stages", DEFAULT_CONFIG["review_stages"])),
        }

    def _test_translation(self):
        self.lbl_status.setText("正在测试连接翻译中...")
        from core.translator import TranslationManager
        from ui.translate_worker import start_translate

        cfg = self._gather_config()
        mgr = TranslationManager(cfg)
        test_src = "今天天气真好，一起去公园散步吧。"

        is_llm = cfg.get("engine") == "llm"
        model_name = cfg.get("llm_model", "deepseek-chat")
        mode_desc = f"大模型 Pro 通道 ({model_name})" if is_llm else "内置免费极速通道 (免Key)"
        # 测试翻译放后台线程：离线回退时设置页不再冻住；结果回主线程弹窗。
        self._test_mode_desc = mode_desc
        start_translate(
            self, self._translate_workers, mgr.translate_to_en, test_src,
            self._on_test_translation_done,
        )

    def _on_test_translation_done(self, payload):
        test_src = payload["text"]
        mode_desc = self._test_mode_desc
        elapsed_ms = payload["elapsed_ms"]
        if payload.get("ok") and payload.get("result"):
            self.lbl_status.setText(f"✓ 测试成功！通道响应正常 ({elapsed_ms}ms)")
            dlg = TranslationTestDialog(
                parent=self,
                is_success=True,
                source_text=test_src,
                target_text=payload["result"],
                mode_name=mode_desc,
                elapsed_ms=elapsed_ms
            )
            dlg.exec()
        else:
            self.lbl_status.setText("❌ 测试失败，请检查网络或参数")
            dlg = TranslationTestDialog(
                parent=self,
                is_success=False,
                source_text=test_src,
                mode_name=mode_desc,
                elapsed_ms=elapsed_ms,
                error_msg=payload.get("error", "未知错误")
            )
            dlg.exec()

    def _save_and_apply(self):
        if self._editing_action is not None:
            self._cancel_hotkey_edit()
        # 运行时写入的键（稍后更新的版本号、模型校验值）不在 29 键冻结清单内，
        # 但保存配置时必须保留，否则点一次「保存并应用」就会被静默抹掉。
        new_cfg = dict(self.config or {})
        new_cfg.update(self._gather_config())
        err = validate_hotkeys(new_cfg.get("hotkeys"))
        if err:
            themed_dialog.warning(self, "热键无效", err + "，请重新修改后再保存。")
            return
        if not save_config(new_cfg):
            themed_dialog.error(self, "保存失败", "配置未能写入磁盘（见日志），请检查目录权限后重试。")
            self.lbl_status.setText("❌ 配置保存失败")
            return
        self.config = new_cfg
        self.config_changed.emit(new_cfg)
        if hasattr(self, "btn_go_main"):
            self.btn_go_main.setText(f"打开主工作台 ({new_cfg['hotkeys']['workbench']})")
        self.lbl_dirty.setVisible(False)
        self.lbl_status.setText("✓ 配置已保存并实时生效")
        themed_dialog.success(self, "保存成功", "所有偏好配置已成功保存并立即生效！")
        self.hide()
