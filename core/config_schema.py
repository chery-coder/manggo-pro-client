"""配置键清单与默认值应用（Qt-free，供四处同步守卫与往返单测使用）。

本模块**不存放第二份默认值**：19 个新键的默认值唯一来源是
``ui/settings_window.py::DEFAULT_CONFIG``。这里只登记键名与新增 section 名，
并提供 ``apply_defaults()`` 做深拷贝合并——``DEFAULT_CONFIG.copy()`` 是浅
拷贝，``style_process_map`` / ``review_stages`` / ``hotkeys`` 会与全局默认
对象共享引用，UI 一改就污染默认值且「恢复默认」失效（架构 §4.2 / D-13）。

依赖方向：本模块属于 core 纯函数层，不 import Qt、不 import UI 模块。
"""
from __future__ import annotations

import copy
from typing import Any

# 波 1（T01）冻结：19 个新配置键，顺序与架构 §4.1 表一致。
# T04 / T05 只允许把 ``_gather_config`` / ``_load_values`` 里的「透传」
# 替换为控件读取，**不得增删任何键**。
NEW_CONFIG_KEYS: tuple[str, ...] = (
    "default_target_lang",
    "other_lang_target",
    "english_action",
    "default_style",
    "style_process_map",
    "glossary_case_sensitive",
    "cache_enabled",
    "cache_max_chars",
    "cache_limit",
    "ocr_display",
    "clipboard_watch_enabled",
    "clipboard_throttle_ms",
    "llm_stream_enabled",
    "tts_rate",
    "tts_lang",
    "offline_backend",
    "model_download_base",
    "ocr_model_lang",
    "review_stages",
)

# 新增的 4 个搜索分区（只往既有 6 页里追加，不新增页，见架构 D-18）。
CONFIG_SECTION_KEYS: tuple[str, ...] = (
    "glossary",
    "privacy",
    "models",
    "learning",
)


def apply_defaults(data: dict | None, defaults: dict) -> dict:
    """把用户配置合并到一份**深拷贝**的默认值上，返回全新字典。

    合并语义：

    1. 先 ``copy.deepcopy(defaults)``，保证返回值里的可变对象（dict / list）
       与 ``defaults`` 内的对象 ``is not``；
    2. ``update(data)`` 让用户显式设置的值覆盖默认值（老 ``config.json``
       只有 7 键时，缺的键全部由默认值兜底，实现零迁移）；
    3. 缺键兜底：``defaults`` 中存在但结果为 ``None`` 的键也回退到默认值，
       避免外部写入 ``null`` 污染运行期类型。

    ``data`` 里额外的未知键会保留（前向兼容），不做裁剪。

    Args:
        data: 从 ``config.json`` 读出的用户配置，允许为 ``None``。
        defaults: 默认值字典，通常为 ``ui.settings_window.DEFAULT_CONFIG``。

    Returns:
        全新字典；调用方可随意修改而不影响 ``defaults``。
    """
    cfg: dict[str, Any] = copy.deepcopy(defaults)
    if data:
        cfg.update(data)
    for key, value in defaults.items():
        if key not in cfg or cfg[key] is None:
            cfg[key] = copy.deepcopy(value)
    return cfg
