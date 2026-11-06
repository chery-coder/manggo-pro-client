"""D / E / F 的复习纯函数（架构 §3.5 / §2.1 N09）。

波 1（T02）实现：阶段表 / 三档反馈调度 / 到期集合 / 完形填空 / 复习提示。
``daily_stats`` / ``streak_days`` 只留签名骨架，由 **T05** 填充实现；骨架
抛 ``NotImplementedError``，绝不返回占位数据冒充统计成功（NFR-6）。

本模块零 Qt、零 SQL：所有记录以 ``list[dict]`` 传入，查询由
``core/database.py`` 负责，判定一律在这里（架构 §1.3）。
"""
from __future__ import annotations

from datetime import date, timedelta

# 简化艾宾浩斯阶段表（A5）：认识进下一阶段、模糊停当前、不认识退回第一阶段。
REVIEW_STAGES: tuple[int, ...] = (1, 2, 4, 7, 15, 30)

# F 完形填空干扰项不足时的固定占位（免费通道不依赖模型）。
_FILLER_OPTIONS: tuple[str, ...] = ("translate", "vocabulary", "context")


def _clamp_stage(stage: int) -> int:
    """把阶段夹到合法下标区间。"""
    try:
        value = int(stage)
    except (TypeError, ValueError):
        value = 0
    return max(0, min(len(REVIEW_STAGES) - 1, value))


def next_review(stage: int, feedback: str, today: date) -> tuple[int, str]:
    """按三档反馈计算下一次复习。

    Args:
        stage: 当前阶段下标（0 起）。
        feedback: ``known`` / ``vague`` / ``unknown``。
        today: 本地日期。

    Returns:
        ``(new_stage, due_date)``，``due_date`` 为 ``YYYY-MM-DD``。

    Raises:
        ValueError: 反馈值不在三档之内（不静默当成「认识」）。
    """
    current = _clamp_stage(stage)
    if feedback == "known":
        new_stage = min(current + 1, len(REVIEW_STAGES) - 1)
        days = REVIEW_STAGES[new_stage]
    elif feedback == "vague":
        new_stage = current
        days = REVIEW_STAGES[new_stage]
    elif feedback == "unknown":
        new_stage = 0
        days = REVIEW_STAGES[0]
    else:
        raise ValueError(f"未知的复习反馈：{feedback}")
    due = today + timedelta(days=days)
    return (new_stage, due.isoformat())


def _is_starred(value: object) -> bool:
    """兼容 SQLite 的 0/1、Python bool 与字符串 "1"。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in ("1", "true", "yes")


def due_cards(records: list[dict], today: date) -> list[dict]:
    """筛选到期词卡：``review_due <= today`` 且 ``is_starred=1``。

    ``review_due`` 为空串表示「未排期」（架构 §6.7），不算到期。
    """
    today_str = today.isoformat() if hasattr(today, "isoformat") else str(today)
    result: list[dict] = []
    for record in records or []:
        if not isinstance(record, dict):
            continue
        due = str(record.get("review_due", "") or "").strip()
        if not due or not _is_starred(record.get("is_starred")):
            continue
        if due <= today_str:
            result.append(record)
    return result


def make_cloze(record: dict, pool: list[dict]) -> dict:
    """从词卡的 ``example`` 挖空 ``source_text``，生成 4 选 1 题目。

    干扰项优先取自同批其他词卡的 ``source_text``，不足时用固定占位补齐；
    整个过程只用本地字段，免费通道下不依赖模型（F 验收）。

    Returns:
        ``{"question": str, "options": list[str], "answer": str, "blank": str}``。
    """
    record = record or {}
    blank = str(record.get("source_text", "") or "").strip()
    example = str(record.get("example", "") or "").strip()
    if blank and blank in example:
        question = example.replace(blank, "____", 1)
    elif example:
        question = f"{example}\n\n请从选项中选出应填入 ____ 的单词。"
    else:
        question = "请从选项中选出应填入 ____ 的单词。"

    options: list[str] = [blank or "____"]
    seen: set[str] = {blank}
    for other in pool or []:
        if len(options) >= 4:
            break
        if not isinstance(other, dict) or other is record:
            continue
        candidate = str(other.get("source_text", "") or "").strip()
        if candidate and candidate not in seen:
            options.append(candidate)
            seen.add(candidate)
    for filler in _FILLER_OPTIONS:
        if len(options) >= 4:
            break
        if filler not in seen:
            options.append(filler)
            seen.add(filler)
    while len(options) < 4:
        options.append(f"选项{len(options) + 1}")
    return {
        "question": question,
        "options": options[:4],
        "answer": blank,
        "blank": blank,
    }


def review_hint(record: dict, today: date) -> str:
    """生成历史窗口 _lbl_review 的真实文案（替换写死静态文案）。

    数据源：``review_due`` / ``review_stage`` / ``review_count``。
    """
    record = record or {}
    due = str(record.get("review_due", "") or "").strip()
    if not due:
        return "未加入复习计划"
    try:
        stage = int(record.get("review_stage", 0) or 0)
    except (TypeError, ValueError):
        stage = 0
    try:
        count = int(record.get("review_count", 0) or 0)
    except (TypeError, ValueError):
        count = 0
    label = f"第 {stage + 1} 阶段"
    today_str = today.isoformat() if hasattr(today, "isoformat") else str(today)
    if due <= today_str:
        return f"今日待复习 · {label} · 已复习 {count} 次"
    return f"下次复习：{due} · {label} · 已复习 {count} 次"


def daily_stats(records: list[dict], review_rows: list[dict], today: date) -> dict:
    """E 的每日统计（每日新词 / 复习完成 / 连续天数）。

    T05 填充实现；骨架阶段显式抛异常，**不返回占位数据冒充成功**。
    """
    raise NotImplementedError("daily_stats 由 T05 实现（统计查询与边界）")


def streak_days(review_rows: list[dict], today: date) -> int:
    """E 的连续复习天数（按有复习记录的自然日计数）。

    T05 填充实现；骨架阶段显式抛异常，**不返回 0 冒充已统计**。
    """
    raise NotImplementedError("streak_days 由 T05 实现（跨月 / 闰日边界）")
