"""浏览器插件本地桥接服务（零第三方依赖、零 Qt）。

浏览器插件运行在扩展沙箱里，没法直接复用桌面端的翻译通道、SQLite 历史与
生词本。本模块在 **127.0.0.1** 上起一个极小的 HTTP 服务，把桌面端能力以
只读配置 + 翻译 + 写历史/生词本 + 朗读的形式暴露给插件。

设计约束（改动前请先读）：
- 只监听回环地址；绝不接受 ``0.0.0.0``，也绝不写进 PyInstaller 的对外端口。
- 默认不要求 token：靠 **Origin 扩展来源白名单 + Host 回环校验 + 只监听回环**
  三层挡住普通网页和 DNS rebinding。设置环境变量 ``MANGGO_BRIDGE_TOKEN``
  后才会强制校验 ``X-Manggo-Token`` / ``Authorization: Bearer``。
- ``/config`` 只回脱敏字段，**永远不返回 API Key / API URL / 选区正文**。
- 日志只记长度与状态码，不记正文、不记 Key（与 core.logging 的隐私口径一致）。
- 所有依赖（翻译器、数据库、配置、日志）都由 AppCoordinator 注入，本模块
  顶层不 import PySide6、不 import database（后者顶层会建表），方便零 Qt 单测。
- 服务启动失败绝不能拖垮主程序：``start_bridge()`` 吞掉所有异常并返回 None。

手动运行（不启动桌面 UI，便于调试/单测）：

    python -m core.bridge_server            # 用内置假翻译器起服务
    MANGGO_BRIDGE_PORT=17839 python -m core.bridge_server
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

BRIDGE_PROTOCOL = 1
DEFAULT_PORT = 17839
PORT_ATTEMPTS = 12
MAX_BODY_BYTES = 256 * 1024
MAX_TEXT_CHARS = 8000

STATE_FILENAME = "manggo-bridge.json"
ENV_PORT = "MANGGO_BRIDGE_PORT"
ENV_DISABLE = "MANGGO_BRIDGE_DISABLE"
ENV_TOKEN = "MANGGO_BRIDGE_TOKEN"

_EXTENSION_ORIGINS = (
    "chrome-extension://",
    "moz-extension://",
    "safari-web-extension://",
    "edge-extension://",
)
_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "::1")
_ALLOWED_SOURCE_TYPES = (
    "browser_selection",
    "browser_triple_space",
    "browser_popup",
    "browser_context_menu",
    "browser_ocr",
)


def _log_info(tag: str, message: str, logger: Optional[Callable] = None) -> None:
    if logger is not None:
        try:
            logger("INFO", tag, message)
        except Exception:
            pass
        return
    try:
        from core.logging import info as _info

        _info(tag, message)
    except Exception:
        pass


def _log_error(tag: str, message: str, logger: Optional[Callable] = None) -> None:
    if logger is not None:
        try:
            logger("ERROR", tag, message)
        except Exception:
            pass
        return
    try:
        from core.logging import error as _error

        _error(tag, message)
    except Exception:
        pass


def state_file_path() -> str:
    """桥接状态文件落在与主程序相同的数据目录（复用 core.paths 的可写兜底）。"""
    try:
        from core.paths import data_file

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return data_file(os.path.join(root, STATE_FILENAME))
    except Exception:
        return os.path.join(os.path.expanduser("~"), STATE_FILENAME)


def origin_allowed(origin: str) -> bool:
    """扩展来源才放行；普通网页的 Origin 一定是 https://...，直接拒绝。

    无 Origin（部分浏览器后台 fetch / curl 诊断）也放行，此时靠 Host 校验、
    回环绑定与可选 token 兜底。浏览器不允许网页伪造 Origin 头，所以这层
    白名单足以挡住"任意网站静默调用本机翻译"。
    """
    if not origin:
        return True
    value = origin.strip().lower()
    if value in ("null", "file://", "about:blank"):
        return False
    return value.startswith(_EXTENSION_ORIGINS)


def host_allowed(host_header: str) -> bool:
    """DNS rebinding 防护：Host 必须是回环地址（可带端口）。"""
    if not host_header:
        return False
    value = host_header.strip().lower()
    if value.startswith("["):  # IPv6 字面量 [::1]:17839
        name = value[1: value.find("]")] if "]" in value else value
    else:
        name = value.split(":", 1)[0]
    return name in _ALLOWED_HOSTS


def token_matches(headers: Any, expected: str) -> bool:
    """expected 为空 = 不启用强制鉴权。比较用 hmac.compare_digest 防时序侧信道。"""
    if not expected:
        return True
    got = ""
    try:
        got = headers.get("X-Manggo-Token") or ""
        if not got:
            auth = headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                got = auth[7:].strip()
    except Exception:
        return False
    if not got:
        return False
    return hmac.compare_digest(str(got), str(expected))


def public_config(config: Optional[Dict[str, Any]], version: str = "") -> Dict[str, Any]:
    """返回可安全交给插件的配置（脱敏；字段名与桌面端 DEFAULT_CONFIG 对齐）。"""
    cfg = config or {}
    return {
        "version": version or "未知",
        "protocol": BRIDGE_PROTOCOL,
        "engine": cfg.get("engine", "free"),
        "defaultTargetLang": cfg.get("default_target_lang", "en"),
        "otherLangTarget": cfg.get("other_lang_target", "zh-CN"),
        "englishAction": cfg.get("english_action", "translate_zh"),
        "defaultStyle": cfg.get("default_style", ""),
        "cacheEnabled": bool(cfg.get("cache_enabled", True)),
        "tripleSpaceEnabled": bool(cfg.get("triple_space_enabled", True)),
        # 明确不返回：llm_api_key / llm_api_url / llm_prompt / hotkeys / 任何正文
    }


def resolve_translation_params(text: str, payload: Dict[str, Any], config: Dict[str, Any]) -> Dict[str, Any]:
    """把插件请求解析成 TranslationManager 的参数。

    ``action=auto``（划词/三连空格）复用桌面端 core.actions.decide_action，
    保证浏览器里的语言判定与桌面端完全一致；显式 targetLang 时直接用它。
    """
    cfg = config or {}
    action = str(payload.get("action") or "translate")
    explicit_target = str(payload.get("targetLang") or "").strip()
    style = str(payload.get("style") or cfg.get("default_style") or "")

    if action in ("auto", "inplace") or not explicit_target:
        try:
            from core.actions import Action, decide_action

            decision = decide_action(text, cfg, process_name="")
            if decision.action in (Action.SKIP, Action.UNSUPPORTED):
                return {
                    "skip": True,
                    "message": decision.message,
                    "sourceLang": decision.source_lang,
                    "targetLang": "",
                    "style": decision.style,
                    "action": decision.action.value,
                }
            return {
                "skip": False,
                "sourceLang": decision.source_lang,
                "targetLang": explicit_target or decision.target_lang,
                "style": decision.style or style,
                "action": "polish" if decision.action == Action.POLISH else "translate",
            }
        except Exception:
            # core.actions 不可用时退化为插件给定值 / 配置默认值，绝不静默失败成原文。
            pass

    return {
        "skip": False,
        "sourceLang": str(payload.get("sourceLang") or "auto"),
        "targetLang": explicit_target or str(cfg.get("default_target_lang") or "en"),
        "style": style,
        "action": "polish" if action == "polish" else "translate",
    }


class _BridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler_cls, controller: "BridgeController"):
        self.bridge = controller
        super().__init__(address, handler_cls)


class BridgeHandler(BaseHTTPRequestHandler):
    """请求处理：统一 JSON 出入、统一 CORS 与鉴权。"""

    protocol_version = "HTTP/1.0"
    server_version = "ManggoBridge/1.0"

    # ---- 基础工具 -------------------------------------------------------
    @property
    def controller(self) -> "BridgeController":
        return self.server.bridge  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        # 默认实现会打到 stderr（pythonw 下是黑洞），改走统一日志且只记路径。
        try:
            _log_info("BRIDGE", fmt % args, self.controller.logger)
        except Exception:
            pass

    def _origin(self) -> str:
        return self.headers.get("Origin") or ""

    def _send_headers(self, status: int, length: int, content_type: str = "application/json; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        origin = self._origin()
        # 只回显扩展来源；健康探测（无 Origin）回 *，但 /health 不含任何敏感信息。
        self.send_header("Access-Control-Allow-Origin", origin if origin_allowed(origin) and origin else "*")
        if origin:
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Manggo-Token, Authorization")
        self.send_header("Access-Control-Max-Age", "600")
        # Chrome PNA：扩展 origin -> 本机回环属于 private network 请求。
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Connection", "close")
        self.end_headers()

    def _json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_headers(status, len(body))
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _fail(self, status: int, code: str, message: str) -> None:
        self._json(status, {"ok": False, "error": {"code": code, "message": message}})

    def _authorized(self) -> bool:
        origin = self._origin()
        if not origin_allowed(origin):
            self._fail(403, "origin_denied", "只允许浏览器扩展来源访问")
            return False
        if not host_allowed(self.headers.get("Host") or ""):
            self._fail(403, "host_denied", "Host 必须是本机回环地址")
            return False
        if not token_matches(self.headers, self.controller.token):
            self._fail(401, "token_invalid", "桥接令牌不正确")
            return False
        return True

    def _read_body(self) -> Optional[Dict[str, Any]]:
        try:
            raw_len = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raw_len = -1
        if raw_len < 0 or raw_len > MAX_BODY_BYTES:
            self._fail(413, "body_too_large", f"请求体不得超过 {MAX_BODY_BYTES} 字节")
            return None
        raw = self.rfile.read(raw_len) if raw_len else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._fail(400, "bad_json", "请求体必须是 UTF-8 JSON")
            return None
        if not isinstance(data, dict):
            self._fail(400, "bad_json", "请求体必须是 JSON 对象")
            return None
        return data

    # ---- 路由 -----------------------------------------------------------
    def _preflight_ok(self) -> bool:
        """预检不带自定义头，因此只校验来源与 Host，不校验 token。"""
        origin = self._origin()
        if not origin_allowed(origin):
            self._fail(403, "origin_denied", "只允许浏览器扩展来源访问")
            return False
        if not host_allowed(self.headers.get("Host") or ""):
            self._fail(403, "host_denied", "Host 必须是本机回环地址")
            return False
        return True

    def do_OPTIONS(self) -> None:  # noqa: N802 (BaseHTTPRequestHandler 约定)
        if not self._preflight_ok():
            return
        self._send_headers(204, 0)  # 204 不能有 body

    def do_GET(self) -> None:  # noqa: N802
        if not self._authorized():
            return
        path = urlparse(self.path).path.rstrip("/") or "/"
        if path == "/health":
            self._json(200, {
                "ok": True,
                "app": "manggo-pro-client",
                "bridge": True,
                "protocol": BRIDGE_PROTOCOL,
                "version": self.controller.version,
                "engine": (self.controller.config or {}).get("engine", "free"),
                "requireToken": bool(self.controller.token),
            })
            return
        if path == "/config":
            self._json(200, {"ok": True, "config": public_config(self.controller.config, self.controller.version)})
            return
        self._fail(404, "not_found", "未知端点")

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            return
        path = urlparse(self.path).path.rstrip("/") or "/"
        payload = self._read_body()
        if payload is None:
            return
        try:
            if path == "/translate":
                self._post_translate(payload)
            elif path == "/history":
                self._post_history(payload)
            elif path == "/word":
                self._post_word(payload)
            elif path == "/speak":
                self._post_speak(payload)
            else:
                self._fail(404, "not_found", "未知端点")
        except Exception as exc:  # 单个请求异常绝不能打挂服务线程
            _log_error("BRIDGE", f"{path} failed: {type(exc).__name__}", self.controller.logger)
            self._fail(500, "internal_error", "桥接服务处理失败")

    def _text_of(self, payload: Dict[str, Any], key: str = "text") -> Optional[str]:
        value = payload.get(key)
        if value is None:
            return ""
        if not isinstance(value, str):
            self._fail(400, "bad_text", f"{key} 必须是字符串")
            return None
        if len(value) > MAX_TEXT_CHARS:
            self._fail(413, "text_too_long", f"文本不得超过 {MAX_TEXT_CHARS} 字符")
            return None
        return value.strip()

    def _post_translate(self, payload: Dict[str, Any]) -> None:
        text = self._text_of(payload)
        if text is None:
            return
        if not text:
            self._fail(400, "empty_text", "待翻译文本为空")
            return
        params = resolve_translation_params(text, payload, self.controller.config or {})
        if params.get("skip"):
            self._json(200, {"ok": True, "skipped": True, "text": "", "message": params.get("message", "")})
            return
        translator = self.controller.translator
        if translator is None:
            self._fail(503, "no_translator", "桌面端翻译通道尚未就绪")
            return
        started = time.monotonic()
        try:
            if hasattr(translator, "translate_with_meta"):
                result = translator.translate_with_meta(
                    text,
                    source_lang=params["sourceLang"],
                    target_lang=params["targetLang"],
                    style=params["style"],
                    action=params["action"],
                )
                translated = getattr(result, "text", "")
                from_cache = bool(getattr(result, "from_cache", False))
                channel = str(getattr(result, "channel", "") or "")
                missed = list(getattr(result, "glossary_missed", []) or [])
            else:
                translated = translator.translate(
                    text, params["sourceLang"], params["targetLang"], params["style"], params["action"]
                )
                from_cache, channel, missed = False, "", []
        except Exception as exc:
            _log_error("BRIDGE", f"translate failed: {type(exc).__name__}", self.controller.logger)
            self._fail(502, "translation_failed", str(exc) or "翻译通道返回失败")
            return
        if not translated:
            self._fail(502, "empty_translation", "翻译通道返回空结果")
            return
        _log_info("BRIDGE", f"translate ok len={len(text)} ms={int((time.monotonic() - started) * 1000)}",
                  self.controller.logger)
        self._json(200, {
            "ok": True,
            "text": translated,
            "channel": channel,
            "fromCache": from_cache,
            "glossaryMissed": missed,
            "sourceLang": params["sourceLang"],
            "targetLang": params["targetLang"],
            "style": params["style"],
            "action": params["action"],
        })

    def _write_record(self, payload: Dict[str, Any], starred: bool) -> None:
        src = self._text_of(payload, "sourceText")
        tgt = self._text_of(payload, "targetText")
        if src is None or tgt is None:
            return
        if not src or not tgt:
            self._fail(400, "empty_record", "原文与译文都不能为空")
            return
        database = self.controller.database
        if database is None or not hasattr(database, "add_record"):
            self._fail(503, "no_database", "桌面端历史库尚未就绪")
            return
        source_type = str(payload.get("sourceType") or "browser_selection")
        if source_type not in _ALLOWED_SOURCE_TYPES:
            source_type = "browser_selection"
        kwargs = dict(
            source_text=src,
            target_text=tgt,
            source_type=source_type,
            source_lang=str(payload.get("sourceLang") or "auto"),
            target_lang=str(payload.get("targetLang") or "en"),
            kind="word" if starred else "sentence",
        )
        try:
            record_id = database.add_record(**kwargs)
            if starred and record_id and record_id > 0 and hasattr(database, "toggle_star"):
                database.toggle_star(int(record_id))
        except Exception as exc:
            _log_error("BRIDGE", f"record write failed: {type(exc).__name__}", self.controller.logger)
            self._fail(500, "record_failed", "写入历史/生词本失败")
            return
        self._json(200, {"ok": True, "id": int(record_id or -1), "starred": bool(starred)})

    def _post_history(self, payload: Dict[str, Any]) -> None:
        self._write_record(payload, starred=False)

    def _post_word(self, payload: Dict[str, Any]) -> None:
        self._write_record(payload, starred=True)

    def _post_speak(self, payload: Dict[str, Any]) -> None:
        text = self._text_of(payload)
        if text is None:
            return
        if not text:
            self._fail(400, "empty_text", "朗读文本为空")
            return
        try:
            from core.tts import tts_player

            tts_player.speak(text, lang=payload.get("lang") or None)
        except Exception as exc:
            _log_error("BRIDGE", f"speak failed: {type(exc).__name__}", self.controller.logger)
            self._fail(503, "tts_unavailable", "本机朗读通道不可用，请用浏览器朗读")
            return
        self._json(200, {"ok": True})


class BridgeController:
    """桥接服务的生命周期句柄。start()/stop() 幂等，线程全部为 daemon。"""

    def __init__(
        self,
        translator: Any = None,
        database: Any = None,
        config: Optional[Dict[str, Any]] = None,
        version: str = "",
        port: Optional[int] = None,
        token: str = "",
        logger: Optional[Callable] = None,
        state_path: Optional[str] = None,
    ) -> None:
        self.translator = translator
        self.database = database
        self.config: Dict[str, Any] = dict(config or {})
        self.version = version
        self.token = token or ""
        self.logger = logger
        self._preferred_port = int(port if port is not None else _env_port())
        self._server: Optional[_BridgeHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.port = 0
        # 单测可传临时路径，避免往项目根写 manggo-bridge.json。
        self.state_path = state_path or state_file_path()

    def update_config(self, new_config: Dict[str, Any]) -> None:
        """设置页保存后热更新（不含任何 Key 的派生逻辑，直接整份替换）。"""
        self.config = dict(new_config or {})

    def start(self) -> bool:
        with self._lock:
            if self._server is not None:
                return True
            last_error: Optional[Exception] = None
            for offset in range(PORT_ATTEMPTS):
                port = self._preferred_port + offset
                try:
                    server = _BridgeHTTPServer(("127.0.0.1", port), BridgeHandler, self)
                except OSError as exc:
                    last_error = exc
                    continue
                self._server = server
                # port=0 时由系统分配，必须记录真实端口（单测与状态文件都依赖它）。
                self.port = int(server.server_address[1])
                break
            if self._server is None:
                _log_error("BRIDGE", f"no free port: {last_error}", self.logger)
                return False

            def _serve() -> None:
                try:
                    self._server.serve_forever(poll_interval=0.25)  # type: ignore[union-attr]
                except Exception as exc:
                    _log_error("BRIDGE", f"serve stopped: {type(exc).__name__}", self.logger)

            self._thread = threading.Thread(target=_serve, name="manggo-bridge", daemon=True)
            self._thread.start()
            self._write_state()
            _log_info("BRIDGE", f"listening 127.0.0.1:{self.port} protocol={BRIDGE_PROTOCOL}", self.logger)
            return True

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            if server is None:
                return
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
            self._remove_state()
            _log_info("BRIDGE", "stopped", self.logger)

    def _write_state(self) -> None:
        """写诊断用状态文件；写不进（只读安装目录）也不影响服务。"""
        payload = {
            "app": "manggo-pro-client",
            "protocol": BRIDGE_PROTOCOL,
            "port": self.port,
            "version": self.version,
            "pid": os.getpid(),
            "startedAt": int(time.time()),
            "requireToken": bool(self.token),
        }
        try:
            path = self.state_path
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            try:
                os.chmod(path, 0o600)
            except Exception:
                pass
        except Exception as exc:
            _log_error("BRIDGE", f"state write skipped: {type(exc).__name__}", self.logger)

    def _remove_state(self) -> None:
        try:
            if os.path.exists(self.state_path):
                os.remove(self.state_path)
        except Exception:
            pass


def _env_port() -> int:
    try:
        return int(os.environ.get(ENV_PORT) or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT


def start_bridge(
    translator: Any,
    database: Any,
    config: Optional[Dict[str, Any]] = None,
    version: str = "",
    logger: Optional[Callable] = None,
) -> Optional[BridgeController]:
    """AppCoordinator 调用的唯一入口：失败一律返回 None，绝不影响主程序启动。"""
    if (os.environ.get(ENV_DISABLE) or "").strip() in ("1", "true", "yes"):
        _log_info("BRIDGE", "disabled by env", logger)
        return None
    try:
        controller = BridgeController(
            translator=translator,
            database=database,
            config=config,
            version=version,
            token=(os.environ.get(ENV_TOKEN) or "").strip(),
            logger=logger,
        )
        if not controller.start():
            return None
        return controller
    except Exception as exc:
        _log_error("BRIDGE", f"start failed: {type(exc).__name__}", logger)
        return None


def stop_bridge(controller: Optional[BridgeController]) -> None:
    if controller is None:
        return
    try:
        controller.stop()
    except Exception:
        pass


class _DemoTranslator:
    """``python -m core.bridge_server`` 的占位翻译器：只用于连通性自检。"""

    def translate_with_meta(self, text, source_lang="auto", target_lang="auto", style="", action="translate"):
        from core.translator import TranslateResult

        return TranslateResult(f"[桥接自检] 收到 {len(text)} 字符 → {target_lang}", False, [], "demo")


def _main() -> None:
    controller = BridgeController(
        translator=_DemoTranslator(),
        database=None,
        config={"engine": "free", "default_target_lang": "en"},
        version="bridge-selftest",
    )
    if not controller.start():
        raise SystemExit("桥接服务启动失败")
    print(f"Manggo bridge: http://127.0.0.1:{controller.port}/health")
    print("Ctrl+C 退出")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        controller.stop()


if __name__ == "__main__":
    _main()
