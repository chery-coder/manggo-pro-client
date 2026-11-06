"""语言检测：按 Unicode 脚本区块占比判定语言（纯函数，零 Qt）。

架构 §3.2 判定顺序（表驱动）：

1. 空串 / 纯数字 / 纯标点 / 空白 → ``und``
2. 谚文命中 → ``ko``
3. 假名命中 → ``ja``
4. 西里尔占比最高 → ``ru``
5. 汉字占比 ≥ 0.2 → ``zh-CN``（中英混排归中文）
6. 拉丁为主 → 极小停用词表区分 ``fr`` / ``de`` / ``es``，未命中 → ``en``
7. 其余 → ``und``

语言码一律从 ``core.languages`` 的表中取，不在本模块硬编码。
``script_ratios()`` 的比例分母是「非空白字符数」，与既有
``translator.is_predominantly_chinese()`` 的 0.2 口径保持一致。
"""
from __future__ import annotations

import re

from core import languages

_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
_LATIN_RE = re.compile(r"[A-Za-z\u00c0-\u024f]")
_WORD_RE = re.compile(r"[a-z\u00c0-\u024f]+")

# 从语言表按位置取码，避免本模块硬编码语言码字符串（架构 §6.2）。
_ZH = languages.LANGUAGES[0].code
_EN = languages.LANGUAGES[1].code
_JA = languages.LANGUAGES[2].code
_KO = languages.LANGUAGES[3].code
_FR = languages.LANGUAGES[4].code
_DE = languages.LANGUAGES[5].code
_ES = languages.LANGUAGES[6].code
_RU = languages.LANGUAGES[7].code

# 极小停用词表：只用于把「明显是法/德/西」的拉丁文本从英文里区分出来，
# 不追求准确率，未命中一律回落英文（保持老行为）。
_STOPWORDS: dict[str, frozenset[str]] = {
    _FR: frozenset({
        "le", "la", "les", "des", "de", "un", "une", "est", "et", "je",
        "vous", "pas", "pour", "dans", "avec", "que", "qui", "bonjour",
        "merci", "nous", "sur", "ce", "cette",
    }),
    _DE: frozenset({
        "der", "die", "das", "und", "ist", "nicht", "ein", "eine", "ich",
        "sie", "mit", "auf", "fur", "für", "zu", "bitte", "hallo", "wir",
        "den", "dem", "es",
    }),
    _ES: frozenset({
        "el", "los", "las", "de", "una", "es", "y", "no", "por", "para",
        "con", "que", "hola", "gracias", "como", "mas", "más", "en", "un",
        "se", "su",
    }),
}

_CHINESE_THRESHOLD = 0.2


def script_ratios(text: str) -> dict[str, float]:
    """统计各脚本字符占「非空白字符总数」的比例。

    Returns:
        含 ``han`` / ``kana`` / ``hangul`` / ``cyrillic`` / ``latin`` /
        ``other`` 六个键的字典；空文本时全为 ``0.0``。
    """
    chars = [ch for ch in (text or "") if not ch.isspace()]
    total = len(chars)
    result: dict[str, float] = {
        "han": 0.0,
        "kana": 0.0,
        "hangul": 0.0,
        "cyrillic": 0.0,
        "latin": 0.0,
        "other": 0.0,
    }
    if total == 0:
        return result
    joined = "".join(chars)
    counts = {
        "han": len(_HAN_RE.findall(joined)),
        "kana": len(_KANA_RE.findall(joined)),
        "hangul": len(_HANGUL_RE.findall(joined)),
        "cyrillic": len(_CYRILLIC_RE.findall(joined)),
        "latin": len(_LATIN_RE.findall(joined)),
    }
    counts["other"] = total - sum(counts.values())
    for key, value in counts.items():
        result[key] = max(0.0, float(value) / float(total))
    return result


def detect_language(text: str) -> str:
    """判定文本语言，返回内部码或 ``languages.UND``（不可判定）。

    本函数不读系统、不发请求、不写日志，可表驱动单测。
    """
    if not text or not text.strip():
        return languages.UND

    ratios = script_ratios(text)
    han = ratios["han"]
    kana = ratios["kana"]
    hangul = ratios["hangul"]
    cyrillic = ratios["cyrillic"]
    latin = ratios["latin"]

    # 1. 纯数字 / 纯标点 / 空白：一个字母类字符都没有。
    if han + kana + hangul + cyrillic + latin == 0.0:
        return languages.UND
    # 2. 谚文命中（日韩混排时韩文优先，顺序与架构 §3.2 一致）。
    if hangul > 0.0:
        return _KO
    # 3. 假名命中。
    if kana > 0.0:
        return _JA
    # 4. 西里尔占比最高。
    if cyrillic > 0.0 and cyrillic >= max(han, latin, kana, hangul):
        return _RU
    # 5. 汉字占比 ≥ 0.2：中英混排归中文。
    if han >= _CHINESE_THRESHOLD:
        return _ZH
    # 6. 拉丁为主：停用词表区分法 / 德 / 西，未命中回落英文。
    if latin > 0.0:
        tokens = _WORD_RE.findall(text.lower())
        best_code = _EN
        best_hits = 0
        for code, words in _STOPWORDS.items():
            hits = sum(1 for token in tokens if token in words)
            if hits > best_hits:
                best_code = code
                best_hits = hits
        return best_code
    # 7. 其余（希腊字母、泰文等表外脚本）。
    return languages.UND
