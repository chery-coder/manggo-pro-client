"""
翻译引擎模块：支持内置免费通道与大模型 Pro 通道，支持中英双向互译与语言自动检测。

波 2（T03）：叠加 ``TranslateResult`` / SSE 流式 / 翻译缓存前后置 / 术语表命中 /
离线后端路由。1.0.50 的三条公共回退断言（401 不回退、非鉴权失败不回退、
显式开启回退才用免费通道）与 ``is_predominantly_chinese`` / ``split_text_chunks``
/ ``_is_local_url`` / ``translate_to_en`` 全部保持原样语义。

失败显式化（NFR-6）：任何通道失败都抛 ``TranslationError``，绝不返回原文冒充译文；
P5 流式中断不留半截译文、不写缓存；缓存命中标记「来自缓存」但不算静默回退。
"""
from __future__ import annotations

from core.logging import error as _log_error, debug as _log_debug
import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from core import languages
from core.glossary import Glossary, build_glossary_prompt, load_glossary, match_entries
from core.offline_backend import BackendRegistry, ModelNotInstalledError
from core.paths import data_file as _data_file
from core.styles import style_prompt as _style_prompt_text
from core.translation_cache import TranslationCache, channel_fingerprint, make_cache_key


class TranslationError(Exception):
    """翻译失败：调用方必须把原因展示给用户，绝不能悄悄返回原文冒充译文。"""


def _is_local_url(url: str) -> bool:
    """本地大模型地址（Ollama 等）不需要 API Key：localhost、回环/私网 IP、.local。"""
    try:
        host = urllib.parse.urlparse(url or "").hostname or ""
    except Exception:
        return False
    if not host:
        return False
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def is_predominantly_chinese(text: str) -> bool:
    zh_chars = len(re.findall(r'[\u4e00-\u9fa5]', text))
    total_chars = len(text.strip())
    if total_chars == 0:
        return False
    return (zh_chars / total_chars) > 0.2


@dataclass
class TranslateResult:
    """统一返回体：译文 + 是否来自缓存 + 未命中的术语 + 通道指纹。"""

    text: str
    from_cache: bool = False
    glossary_missed: list[str] = field(default_factory=list)
    channel: str = ""


def _iter_sse_chunks(resp):
    """解析 OpenAI 兼容 SSE（``data: {...}`` / ``[DONE]``），逐块产出增量文本。

    解析失败直接抛 ``TranslationError``，绝不把半截文本交给上层。
    """
    for raw_line in resp:
        if isinstance(raw_line, bytes):
            line = raw_line.decode("utf-8", "ignore").strip()
        else:
            line = str(raw_line).strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        try:
            data = json.loads(payload)
        except (ValueError, TypeError) as exc:
            raise TranslationError(f"流式响应解析失败：{exc}") from exc
        choices = data.get("choices") or []
        if not choices:
            continue
        delta = (choices[0] or {}).get("delta") or {}
        content = delta.get("content")
        if content:
            yield content


def _is_source_echo(source: str, result: str) -> bool:
    """判定「原文回显」：翻译接口把源文本原样返回，不是有效译文。

    归一化所有空白后比对（忽略首尾引号标点与大小写差异）；
    空串不判定，交回上层按「无结果」处理。NFR-6：原文绝不能冒充译文。
    """
    if not (source or "").strip() or not (result or "").strip():
        return False
    s_raw = "".join(source.split())
    r_raw = "".join(result.split())
    if s_raw == r_raw:
        return True
    # 忽略大小写及常见首尾标点差异（如接口只把首字母大写或加了句号）
    s_norm = s_raw.lower().strip("`\"'.,;:!?-“”‘’")
    r_norm = r_raw.lower().strip("`\"'.,;:!?-“”‘’")
    if s_norm and s_norm == r_norm:
        return True
    return False


def _is_missing_target_lang(source: str, result: str, target_lang: str) -> bool:
    """当目标语言为中文、而源文本是非中文时，若译文完全未包含任何中文字符，判定为未翻译。"""
    if not (source or "").strip() or not (result or "").strip():
        return False
    tl = (target_lang or "").lower()
    is_zh = tl in ("zh-cn", "zh", "zh-chs", "simplified chinese") or (
        tl == "auto" and not is_predominantly_chinese(source)
    )
    if is_zh:
        has_zh_in_source = bool(_CJK_CHAR_RE.search(source))
        has_zh_in_result = bool(_CJK_CHAR_RE.search(result))
        # 原文纯外文，而译文也完全无中文 -> 未获得有效中文译文
        if not has_zh_in_source and not has_zh_in_result:
            return True
    return False


# 部分回显判定参数：纯拉丁源文本 ≥5 个英文词、译文原样保留 ≥75% 视为
# 「半翻译」。实测案例（2026-11-12 PayPal 横幅）：OCR 粘连文本经有道
# 分词式翻译只把 You → 你，其余 95% 原样返回——精确回显判定拦不住，
# 垃圾结果被展示并写进缓存。阈值依据：正常中译里原样保留的拉丁词只有
# 专名（PayPal / KYC / ITIN），占比通常 <30%；半翻译 >80%。
_PARTIAL_ECHO_MIN_TOKENS = 5
_PARTIAL_ECHO_KEEP_RATIO = 0.75
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def _latin_tokens(text: str) -> list:
    """抽取英文词（≥3 字母）并小写化；数字/单双字母词不参与判定。"""
    return [t.lower() for t in _LATIN_WORD_RE.findall(text or "")]


def _is_partial_echo(source: str, result: str) -> bool:
    """判定「部分回显」：译文几乎原样保留源文本，只有零星词被翻译。

    只对**纯拉丁**源文本判定——中英混排源里英文专名原样保留是正常
    译文（"A New Zealand PayPal account 能不能付款…" → 英译保留
    PayPal/NZ），不能误伤。词数不足的短文本（Individual → 个人）
    也不判定，避免小样本误判。
    """
    if not (source or "").strip() or not (result or "").strip():
        return False
    if _CJK_CHAR_RE.search(source):
        return False
    src_tokens = _latin_tokens(source)
    if len(src_tokens) < _PARTIAL_ECHO_MIN_TOKENS:
        return False
    kept = sum(1 for t in set(src_tokens) if t in set(_latin_tokens(result)))
    return kept / len(set(src_tokens)) >= _PARTIAL_ECHO_KEEP_RATIO


class BaseTranslator:
    def translate(self, text: str, source_lang: str = "auto", target_lang: str = "auto") -> str:
        raise NotImplementedError


# 免费通道单次请求的文本上限：三家免费接口都有长度天花板
# （MyMemory 的 q 上限 500 字符最严，Google gtx 约 2000，
# 有道演示接口超长直接失败）——整段发过去必然全军覆没，长
# 文本只能分段。450 留一点余量（q 还要 URL 编码膨胀）。
FREE_CHUNK_LIMIT = 450


def split_text_chunks(text: str, limit: int = FREE_CHUNK_LIMIT):
    """把长文本切成每块 <= limit 字的 [(块文本, 其后分隔符)]。

    优先在段落边界切，其次句末标点，最后才硬切；分隔符原样
    保留，所以 "".join(t + sep) 能逐字还原原文版式。翻译时逐
    块翻、用原文分隔符拼回，段落结构不丢。
    """
    if len(text) <= limit:
        return [(text, "")]

    def _paired(parts):
        out = []
        for i in range(0, len(parts), 2):
            sep = parts[i + 1] if i + 1 < len(parts) else ""
            out.append((parts[i], sep))
        return out

    units = []
    for para, para_sep in _paired(re.split(r"(\n\s*\n)", text)):
        if len(para) <= limit:
            units.append((para, para_sep))
            continue
        for sent, sent_sep in _paired(
            re.split(r"((?<=[.!?。！？…])\s+)", para)
        ):
            if len(sent) <= limit:
                units.append((sent, sent_sep if sent is not para else para_sep))
                continue
            # 单句仍超长：硬切，只有最后一片继承原分隔符。
            pieces = [sent[i:i + limit] for i in range(0, len(sent), limit)]
            for j, piece in enumerate(pieces):
                units.append(
                    (piece, sent_sep if j == len(pieces) - 1 else "")
                )
        # 段落分隔符挂在该段最后一个单元上：上面的循环把句子
        # 分隔符挂到了末单元，这里替换成段落分隔符（句子分隔
        # 符是标点后空白，段落分隔才是版式关键）。
        if units:
            last_text, _ = units[-1]
            units[-1] = (last_text, para_sep)
    # 贪心打包相邻单元成 <= limit 的块（块内分隔符计入长度）。
    chunks = []
    cur_text, cur_sep, started = "", "", False
    for unit_text, unit_sep in units:
        if started and len(cur_text) + len(cur_sep) + len(unit_text) > limit:
            chunks.append((cur_text, cur_sep))
            cur_text, cur_sep = unit_text, unit_sep
        elif started:
            cur_text = cur_text + cur_sep + unit_text
            cur_sep = unit_sep
        else:
            cur_text, cur_sep, started = unit_text, unit_sep, True
    if started:
        chunks.append((cur_text, cur_sep))
    return chunks


# 有道公共接口在国内直连毫秒级响应：Auto→Auto 可将非中文自动翻译为中文，
# 中文自动翻译为英文。扩充可快速直连的方向集合。
_YOUDAO_DIRECTIONS = frozenset({
    ("zh-CN", "en"), ("en", "zh-CN"), ("auto", "en"), ("auto", "zh-CN"),
    ("zh", "en"), ("en", "zh"), ("auto", "zh"), ("zh", "auto"),
    ("zh-CN", "auto"), ("auto", "auto"),
})


class FreeTranslator(BaseTranslator):
    """
    内置开箱即用的免费翻译引擎（基于公用翻译接口，无需 API Key）
    """
    def __init__(self):
        self.user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

    def translate(self, text: str, source_lang: str = "auto", target_lang: str = "auto") -> str:
        clean_text = text.strip()
        if not clean_text:
            return ""

        # 智能判定目标语言
        if target_lang == "auto":
            target_lang = "en" if is_predominantly_chinese(clean_text) else "zh-CN"

        if len(clean_text) > FREE_CHUNK_LIMIT:
            # 长文本分段翻译（实测：2104 字整段发送时三家免费
            # 通道全部因长度失败，界面只剩一句“翻译失败”，用户
            # 观感是“点了没反应”）。任一段失败整体报错并标明
            # 段号，绝不拿半截译文冒充完整结果。
            chunks = split_text_chunks(clean_text)
            parts = []
            for idx, (chunk, sep) in enumerate(chunks, start=1):
                try:
                    parts.append(
                        self._translate_once(chunk, source_lang, target_lang) + sep
                    )
                except TranslationError as e:
                    raise TranslationError(
                        f"长文本分段翻译失败（第 {idx}/{len(chunks)} 段）：{e}"
                    )
            return "".join(parts).strip()

        return self._translate_once(clean_text, source_lang, target_lang)

    def _translate_once(self, clean_text: str, source_lang: str, target_lang: str) -> str:
        """单次（<= FREE_CHUNK_LIMIT 字）翻译：依次试三家免费通道。

        任一家拿到「原文回显」都不算成功，记日志后继续试下一家；
        三家全回显 / 全失败都抛 ``TranslationError``，绝不返回原文（NFR-6）。
        """
        attempted = 0
        echoed = 0

        # 1. 优先尝试国内极速通道 (有道公共引擎，国内直连毫秒级响应)。
        #    有道公共接口支持任意非中文->中文，以及中文->英文。
        is_zh_target = target_lang in ("zh-CN", "zh", "zh-CHS") or (target_lang == "auto" and not is_predominantly_chinese(clean_text))
        is_en_target = target_lang == "en" and is_predominantly_chinese(clean_text)
        can_use_youdao = (source_lang, target_lang) in _YOUDAO_DIRECTIONS or is_zh_target or is_en_target
        if can_use_youdao:
            attempted += 1
            try:
                yd_url = "https://aidemo.youdao.com/trans"
                yd_to = "zh-CHS" if is_zh_target else ("en" if is_en_target else "Auto")
                data = urllib.parse.urlencode({"q": clean_text, "from": "Auto", "to": yd_to}).encode("utf-8")
                req = urllib.request.Request(yd_url, data=data, headers={"User-Agent": self.user_agent})
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                    trans_arr = res.get("translation", [])
                    candidate = ""
                    if trans_arr and trans_arr[0]:
                        candidate = trans_arr[0].strip()
                    elif res.get("ec", {}).get("word"):
                        # 兼容单词/短语截图场景下的词典释义提取
                        for w in res.get("ec", {}).get("word", []):
                            trs = w.get("trs", [])
                            if trs and isinstance(trs[0], dict):
                                tr_text = trs[0].get("tr", [{}])[0].get("l", {}).get("i", [""])[0]
                                if tr_text:
                                    candidate = tr_text.strip()
                                    break
                    if candidate and not _is_source_echo(clean_text, candidate) \
                            and not _is_partial_echo(clean_text, candidate) \
                            and not _is_missing_target_lang(clean_text, candidate, target_lang):
                        return candidate
                    _log_debug("TRANSLATOR", "free channel Youdao returned source text (or partial/untranslated echo), trying next channel")
                    echoed += 1
            except Exception as e:
                _log_debug("TRANSLATOR", f"free channel Youdao failed: {e}")

        # 2. 尝试 Google 网页翻译中继接口；语言码一律走 languages 表。
        google_sl = languages.channel_code(source_lang, "google")
        google_tl = languages.channel_code(target_lang, "google")
        if google_sl and google_tl:
            attempted += 1
            try:
                url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl={google_sl}&tl={google_tl}&dt=t&q={urllib.parse.quote(clean_text)}"
                req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
                with urllib.request.urlopen(req, timeout=1.8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    result = "".join([segment[0] for segment in data[0] if segment[0]])
                    if result:
                        candidate = result.strip()
                        if candidate and not _is_source_echo(clean_text, candidate) \
                                and not _is_partial_echo(clean_text, candidate) \
                                and not _is_missing_target_lang(clean_text, candidate, target_lang):
                            return candidate
                        _log_debug("TRANSLATOR", "free channel Google returned source text (or partial/untranslated echo), trying next channel")
                        echoed += 1
            except Exception as e:
                _log_debug("TRANSLATOR", f"free channel Google failed: {e}")

        # 3. 备选：MyMemory 免费公开接口；langpair 不再写死 zh|en。
        mm_sl = languages.channel_code(source_lang, "mymemory")
        mm_tl = languages.channel_code(target_lang, "mymemory")
        if mm_sl and mm_tl:
            attempted += 1
            try:
                url = f"https://api.mymemory.translated.net/get?q={urllib.parse.quote(clean_text)}&langpair={mm_sl}|{mm_tl}"
                req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                    trans = res.get("responseData", {}).get("translatedText", "")
                    # MYMEMORY 前缀的都是接口报错文本（含超限、WARNING 等），不是译文；
                    # 超长报错（QUERY LENGTH LIMIT）不带前缀，也要拦住。
                    if trans and not trans.strip().upper().startswith("MYMEMORY") \
                            and "QUERY LENGTH LIMIT" not in trans.upper():
                        candidate = trans.strip()
                        if candidate and not _is_source_echo(clean_text, candidate) \
                                and not _is_partial_echo(clean_text, candidate) \
                                and not _is_missing_target_lang(clean_text, candidate, target_lang):
                            return candidate
                        _log_debug("TRANSLATOR", "free channel MyMemory returned source text (or partial/untranslated echo), trying next channel")
                        echoed += 1
            except Exception as e:
                _log_debug("TRANSLATOR", f"free channel MyMemory failed: {e}")

        if attempted == 0:
            # 三家全部被跳过：显式提示，不静默返回错误语言的结果（A7 / D-5）。
            raise TranslationError("免费通道不支持该目标语言，请切换大模型通道")
        if echoed:
            # 有接口响应、但都只是把原文送回来：明确告诉用户换选区 / 换通道，
            # 绝不把原文当译文交给界面（NFR-6）。
            raise TranslationError(
                "免费通道均返回原文，未获得有效译文（可能是网址、快捷键或 OCR 粘连文字，可换个选区或切换翻译通道）"
            )
        # 全部通道失败时抛错，不返回原文：界面与历史绝不能把原文当译文。
        raise TranslationError(
            "免费通道全部失败（有道、Google、MyMemory 均无响应），请检查网络后重试"
        )


# 旧配置里残留的 "zh" 别名，保持 1.0.50 的提示词文案不变。
_LEGACY_TARGET_NAMES: dict[str, str] = {"zh": "Simplified Chinese"}


class LLMTranslator(BaseTranslator):
    """
    大模型 Pro 通道：支持 DeepSeek, 通义千问, OpenAI, 本地 Ollama 等
    """
    def __init__(self, api_url: str, api_key: str, model_name: str, style_prompt: str = "",
                 allow_public_fallback: bool = False):
        self.api_url = api_url.rstrip("/")
        if not self.api_url.endswith("/chat/completions"):
            self.api_url = f"{self.api_url}/chat/completions"
        self.api_key = api_key
        self.model_name = model_name
        # 公共通道回退默认关闭（2026-10-28 review 问题6）：大模型失败时
        # 不再悄悄改用免费通道，否则 Key 错误时“测试连接”也会显示成功。
        self.allow_public_fallback = allow_public_fallback
        self.style_prompt = style_prompt or "You are an expert bilingual translator. Translate the given text accurately and naturally. If the text is Chinese, translate it to English. If it is English, translate it to Chinese. Output ONLY the translation without any quotes or explanations."

    def _target_name(self, text: str, target_lang: str) -> str:
        """目标语言的人话名；``auto`` 沿用 1.0.50 的中文判定口径。"""
        if not target_lang or target_lang == "auto":
            return "English" if is_predominantly_chinese(text) else "Simplified Chinese"
        if target_lang in _LEGACY_TARGET_NAMES:
            return _LEGACY_TARGET_NAMES[target_lang]
        return languages.prompt_name(target_lang)

    def _build_system_prompt(
        self,
        text: str,
        target_lang: str,
        style: str,
        glossary_prompt: str,
        action: str,
    ) -> str:
        """系统提示词 = 全局 prompt + 风格模板 + 仅命中术语 + 动作指令 + 目标语言名。

        **绝不接收 / 拼接进程名**（NFR-2）：风格只以 ``style`` 键传入。
        """
        parts = [self.style_prompt]
        template = _style_prompt_text(style) if style else ""
        if template:
            parts.append(template)
        if glossary_prompt:
            parts.append(glossary_prompt)
        if action == "polish":
            parts.append("请润色用户给出的文本，保持原语言不变，只输出润色后的文本。")
        else:
            parts.append("请翻译用户给出的文本，只输出译文，不要加引号或解释。")
        parts.append(f"Target language: {self._target_name(text, target_lang)}.")
        return "\n".join(parts)

    def _payload(self, text: str, sys_prompt: str, stream: bool = False) -> dict:
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": text}
            ],
            "temperature": 0.3,
            "max_tokens": max(min(len(text) * 4, 4096), 512),
        }
        if stream:
            payload["stream"] = True
        return payload

    def _headers(self) -> dict:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "ManggoProClient/1.0",
        }
        # 本地地址允许不填 Key：空 Key 时不发空 Bearer 头。
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _request(self, payload: dict, timeout: int = 10):
        req = urllib.request.Request(
            self.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
        )
        return urllib.request.urlopen(req, timeout=timeout)

    def translate(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: str = "auto",
        style: str = "",
        glossary_prompt: str = "",
        action: str = "translate",
    ) -> str:
        """一次性翻译（旧三参数签名完全兼容，新增参数都有默认值）。"""
        clean_text = text.strip()
        if not clean_text:
            return ""

        sys_prompt = self._build_system_prompt(
            clean_text, target_lang, style, glossary_prompt, action
        )
        payload = self._payload(clean_text, sys_prompt)
        try:
            with self._request(payload) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                out = res["choices"][0]["message"]["content"].strip()
                if (out.startswith('"') and out.endswith('"')) or (out.startswith("'") and out.endswith("'")):
                    out = out[1:-1].strip()
                return out
        except urllib.error.HTTPError as e:
            # Key 错误是配置问题，绝不能回退掩盖：用户必须看到它。
            if e.code in (401, 403):
                raise TranslationError(
                    f"大模型 API Key 无效或未授权（HTTP {e.code}），请检查密钥"
                )
            err = e
        except Exception as e:
            err = e
        if self.allow_public_fallback:
            _log_error("LLM", f"LLM failed ({err}), falling back to free channels (option on)")
            return FreeTranslator().translate(clean_text, source_lang, target_lang)
        raise TranslationError(
            f"大模型通道失败：{err}（公共通道回退未启用，可在设置中开启）"
        )

    def translate_stream(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: str = "auto",
        style: str = "",
        glossary_prompt: str = "",
        on_delta: Callable[[str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> str:
        """SSE 流式翻译：返回值 == ``"".join(所有 on_delta 实参)``。

        中断 / 超时 / 解析失败一律抛 ``TranslationError``，不留半截译文、
        不写缓存（由 ``translate_with_meta`` 保证）。
        """
        clean_text = text.strip()
        if not clean_text:
            return ""
        sys_prompt = self._build_system_prompt(
            clean_text, target_lang, style, glossary_prompt, "translate"
        )
        payload = self._payload(clean_text, sys_prompt, stream=True)
        chunks: list[str] = []
        try:
            with self._request(payload, timeout=15) as resp:
                for piece in _iter_sse_chunks(resp):
                    if cancel is not None and cancel():
                        raise TranslationError("流式输出已取消")
                    chunks.append(piece)
                    if on_delta is not None:
                        on_delta(piece)
        except TranslationError:
            raise
        except Exception as e:
            raise TranslationError(f"流式输出失败：{e}") from e
        result = "".join(chunks)
        if not result.strip():
            raise TranslationError("流式输出无内容")
        return result

    def request_json(self, prompt: str) -> str:
        """B / C 的词卡 / 修改点请求：原样返回模型文本，由调用方做 JSON 容错。"""
        payload = {
            "model": self.model_name,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
        }
        try:
            with self._request(payload) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                return res["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise TranslationError(
                    f"大模型 API Key 无效或未授权（HTTP {e.code}），请检查密钥"
                ) from e
            raise TranslationError(f"结构化请求失败：HTTP {e.code}") from e
        except Exception as e:
            raise TranslationError(f"结构化请求失败：{e}") from e


class TranslationManager:
    """
    统一管理翻译通道与自动路由（缓存前后置只在 ``translate_with_meta`` 里）。
    """
    def __init__(
        self,
        config: Dict[str, Any],
        cache: Optional[TranslationCache] = None,
        glossary: Optional[Glossary] = None,
    ):
        self.config = dict(config or {})
        self.free_translator = FreeTranslator()
        self._init_engine()
        self._channel = channel_fingerprint(self.config)
        # 允许测试注入内存 SQLite 缓存 / 临时术语表；生产用同库不同表。
        self._external_cache = cache
        self._external_glossary = glossary
        self.glossary = glossary if glossary is not None else self._load_glossary()
        self.cache = cache if cache is not None else self._make_cache()

    def _load_glossary(self) -> Glossary:
        """术语表落 ``paths.data_file(glossary.json)``；文件不存在返回空表。"""
        default_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "glossary.json",
        )
        path = self.config.get("glossary_path") or _data_file(default_path)
        return load_glossary(path)

    def _make_cache(self) -> TranslationCache:
        """缓存与 history 同库不同表：复用模块级 HistoryDB 单例的连接（D-17）。"""
        from core.database import db

        return TranslationCache(
            lambda: db._get_conn(),
            enabled=bool(self.config.get("cache_enabled", True)),
            max_chars=int(self.config.get("cache_max_chars", 1000) or 1000),
            limit=int(self.config.get("cache_limit", 5000) or 5000),
        )

    def _init_engine(self):
        engine_type = self.config.get("engine", "free")
        self._backend_registry: BackendRegistry | None = None
        if engine_type == "llm":
            # 选了大模型就用大模型：Key 为空时本地地址直接跑（Ollama 不用 Key），
            # 云端地址会在调用时报 401 显式错误——绝不再悄悄用免费通道冒充大模型。
            from core.styles import migrate_prompt
            raw_prompt = self.config.get("llm_prompt", "")
            safe_prompt = migrate_prompt(raw_prompt)
            self.active_translator = LLMTranslator(
                api_url=self.config.get("llm_api_url", "https://api.deepseek.com/v1"),
                api_key=self.config.get("llm_api_key", ""),
                model_name=self.config.get("llm_model", "deepseek-chat"),
                style_prompt=safe_prompt,
                allow_public_fallback=bool(self.config.get("allow_public_fallback", False)),
            )
        elif engine_type == "offline":
            self.active_translator = None
            self._backend_registry = BackendRegistry(self.config)
        else:
            self.active_translator = self.free_translator

    def update_config(self, new_config: Dict[str, Any]):
        """保留 + 重建指纹：换通道 / 换 prompt / 改术语表后缓存键必变。"""
        self.config.update(new_config)
        self._init_engine()
        self._channel = channel_fingerprint(self.config)
        if self._external_cache is None:
            self.cache = self._make_cache()
        if self._external_glossary is None:
            self.glossary = self._load_glossary()

    def _translate_offline(
        self,
        text: str,
        source_lang: str,
        target_lang: str,
        cancel: Callable[[], bool] | None,
    ) -> str:
        """离线引擎路由；模型未安装时包装成 TranslationError，不静默回退在线。"""
        registry = self._backend_registry or BackendRegistry(self.config)
        self._backend_registry = registry
        backend = registry.active()
        if backend is None:
            raise TranslationError("未安装离线模型")
        try:
            return backend.translate(text, source_lang, target_lang, cancel)
        except ModelNotInstalledError as e:
            raise TranslationError(str(e)) from e

    def translate_with_meta(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: str = "auto",
        style: str = "",
        action: str = "translate",
        on_delta: Callable[[str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
        glossary: Optional[Glossary] = None,
    ) -> TranslateResult:
        """缓存前后置 + 术语命中 + 流式 / 离线路由的唯一入口。

        写入规则：仅成功、非空、``len(text) <= cache_max_chars``、
        ``cache_enabled=True`` 时写；失败 / 中断 / 超长 / 关闭缓存均不写。
        """
        clean = (text or "").strip()
        channel = self._channel
        if not clean:
            return TranslateResult("", False, [], channel)

        glossary_obj = glossary if glossary is not None else self.glossary
        version = int(getattr(glossary_obj, "version", 0) or 0)
        key = make_cache_key(clean, target_lang, channel, style, version)

        cached = self.cache.get(key)
        if cached is not None:
            if _is_source_echo(clean, cached) or (
                action == "translate" and _is_partial_echo(clean, cached)
            ):
                # 早期版本会把原文回显写进缓存，这里自愈：删掉坏条目，
                # 当作未命中继续走真实翻译，绝不返回「来自缓存」的原文。
                # 部分回显（半翻译）同理——只在 action=translate 时判定，
                # 润色（polish）的轻度改写是合法产物，不能误伤。
                # 测试可注入自定义 cache；没有 delete 时只跳过清理、不影响主链路。
                delete = getattr(self.cache, "delete", None)
                if callable(delete):
                    delete(key)
            else:
                # 缓存命中不算静默回退，UI 固定显示「来自缓存」。
                return TranslateResult(cached, True, [], channel)

        matched = match_entries(clean, glossary_obj) if glossary_obj else []
        glossary_prompt = build_glossary_prompt(matched)

        engine = self.config.get("engine", "free")
        if engine == "offline":
            result = self._translate_offline(clean, source_lang, target_lang, cancel)
        elif engine == "llm" and bool(self.config.get("llm_stream_enabled", True)) and on_delta is not None:
            result = self.active_translator.translate_stream(
                clean, source_lang, target_lang, style, glossary_prompt,
                on_delta, cancel,
            )
        elif engine == "llm":
            result = self.active_translator.translate(
                clean, source_lang, target_lang, style, glossary_prompt, action
            )
        else:
            # A9：免费通道不启用流式，行为不变。
            result = self.free_translator.translate(clean, source_lang, target_lang)

        missed: list[str] = []
        if engine == "free" and matched:
            # 免费通道术语未命中只提示，绝不自动改写译文（A10）。
            for entry in matched:
                if entry.target and entry.target not in result:
                    missed.append(entry.source)

        max_chars = int(self.config.get("cache_max_chars", 1000) or 1000)
        # 关闭缓存时连 put 都不调用：零 SQL、零写入尝试（NFR-1 / A9）。
        # 原文回显 / 部分回显绝不写缓存（NFR-6），否则会形成永不再重试的自锁。
        if result and not _is_source_echo(clean, result) \
                and not (action == "translate" and _is_partial_echo(clean, result)) \
                and self.cache.enabled and len(clean) <= max_chars:
            self.cache.put(
                key, clean, result,
                {
                    "target_lang": target_lang,
                    "channel": channel,
                    "style": style,
                    "glossary_version": version,
                },
            )
        # 兜底：LLM / offline / 流式通道若回显原文，同样拦住，绝不冒充译文。
        # 部分回显/缺失目标语言只在 action=translate 时拦：润色的轻度改写是合法产物。
        if _is_source_echo(clean, result) or (
            action == "translate" and (
                _is_partial_echo(clean, result) or _is_missing_target_lang(clean, result, target_lang)
            )
        ):
            raise TranslationError("翻译结果与原文本相同（或未成功翻译成目标语言），未获得有效译文，请重试或切换翻译通道")
        return TranslateResult(result, False, missed, channel)

    def translate(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: str = "auto",
        style: str = "",
        action: str = "translate",
    ) -> str:
        """兼容薄包装：老调用点（主窗口 / 截图 worker）零改动。"""
        return self.translate_with_meta(
            text, source_lang, target_lang, style, action
        ).text

    def translate_to_en(self, text: str) -> str:
        """保留 1.0.50 的测试连接 / 旧调用语义。

        统一走 ``translate_with_meta``：设置页「测试当前翻译」也享受回显
        守卫 / 坏缓存自愈 / 不写坏缓存，LLM 引擎把原文回显时不会误报成功。
        """
        return self.translate_with_meta(text, target_lang="en").text
