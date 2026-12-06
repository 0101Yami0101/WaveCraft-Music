"""
Tests for voice/pronounce.py: words spelled the same but said two ways get a spelling the narrator can't misread.

    python -m unittest tests.test_pronounce -v
"""
import unittest
from unittest import mock

from voice import pronounce


class Pronounce(unittest.TestCase):
    def test_finds_risky_words_with_punctuation_and_capitals(self):
        self.assertEqual(pronounce.find("Read this. They lead, we live!"), [(0, "read"), (3, "lead"), (5, "live")])
        self.assertEqual(pronounce.find("Nothing to see here."), [])

    def test_gemini_picks_the_meaning_and_only_table_spellings_are_used(self):
        lines = [{"id": "B1", "text": "I read it yesterday."}, {"id": "B2", "text": "Now you read it, live."},
                 {"id": "B3", "text": "No risky words."}]
        chat = mock.Mock(return_value={"choices": [{"n": 1, "meaning": 1}, {"n": 2, "meaning": 0},
                                                   {"n": 3, "meaning": 1}, {"n": 9, "meaning": 0}]})
        out = pronounce.fix_lines(lines, chat)
        self.assertEqual(out[0]["speak"], "I red it yesterday.")
        self.assertEqual(out[1]["speak"], "Now you reed it, lyve.")
        self.assertNotIn("speak", out[2])
        self.assertEqual(out[0]["text"], "I read it yesterday.")                  # captions keep the real word
        prompt = chat.call_args.args[0]
        self.assertIn("[[read]]", prompt)
        self.assertEqual(len(out[1]["speak"].split()), len(out[1]["text"].split()))   # one word for one word

    def test_without_gemini_safe_grammar_rules_still_fix_read(self):
        lines = [{"id": "a", "text": "You have to read the fine print."}, {"id": "b", "text": "Nobody has read it."},
                 {"id": "c", "text": "I read it."}]
        out = pronounce.fix_lines(lines, None)
        self.assertEqual(out[0]["speak"], "You have to reed the fine print.")
        self.assertEqual(out[1]["speak"], "Nobody has red it.")
        self.assertNotIn("speak", out[2])                                          # unsure: left alone
        broken = pronounce.fix_lines([{"id": "a", "text": "Learn to read."}], mock.Mock(side_effect=RuntimeError))
        self.assertEqual(broken[0]["speak"], "Learn to reed.")

    def test_a_capital_and_a_meaning_that_keeps_the_spelling(self):
        self.assertEqual(pronounce.spoken("Read it now.", {0: 0}), "Reed it now.")
        self.assertEqual(pronounce.spoken("The wind howls.", {1: 0}), "The wind howls.")
        self.assertEqual(pronounce.spoken("Close the app.", {0: 0}), "Cloze the app.")
        self.assertEqual(pronounce.spoken("Read it now.", {0: 7}), "Read it now.")   # an out-of-range answer is ignored


if __name__ == "__main__":
    unittest.main()
