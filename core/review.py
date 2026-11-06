"""D / E / F 的复习纯函数（架构 §3.5 / §2.1 N09）。

波 1（T02）实现：阶段表 / 三档反馈调度 / 到期集合 / 完形填空 / 复习提示。
T05 补齐 ``daily_stats`` / ``streak_days``：每日新词 / 复习完成 / 连续天数，
全部按本地自然日（``datetime.date``）运算，无数据返回 0 而不是抛异常。

本模块零 Qt、零 SQL：所有记录以 ``list[dict]`` 传入，查询由
``core/database.py`` 负责，判定一律在这里（架构 §1.3 / §6.7）。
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


# 复习日志里可能承载日期的字段名，按优先级取第一个有效值。
# ``review_log.reviewed_at`` 是主字段；其余别名兼容内存表驱动测试与导出数据。
_REVIEW_DATE_KEYS: tuple[str, ...] = ("reviewed_at", "date", "review_date", "created_at")

# 词卡 / 历史记录里承载创建日期的字段名。
_RECORD_DATE_KEYS: tuple[str, ...] = ("created_at", "date", "review_date")


def _date_text(value: object) -> str:
    """把日期值规范成 ``YYYY-MM-DD``；无法解析返回空串（不冒充有效日期）。

    兼容 ``datetime.date`` / ``datetime.datetime``、SQLite 的
    ``YYYY-MM-DD HH:MM:SS``、ISO 的 ``YYYY-MM-DDTHH:MM:SS`` 等写法。
    只取前 10 位，避免把时分秒当成日期的一部分参与自然日判定。
    """
    if value is None:
        return ""
    if isinstance(value, date):
        # datetime 是 date 的子类，isoformat() 会带时间，截断到日期即可。
        return value.isoformat()[:10]
    text = str(value).strip()[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except (TypeError, ValueError):
        return ""


def _row_date(row: object, keys: tuple[str, ...]) -> str:
    """从一行记录里取出规范化的自然日；非字典 / 无有效日期返回空串。"""
    if not isinstance(row, dict):
        return ""
    for key in keys:
        if key not in row:
            continue
        text = _date_text(row.get(key))
        if text:
            return text
    return ""


def _today_text(today: object) -> str:
    """把 ``today`` 规范成 ``YYYY-MM-DD``；非法输入回退到本地今天（查询不可用不报错）。"""
    return _date_text(today) or date.today().isoformat()


def daily_stats(records: list[dict], review_rows: list[dict], today: date) -> dict:
    """E 的每日统计（架构 §3.5 / §6.7，纯函数、零 Qt）。

    Args:
        records: 历史 / 词卡记录列表；按 ``created_at`` 的自然日统计「每日新词」。
        review_rows: 复习日志列表；按 ``reviewed_at`` 的自然日统计「复习完成」，
            同一批数据同时用于计算连续天数。
        today: 本地日期（``date`` / ``datetime`` / ``YYYY-MM-DD`` 字符串均可）。

    Returns:
        ``{"new_words": int, "reviews_done": int, "streak": int}``。
        无数据 / 非字典行 / 日期字段缺失时对应计数为 0，绝不抛异常，
        也不返回占位文案冒充统计成功（NFR-6）。
    """
    today_str = _today_text(today)

    new_words = 0
    for record in records or []:
        if _row_date(record, _RECORD_DATE_KEYS) == today_str:
            new_words += 1

    reviews_done = 0
    for row in review_rows or []:
        if _row_date(row, _REVIEW_DATE_KEYS) == today_str:
            reviews_done += 1

    return {
        "new_words": new_words,
        "reviews_done": reviews_done,
        "streak": streak_days(review_rows, today),
    }


def streak_days(review_rows: list[dict], today: date) -> int:
    """E 的连续复习天数（按有复习记录的自然日计数）。

    口径（架构 §6.7）：从 ``today`` 起向前逐日回溯，遇到第一个没有复习记录
    的自然日即停止；同一天多条复习只算一天。**今天没有复习记录就返回 0**，
    不拿昨天的记录冒充今天的连续天数。逐日用 ``datetime.date`` 减
    ``timedelta(days=1)``，跨月 / 跨年 / 闰日（2024-02-29）自动正确，
    绝不用「减 86400 秒」这类会踩时区与闰秒的写法。

    Args:
        review_rows: 复习日志列表；``reviewed_at``（或 ``date`` / ``created_at``）
            承载自然日。
        today: 本地日期，接受 ``date`` / ``datetime`` / ``YYYY-MM-DD`` 字符串。

    Returns:
        连续天数；无数据返回 0，不报错。
    """
    today_str = _today_text(today)
    try:
        cursor = date.fromisoformat(today_str)
    except ValueError:
        return 0

    active_days: set[str] = set()
    for row in review_rows or []:
        text = _row_date(row, _REVIEW_DATE_KEYS)
        if text:
            active_days.add(text)

    if today_str not in active_days:
        return 0

    count = 0
    one_day = timedelta(days=1)
    while cursor.isoformat() in active_days:
        count += 1
        cursor -= one_day
    return count
