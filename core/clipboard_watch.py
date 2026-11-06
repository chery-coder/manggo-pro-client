"""P6 剪贴板监听的**语言门槛 + 节流**纯函数（架构 §2.1 N13 / D-9）。

本模块不含任何轮询：``main.py`` 的主线程定时器负责取剪贴板文本，判定与
节流全部在这里。``now`` 由调用方注入，便于表驱动单测（连续复制 10 次
不产生卡片风暴）。

隐私口径（NFR-1 / NFR-3）：默认关闭；未通过语言门槛前不发起任何翻译
请求；剪贴板正文不写日志、不进历史、不进导出文件。
"""
from __future__ import annotations

from core import languages
from core.lang_detect import detect_language


def _is_supported(text: str) -> bool:
    """语言门槛：必须是 8 种受支持语言之一（``und`` 直接挡掉）。"""
    return detect_language(text) in languages.all_codes()


def should_translate(
    text: str,
    config: dict,
    last_text: str,
    last_ts: float,
    now: float,
) -> bool:
    """判断这次剪贴板变化是否应该触发翻译。

    Args:
        text: 当前剪贴板文本。
        config: 运行期配置（``clipboard_watch_enabled`` /
            ``clipboard_throttle_ms``）。
        last_text: 上一次触发（或上一次看到）的文本。
        last_ts: 上一次触发的时间戳（秒）。
        now: 当前时间戳（秒），由调用方注入。

    Returns:
        开关关闭 / 空文本 / 未过语言门槛 / 与上次相同 / 未过节流间隔
        → ``False``；否则 ``True``。
    """
    cfg = config or {}
    if not cfg.get("clipboard_watch_enabled", False):
        return False
    current = (text or "").strip()
    if not current:
        return False
    if not _is_supported(current):
        return False
    if current == (last_text or "").strip():
        return False
    try:
        throttle_ms = float(cfg.get("clipboard_throttle_ms", 1200) or 1200)
    except (TypeError, ValueError):
        throttle_ms = 1200.0
    try:
        elapsed = float(now) - float(last_ts)
    except (TypeError, ValueError):
        elapsed = throttle_ms / 1000.0
    return elapsed >= max(0.0, throttle_ms) / 1000.0


class ClipboardThrottle:
    """有状态的节流器（本身代表「监听已开启」）。

    ``should_accept`` 复用 ``should_translate`` 的全部判定，只是把
    ``last_text`` / ``last_ts`` 藏在实例里，供 ``main.py`` 的轮询直接调用。
    """

    def __init__(self, interval_ms: float = 1200.0) -> None:
        self.interval_ms: float = float(interval_ms)
        self._last_text: str = ""
        self._last_ts: float = -1.0e18  # 首次一定放行（时间差视为无限大）

    def should_accept(self, text: str, now: float) -> bool:
        """返回是否接受本次文本；接受时记录文本与时间戳。"""
        config = {
            "clipboard_watch_enabled": True,
            "clipboard_throttle_ms": self.interval_ms,
        }
        accepted = should_translate(
            text, config, self._last_text, self._last_ts, now
        )
        if accepted:
            self._last_text = (text or "").strip()
            self._last_ts = float(now)
        return accepted

    def reset(self) -> None:
        """清空历史，下一次调用重新按「首次」处理。"""
        self._last_text = ""
        self._last_ts = -1.0e18
