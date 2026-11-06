# -*- coding: utf-8 -*-
"""词卡 / 修改点 JSON 容错 + 本地词级 diff（架构 §2.1 N11 / N12，零 Qt）。

跑法（仓库根目录）：python tests/test_word_card_writing.py
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import word_card, writing_coach

_WORD_JSON = json.dumps(
    {
        "word": "modularity",
        "phonetic": "/ˌmɒdʒʊˈlærɪti/",
        "pos": "n.",
        "definitions": ["模块性", "模块化程度"],
        "example": "The modularity of the design is excellent.",
        "example_translation": "这个设计的模块化程度很高。",
    },
    ensure_ascii=False,
)


class WordCardTest(unittest.TestCase):
    def test_fields_frozen_and_prompt_uses_language_name(self):
        self.assertEqual(
            word_card.WORD_CARD_FIELDS,
            ("word", "phonetic", "pos", "definitions", "example", "example_translation"),
        )
        prompt = word_card.build_word_prompt("猫", "ja")
        self.assertIn("Japanese", prompt)
        self.assertIn("猫", prompt)
        for field in word_card.WORD_CARD_FIELDS:
            self.assertIn(field, prompt)

    def test_parse_valid_json(self):
        card = word_card.parse_word_card(_WORD_JSON)
        self.assertEqual(set(card), set(word_card.WORD_CARD_FIELDS))
        self.assertEqual(card["word"], "modularity")
        self.assertEqual(card["definitions"], ["模块性", "模块化程度"])
        self.assertEqual(card["pos"], "n.")

    def test_parse_json_in_markdown_fence(self):
        raw = "```json\n" + _WORD_JSON + "\n```"
        self.assertEqual(word_card.parse_word_card(raw)["word"], "modularity")

    def test_parse_json_with_surrounding_noise(self):
        raw = "好的，词卡如下：\n" + _WORD_JSON + "\n希望有帮助！"
        self.assertEqual(word_card.parse_word_card(raw)["word"], "modularity")

    def test_non_json_degrades_to_plain_text_without_error(self):
        raw = "这不是 JSON，只是一段解释文字"
        card = word_card.parse_word_card(raw)
        self.assertEqual(card["definitions"], [raw])
        self.assertEqual(set(card), set(word_card.WORD_CARD_FIELDS))
        self.assertEqual(card["word"], "")

    def test_missing_fields_degrade(self):
        card = word_card.parse_word_card('{"word": "only-word"}')
        self.assertEqual(set(card), set(word_card.WORD_CARD_FIELDS))
        self.assertEqual(card["word"], "only-word")
        self.assertEqual(card["definitions"], ['{"word": "only-word"}'])

    def test_definitions_as_string_is_normalized(self):
        card = word_card.parse_word_card('{"word": "x", "definitions": "单一释义"}')
        self.assertEqual(card["definitions"], ["单一释义"])

    def test_empty_input_is_safe(self):
        card = word_card.parse_word_card("")
        self.assertEqual(card["definitions"], [""])
        self.assertEqual(set(card), set(word_card.WORD_CARD_FIELDS))


class WritingCoachTest(unittest.TestCase):
    def test_polish_prompt_uses_language_name(self):
        prompt = writing_coach.build_polish_prompt("I has a dog", "en")
        self.assertIn("English", prompt)
        self.assertIn("I has a dog", prompt)
        self.assertIn("edits", prompt)

    def test_parse_edits_list_and_wrapped_object(self):
        edits = [{"old": "has", "new": "have", "reason": "主谓一致"}]
        self.assertEqual(writing_coach.parse_edits(json.dumps(edits, ensure_ascii=False)), edits)
        wrapped = {"polished": "I have a dog", "edits": edits}
        self.assertEqual(writing_coach.parse_edits(json.dumps(wrapped, ensure_ascii=False)), edits)

    def test_parse_edits_tolerates_noise_and_missing_fields(self):
        self.assertEqual(writing_coach.parse_edits("非 JSON 返回"), [])
        self.assertEqual(writing_coach.parse_edits(""), [])
        parsed = writing_coach.parse_edits('[{"old": "a"}, 123]')
        self.assertEqual(parsed, [{"old": "a", "new": "", "reason": ""}])

    def test_word_diff_is_local_and_reports_opcodes(self):
        diff = writing_coach.word_diff("hello world", "hello there world")
        self.assertTrue(any(tag == "insert" and "there" in fragment for tag, fragment in diff))
        replaced = writing_coach.word_diff("I like cats", "I like dogs")
        self.assertTrue(any(tag == "replace" for tag, _ in replaced))
        self.assertTrue(any("dogs" in fragment for _, fragment in replaced))
        self.assertEqual(writing_coach.word_diff("same", "same"), [("equal", "same")])
        self.assertEqual(writing_coach.word_diff("", ""), [])

    def test_explain_note(self):
        note = writing_coach.explain_note(
            [{"old": "has", "new": "have", "reason": "主谓一致"}]
        )
        self.assertIn("has → have", note)
        self.assertIn("主谓一致", note)
        self.assertEqual(writing_coach.explain_note([]), "")


if __name__ == "__main__":
    unittest.main()
