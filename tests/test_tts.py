# -*- coding: utf-8 -*-
"""T03 验收测试（二）：A 项「分语言朗读 + 慢速跟读」。

跑法（仓库根目录）：python tests/test_tts.py

零 Qt、零真实进程：``subprocess.run`` / ``shutil.which`` / ``pythoncom`` /
``win32com`` / ``threading.Thread`` 全部用 ``unittest.mock`` 替换，平台常量
``IS_WINDOWS`` / ``IS_MAC`` / ``IS_LINUX`` 按需切换，因此 Windows 机器上也能
验证 macOS / Linux 分支（不依赖真机）。

覆盖点（PRD 第 5 节 A + 架构 §5 T03）：
- ``select_voice`` 表驱动：选对 / 缺声音返回 ``None`` / 大小写与区域前缀。
- 三档语速 ``normal``/``slow``/``very_slow`` → SAPI ``Rate`` 0/-3/-6；
  ``rate``/``lang`` 缺省时与改造前逐字一致；``_speak_locked`` wrapper 语义不变。
- ``mock subprocess.run`` 校验 macOS ``say -v <voice>`` 与 Linux
  ``espeak-ng -v <语言码>`` 参数，以及 ``-r`` / ``-s`` 语速参数。
- 缺对应语言声音时固定提示「未安装该语言语音」且**不用默认声音硬读**。
- 守卫：``tests/test_float_feedback.py`` 依赖的精确签名字符串不能丢。
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import tts


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


# 覆盖 7 种语言字段键（lang / language / Locale / code / voice）与区域写法。
_VOICES = [
    {"name": "Ting-Ting", "lang": "zh-CN"},
    {"name": "Samantha", "language": "en-US"},
    {"name": "Kyoko", "Locale": "ja_JP"},
    {"name": "Yuna", "code": "ko-KR"},
    {"name": "Amelie", "voice": "fr-FR"},
]


# ==========================================================================
# 1. select_voice 纯函数表驱动
# ==========================================================================
class SelectVoiceTest(unittest.TestCase):
    def test_picks_matching_voice_table_driven(self):
        cases = [
            ("zh-CN", "Ting-Ting"),
            ("en", "Samantha"),
            ("ja", "Kyoko"),
            ("ko", "Yuna"),
            ("fr", "Amelie"),
        ]
        for lang, expected in cases:
            with self.subTest(lang=lang):
                self.assertEqual(tts.select_voice(_VOICES, lang), expected)

    def test_missing_voice_returns_none(self):
        self.assertIsNone(tts.select_voice(_VOICES, "ru"))
        self.assertIsNone(tts.select_voice([], "ja"))
        self.assertIsNone(tts.select_voice(_VOICES, ""))
        self.assertIsNone(tts.select_voice(None, "ja"))
        self.assertIsNone(tts.select_voice([{"lang": "ja"}], "ja"), "没有声音名也不冒充成功")

    def test_case_insensitive_codes_and_region_prefix(self):
        cases = [
            ([{"name": "V1", "lang": "ZH_cn"}], "zh-CN", "V1"),
            ([{"name": "V2", "lang": "EN_us"}], "en", "V2"),
            ([{"name": "V3", "lang": "ja-JP"}], "JA", "V3"),
            ([{"name": "V4", "lang": "ja"}], "ja-JP", "V4"),
            ([{"name": "V5", "Language": "Ko_KR"}], "ko", "V5"),
        ]
        for voices, lang, expected in cases:
            with self.subTest(lang=lang, expected=expected):
                self.assertEqual(tts.select_voice(voices, lang), expected)

    def test_name_fallback_keys(self):
        self.assertEqual(tts.select_voice([{"id": "voice-id", "lang": "ja"}], "ja"), "voice-id")
        self.assertEqual(tts.select_voice([{"Name": "COM-Name", "locale": "ja"}], "ja"), "COM-Name")

    def test_non_dict_entries_are_ignored(self):
        self.assertEqual(
            tts.select_voice(["垃圾数据", {"name": "Kyoko", "lang": "ja"}], "ja"),
            "Kyoko",
        )


# ==========================================================================
# 2. Windows SAPI：三档语速 + 默认行为不变 + 兼容 wrapper
# ==========================================================================
class WindowsSapiTest(unittest.TestCase):
    @staticmethod
    def _run(rate, lang=None, text="你好", voices=None):
        """在 Windows 分支跑一次 _speak_locked_ex，返回 (speaker, com)。"""
        speaker = mock.MagicMock()
        com = mock.MagicMock()
        win32com = mock.MagicMock()
        win32com.client.Dispatch.return_value = speaker
        patches = {
            "IS_WINDOWS": True,
            "IS_MAC": False,
            "IS_LINUX": False,
            "pythoncom": com,
            "win32com": win32com,
        }
        with mock.patch.multiple("core.tts", **patches):
            with mock.patch(
                "core.tts._sapi_voices",
                return_value=voices if voices is not None else [],
            ):
                tts.TTSPlayer()._speak_locked_ex(text, lang, rate)
        return speaker, com

    def test_rate_mapping_table_driven(self):
        cases = [("normal", 0), ("slow", -3), ("very_slow", -6)]
        for rate, expected in cases:
            with self.subTest(rate=rate):
                speaker, com = self._run(rate)
                self.assertEqual(speaker.Rate, expected)
                self.assertEqual(tts._RATE_TO_SAPI[rate], expected)
                self.assertEqual(speaker.Volume, 100)
                speaker.Speak.assert_called_once_with("你好")
                com.CoInitialize.assert_called_once()
                com.CoUninitialize.assert_called_once()

    def test_defaults_keep_legacy_behaviour(self):
        """rate / lang 都缺省：Rate=0、Volume=100、直接 Speak 原文。"""
        speaker, com = self._run(None)
        self.assertEqual(speaker.Rate, 0)
        self.assertEqual(speaker.Volume, 100)
        speaker.Speak.assert_called_once_with("你好")

    def test_default_lang_does_not_enumerate_voices(self):
        """旧行为没有声音枚举；缺省 lang 时不得新增枚举 / 切 Voice 动作。"""
        speaker = mock.MagicMock()
        com = mock.MagicMock()
        win32com = mock.MagicMock()
        win32com.client.Dispatch.return_value = speaker
        with mock.patch.multiple(
            "core.tts", IS_WINDOWS=True, IS_MAC=False, IS_LINUX=False,
            pythoncom=com, win32com=win32com,
        ):
            with mock.patch("core.tts._sapi_voices") as voices:
                tts.TTSPlayer()._speak_locked_ex("你好", None, None)
        voices.assert_not_called()
        speaker.Speak.assert_called_once_with("你好")

    def test_legacy_wrapper_delegates_with_none_lang_and_rate(self):
        player = tts.TTSPlayer()
        with mock.patch.object(player, "_speak_locked_ex") as ex:
            player._speak_locked("你好")
        ex.assert_called_once_with("你好", None, None)

    def test_missing_voice_logs_and_never_speaks_with_default_voice(self):
        speaker = mock.MagicMock()
        com = mock.MagicMock()
        win32com = mock.MagicMock()
        win32com.client.Dispatch.return_value = speaker
        english_only = [{"name": "Samantha", "lang": "en-US", "voice": None}]
        with mock.patch.multiple(
            "core.tts",
            IS_WINDOWS=True, IS_MAC=False, IS_LINUX=False,
            pythoncom=com, win32com=win32com,
        ):
            with mock.patch("core.tts._sapi_voices", return_value=english_only):
                with mock.patch("core.tts._log_error") as log_error:
                    tts.TTSPlayer()._speak_locked_ex("こんにちは", "ja", None)
        speaker.Speak.assert_not_called()
        logged = [str(call.args[1]) for call in log_error.call_args_list]
        self.assertTrue(
            any("未安装该语言语音" in msg for msg in logged),
            "应提示「未安装该语言语音」，实际日志: " + repr(logged),
        )


# ==========================================================================
# 3. speak() 签名兼容：on_done 仍第 2 位，lang/rate 缺省 None，零线程
# ==========================================================================
class SpeakSignatureTest(unittest.TestCase):
    def test_on_done_second_position_and_new_kwargs(self):
        player = tts.TTSPlayer()
        on_done = mock.Mock()
        cases = [
            (("你好", on_done), ("你好", on_done, None, None)),
            (("你好", on_done, "ja", "slow"), ("你好", on_done, "ja", "slow")),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                with mock.patch("core.tts.threading.Thread") as thread:
                    player.speak(*args)
                self.assertEqual(thread.call_args.kwargs["args"], expected)
                self.assertTrue(thread.call_args.kwargs["daemon"])

    def test_blank_text_starts_no_thread(self):
        with mock.patch("core.tts.threading.Thread") as thread:
            tts.TTSPlayer().speak("   ")
        thread.assert_not_called()


# ==========================================================================
# 4. macOS say -v / Linux espeak-ng -v：mock subprocess.run 校验参数
# ==========================================================================
class MacSayTest(unittest.TestCase):
    @staticmethod
    def _run(rate, lang="ja", text="こんにちは"):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            out = mock.MagicMock()
            # say -v ? 的清单输出：名字 + 语言码
            out.stdout = "Ting-Ting zh_CN\nSamantha en_US\nKyoko ja_JP\n"
            return out

        with mock.patch.multiple(
            "core.tts", IS_WINDOWS=False, IS_MAC=True, IS_LINUX=False
        ):
            with mock.patch("core.tts.subprocess.run", side_effect=fake_run):
                tts.TTSPlayer()._speak_locked_ex(text, lang, rate)
        return calls

    def test_say_uses_selected_voice_and_default_rate_has_no_r_flag(self):
        calls = self._run(None)
        self.assertEqual(calls[0][:3], ["say", "-v", "?"], "先列声音清单")
        final = calls[-1]
        self.assertEqual(final[0], "say")
        self.assertEqual(final[1:3], ["-v", "Kyoko"])
        self.assertEqual(final[-1], "こんにちは")
        self.assertNotIn("-r", final, "rate 缺省不得追加语速参数")

    def test_say_rate_flags_table_driven(self):
        cases = [("normal", None), ("slow", "120"), ("very_slow", "80")]
        for rate, wpm in cases:
            with self.subTest(rate=rate):
                final = self._run(rate)[-1]
                if wpm is None:
                    self.assertNotIn("-r", final)
                else:
                    self.assertIn("-r", final)
                    self.assertEqual(final[final.index("-r") + 1], wpm)

    def test_text_starting_with_dash_is_not_treated_as_option(self):
        calls = self._run(None, text="-dash")
        self.assertEqual(calls[-1][-1], " -dash")

    def test_missing_voice_logs_and_never_runs_say(self):
        with mock.patch.multiple(
            "core.tts", IS_WINDOWS=False, IS_MAC=True, IS_LINUX=False
        ):
            with mock.patch(
                "core.tts._system_voices",
                return_value=[{"name": "Samantha", "lang": "en-US"}],
            ):
                with mock.patch("core.tts._log_error") as log_error:
                    with mock.patch("core.tts.subprocess.run") as run:
                        tts.TTSPlayer()._speak_locked_ex("こんにちは", "ja", None)
        run.assert_not_called()
        logged = [str(call.args[1]) for call in log_error.call_args_list]
        self.assertTrue(any("未安装该语言语音" in msg for msg in logged))


class LinuxEspeakTest(unittest.TestCase):
    @staticmethod
    def _run(rate, lang="ja", text="こんにちは"):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            out = mock.MagicMock()
            # espeak-ng --voices：首列是数字序号，第二列是语言/声音码
            out.stdout = " 5 ja\n 6 en\n"
            return out

        with mock.patch.multiple(
            "core.tts", IS_WINDOWS=False, IS_MAC=False, IS_LINUX=True
        ):
            with mock.patch("core.tts.shutil.which", return_value="espeak-ng"):
                with mock.patch("core.tts.subprocess.run", side_effect=fake_run):
                    tts.TTSPlayer()._speak_locked_ex(text, lang, rate)
        return calls

    def test_espeak_ng_uses_language_code_and_double_dash(self):
        calls = self._run(None)
        self.assertEqual(calls[0][:2], ["espeak-ng", "--voices"])
        final = calls[-1]
        self.assertEqual(final[0], "espeak-ng")
        self.assertEqual(final[1:3], ["-v", "ja"], "espeak-ng -v <语言码>")
        self.assertIn("--", final, "-- 之后的文本一律不当选项")
        self.assertEqual(final[-1], "こんにちは")
        self.assertNotIn("-s", final, "rate 缺省不得追加语速参数")

    def test_espeak_rate_flags_table_driven(self):
        cases = [("normal", None), ("slow", "120"), ("very_slow", "80")]
        for rate, wpm in cases:
            with self.subTest(rate=rate):
                final = self._run(rate)[-1]
                if wpm is None:
                    self.assertNotIn("-s", final)
                else:
                    self.assertIn("-s", final)
                    self.assertEqual(final[final.index("-s") + 1], wpm)

    def test_missing_voice_logs_and_never_runs_espeak(self):
        with mock.patch.multiple(
            "core.tts", IS_WINDOWS=False, IS_MAC=False, IS_LINUX=True
        ):
            with mock.patch("core.tts.shutil.which", return_value="espeak-ng"):
                with mock.patch(
                    "core.tts._system_voices",
                    return_value=[{"name": "en", "lang": "en"}],
                ):
                    with mock.patch("core.tts._log_error") as log_error:
                        with mock.patch("core.tts.subprocess.run") as run:
                            tts.TTSPlayer()._speak_locked_ex("こんにちは", "ja", None)
        run.assert_not_called()
        logged = [str(call.args[1]) for call in log_error.call_args_list]
        self.assertTrue(any("未安装该语言语音" in msg for msg in logged))


# ==========================================================================
# 5. 逐句朗读复用 split_text_chunks + 精确签名字符串守卫
# ==========================================================================
class TtsGuardTest(unittest.TestCase):
    def test_speech_chunks_delegate_to_split_text_chunks(self):
        src = _read("core", "tts.py")
        self.assertIn("split_text_chunks", src)
        self.assertEqual(tts.speech_chunks("  \n "), [])
        chunks = tts.speech_chunks("第一句。第二句！第三句？")
        self.assertTrue(chunks)
        self.assertTrue(all(chunk.strip() for chunk in chunks))

    def test_legacy_precise_signature_strings_are_preserved(self):
        """tests/test_float_feedback.py 与 test_space_guard.py 依赖这些字面量。"""
        src = _read("core", "tts.py")
        self.assertIn("def _speak_locked(self, text: str)", src)
        self.assertIn("def speak(self, text: str, on_done=None, lang=None, rate=None)", src)
        self.assertIn("def is_speaking(self)", src)
        self.assertIn("def _speak_locked_ex(self, text: str, lang=None, rate=None)", src)


if __name__ == "__main__":
    unittest.main()
