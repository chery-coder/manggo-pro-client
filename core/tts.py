"""
语音朗读 (TTS)：
- Windows：原生 SAPI 语音引擎，纯离线极速播放（原有行为不变）。
- macOS：系统自带 say 命令。
- Linux：尝试 espeak / espeak-ng，未安装则记日志，不崩溃。
"""
import shutil
import subprocess
import threading

from core.logging import error as _log_error, debug as _log_debug
from core.platform import IS_LINUX, IS_MAC, IS_WINDOWS

if IS_WINDOWS:
    import pythoncom
    import win32com.client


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

    def speak(self, text: str, on_done=None):
        """异步朗读文本；on_done 在本次朗读结束（成功失败都算）
        后于 worker 线程回调，UI 侧需自行切回主线程刷新。"""
        if not text.strip():
            return
        with self._count_lock:
            self._active += 1
        threading.Thread(
            target=self._speak_worker, args=(text, on_done), daemon=True
        ).start()

    def _speak_worker(self, text: str, on_done=None):
        try:
            self._speak_locked(text)
        finally:
            with self._count_lock:
                self._active = max(0, self._active - 1)
            if on_done is not None:
                try:
                    on_done()
                except Exception:
                    pass

    def _speak_locked(self, text: str):
        with self._lock:
            if IS_WINDOWS:
                try:
                    pythoncom.CoInitialize()
                    speaker = win32com.client.Dispatch("SAPI.SpVoice")
                    # 设置适中语速
                    speaker.Rate = 0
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
                try:
                    subprocess.run(["say", say_text], check=False)
                except Exception as e:
                    _log_error("TTS", f"Error (say): {e}")
                return
            if IS_LINUX:
                engine = shutil.which("espeak-ng") or shutil.which("espeak")
                if not engine:
                    _log_error("TTS", "espeak not installed; install espeak-ng for speech on Linux")
                    return
                try:
                    # espeak 是标准 getopt 解析，-- 之后的一律按文本处理。
                    subprocess.run([engine, "--", text], check=False)
                except Exception as e:
                    _log_error("TTS", f"Error ({engine}): {e}")
                return


tts_player = TTSPlayer()
