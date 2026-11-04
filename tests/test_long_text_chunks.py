# -*- coding: utf-8 -*-
"""长文本分段翻译的守卫测试：切分可还原、块长达标、逐块拼接。

实测背景：2104 字选中翻译时三家免费通道全部因长度失败
（MyMemory q 上限 500、Google gtx 约 2000），用户观感是
“点了没反应”。修复=FreeTranslator 按 450 字分段逐块翻。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.translator import (
    FREE_CHUNK_LIMIT,
    FreeTranslator,
    TranslationError,
    split_text_chunks,
)


def _join(chunks):
    return "".join(t + sep for t, sep in chunks)


class SplitChunksTest(unittest.TestCase):
    def test_short_text_single_chunk(self):
        self.assertEqual(split_text_chunks("hello world"), [("hello world", "")])

    def test_reconstruction_and_limit(self):
        samples = [
            ("First para has several sentences. Second one follows! "
             "And a third? Yes indeed. " * 8)
            + "\n\n"
            + ("Second para is here. With more text to fill it up. " * 9)
            + "\n\n"
            + "Tail paragraph.",
            "没有标点的长中文段落" * 120,
            "中文句子一句。接着第二句！还有第三句？继续堆长。" * 25,
            "x" * 2104,
            "Line one\nLine two\n" * 60,
            "\n\nlead blank" + " filler" * 200,
        ]
        for text in samples:
            with self.subTest(head=text[:12]):
                chunks = split_text_chunks(text)
                self.assertEqual(_join(chunks), text)
                self.assertTrue(all(len(t) <= FREE_CHUNK_LIMIT for t, _ in chunks))
                self.assertGreater(len(chunks), 1)


class FreeTranslatorChunkingTest(unittest.TestCase):
    def test_long_text_translated_in_chunks(self):
        tr = FreeTranslator()
        seen = []

        def fake_once(chunk, source_lang, target_lang):
            seen.append(chunk)
            # 用 upper 作假翻译：保留空白与换行。段界若是分隔符会
            # 原样拼回，若落在块内也会随块文本保留——两种情况
            # 输出里都必须还能看到 \n\n。
            return chunk.upper()

        tr._translate_once = fake_once
        text = ("Alpha bravo charlie. " * 40) + "\n\n" + ("Delta echo foxtrot. " * 40)
        out = tr.translate(text)
        self.assertGreater(len(seen), 1)
        self.assertTrue(all(len(c) <= FREE_CHUNK_LIMIT for c in seen))
        self.assertIn("\n\n", out)  # paragraph structure preserved

    def test_short_text_single_shot(self):
        tr = FreeTranslator()
        calls = []
        tr._translate_once = lambda c, s, t: calls.append(c) or "译文"
        self.assertEqual(tr.translate("short text"), "译文")
        self.assertEqual(calls, ["short text"])

    def test_chunk_failure_reports_position(self):
        tr = FreeTranslator()

        def boom(chunk, source_lang, target_lang):
            raise TranslationError("全部失败")

        tr._translate_once = boom
        with self.assertRaises(TranslationError) as cm:
            tr.translate("word. " * 300)
        self.assertIn("第 1/", str(cm.exception))


class MainProgressToastTest(unittest.TestCase):
    SRC = open(os.path.join(os.path.dirname(__file__), "..", "main.py"),
               encoding="utf-8").read()

    def test_long_selection_shows_translating_and_dismisses(self):
        self.assertIn("_selection_long_pending", self.SRC)
        self.assertIn("长文本翻译中", self.SRC)
        self.assertIn("self.toast.dismiss()", self.SRC)


if __name__ == "__main__":
    unittest.main()
