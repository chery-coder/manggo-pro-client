"""P7 / G **共用**的离线后端注册表 + 按需下载框架（架构 §3.6 / D-14 / D-19）。

波 1（T02）实现：``OfflineBackend`` / ``BackendRegistry`` / ``OllamaBackend`` /
``ModelNotInstalledError`` / ``ModelSpec`` / ``DownloadStatus`` / ``DownloadState``
以及 ``ModelManager.register`` / ``status``。

``ModelManager`` 的 ``download`` / ``ensure`` / ``manual_path`` / ``cancel``
只留签名骨架，由 **T05** 填充下载状态机（urlopen 流式 → SHA-256 校验 →
os.replace → 重试 → 进度回调）。骨架一律抛 ``ModelNotInstalledError``，
**绝不返回原文 / 假路径冒充成功**（NFR-6）。

依赖方向：本模块顶层**不 import ``core.translator``**（避免与 T03 的
translator → offline_backend 形成循环）；``OllamaBackend`` 内部用延迟
import 复用 ``translator._is_local_url`` / ``LLMTranslator``（D-19）。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Callable


class ModelNotInstalledError(Exception):
    """离线模型未安装 / 不可用；由 translator.py / ocr.py 捕获并包装成 TranslationError。"""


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


class ModelManager:
    """P7 / G 共用的模型下载管理器。

    波 1 冻结签名 + 注册表 / 状态查询；实际下载状态机由 T05 填充。
    """

    def __init__(self, data_dir: str | None = None) -> None:
        self._specs: dict[str, ModelSpec] = {}
        self._status: dict[str, DownloadStatus] = {}
        self._cancelled: set[str] = set()
        self.data_dir: str | None = data_dir

    def register(self, spec: ModelSpec) -> None:
        """登记模型规格，并初始化为 ``NOT_INSTALLED`` 状态。"""
        if not spec or not spec.key:
            raise ValueError("ModelSpec 必须提供非空的 key")
        self._specs[spec.key] = spec
        self._status.setdefault(
            spec.key,
            DownloadStatus(spec.key, DownloadState.NOT_INSTALLED, 0.0, "未安装离线模型", ""),
        )

    def status(self, key: str) -> DownloadStatus:
        """返回状态快照；未登记的 key 返回 ``NOT_INSTALLED``（安全默认）。"""
        return self._status.get(
            key,
            DownloadStatus(key, DownloadState.NOT_INSTALLED, 0.0, "未安装离线模型", ""),
        )

    def ensure(self, key: str) -> str:
        """返回可用的本地权重路径；骨架阶段显式报未安装（T05 实现）。"""
        raise ModelNotInstalledError("未安装离线模型")

    def download(
        self,
        key: str,
        on_progress: Callable[[DownloadStatus], None],
        retries: int = 2,
    ) -> str:
        """按需下载 + SHA-256 校验 + 进度回调；T05 实现。"""
        raise ModelNotInstalledError("未安装离线模型")

    def manual_path(self, key: str) -> str | None:
        """检查用户手动放置的权重；T05 实现。"""
        raise ModelNotInstalledError("未安装离线模型")

    def cancel(self, key: str) -> None:
        """取消进行中的下载；T05 实现。"""
        raise ModelNotInstalledError("未安装离线模型")
