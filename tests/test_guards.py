# -*- coding: utf-8 -*-
"""T03 验收测试（四）：跨文件契约、既有回退语义与隐私守卫。

跑法（仓库根目录）：python tests/test_guards.py

零 Qt、零真实网络：通道全部用 ``unittest.mock`` 替换，缓存用 ``:memory:``
SQLite 自建同结构表，不依赖 ``core.database`` 的模块级单例。与另外三个
T03 测试文件的分工：``test_translator_ext.py`` 管缓存/术语/流式行为，
``test_tts.py`` 管朗读，``test_replacer_guard.py`` 管三端源码接线，
本文件管「1.0.50 不能被改坏的契约」与跨模块边界。

覆盖点（架构 §5 T03 完成判据 + §6.5 NFR-2/3）：
- ``tests/test_translator.py`` 的 3 条公共回退断言仍在，且运行时逐条复验；
  ``allow_public_fallback`` 默认仍是 ``False``。
- ``_iter_sse_chunks`` 的 ``data:`` / ``[DONE]`` / 坏 JSON 解析口径。
- ``channel_fingerprint`` 绝不含 ``llm_api_key`` 明文；缓存键五要素任一变化必变。
- ``TranslateResult`` 四字段与空文本的零请求短路。
- 免费通道不启用流式；免费通道术语未命中只标记、不改写译文。
- ``engine == "offline"`` 时 ``ModelNotInstalledError`` 包装成 ``TranslationError``。
- 源码守卫：translator payload 无进程名、TTS ``on_done`` 仍第 2 位、
  ``main.py`` 三处 ``translate_func`` 全部指向 ``_inplace_translate``。
"""
import json
import os
import sqlite3
import sys
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.glossary import Glossary, GlossaryEntry
from core.offline_backend import BackendRegistry, ModelNotInstalledError
from core.translation_cache import TranslationCache, channel_fingerprint, make_cache_key
from core.translator import (
    FreeTranslator,
    LLMTranslator,
    TranslateResult,
    TranslationError,
    TranslationManager,
    _iter_sse_chunks,
)


def _read(*parts):
    """读取仓库内源码文本（统一 UTF-8，供源码级守卫使用）。"""
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def _memory_cache(enabled: bool = True) -> TranslationCache:
    """建一张与 ``_migrate_v1()`` 同结构的内存缓存表，返回绑定它的缓存对象。"""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE translation_cache (
            cache_key TEXT PRIMARY KEY,
            source_text TEXT,
            target_text TEXT,
            target_lang TEXT,
            channel TEXT,
            style TEXT,
            glossary_version INTEGER,
            created_at REAL,
            last_used REAL
        )
        """
    )
    return TranslationCache(lambda: conn, enabled=enabled, max_chars=1000, limit=5000)


def _manager(config: dict | None = None, cache: TranslationCache | None = None,
             glossary: Glossary | None = None) -> TranslationManager:
    """构造一个不落盘、不联网的 TranslationManager。"""
    cfg = dict(config or {})
    cfg.setdefault("engine", "free")
    return TranslationManager(
        cfg,
        cache=cache if cache is not None else _memory_cache(),
        glossary=glossary if glossary is not None else Glossary(),
    )


class ExistingFallbackGuardTest(unittest.TestCase):
    """1.0.50 的三条公共回退断言必须原样通过，默认开关不得被波 2 改坏。"""

    SRC = _read("tests", "test_translator.py")

    def test_three_fallback_assertions_are_still_present(self):
        for name in (
            "test_401_raises_and_never_falls_back",
            "test_non_auth_failure_without_fallback_raises",
            "test_non_auth_failure_with_fallback_uses_free_channels",
        ):
            self.assertIn(name, self.SRC)

    def test_allow_public_fallback_defaults_to_false(self):
        llm = LLMTranslator("https://api.deepseek.com/v1", "sk-test", "deepseek-chat")
        self.assertIs(llm.allow_public_fallback, False)

    def test_401_never_falls_back(self):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", None, None
            )

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            with mock.patch.object(
                FreeTranslator, "translate",
                side_effect=AssertionError("must not fall back on 401"),
            ):
                with self.assertRaises(TranslationError) as ctx:
                    LLMTranslator(
                        "https://api.deepseek.com/v1", "sk-test", "m"
                    ).translate("你好")
        self.assertIn("Key", str(ctx.exception))

    def test_non_auth_failure_without_fallback_raises_without_calling_free(self):
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
        ):
            with mock.patch.object(FreeTranslator, "translate") as free:
                with self.assertRaises(TranslationError):
                    LLMTranslator(
                        "https://api.deepseek.com/v1", "k", "m",
                        allow_public_fallback=False,
                    ).translate("你好")
        self.assertEqual(free.call_count, 0)

    def test_explicit_fallback_uses_free_channels(self):
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
        ):
            with mock.patch.object(FreeTranslator, "translate", return_value="Hello"):
                out = LLMTranslator(
                    "https://api.deepseek.com/v1", "k", "m",
                    allow_public_fallback=True,
                ).translate("你好")
        self.assertEqual(out, "Hello")


class SseParserTest(unittest.TestCase):
    """P5 的 SSE 解析：只产出 delta.content，坏块显式报错。"""

    def test_parses_delta_and_done(self):
        lines = [
            b"data: " + json.dumps(
                {"choices": [{"delta": {"content": "Hel"}}]}
            ).encode("utf-8") + b"\n",
            "data: " + json.dumps({"choices": [{"delta": {"content": "lo"}}]}),
            "data: [DONE]",
            "data: " + json.dumps({"choices": [{"delta": {"content": "ignored"}}]}),
        ]
        self.assertEqual(list(_iter_sse_chunks(lines)), ["Hel", "lo"])

    def test_ignores_non_data_lines_and_empty_choices(self):
        lines = [
            "event: ping",
            "data: " + json.dumps({"choices": []}),
            "data: " + json.dumps({"choices": [{"delta": {}}]}),
            "",
        ]
        self.assertEqual(list(_iter_sse_chunks(lines)), [])

    def test_bad_json_raises_translation_error(self):
        with self.assertRaises(TranslationError):
            list(_iter_sse_chunks(["data: {not json"]))

    def test_empty_stream_yields_nothing(self):
        self.assertEqual(list(_iter_sse_chunks([])), [])


class FingerprintGuardTest(unittest.TestCase):
    """缓存键算法冻结：五要素必变，API Key 绝不进入指纹（NFR-3）。"""

    BASE = {
        "engine": "llm",
        "llm_api_url": "https://api.deepseek.com/v1",
        "llm_model": "deepseek-chat",
        "llm_prompt": "global prompt",
    }

    def test_api_key_never_enters_fingerprint(self):
        without_key = channel_fingerprint(self.BASE)
        with_key = channel_fingerprint(dict(self.BASE, llm_api_key="sk-SUPER-SECRET"))
        self.assertEqual(without_key, with_key)
        self.assertNotIn("sk-SUPER-SECRET", with_key)
        self.assertEqual(len(with_key), 16)

    def test_every_channel_field_invalidates_fingerprint(self):
        base = channel_fingerprint(self.BASE)
        for key in ("engine", "llm_api_url", "llm_model", "llm_prompt"):
            changed = dict(self.BASE)
            changed[key] = str(changed[key]) + "-changed"
            self.assertNotEqual(base, channel_fingerprint(changed), key)

    def test_cache_key_depends_on_all_five_fields(self):
        base = make_cache_key("你好", "en", "ch", "social", 3)
        variants = (
            make_cache_key("你好!", "en", "ch", "social", 3),
            make_cache_key("你好", "ja", "ch", "social", 3),
            make_cache_key("你好", "en", "ch-2", "social", 3),
            make_cache_key("你好", "en", "ch", "business", 3),
            make_cache_key("你好", "en", "ch", "social", 4),
        )
        for variant in variants:
            self.assertNotEqual(base, variant)

    def test_cache_key_is_stable_hex_and_strips_text(self):
        key = make_cache_key("  你好  ", "en", "ch", "", 0)
        self.assertEqual(len(key), 64)
        self.assertEqual(key, make_cache_key("你好", "en", "ch", "", 0))
        int(key, 16)  # 必须是合法十六进制 SHA-256


class TranslateResultGuardTest(unittest.TestCase):
    """统一返回体与空文本短路（不发任何请求）。"""

    def test_fields_and_safe_defaults(self):
        result = TranslateResult("Hello")
        self.assertEqual(result.text, "Hello")
        self.assertFalse(result.from_cache)
        self.assertEqual(result.glossary_missed, [])
        self.assertEqual(result.channel, "")

    def test_missed_and_channel_are_independent_per_instance(self):
        first = TranslateResult("a")
        second = TranslateResult("b")
        first.glossary_missed.append("术语")
        self.assertEqual(second.glossary_missed, [])

    def test_empty_text_short_circuits_without_network(self):
        mgr = _manager()
        with mock.patch(
            "urllib.request.urlopen", side_effect=AssertionError("must not request")
        ):
            out = mgr.translate_with_meta("   ")
        self.assertEqual(out.text, "")
        self.assertFalse(out.from_cache)
        self.assertEqual(out.channel, mgr._channel)

    def test_cache_hit_is_flagged_from_cache(self):
        mgr = _manager({"engine": "free"})
        with mock.patch.object(FreeTranslator, "translate", return_value="Hello") as free:
            first = mgr.translate_with_meta("你好")
            second = mgr.translate_with_meta("你好")
        self.assertFalse(first.from_cache)
        self.assertTrue(second.from_cache)
        self.assertEqual(second.text, "Hello")
        self.assertEqual(free.call_count, 1)


class FreeChannelGuardTest(unittest.TestCase):
    """A9 / A10：免费通道不流式、术语未命中只提示。"""

    def test_free_channel_never_streams(self):
        deltas = []
        mgr = _manager({"engine": "free"})
        with mock.patch.object(FreeTranslator, "translate", return_value="Hello"):
            out = mgr.translate_with_meta("你好", on_delta=deltas.append)
        self.assertEqual(out.text, "Hello")
        self.assertEqual(deltas, [])

    def test_free_channel_glossary_miss_only_flags(self):
        glossary = Glossary(1, [GlossaryEntry("苹果", "Apple", False)])
        mgr = _manager({"engine": "free"}, glossary=glossary)
        with mock.patch.object(
            FreeTranslator, "translate", return_value="I like pingguo"
        ):
            out = mgr.translate_with_meta("苹果")
        self.assertEqual(out.text, "I like pingguo")
        self.assertEqual(out.glossary_missed, ["苹果"])

    def test_llm_system_prompt_only_contains_matched_entries(self):
        glossary = Glossary(
            2,
            [
                GlossaryEntry("苹果", "Apple", False),
                GlossaryEntry("香蕉", "Banana", False),
            ],
        )
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            resp = mock.MagicMock()
            resp.read.return_value = json.dumps(
                {"choices": [{"message": {"content": "I like Apple"}}]}
            ).encode("utf-8")
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        mgr = _manager({"engine": "llm", "llm_stream_enabled": False}, glossary=glossary)
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = mgr.translate_with_meta("苹果")
        system = captured["payload"]["messages"][0]["content"]
        self.assertIn("Apple", system)
        self.assertNotIn("Banana", system)
        self.assertNotIn("wechat", system.lower())
        self.assertNotIn("outlook", system.lower())
        self.assertEqual(out.text, "I like Apple")


class OfflineRoutingGuardTest(unittest.TestCase):
    """离线引擎：模型未安装必须显式报错，绝不静默回退在线通道。"""

    def test_missing_backend_raises_translation_error(self):
        mgr = _manager({"engine": "offline"})
        with mock.patch.object(BackendRegistry, "active", return_value=None):
            with self.assertRaises(TranslationError) as ctx:
                mgr.translate_with_meta("你好")
        self.assertIn("离线", str(ctx.exception))

    def test_model_not_installed_is_wrapped(self):
        backend = mock.MagicMock()
        backend.translate.side_effect = ModelNotInstalledError("未安装离线模型")
        mgr = _manager({"engine": "offline"})
        with mock.patch.object(BackendRegistry, "active", return_value=backend):
            with self.assertRaises(TranslationError) as ctx:
                mgr.translate_with_meta("你好")
        self.assertIn("未安装离线模型", str(ctx.exception))


class SourceContractGuardTest(unittest.TestCase):
    """源码级契约：进程名禁写、TTS 签名兼容、main.py 三处接线。"""

    TRANSLATOR = _read("core", "translator.py")
    TTS = _read("core", "tts.py")
    MAIN = _read("main.py")

    def test_translator_has_no_process_name_at_all(self):
        # payload / messages / 日志构造都不能出现进程名变量（NFR-2）。
        self.assertNotIn("process_name", self.TRANSLATOR)

    def test_tts_signature_keeps_on_done_second_and_locked_wrapper(self):
        self.assertIn(
            "def speak(self, text: str, on_done=None, lang=None, rate=None)", self.TTS
        )
        self.assertIn("def _speak_locked(self, text: str)", self.TTS)
        self.assertIn("def _speak_locked_ex(self, text: str, lang=None, rate=None)", self.TTS)
        self.assertIn("def is_speaking(self)", self.TTS)

    def test_main_uses_inplace_translate_three_times(self):
        self.assertEqual(
            self.MAIN.count("translate_func=self._inplace_translate,"), 3
        )
        self.assertNotIn(
            "translate_func=self.trans_mgr.translate_to_en", self.MAIN
        )
        self.assertIn("def _inplace_translate(self, text: str", self.MAIN)
        self.assertIn("self.replacer.config = new_cfg", self.MAIN)

    def test_translator_keeps_legacy_helpers(self):
        for token in (
            "def is_predominantly_chinese(text: str) -> bool:",
            "def split_text_chunks(",
            "def translate_to_en(self, text: str) -> str:",
            "def update_config(self, new_config:",
        ):
            self.assertIn(token, self.TRANSLATOR)


# ---------------------------------------------------------------------------
# T05 追加：产物 / 调优 / 隐私守卫（架构 §6.5 / §7.2 / NFR-7）。
# 上面的 T03 契约守卫逐字保留，不删不改；本段只做新增。
# ---------------------------------------------------------------------------
from core import languages

import subprocess
import tempfile

# 仓库里早就存在的构建 / 第三方包目录，不是「本批新增权重」，明确排除：
# .venv-build/Lib/site-packages（rapidocr / onnxruntime 自带 .onnx / .pth）、
# dist-1050/ 与 dist_new/（安装器解包）、release-staging/、mobile/android/.gradle
# （Gradle 的 *.bin 缓存）。这些目录本来就不会被纳入版本控制。
_T05_BUILD_PREFIXES = (
    ".venv-build/", ".venv/", "venv/", "dist-", "dist_new/", "release-staging/",
    "build/", "mobile/", "node_modules/", ".pytest_cache/", "__pycache__/",
)
_T05_SKIP_DIRS = {
    ".git", ".hg", ".svn", "__pycache__", ".pytest_cache", "node_modules",
    "dist", "dist_new", "build", "release-staging", "venv", ".venv",
}
_T05_SOURCE_DIRS = ("core", "ui", "tests", "tools", "docs", "packaging")
_T05_WEIGHT_SUFFIXES = (
    ".onnx", ".bin", ".pt", ".pth", ".ckpt", ".safetensors",
    ".weights", ".pb", ".tflite",
)
# requirements.txt 的 7 行依赖，逐字冻结（本批新增第三方包 0 个）。
_T05_FROZEN_DEPENDENCIES = (
    "PySide6-Essentials>=6.6",
    "pyperclip>=1.8",
    "Pillow>=10.0",
    "numpy>=1.26",
    "rapidocr-onnxruntime>=1.3",
    'pywin32>=306; sys_platform == "win32"',
    'python-xlib>=0.33; sys_platform == "linux"',
)
# 1.0.50 性能调优的 6 组字符串（逐字，test_ocr_tuning.py 也守着其中 3 个）。
_T05_TUNING_GROUPS = (
    ("USE_ANGLE_CLS = False",),
    ('DET_LIMIT_TYPE = "max"',),
    ("DET_LIMIT_SIDE_LEN = 1280",),
    ("rec_batch_num 保持默认 6", "默认 6"),
    ("det_box_thresh 保持库默认 0.5", "0.5"),
    ("def preload_async(self)", "def _warmup_once(self)", "_preload_started"),
)


def _git_output(args):
    """执行只读 git 命令；git 不可用 / 超时返回 ``None``（不冒充成功）。"""
    try:
        result = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=15
        )
        return result.stdout if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _is_weight(path):
    return path.lower().endswith(_T05_WEIGHT_SUFFIXES)


def _is_existing_build_artifact(path):
    """是否属于仓库里早就存在、且永远不会纳入版本控制的构建产物。"""
    normalized = path.replace("\\", "/")
    return normalized.startswith(_T05_BUILD_PREFIXES) or (
        "/site-packages/" in normalized or "/.gradle/" in normalized
    )


def _scan_source_weights(base):
    """扫描源码目录 + 仓库根文件里的权重文件（不依赖 git，兜底判定）。"""
    found = []
    for top in _T05_SOURCE_DIRS:
        directory = os.path.join(base, top)
        if not os.path.isdir(directory):
            continue
        for current, dirs, files in os.walk(directory):
            dirs[:] = [name for name in dirs if name not in _T05_SKIP_DIRS]
            for name in files:
                if _is_weight(name):
                    found.append(os.path.relpath(os.path.join(current, name), base))
    for name in os.listdir(base):
        path = os.path.join(base, name)
        if os.path.isfile(path) and _is_weight(name):
            found.append(name)
    return found


class ArtifactGuardTest(unittest.TestCase):
    """仓库内无新增权重、依赖行未变、下载器只用标准库。"""

    def test_no_model_weights_added_to_repository(self):
        # 判据 1：所有**纳入版本控制**的文件（`git ls-files`）都不允许有
        # 权重后缀。不管权重被塞进哪个目录，只要真被提交进包就一定被抓到。
        tracked_out = _git_output(["ls-files", "-z"])
        if tracked_out is not None:
            tracked = [path for path in tracked_out.split("\0") if path]
            self.assertTrue(tracked, "git ls-files 返回空列表，守卫无法判定")
            offenders = [path for path in tracked if _is_weight(path)]
            self.assertEqual(offenders, [], f"版本控制内出现权重文件：{offenders}")

        # 判据 2：本批新增（`git status --short` 的未跟踪 / 新增项）里，
        # 排除上述既有构建产物目录后仍不许出现权重文件。
        status_out = _git_output(["status", "--short", "--untracked-files=all"])
        if status_out is not None:
            new_paths = [line[3:].strip().strip('"') for line in status_out.splitlines() if len(line) > 3]
            offenders = [
                path for path in new_paths
                if _is_weight(path) and not _is_existing_build_artifact(path)
            ]
            self.assertEqual(offenders, [], f"本批新增权重文件：{offenders}")

        # 判据 3：不依赖 git 的源码目录兜底扫描（git 不可用时仍然有效）。
        self.assertEqual(
            _scan_source_weights(ROOT), [], "源码目录 / 仓库根出现权重文件"
        )

    def test_guard_still_detects_a_planted_weight(self):
        """反向自测：守卫不是「放宽到永远通过」，真有权重就必须报出来。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            os.makedirs(os.path.join(tmp, "core"))
            planted_core = os.path.join(tmp, "core", "evil_model.onnx")
            planted_root = os.path.join(tmp, "shipped_weights.bin")
            with open(planted_core, "wb") as handle:
                handle.write(b"fake")
            with open(planted_root, "wb") as handle:
                handle.write(b"fake")
            found = _scan_source_weights(tmp)
            self.assertIn(os.path.join("core", "evil_model.onnx"), found)
            self.assertIn("shipped_weights.bin", found)
            # 构建产物目录仍被排除（这里验证路径判定本身）。
            self.assertTrue(_is_existing_build_artifact("dist-1050/_internal/a.onnx"))
            self.assertTrue(_is_existing_build_artifact(".venv-build/Lib/site-packages/x.onnx"))
            self.assertFalse(_is_existing_build_artifact("core/evil_model.onnx"))

    def test_requirements_dependency_lines_are_unchanged(self):
        lines = [
            line.strip()
            for line in _read("requirements.txt").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertEqual(lines, list(_T05_FROZEN_DEPENDENCIES))

    def test_download_framework_uses_only_stdlib(self):
        source = _read("core", "offline_backend.py")
        for module in ("hashlib", "urllib.request", "tempfile", "os"):
            self.assertIn(module, source)
        self.assertNotIn("import requests", source)
        self.assertNotIn("import aiohttp", source)


class DefaultLanguageGuardTest(unittest.TestCase):
    """默认仍中英模型，老用户零感知（G / §6.6）。"""

    def test_default_ocr_lang_is_zh_cn(self):
        self.assertIn('"ocr_model_lang": "zh-CN"', _read("ui", "settings_window.py"))
        self.assertIn('"ocr_model_lang"', _read("core", "config_schema.py"))
        self.assertIn('"model_download_base"', _read("core", "config_schema.py"))
        self.assertIn('_DEFAULT_OCR_LANG = "zh-CN"', _read("core", "ocr.py"))
        self.assertEqual(languages.ocr_model_key("zh-CN"), "zh_en")
        self.assertEqual(languages.ocr_model_key("und"), "zh_en")
        self.assertEqual(languages.ocr_model_key("ja"), "ja")
        self.assertEqual(languages.ocr_model_key("ko"), "ko")

    def test_six_tuning_strings_are_preserved_verbatim(self):
        source = _read("core", "ocr.py")
        self.assertEqual(len(_T05_TUNING_GROUPS), 6)
        for group in _T05_TUNING_GROUPS:
            for literal in group:
                with self.subTest(literal=literal):
                    self.assertIn(literal, source)
        for literal in ("threading.RLock", "preload failed"):
            self.assertIn(literal, source)
        self.assertIn("ocr_engine.preload_async()", _read("main.py"))


class PrivacyGuardTest(unittest.TestCase):
    """缓存 / 术语表不随日志或 CSV 导出（NFR-2 / NFR-3）。"""

    def test_cache_and_glossary_are_not_exported(self):
        exporters = _read("core", "exporters.py")
        self.assertIn("CSV_COLUMNS: tuple[str, ...] = (", exporters)
        for banned in ("cache_get", "translation_cache", "match_entries", "Glossary", "debug_app.log"):
            self.assertNotIn(banned, exporters)
        columns_block = exporters.split("CSV_COLUMNS: tuple[str, ...] = (", 1)[1].split(")", 1)[0]
        for banned in ("Cache", "Glossary", "API", "Log"):
            self.assertNotIn(banned, columns_block)

        logging_source = _read("core", "logging.py")
        for banned in ("source_text", "target_text", "glossary", "cache_get", "llm_api_key"):
            self.assertNotIn(banned, logging_source)

        # OCR 日志只记尺寸 / 行数 / 分段耗时，不记识别出的正文。
        ocr_source = _read("core", "ocr.py")
        self.assertIn("lines=", ocr_source)
        self.assertNotIn("item[1]", ocr_source.split("_log_info(", 1)[1].split(")", 1)[0])


if __name__ == "__main__":
    unittest.main()
