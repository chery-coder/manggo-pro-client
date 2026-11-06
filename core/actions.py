"""三次空格就地转译的**单一动作决策纯函数**（FR-1 核心，架构 §3.2）。

三端 replacer 只负责「取文本 → 调本函数 → 按 ``Decision`` 调翻译」，
不复制任何判定逻辑，避免三平台行为不一致（R-1）。

三条硬约束：

- ``Decision`` **不含 ``process_name`` 字段**（NFR-2 / 源码守卫会查）；
  进程名只在函数内部交给 ``resolve_style()`` 换成一个模板键，返回即丢弃。
- 本函数不读系统、不发请求、不写日志、不写历史。
- 语言码一律走 ``core.languages`` 的表，不硬编码。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from core import languages
from core.lang_detect import detect_language
from core.styles import resolve_style

UNSUPPORTED_MESSAGE: str = "当前语言不在支持范围"
SKIP_MESSAGE: str = "已按设置跳过英文文本"

# 从语言表按位置取码（不在本模块硬编码语言码字符串）。
_ZH = languages.LANGUAGES[0].code
_EN = languages.LANGUAGES[1].code


class Action(str, Enum):
    """触发后的动作类型。"""

    TRANSLATE = "translate"
    POLISH = "polish"
    SKIP = "skip"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class Decision:
    """动作决策结果。

    Attributes:
        action: 要执行的动作。
        source_lang: 检测到的源语言内部码（``und`` 表示不可判定）。
        target_lang: 目标语言内部码；不支持 / 跳过时为空串或源语言。
        style: 风格键（由进程名解析得到，**不含进程名本身**）。
        message: 需要直接展示给用户的固定文案，正常动作时为空串。
    """

    action: Action
    source_lang: str
    target_lang: str
    style: str
    message: str


def decide_action(text: str, config: dict, process_name: str = "") -> Decision:
    """根据文本语言与配置决定动作，返回不可变 ``Decision``。

    Args:
        text: 抓到的选区文本。
        config: 运行期配置（``default_target_lang`` / ``english_action`` /
            ``other_lang_target`` / ``default_style`` / ``style_process_map``）。
        process_name: 前台进程名，仅 Windows 传入；mac / Linux 传 ``""``。

    Returns:
        ``Decision``；不支持的语言返回 ``Action.UNSUPPORTED`` 与固定文案，
        绝不静默失败（NFR-6）。
    """
    cfg = config or {}
    source_lang = detect_language(text)
    if source_lang not in languages.all_codes():
        return Decision(Action.UNSUPPORTED, source_lang, "", "", UNSUPPORTED_MESSAGE)

    # 进程名只在本次函数栈内使用：换成风格键后即丢弃，不进入 Decision。
    style = resolve_style(process_name, cfg)

    if source_lang == _ZH:
        target = cfg.get("default_target_lang") or _EN
        return Decision(Action.TRANSLATE, source_lang, target, style, "")

    if source_lang == _EN:
        english_action = cfg.get("english_action") or "translate_zh"
        if english_action == "polish":
            return Decision(Action.POLISH, source_lang, _EN, style, "")
        if english_action == "skip":
            return Decision(Action.SKIP, source_lang, _EN, "", SKIP_MESSAGE)
        # 默认 translate_zh：保持 1.0.50 的老行为。
        return Decision(Action.TRANSLATE, source_lang, _ZH, style, "")

    target = cfg.get("other_lang_target") or _ZH
    return Decision(Action.TRANSLATE, source_lang, target, style, "")
