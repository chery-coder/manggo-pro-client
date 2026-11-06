"""P7 / G **共用**的离线后端注册表 + 按需下载框架（架构 §3.6 / D-14 / D-19）。

波 1（T02）实现：``OfflineBackend`` / ``BackendRegistry`` / ``OllamaBackend`` /
``ModelNotInstalledError`` / ``ModelSpec`` / ``DownloadStatus`` / ``DownloadState``
以及 ``ModelManager.register`` / ``status``。

T05 填充 ``ModelManager`` 的 ``ensure`` / ``download`` / ``manual_path`` /
``cancel``：``urlopen`` 流式写临时文件 → ``hashlib.sha256`` 校验 →
``os.replace`` 到 ``core.paths.data_file()`` 所在目录 → 校验失败删临时文件并
重试（默认最多额外 2 次）→ ``on_progress(DownloadStatus)`` 按
``NOT_INSTALLED / DOWNLOADING / VERIFYING / READY / FAILED / CANCELLED`` 推进。
未安装 / 未配置 ``model_download_base`` 一律抛 ``ModelNotInstalledError`` 并
给出可读提示，**绝不静默回退在线通道、绝不返回假路径冒充成功**（NFR-1 / NFR-6）。
用户也可把权重手动放到数据目录后由 ``manual_path()`` 直接启用（假设 A2）。

依赖方向：本模块顶层**不 import ``core.translator``**（避免与 T03 的
translator → offline_backend 形成循环）；``OllamaBackend`` 内部用延迟
import 复用 ``translator._is_local_url`` / ``LLMTranslator``（D-19）。
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import urllib.request
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Callable
from urllib.request import urlopen as _stdlib_urlopen

# 下载块大小：流式写盘，避免把整份权重读进内存。
_CHUNK_SIZE = 64 * 1024
# 单次网络操作的超时（秒）。
_URL_TIMEOUT = 30.0
# 仓库根：config.json / 历史库都放在这里（或用户目录兜底）。
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 模块级别名：测试可直接 patch ``core.offline_backend.urlopen``；
# 未 patch 时走 ``urllib.request.urlopen``（也支持 patch 标准库路径）。
urlopen = _stdlib_urlopen


class ModelNotInstalledError(Exception):
    """离线模型未安装 / 不可用；由 translator.py / ocr.py 捕获并包装成 TranslationError。"""


class _DownloadCancelled(Exception):
    """内部信号：本次下载被 ``cancel()`` 中断（不对外暴露）。"""


@dataclass(frozen=True)
class OfflineBackend:
    """离线后端描述项。

    ``config`` 由 ``BackendRegistry`` 在 ``active()`` 时注入（``dataclasses.replace``），
    因此 ``translate()`` 不必破坏冻结签名去接一个 config 参数。
    """

    key: str
    label: str
    kind: str
    config: dict = field(default_factory=dict, repr=False, compare=False)

    def is_available(self, config: dict) -> bool:
        """基类不假定任何后端已安装：一律返回 ``False``（不冒充可用）。"""
        return False

    def translate(self, text: str, src: str, tgt: str, cancel: Callable[[], bool] | None = None) -> str:
        """基类不提供翻译实现，显式抛未安装异常。"""
        raise ModelNotInstalledError("未安装离线模型")


@dataclass(frozen=True)
class OllamaBackend(OfflineBackend):
    """内置本地 Ollama 后端：复用 ``translator._is_local_url`` 开箱可用。"""

    def is_available(self, config: dict) -> bool:
        """配置的 API 地址是 localhost / 回环 / 私网 / .local 时可用。"""
        cfg = config or self.config or {}
        url = str(cfg.get("llm_api_url", "") or "")
        if not url:
            return False
        try:
            from core.translator import _is_local_url  # 延迟 import，避免循环
        except ImportError:
            return False
        return bool(_is_local_url(url))

    def translate(
        self,
        text: str,
        src: str,
        tgt: str,
        cancel: Callable[[], bool] | None = None,
    ) -> str:
        """走本地 OpenAI 兼容 ``/chat/completions`` 完成翻译。"""
        if cancel is not None and cancel():
            raise ModelNotInstalledError("离线翻译已取消")
        cfg = dict(self.config or {})
        if not self.is_available(cfg):
            raise ModelNotInstalledError("未安装离线模型")
        try:
            from core.translator import LLMTranslator  # 延迟 import，避免循环
        except ImportError as exc:
            raise ModelNotInstalledError("未安装离线模型") from exc
        llm = LLMTranslator(
            str(cfg.get("llm_api_url", "") or ""),
            str(cfg.get("llm_api_key", "") or ""),
            str(cfg.get("llm_model", "") or ""),
            str(cfg.get("llm_prompt", "") or ""),
            bool(cfg.get("allow_public_fallback", False)),
        )
        # TranslationError 原样向上传播：调用方已有 except TranslationError 链路，
        # 失败原因必须展示给用户，不在这里改成静默回退。
        return llm.translate(text, source_lang=src, target_lang=tgt)


class BackendRegistry:
    """离线后端注册表（register / unregister / select / active / list_backends）。"""

    def __init__(self, config: dict | None = None, auto_register_ollama: bool = True) -> None:
        self._backends: dict[str, OfflineBackend] = {}
        self._active_key: str | None = None
        self._config: dict = dict(config or {})
        if auto_register_ollama:
            # 内置 Ollama 本地后端开箱可用（D-14）。
            self.register(OllamaBackend("ollama", "本地 Ollama", "llm"))
            self.select("ollama")

    def set_config(self, config: dict) -> None:
        """更新注入给后端实例的运行期配置（``_on_config_changed`` 调用）。"""
        self._config = dict(config or {})

    def register(self, backend: OfflineBackend) -> None:
        """注册（或按同名覆盖）一个后端。"""
        if not backend or not getattr(backend, "key", ""):
            raise ValueError("后端必须提供非空的 key")
        self._backends[backend.key] = backend

    def unregister(self, key: str) -> None:
        """卸载后端；若正在使用则清空当前选中项。"""
        self._backends.pop(key, None)
        if self._active_key == key:
            self._active_key = None

    def select(self, key: str) -> bool:
        """选中一个已注册后端；未注册返回 ``False``。"""
        if key not in self._backends:
            return False
        self._active_key = key
        return True

    def active(self) -> OfflineBackend | None:
        """返回注入了当前配置的活跃后端；没有选中项返回 ``None``。"""
        if not self._active_key:
            return None
        backend = self._backends.get(self._active_key)
        if backend is None:
            return None
        return replace(backend, config=dict(self._config))

    def list_backends(self) -> list[OfflineBackend]:
        """返回全部已注册后端（各自带当前配置副本）。"""
        return [replace(item, config=dict(self._config)) for item in self._backends.values()]


class DownloadState(str, Enum):
    """按需下载状态机的 6 个状态（架构 §3.6）。"""

    NOT_INSTALLED = "not_installed"
    DOWNLOADING = "downloading"
    VERIFYING = "verifying"
    READY = "ready"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ModelSpec:
    """一个可下载模型的规格描述。"""

    key: str = ""
    kind: str = ""
    url: str = ""
    sha256: str = ""
    filename: str = ""


@dataclass
class DownloadStatus:
    """下载进度快照；``progress ∈ [0.0, 1.0]``。"""

    key: str = ""
    state: DownloadState = DownloadState.NOT_INSTALLED
    progress: float = 0.0
    message: str = ""
    local_path: str = ""


def model_data_dir() -> str:
    """权重目录 = ``paths.data_file()`` 返回路径所在的目录（与 config.json 同目录）。

    程序目录可写时就是程序旁；系统安装版落到用户目录，行为与历史库一致。
    """
    try:
        from core.paths import data_file

        return os.path.dirname(data_file(os.path.join(_REPO_ROOT, "config.json")))
    except Exception:
        return _REPO_ROOT


def runtime_config() -> dict:
    """惰性读取 ``config.json``（零 Qt，不 import ``ui.*``）；失败返回空字典。

    只用来取 ``model_download_base`` 这类非敏感配置，绝不记录 API Key。
    """
    try:
        from core.paths import data_file

        path = data_file(os.path.join(_REPO_ROOT, "config.json"))
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _open_url(url: str, timeout: float = _URL_TIMEOUT):
    """解析 ``urlopen``：同时兼容 patch 本模块别名与 patch 标准库路径。"""
    patched = globals().get("urlopen")
    if patched is not None and patched is not _stdlib_urlopen:
        return patched(url, timeout=timeout)
    return urllib.request.urlopen(url, timeout=timeout)


def _content_length(response: object) -> int:
    """读取 Content-Length 用于进度；没有就返回 0（进度只从 0 走到完成）。"""
    try:
        headers = getattr(response, "headers", None)
        raw = headers.get("Content-Length") if headers is not None else None
        return max(0, int(raw))
    except Exception:
        return 0


def _remove_file(path: str) -> None:
    """删除临时文件；不存在 / 删不掉都静默（残留不影响正确性）。"""
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


class ModelManager:
    """P7 / G 共用的模型下载管理器（架构 §3.6 状态机）。

    ``data_dir`` / ``config`` 均可注入，便于标准库单测用临时目录隔离；
    不注入时分别回落到 ``paths.data_file()`` 目录与 ``config.json``。
    """

    def __init__(self, data_dir: str | None = None, config: dict | None = None) -> None:
        self._specs: dict[str, ModelSpec] = {}
        self._status: dict[str, DownloadStatus] = {}
        self._cancelled: set[str] = set()
        self.data_dir: str | None = data_dir
        self._config: dict | None = dict(config) if config is not None else None

    # ------------------------------------------------------------------ 配置
    def set_config(self, config: dict | None) -> None:
        """注入运行期配置（``main.py::_on_config_changed`` 调用）。"""
        self._config = dict(config or {}) if config is not None else None

    def _config_value(self, key: str, default: str = "") -> str:
        """优先用注入的配置，否则惰性读一次 ``config.json``。"""
        cfg = self._config if self._config is not None else runtime_config()
        value = cfg.get(key, default)
        return str(value if value is not None else default)

    # ------------------------------------------------------------------ 路径
    def _target_dir(self) -> str:
        """返回（并确保存在）权重落盘目录。"""
        directory = self.data_dir or model_data_dir()
        try:
            os.makedirs(directory, exist_ok=True)
        except OSError as exc:
            raise ModelNotInstalledError(f"未安装离线模型：模型目录不可写 {directory}（{exc}）") from exc
        return directory

    def _target_path(self, spec: ModelSpec) -> str:
        """按规格算出最终路径；``filename`` 取 basename，避免路径穿越。"""
        filename = os.path.basename(str(spec.filename or "").strip()) or f"{spec.key}.onnx"
        return os.path.join(self._target_dir(), filename)

    def _missing_message(self, key: str, spec: ModelSpec) -> str:
        """未安装时的可读提示：固定文案 + 下载源 / 手动放置目录（§6.4）。"""
        directory = self.data_dir or model_data_dir()
        filename = os.path.basename(str(spec.filename or "").strip()) or f"{key}.onnx"
        base = self._config_value("model_download_base", "").strip()
        if not base:
            return (
                f"未安装离线模型（{key}）：未配置模型下载源，"
                f"请手动放置权重到 {directory}（文件名 {filename}）"
            )
        return (
            f"未安装离线模型（{key}）：请前往设置下载，"
            f"或手动放置权重到 {directory}（文件名 {filename}）"
        )

    # ------------------------------------------------------------------ 状态
    def _emit(
        self,
        key: str,
        state: DownloadState,
        progress: float,
        message: str,
        local_path: str,
        on_progress: Callable[[DownloadStatus], None] | None,
    ) -> DownloadStatus:
        """写入状态快照并回调进度；``progress`` 夹在 [0, 1]。"""
        snapshot = DownloadStatus(
            key=key,
            state=state,
            progress=max(0.0, min(1.0, float(progress))),
            message=message,
            local_path=local_path,
        )
        self._status[key] = snapshot
        if on_progress is not None:
            try:
                on_progress(snapshot)
            except Exception:
                # UI 回调异常不能拖垮下载本身（状态快照已落盘）。
                pass
        return snapshot

    def register(self, spec: ModelSpec) -> None:
        """登记模型规格；首次登记初始化为 ``NOT_INSTALLED`` 状态。"""
        if not spec or not spec.key:
            raise ValueError("ModelSpec 必须提供非空的 key")
        self._specs[spec.key] = spec
        if spec.key not in self._status:
            self._status[spec.key] = DownloadStatus(
                spec.key, DownloadState.NOT_INSTALLED, 0.0, "未安装离线模型", ""
            )

    def status(self, key: str) -> DownloadStatus:
        """返回状态快照；未登记的 key 返回 ``NOT_INSTALLED``（安全默认）。"""
        return self._status.get(
            key,
            DownloadStatus(key, DownloadState.NOT_INSTALLED, 0.0, "未安装离线模型", ""),
        )

    def manual_path(self, key: str) -> str | None:
        """检查用户手动放置的权重；命中即置为 ``READY`` 并直接启用（假设 A2）。

        手动放置属于用户可信操作，不强制 SHA-256 校验；未命中返回 ``None``，
        由 ``ensure()`` / ``download()`` 给出显式提示，不静默回退任何在线通道。
        """
        spec = self._specs.get(key)
        if spec is None:
            return None
        try:
            path = self._target_path(spec)
        except ModelNotInstalledError:
            return None
        if os.path.isfile(path):
            self._emit(key, DownloadState.READY, 1.0, "已手动放置模型权重", path, None)
            return path
        return None

    def ensure(self, key: str) -> str:
        """返回可用的本地权重路径；未安装显式抛 ``ModelNotInstalledError``。"""
        spec = self._specs.get(key)
        if spec is None:
            raise ModelNotInstalledError(f"未安装离线模型：模型 {key} 尚未登记")

        snapshot = self.status(key)
        if (
            snapshot.state == DownloadState.READY
            and snapshot.local_path
            and os.path.isfile(snapshot.local_path)
        ):
            return snapshot.local_path

        manual = self.manual_path(key)
        if manual:
            return manual
        # 绝不返回原文 / 假路径冒充成功，也不静默改用在线通道（NFR-1 / NFR-6）。
        raise ModelNotInstalledError(self._missing_message(key, spec))

    def cancel(self, key: str) -> None:
        """取消进行中的下载；下载循环会在下一个读取边界检测到并回调 ``CANCELLED``。"""
        self._cancelled.add(key)
        snapshot = self._status.get(key)
        if snapshot is not None and snapshot.state in (
            DownloadState.DOWNLOADING,
            DownloadState.VERIFYING,
        ):
            self._status[key] = DownloadStatus(
                key,
                DownloadState.CANCELLED,
                snapshot.progress,
                "下载已取消",
                snapshot.local_path,
            )

    # ------------------------------------------------------------------ 下载
    @staticmethod
    def _download_url(spec: ModelSpec, base: str) -> str:
        """完整 URL：``spec.url`` 已是 http(s) 绝对地址则直接用，否则拼到下载源下。"""
        url = str(spec.url or "").strip()
        if url.startswith(("http://", "https://", "file://")):
            return url
        tail = url or os.path.basename(str(spec.filename or "").strip()) or spec.key
        return base.rstrip("/") + "/" + tail.lstrip("/")

    def _stream_download(
        self,
        key: str,
        url: str,
        on_progress: Callable[[DownloadStatus], None] | None,
    ) -> tuple[str, str, int]:
        """流式写临时文件并累计 SHA-256，返回 ``(临时路径, 十六进制摘要, 字节数)``。

        任何异常（含取消）都会先删掉临时文件再向上抛，绝不留下半截权重。
        """
        tmp_path = ""
        digest = hashlib.sha256()
        downloaded = 0
        fd, tmp_path = tempfile.mkstemp(
            prefix=".manggo-model-", suffix=".part", dir=self._target_dir()
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                response = _open_url(url, _URL_TIMEOUT)
                try:
                    total = _content_length(response)
                    while True:
                        if key in self._cancelled:
                            raise _DownloadCancelled()
                        chunk = response.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        handle.write(chunk)
                        digest.update(chunk)
                        downloaded += len(chunk)
                        if key in self._cancelled:
                            raise _DownloadCancelled()
                        progress = min(0.9, downloaded * 0.9 / total) if total else 0.0
                        self._emit(
                            key,
                            DownloadState.DOWNLOADING,
                            progress,
                            f"已下载 {downloaded} 字节",
                            "",
                            on_progress,
                        )
                finally:
                    try:
                        response.close()
                    except Exception:
                        pass
            return tmp_path, digest.hexdigest(), downloaded
        except Exception:
            _remove_file(tmp_path)
            raise

    def download(
        self,
        key: str,
        on_progress: Callable[[DownloadStatus], None],
        retries: int = 2,
    ) -> str:
        """按需下载 → SHA-256 校验 → 落盘；失败重试，进度 0 → 1（架构 §3.6）。

        Args:
            key: 已登记的模型键。
            on_progress: 每次状态变化回调一次 ``DownloadStatus``。
            retries: **额外**重试次数（默认 2，即最多 3 次尝试），上限 2 次重试。

        Returns:
            校验通过并 ``os.replace`` 到缓存目录后的绝对路径。

        Raises:
            ModelNotInstalledError: 未登记 / 未配置下载源 / 缺 SHA-256 /
                校验或网络失败且重试耗尽 / 下载被取消。一律显式提示，
                不静默回退在线通道、不静默用中英模型凑数。
        """
        spec = self._specs.get(key)
        if spec is None:
            message = f"未安装离线模型：模型 {key} 尚未登记"
            self._emit(key, DownloadState.FAILED, 0.0, message, "", on_progress)
            raise ModelNotInstalledError(message)

        # 每次下载重新起算：清掉上一次遗留的取消标记。
        self._cancelled.discard(key)
        ready = self.manual_path(key)
        if ready:
            self._emit(key, DownloadState.READY, 1.0, "模型已就绪", ready, on_progress)
            return ready

        base = self._config_value("model_download_base", "").strip()
        if not base:
            message = self._missing_message(key, spec)
            self._emit(key, DownloadState.FAILED, 0.0, message, "", on_progress)
            raise ModelNotInstalledError(message)

        expected = str(spec.sha256 or "").strip().lower()
        if not expected:
            message = f"未安装离线模型：模型 {key} 未提供 SHA-256 校验值，无法安全下载"
            self._emit(key, DownloadState.FAILED, 0.0, message, "", on_progress)
            raise ModelNotInstalledError(message)

        url = self._download_url(spec, base)
        attempts = 1 + max(0, min(2, int(retries or 0)))
        last_error = ""

        for attempt in range(attempts):
            if key in self._cancelled:
                message = "下载已取消"
                self._emit(key, DownloadState.CANCELLED, 0.0, message, "", on_progress)
                raise ModelNotInstalledError(message)

            self._emit(
                key,
                DownloadState.DOWNLOADING,
                0.0,
                f"开始下载（第 {attempt + 1}/{attempts} 次）",
                "",
                on_progress,
            )
            try:
                tmp_path, actual, downloaded = self._stream_download(key, url, on_progress)
            except _DownloadCancelled:
                message = "下载已取消"
                self._emit(key, DownloadState.CANCELLED, 0.0, message, "", on_progress)
                raise ModelNotInstalledError(message) from None
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                self._emit(
                    key,
                    DownloadState.FAILED,
                    0.0,
                    f"下载失败（{last_error}），准备重试",
                    "",
                    on_progress,
                )
                continue

            self._emit(
                key,
                DownloadState.VERIFYING,
                0.95,
                f"正在校验 SHA-256（{downloaded} 字节）",
                "",
                on_progress,
            )
            if actual != expected:
                # 校验失败：删临时文件再重试，绝不把损坏权重 os.replace 进缓存。
                _remove_file(tmp_path)
                last_error = f"SHA-256 校验失败：期望 {expected}，实际 {actual}"
                self._emit(
                    key,
                    DownloadState.FAILED,
                    0.95,
                    f"{last_error}，准备重试",
                    "",
                    on_progress,
                )
                continue

            target = self._target_path(spec)
            try:
                os.replace(tmp_path, target)
            except OSError as exc:
                _remove_file(tmp_path)
                last_error = f"落盘失败：{exc}"
                self._emit(
                    key, DownloadState.FAILED, 0.95, f"{last_error}，准备重试", "", on_progress
                )
                continue

            self._emit(key, DownloadState.READY, 1.0, "模型已就绪", target, on_progress)
            return target

        message = f"未安装离线模型：{key} 下载失败（{last_error or '未知错误'}）"
        self._emit(key, DownloadState.FAILED, 0.0, message, "", on_progress)
        raise ModelNotInstalledError(message)
