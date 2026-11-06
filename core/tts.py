"""
语音朗读 (TTS)：
- Windows：原生 SAPI 语音引擎，纯离线极速播放（原有行为不变）。
- macOS：系统自带 say 命令。
- Linux：尝试 espeak / espeak-ng，未安装则记日志，不崩溃。

波 2（T03 / A 项）：``speak`` 追加 ``lang`` / ``rate``（``on_done`` 仍保持
第 2 位，旧调用点零改动）；``_speak_locked(self, text: str)`` 保留为兼容
wrapper（``tests/test_float_feedback.py`` 的精确源码字符串不能丢）；
新增 ``_speak_locked_ex`` 实现 SAPI Rate / ``say -v`` / ``espeak-ng -v``。

缺对应语言声音时固定提示「未安装该语言语音」并放弃朗读，**不再用默认
声音硬读**；``lang`` / ``rate`` 都缺省时行为与改造前逐字一致。
"""
from __future__ import annotations

import shutil
import subprocess
import threading

from core.logging import error as _log_error, debug as _log_debug
from core.platform import IS_LINUX, IS_MAC, IS_WINDOWS
from core import languages
from core.translator import split_text_chunks

if IS_WINDOWS:
    try:
        import pythoncom
        import win32com.client
    except ImportError:  # 便携版缺 pywin32 时不让 import 崩掉，朗读分支显式报错
        pythoncom = None
        win32com = None
else:
    pythoncom = None
    win32com = None

# 三档语速：正常 / 慢 / 很慢。缺省（None / normal）保持 1.0.50 行为。
_RATE_TO_SAPI: dict[str, int] = {"normal": 0, "slow": -3, "very_slow": -6}
_RATE_TO_WPM: dict[str, int | None] = {"normal": None, "slow": 120, "very_slow": 80}

# SAPI 声音的 Language 属性是十进制 LCID，映射到常用语言标签供 select_voice 判定。
_LCID_LANG: dict[str, str] = {
    "2052": "zh-CN", "1033": "en-US", "1041": "ja-JP", "1042": "ko-KR",
    "1036": "fr-FR", "1031": "de-DE", "1034": "es-ES", "1049": "ru-RU",
}


def select_voice(voices: list[dict], lang: str) -> str | None:
    """从系统声音清单里挑出匹配 ``lang`` 的声音名；缺声音返回 ``None``。

    清单项至少含 ``name`` 与一个语言字段（``lang`` / ``language`` /
    ``Locale`` / ``code``）；语言值形如 ``zh-CN`` / ``en_US`` / ``ja``
    都能匹配。匹配口径走 ``languages.tts_code()``，不硬编码内部码。
    """
    if not voices or not lang:
        return None
    wanted = str(languages.tts_code(lang) or "").lower().replace("-", "_")
    if not wanted:
        return None
    wanted_root = wanted.split("_")[0]
    for voice in voices:
        if not isinstance(voice, dict):
            continue
        raw = ""
        for key in ("lang", "language", "Language", "Locale", "locale", "code", "voice"):
            if voice.get(key):
                raw = str(voice[key])
                break
        value = raw.lower().replace("-", "_")
        if not value:
            continue
        if value == wanted or value.startswith(wanted + "_") or value.split("_")[0] == wanted_root:
            name = voice.get("name") or voice.get("id") or voice.get("Name") or ""
            if name:
                return str(name)
    return None


def _sapi_voices(speaker) -> list[dict]:
    """把 SAPI 声音集合转成 select_voice 可判定的清单（保留 COM 对象）。"""
    out: list[dict] = []
    try:
        voices = speaker.GetVoices()
        for index in range(voices.Count):
            item = voices.Item(index)
            lcid = str(item.GetAttribute("Language") or "")
            out.append({
                "name": str(item.GetAttribute("Name") or ""),
                "lang": _LCID_LANG.get(lcid, lcid),
                "voice": item,
            })
    except Exception as e:
        _log_debug("TTS", f"enumerate SAPI voices failed: {e}")
    return out


def _system_voices() -> list[dict]:
    """列出 macOS / Linux 的系统声音；命令不可用返回空列表（不冒充成功）。"""
    if IS_MAC:
        try:
            proc = subprocess.run(
                ["say", "-v", "?"], capture_output=True, text=True, timeout=3
            )
            voices = []
            for line in (proc.stdout or "").splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    voices.append({"name": parts[0], "lang": parts[1]})
            return voices
        except Exception as e:
            _log_debug("TTS", f"list say voices failed: {e}")
            return []
    if IS_LINUX:
        engine = shutil.which("espeak-ng") or shutil.which("espeak")
        if not engine:
            return []
        try:
            proc = subprocess.run(
                [engine, "--voices"], capture_output=True, text=True, timeout=3
            )
            voices = []
            for line in (proc.stdout or "").splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0].isdigit():
                    voices.append({"name": parts[1], "lang": parts[1]})
            return voices
        except Exception as e:
            _log_debug("TTS", f"list espeak voices failed: {e}")
            return []
    return []


def speech_chunks(text: str) -> list[str]:
    """逐句朗读分块：复用 ``split_text_chunks``，供卡片「重播本句」调用。"""
    return [chunk.strip() for chunk, _sep in split_text_chunks(text) if chunk.strip()]


class TTSPlayer:
    def __init__(self):
        self._lock = threading.Lock()
        # 在播计数：speak() 入队即 +1，worker 播完 -1。UI 靠它给
        # 朗读按钮做进行态反馈（此前 speak 是纯发后不管，点了没
        # 任何状态，引擎缺失/报错时用户完全看不出来）。
        self._active = 0
        self._count_lock = threading.Lock()

    @property
    def is_speaking(self) -> bool:
        with self._count_lock:
            return self._active > 0

    def speak(self, text: str, on_done=None, lang=None, rate=None):
        """异步朗读文本；``on_done`` 仍保持第 2 位，旧调用点零改动。

        ``lang`` / ``rate`` 缺省时行为与 1.0.50 完全一致；指定语言但
        系统没有对应声音时显式记录「未安装该语言语音」并不朗读。
        """
        if not text.strip():
            return
        with self._count_lock:
            self._active += 1
        threading.Thread(
            target=self._speak_worker,
            args=(text, on_done, lang, rate),
            daemon=True,
        ).start()

    def _speak_worker(self, text: str, on_done=None, lang=None, rate=None):
        try:
            self._speak_locked_ex(text, lang, rate)
        finally:
            with self._count_lock:
                self._active = max(0, self._active - 1)
            if on_done is not None:
                try:
                    on_done()
                except Exception:
                    pass

    def _speak_locked(self, text: str):
        """兼容 wrapper：精确签名字符串被 tests/test_float_feedback.py 守卫。"""
        self._speak_locked_ex(text, None, None)

    def _speak_locked_ex(self, text: str, lang=None, rate=None):
        rate_key = str(rate or "normal")
        sapi_rate = _RATE_TO_SAPI.get(rate_key, 0)
        wpm = _RATE_TO_WPM.get(rate_key)
        with self._lock:
            if IS_WINDOWS:
                if pythoncom is None or win32com is None:
                    _log_error("TTS", "未安装该语言语音（SAPI 组件不可用）")
                    return
                try:
                    pythoncom.CoInitialize()
                    speaker = win32com.client.Dispatch("SAPI.SpVoice")
                    if lang:
                        voices = _sapi_voices(speaker)
                        name = select_voice(voices, lang)
                        if not name:
                            _log_error("TTS", "未安装该语言语音")
                            return
                        for item in voices:
                            if item["name"] == name and item.get("voice") is not None:
                                speaker.Voice = item["voice"]
                                break
                    # 设置适中语速（缺省 0，与改造前一致）
                    speaker.Rate = sapi_rate
                    speaker.Volume = 100
                    speaker.Speak(text)
                except Exception as e:
                    _log_error("TTS", f"Error: {e}")
                finally:
                    try:
                        pythoncom.CoUninitialize()
                    except Exception as e:
                        _log_debug("TTS", f"CoUninitialize failed: {e}")
                return
            if IS_MAC:
                # 以 - 开头的文本会被 say 当成选项；say 对 -- 的支持不确定，
                # 前面补一个空格最稳妥（朗读时听不出来）。
                say_text = text if not text.startswith("-") else " " + text
                cmd = ["say"]
                if lang:
                    name = select_voice(_system_voices(), lang)
                    if not name:
                        _log_error("TTS", "未安装该语言语音")
                        return
                    cmd += ["-v", name]
                if wpm is not None:
                    cmd += ["-r", str(wpm)]
                cmd.append(say_text)
                try:
                    subprocess.run(cmd, check=False)
                except Exception as e:
                    _log_error("TTS", f"Error (say): {e}")
                return
            if IS_LINUX:
                engine = shutil.which("espeak-ng") or shutil.which("espeak")
                if not engine:
                    _log_error("TTS", "espeak not installed; install espeak-ng for speech on Linux")
                    return
                cmd = [engine]
                if lang:
                    name = select_voice(_system_voices(), lang)
                    if not name:
                        _log_error("TTS", "未安装该语言语音")
                        return
                    cmd += ["-v", name]
                if wpm is not None:
                    cmd += ["-s", str(wpm)]
                # espeak 是标准 getopt 解析，-- 之后的一律按文本处理。
                cmd += ["--", text]
                try:
                    subprocess.run(cmd, check=False)
                except Exception as e:
                    _log_error("TTS", f"Error ({engine}): {e}")
                return


tts_player = TTSPlayer()
