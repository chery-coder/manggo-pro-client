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
from PySide6.QtCore import Qt, Signal, QSize, QEvent, QThread, QTimer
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
from core.logging import error as _log_error, debug as _log_debug
from core.version import get_version, get_channel
from core import updater
from core.settings_search import section_matches


def _display_hotkey(combo: str) -> str:
    """K05：展示层把组合键的 ``+`` 换成稿面/托盘使用的空格排版。

    数据层 ``DEFAULT_HOTKEYS`` / ``parse_hotkey`` / ``_hotkey_values`` 仍用
    ``Alt+Q`` 这类带加号的原值，只有 QLabel 徽章与托盘菜单用空格版；
    ``HotkeyEdit`` 输入框继续显示原值，保证 Enter 确认能正常解析。
    """
    return combo.replace("+", " ")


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

PROMPT_TEMPLATES = {
    "💼 职场商务 & 外企口语": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
    "🎓 学术论文 & 正式严谨": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
    "💬 社交日常 & 俚语口语": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
    "💻 极简代码注释 & 变量": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text."
}

# 2026-10-28：旧提示词把方向写死为“中文→英文”，与翻译器按输入自动
# 追加的方向冲突（英文输入时自相矛盾）。已保存的旧文案（默认/预设/
# 风格模板原文）精确匹配时迁移到中性版；用户自己改过的提示词一律不动。
_PROMPT_MIGRATION = {
    "You are a professional translator. Translate the given Chinese text directly into idiomatic, natural English. Output ONLY the English translation without quotes or explanations.": "You are a professional translator. Translate the given text accurately and naturally. Output ONLY the translation without quotes or explanations.",
    "You are an expert bilingual business communicator. Translate the given Chinese text into natural, polite, and professional workplace English. Output ONLY the translated text.": "You are an expert bilingual business communicator. Translate the given text into natural, polite, and professional workplace language. Output ONLY the translated text.",
    "You are an academic translation assistant. Translate the text into formal, precise academic English with rigorous terminology. Output ONLY the translation.": "You are an academic translation assistant. Translate the text into formal, precise academic language with rigorous terminology. Output ONLY the translation.",
    "You are a native English speaker. Translate the text into casual, authentic, and modern spoken English. Output ONLY the translation.": "You are a native speaker. Translate the text into casual, authentic, and modern spoken language. Output ONLY the translation.",
    "You are a software engineer. Translate the text into concise, professional English code comment or commit message format. Output ONLY the translated text.": "You are a software engineer. Translate the text into concise, professional code comment or commit message format. Output ONLY the translated text.",
}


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
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(to_save, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONFIG_FILE)
        return True
    except Exception as e:
        _log_error("CONFIG", f"Error saving config: {e}")
        try:
            os.remove(CONFIG_FILE + ".tmp")
        except Exception as e:
            _log_debug("CONFIG", f"tmp cleanup failed: {e}")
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
        lbl_foot_info = QLabel("通道就绪后，可在任意界面随时使用 3 次空格就地转译或 Alt+D 划词翻译。" if is_success else "请修改参数后再次测试。", self)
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
        if m & Qt.KeyboardModifier.AltModifier:
            mods.append("Alt")
        if m & Qt.KeyboardModifier.ControlModifier:
            mods.append("Ctrl")
        if m & Qt.KeyboardModifier.ShiftModifier:
            mods.append("Shift")
        main = _qt_key_name(key)
        if main is None:
            self.invalid.emit("该按键不支持作为热键主键，请用字母、数字、F1-F12 或 Space。")
            return
        if not mods:
            self.invalid.emit("请带上 Alt / Ctrl / Shift 再按一次（单独按键不能做全局热键）。")
            return
        combo = "+".join(mods + [main])
        parsed = parse_hotkey(combo)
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
    ["about"],                                             # 0 常规偏好
    ["hotkeys", "trigger"],                                # 1 快捷键管理（含触发特性）
    ["engine", "glossary"],                                # 2 AI 翻译通道（术语 / 缓存 / 流式）
    ["about", "hotkeys", "models", "privacy", "learning"], # 3 截图 & OCR（模型 / 隐私 / 学习）
    ["hotkeys", "about", "learning"],                      # 4 语音听写输入（语速 / 朗读 / 复习）
    ["about", "engine"],                                   # 5 关于与在线更新
]

# 导航图标色（按设计稿：灰 / 橙 / 绿 / 蓝 / 紫 / 蓝；橙走 theme.WARM_ACCENT 常量）。
_NAV_BLUE = "#3B82F6"
_NAV_PURPLE = "#8B5CF6"

_NAV_ITEMS: list[tuple[str, str, str, str]] = [
    ("sliders", "常规偏好", "开机启动 · 外观主题", theme.SECONDARY),
    ("keyboard", "快捷键管理", "3 连空格 · 全局热键", theme.WARM_ACCENT),
    ("sparkle", "AI 翻译通道", "DeepSeek · 通义 · 本地", theme.BRAND_GREEN),
    ("frame", "截图 & OCR", "RapidOCR 本地离线引擎", _NAV_BLUE),
    ("mic", "语音听写输入", "Alt+Space 实时灵动收音", _NAV_PURPLE),
    ("info", "关于与在线更新", "SHA256 安全校验 · 自动更新", _NAV_BLUE),
]

# 服务商卡：preset_key 必须与 PRESETS 的 key 精确一致，
# 供 _on_provider_selected() 反查 cmb_preset.setCurrentIndex() → 既有 _apply_preset()。
# 卡片放进横向滑动条（_HScrollArea），选项多于可视宽度即出现滚动条；
# 下方补了 DeepSeek-R1 / OpenAI 两张（PRESETS 里本就有，之前没收进卡片）。
_PROVIDERS: list[tuple[str, str, str, str, str]] = [
    ("DeepSeek V3 / R1", "极高性价比与卓越的中文润色质量", "186ms",
     "bolt", "DeepSeek (官方)"),
    ("阿里通义千问 (Qwen-Max)", "国内稳定直连，无网络墙限制", "145ms",
     "diamond", "通义千问 (DashScope)"),
    ("Ollama 本地", "本地离线运行，数据不出设备，零 API 成本", "—",
     "terminal", "本地 Ollama (Qwen2.5)"),
    ("DeepSeek-R1 推理版", "深度推理，复杂长句翻译更稳", "—",
     "bolt", "DeepSeek-R1 (推理版)"),
    ("OpenAI GPT-4o", "全球通用模型，多语言质量稳定", "—",
     "sparkle", "OpenAI (GPT-4o-mini)"),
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

        self._icon = QLabel(self)
        self._icon.setObjectName("NavItemIcon")
        self._icon.setFixedSize(18, 18)
        self._icon.setScaledContents(True)
        root.addWidget(self._icon, 0, Qt.AlignVCenter)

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
        """设置选中态：属性选择器 + polish；同时把主标题切成绿字加粗。"""
        self._selected = bool(on)
        self.setProperty("selected", "true" if self._selected else "false")
        P = theme.PALETTES.get(theme.current_mode(), theme.PALETTES["light"])
        color = P["brand_green_deep"] if self._selected else P["ink"]
        weight = 700 if self._selected else 600
        self._title.setStyleSheet(
            f"color: {color}; font-size: {theme.FS_HEAD}px; "
            f"font-weight: {weight}; background: transparent;"
        )
        self.style().polish(self)

    def apply_mode(self, mode: str) -> None:
        """主题切换时刷新行内字色与图标（行内样式不随 QSS 自动变）。"""
        P = theme.PALETTES.get(mode, theme.PALETTES["light"])
        self._subtitle.setStyleSheet(
            f"color: {P['secondary']}; font-size: {theme.FS_BADGE}px; "
            "background: transparent;"
        )
        self._icon.setPixmap(
            icons.create_line_icon(self._icon_kind, self._icon_color, 18)
            .pixmap(QSize(18, 18))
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
QScrollArea#CardList {{ background: transparent; border: none; }}
QFrame#NotesBlock {{
    background-color: {P['surface_muted']};
    border-radius: {theme.RADIUS_INPUT}px;
}}
QLabel#WarnHint {{
    background-color: {P['brand_green_soft']};
    color: {theme.WARM_ACCENT};
    border-radius: {theme.RADIUS_BTN}px;
    padding: 4px {theme.SPACE_CTRL}px;
    font-size: {theme.FS_BADGE}px;
    font-weight: 600;
}}
QPushButton#AdvancedToggle {{
    background: transparent;
    border: none;
    color: {P['secondary']};
    font-size: {theme.FS_AUX}px;
    text-align: left;
    padding: 4px 0px;
}}
QPushButton#AdvancedToggle:hover {{ color: {P['brand_green_deep']}; }}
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
    background-color: {P['surface_muted']};
    color: {P['ink']};
    font-weight: 600;
    padding: 3px 10px;
    border-radius: 6px;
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
        root_layout.setContentsMargins(0, 0, 0, 0)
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
        footer.setFixedHeight(62)
        footer.setObjectName("SettingsFooter")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(28, 0, 28, 0)

        self.lbl_status = QLabel("", footer)
        self.lbl_status.setStyleSheet(f"color: {theme.SUCCESS_DARK}; font-size: 12px; font-weight: 500;")
        f_layout.addWidget(self.lbl_status)

        f_layout.addStretch()

        self.lbl_dirty = QLabel("● 有未保存更改", footer)
        self.lbl_dirty.setStyleSheet(f"color: {theme.ACCENT}; font-size: 12px;")
        self.lbl_dirty.setVisible(False)
        f_layout.addWidget(self.lbl_dirty)

        self.btn_test = QPushButton("测试当前翻译", footer)
        self.btn_test.setProperty("class", "SecondaryBtn")
        self.btn_test.clicked.connect(self._test_translation)
        f_layout.addWidget(self.btn_test)

        self.btn_save = QPushButton("保存并应用", footer)
        self.btn_save.setProperty("class", "PrimaryBtn")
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
        h_layout.addWidget(lbl_head)
        h_layout.addStretch(1)
        lbl_ver = QLabel("V1.2", header)
        lbl_ver.setObjectName("NavVersion")
        h_layout.addWidget(lbl_ver)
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
        self._sync_provider_cards(preset_key)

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
    # page[0] 常规偏好（新增）：搜索 / 主工作台 / 主题三选 / 开机自启 / 更新 / 关于片段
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

        self.btn_go_main = QPushButton("打开主工作台 (Alt+M)", container)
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

        # 开机启动与在线更新
        l.addWidget(make_section_bar("开机启动与在线更新"))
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

        update_row = QHBoxLayout()
        self.btn_check_update = QPushButton("检查更新")
        # 挂主题的带边框次按钮 class：macOS 原生按钮只剩一行裸文字，
        # 用户看不出能点（实测反馈），三平台统一用 SecondaryBtn。
        self.btn_check_update.setProperty("class", "SecondaryBtn")
        self.btn_check_update.clicked.connect(self._on_check_update)
        update_row.addWidget(self.btn_check_update)
        self.lbl_update_status = QLabel("点击检查更新，查看是否有新版本。")
        self.lbl_update_status.setObjectName("FieldDesc")
        self.lbl_update_status.setWordWrap(True)
        update_row.addWidget(self.lbl_update_status, 1)
        sc_layout.addLayout(update_row)
        self._inline_desc_labels.append(self.lbl_update_status)
        l.addWidget(sys_card)

        # 关于片段（纯展示，业务控件已在上方创建，此处不重复建实例）
        l.addWidget(make_section_bar("关于 Manggo Pro"))
        about_card = QFrame(container)
        about_card.setObjectName("GeneralCard")
        ac_layout = QVBoxLayout(about_card)
        ac_layout.setContentsMargins(20, 16, 20, 16)
        ac_layout.setSpacing(6)
        lbl_app = QLabel("Manggo Pro Client 桌面客户端", about_card)
        lbl_app.setProperty("class", "SectionTitle")
        ac_layout.addWidget(lbl_app)
        lbl_ver = QLabel(
            f"版本号：{get_version()}（{get_channel()}）| 纯本地运行", about_card
        )
        lbl_ver.setObjectName("VersionLine")
        ac_layout.addWidget(lbl_ver)
        l.addWidget(about_card)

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
        # 可改范围按平台后端能力：Windows 四项全可改；macOS/Linux 的钩子
        # 只注册了划选与截图两个动作（工作台/语音未接入这两平台），所以
        # 这两项可改、其余只作展示。主程序保存时对各平台钩子统一调
        # update_hotkeys，改完即时生效（此前界面按“非 Windows 无钩子”
        # 一律锁死，是钩子上线前的旧守卫，用户截图里能看到）。
        self._hotkey_values = normalize_hotkeys(self.config.get("hotkeys"))
        self._hotkey_badges = {}
        self._hotkey_edits = {}
        self._hotkey_cancel_btns = {}
        self._hotkey_hints = {}
        self._editing_action = None

        # (动作 key, 徽章文字, 功能名, 说明)；4 行按设计稿逐字。
        rows = [
            ("selection", None, "划选文本翻译", "选中文字后按下，弹出悬浮翻译卡片"),
            ("screenshot", None, "截图 OCR 翻译", "框选屏幕区域，本地识别后翻译 · Enter 确认，Esc 取消"),
            ("workbench", None, "呼出翻译工作台", "仅 Windows；macOS / Linux 从托盘菜单打开"),
            ("voice", None, "语音听写", "仅 Windows，调用系统听写（Win + H）"),
        ]

        editable_actions = set()
        if IS_WINDOWS:
            editable_actions = {a for a, *_ in rows if a is not None}
        elif IS_MAC or IS_LINUX:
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
        if IS_WINDOWS:
            _hk_text = "修改方法：点组合键变成输入框后直接按下组合键（需带 Alt / Ctrl / Shift，Win 键不支持）；Enter 确认，Esc 取消。"
        elif IS_MAC or IS_LINUX:
            _hk_text = "修改方法：点组合键变成输入框后直接按下组合键（需带 Alt / Ctrl / Shift）；Enter 确认，Esc 取消。工作台与语音输入暂仅 Windows 支持，其组合键在此只作展示。"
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
        # widgetResizable=False：内容保持自身宽度（各卡固定宽之和），比视口宽时由
        # 内部横向滚动条接管；若为 True 会把内容压成视口宽、卡片被挤扁且无滚动。
        provider_scroll.setWidgetResizable(False)
        provider_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        provider_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        provider_scroll.setFrameShape(QFrame.NoFrame)
        # 横向撑满父容器：min width 0 允许被父布局压到视口宽（否则卡片固定宽会撑破
        # 父容器、直接被窗口边缘裁掉）；竖向固定一卡高度，避免卡片被纵向裁切。
        provider_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # 高度留出“卡片下方 → 滚动条”的间隙（见下方 QSS 的 scrollbar margin-top），
        # 否则滚动条会紧贴卡片底部。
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
            card.setFixedWidth(240)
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
        self.btn_toggle_key = QPushButton("👁️ 显示密钥")
        self.btn_toggle_key.setProperty("class", "TextBtn")
        self.btn_toggle_key.clicked.connect(self._toggle_key_visibility)
        h_key_title.addWidget(self.btn_toggle_key)
        cl_layout.addLayout(h_key_title)

        self.txt_key = QLineEdit()
        self.txt_key.setEchoMode(QLineEdit.Password)
        # 稿面为掩码圆点：Qt 在空值时会明文绘制 placeholder，故 placeholder
        # 本身也用掩码圆点。只改显示，text() / _gather_config / _load_values
        # / btn_toggle_key 的 Normal↔Password 切换语义一行未动。
        self.txt_key.setPlaceholderText("••••••••••••••••")
        cl_layout.addWidget(self.txt_key)

        lbl_fallback = QLabel("大模型失败时回退到免费通道", conn_card)
        lbl_fallback.setObjectName("FieldTitle")
        cl_layout.addWidget(lbl_fallback)
        lbl_fallback_desc = QLabel("开启后失败的文本会发给公共接口，默认关闭", conn_card)
        lbl_fallback_desc.setObjectName("FieldDesc")
        lbl_fallback_desc.setWordWrap(True)
        cl_layout.addWidget(lbl_fallback_desc)
        self._inline_desc_labels.append(lbl_fallback_desc)
        self._inline_title_labels.append(lbl_fallback)

        self.chk_public_fallback = QCheckBox("启用回退（默认关闭）")
        cl_layout.addWidget(self.chk_public_fallback)
        l.addWidget(conn_card)

        # 高级折叠区：txt_model / txt_prompt / cmb_prompt_tpl 不删功能，收纳于此。
        btn_advanced = QPushButton("▸ 高级（模型名称 · 提示词 · 风格模板）", container)
        btn_advanced.setObjectName("AdvancedToggle")
        btn_advanced.setCheckable(True)
        btn_advanced.setChecked(False)
        l.addWidget(btn_advanced)

        advanced = QWidget(container)
        advanced.setObjectName("AdvancedPane")
        adv_layout = QVBoxLayout(advanced)
        adv_layout.setContentsMargins(0, 0, 0, 0)
        adv_layout.setSpacing(10)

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
        btn_advanced.toggled.connect(advanced.setVisible)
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

        lbl_title = QLabel("Alt+Space 实时灵动收音", card)
        lbl_title.setObjectName("FieldTitle")
        c_layout.addWidget(lbl_title)
        self._inline_title_labels.append(lbl_title)
        lbl_status = QLabel("仅 Windows，调用系统听写（Win + H）", card)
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

        # 本页保留原有两张卡片，但 chk_auto_start / btn_check_update /
        # lbl_update_status 已移入 page[0]，此处不再重复建实例（一份控件
        # 只能有一个 parent）。
        l.addWidget(make_section_bar("关于与在线更新"))
        card = QFrame(container)
        card.setObjectName("AboutCard")
        c_l = QVBoxLayout(card)
        c_l.setContentsMargins(20, 20, 20, 20)
        c_l.setSpacing(12)

        lbl_app_name = QLabel("Manggo Pro Client 桌面客户端", card)
        lbl_app_name.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        lbl_app_name.setStyleSheet(f"color: {theme.ACCENT};")
        c_l.addWidget(lbl_app_name)

        # 真实版本号：以前这里写死的 "v2.0 Pro Edition" 是假版本，已作废；
        # 现在读 packaging/VERSION（见 core/version.py）。
        lbl_ver = QLabel(
            f"版本号：{get_version()}（{get_channel()}）| 纯本地运行"
        )
        lbl_ver.setStyleSheet(f"color: {theme.TEXT_GRAY600}; font-size: 12px;")
        c_l.addWidget(lbl_ver)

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
            note.setStyleSheet(f"color: {theme.TEXT_GRAY600}; font-size: 12px; background: transparent;")
            n_layout.addWidget(note)
        c_l.addWidget(notes)

        lbl_sha = QLabel("下载后会按 SHA256SUMS 校验，不一致将丢弃更新包。", card)
        lbl_sha.setObjectName("ShaHint")
        lbl_sha.setWordWrap(True)
        c_l.addWidget(lbl_sha)
        self._inline_desc_labels.append(lbl_sha)
        l.addWidget(card)

        # 运行状态卡片：与应用信息分开，状态一目了然。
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
        parsed = parse_hotkey(combo)
        if parsed is None:
            self.lbl_hotkey_status.setText("组合键无效：需带 Alt / Ctrl / Shift，主键用字母、数字、F1-F12 或 Space。")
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
        self.lbl_hotkey_status.setText(f"已修改【{ACTION_NAMES[action]}】：{combo}，点底部【保存并应用】后生效。")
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
        self.lbl_hotkey_status.setText("已恢复默认组合键，点底部【保存并应用】后生效。")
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
            script = updater.write_install_script(
                updater.build_windows_setup_script(
                    os.getpid(), meta["path"], sys.executable
                ),
                work_dir, "install.ps1",
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", script],
                creationflags=0x00000008 | 0x08000000,
            )
        elif kind == "win_portable":
            script = updater.write_install_script(
                updater.build_windows_portable_script(
                    os.getpid(), meta["staged"],
                    os.path.dirname(sys.executable), sys.executable,
                ),
                work_dir, "install.ps1",
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", script],
                creationflags=0x00000008 | 0x08000000,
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
            self.btn_toggle_key.setText("🙈 隐藏密钥")
        else:
            self.txt_key.setEchoMode(QLineEdit.Password)
            self.btn_toggle_key.setText("👁️ 显示密钥")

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

    def _apply_prompt_template(self, idx: int):
        if idx == 0:
            return
        tpl_name = self.cmb_prompt_tpl.currentText()
        content = PROMPT_TEMPLATES.get(tpl_name)
        if content:
            self.txt_prompt.setPlainText(content)

    def _load_values(self):
        # 热键行：配置里的非法/重复项在 normalize 里已回退，这里如实显示回退结果。
        self._hotkey_values = normalize_hotkeys(self.config.get("hotkeys"))
        if hasattr(self, "_hotkey_badges"):
            self._refresh_hotkey_rows()
        if hasattr(self, "btn_go_main"):
            self.btn_go_main.setText(f"打开主工作台 ({self._hotkey_values['workbench']})")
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
        # ---- 波 1（T01）骨架：19 个新键的回填占位 ----
        # 控件由 T04 创建；骨架阶段一律用 hasattr 保护，只把配置值读进局部
        # 变量，保证「加载 → 保存」链路不丢键。T04 把每个 ``_v = ...``
        # 替换为对应控件的 setCurrentIndex / setChecked / setValue 即可，
        # **不得增删键名**（键集合已在 T01 冻结）。
        if hasattr(self, "cmb_default_tgt"):
            _v = self.config.get("default_target_lang", DEFAULT_CONFIG["default_target_lang"])
        if hasattr(self, "cmb_other_tgt"):
            _v = self.config.get("other_lang_target", DEFAULT_CONFIG["other_lang_target"])
        if hasattr(self, "cmb_en_action"):
            _v = self.config.get("english_action", DEFAULT_CONFIG["english_action"])
        if hasattr(self, "cmb_default_style"):
            _v = self.config.get("default_style", DEFAULT_CONFIG["default_style"])
        if hasattr(self, "tbl_style_map"):
            _v = self.config.get("style_process_map", DEFAULT_CONFIG["style_process_map"])
        if hasattr(self, "chk_glossary_case"):
            _v = self.config.get("glossary_case_sensitive", DEFAULT_CONFIG["glossary_case_sensitive"])
        if hasattr(self, "chk_cache"):
            _v = self.config.get("cache_enabled", DEFAULT_CONFIG["cache_enabled"])
        if hasattr(self, "spn_cache_max"):
            _v = self.config.get("cache_max_chars", DEFAULT_CONFIG["cache_max_chars"])
        if hasattr(self, "spn_cache_limit"):
            _v = self.config.get("cache_limit", DEFAULT_CONFIG["cache_limit"])
        if hasattr(self, "cmb_ocr_display"):
            _v = self.config.get("ocr_display", DEFAULT_CONFIG["ocr_display"])
        if hasattr(self, "chk_clipboard"):
            _v = self.config.get("clipboard_watch_enabled", DEFAULT_CONFIG["clipboard_watch_enabled"])
        if hasattr(self, "spn_throttle"):
            _v = self.config.get("clipboard_throttle_ms", DEFAULT_CONFIG["clipboard_throttle_ms"])
        if hasattr(self, "chk_stream"):
            _v = self.config.get("llm_stream_enabled", DEFAULT_CONFIG["llm_stream_enabled"])
        if hasattr(self, "cmb_tts_rate"):
            _v = self.config.get("tts_rate", DEFAULT_CONFIG["tts_rate"])
        if hasattr(self, "cmb_tts_lang"):
            _v = self.config.get("tts_lang", DEFAULT_CONFIG["tts_lang"])
        if hasattr(self, "cmb_offline_backend"):
            _v = self.config.get("offline_backend", DEFAULT_CONFIG["offline_backend"])
        if hasattr(self, "txt_download_base"):
            _v = self.config.get("model_download_base", DEFAULT_CONFIG["model_download_base"])
        if hasattr(self, "cmb_ocr_lang"):
            _v = self.config.get("ocr_model_lang", DEFAULT_CONFIG["ocr_model_lang"])
        if hasattr(self, "lbl_review_stages"):
            _v = self.config.get("review_stages", DEFAULT_CONFIG["review_stages"])
        self._sync_provider_cards()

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
            # ---- 波 1（T01）冻结：19 个新键一次性写全，全部透传 ----
            # 控件由 T04 创建；T04 / T05 只允许把下面的「透传」替换为
            # 控件读取，**禁止增删任何键**（NFR-5 / 架构 §4.2）。
            "default_target_lang": self.config.get("default_target_lang", DEFAULT_CONFIG["default_target_lang"]),
            "other_lang_target": self.config.get("other_lang_target", DEFAULT_CONFIG["other_lang_target"]),
            "english_action": self.config.get("english_action", DEFAULT_CONFIG["english_action"]),
            "default_style": self.config.get("default_style", DEFAULT_CONFIG["default_style"]),
            "style_process_map": dict(self.config.get("style_process_map", DEFAULT_CONFIG["style_process_map"])),
            "glossary_case_sensitive": self.config.get("glossary_case_sensitive", DEFAULT_CONFIG["glossary_case_sensitive"]),
            "cache_enabled": self.config.get("cache_enabled", DEFAULT_CONFIG["cache_enabled"]),
            "cache_max_chars": self.config.get("cache_max_chars", DEFAULT_CONFIG["cache_max_chars"]),
            "cache_limit": self.config.get("cache_limit", DEFAULT_CONFIG["cache_limit"]),
            "ocr_display": self.config.get("ocr_display", DEFAULT_CONFIG["ocr_display"]),
            "clipboard_watch_enabled": self.config.get("clipboard_watch_enabled", DEFAULT_CONFIG["clipboard_watch_enabled"]),
            "clipboard_throttle_ms": self.config.get("clipboard_throttle_ms", DEFAULT_CONFIG["clipboard_throttle_ms"]),
            "llm_stream_enabled": self.config.get("llm_stream_enabled", DEFAULT_CONFIG["llm_stream_enabled"]),
            "tts_rate": self.config.get("tts_rate", DEFAULT_CONFIG["tts_rate"]),
            "tts_lang": self.config.get("tts_lang", DEFAULT_CONFIG["tts_lang"]),
            "offline_backend": self.config.get("offline_backend", DEFAULT_CONFIG["offline_backend"]),
            "model_download_base": self.config.get("model_download_base", DEFAULT_CONFIG["model_download_base"]),
            "ocr_model_lang": self.config.get("ocr_model_lang", DEFAULT_CONFIG["ocr_model_lang"]),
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
        new_cfg = self._gather_config()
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
