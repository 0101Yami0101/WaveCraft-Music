"""
Tests for services/titles.py: the filters, the judge's pick, and the
fallbacks that keep a run going. The LLM is mocked throughout.

    python -m unittest tests.test_titles -v
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services import titles as t


def cands(*names):
    return {"candidates": [{"title": n, "approach": "x"} for n in names]}


class _Temp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        for target, value in ((t, "HISTORY_PATH"), (t, "DATA_DIR")):
            p = mock.patch.object(target, value, Path(self._tmp.name) / ("h.json" if value == "HISTORY_PATH" else ""))
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)


class Filters(unittest.TestCase):
    def test_clean_title_passes(self):
        self.assertEqual(t.title_problems("Two-Dollar Ferry", []), [])

    def test_worn_words_long_titles_and_repeats_are_out(self):
        self.assertTrue(any("worn-out" in p for p in t.title_problems("Echoes of Tomorrow", [])))
        self.assertTrue(t.title_problems("This Title Has Far Too Many Words", []))
        self.assertTrue(t.title_problems("Supercalifragilistic Nights", []))
        self.assertIn("already used", t.title_problems("two-dollar ferry!", ["Two-Dollar Ferry"]))

    def test_tidy_strips_quotes_and_punctuation(self):
        self.assertEqual(t.tidy('  "Lunes No Existe."  '), "Lunes No Existe")


class PickTitle(_Temp):
    def test_judge_picks_among_clean_candidates(self):
        replies = [cands("Echoes of Rain", "Mustard Shirt", "Ferry Dog", "Two-Dollar Ferry"),
                   {"best": "Two-Dollar Ferry",
                    "scores": [{"title": "Two-Dollar Ferry", "score": 8, "reason": "hook"},
                               {"title": "Ferry Dog", "score": 5, "reason": "ok"}]}]
        with mock.patch.object(t.llm, "chat_json", side_effect=replies) as chat:
            self.assertEqual(t.pick_title("lyrics", "request"), "Two-Dollar Ferry")
        judge_prompt = chat.call_args_list[1].args[0]
        self.assertNotIn("Echoes of Rain", judge_prompt)        # filtered before judging
        self.assertIn("Mustard Shirt", judge_prompt)

    def test_judge_naming_a_non_candidate_falls_back_to_top_score(self):
        replies = [cands("Ferry Dog", "Mustard Shirt"),
                   {"best": "Something Else",
                    "scores": [{"title": "Ferry Dog", "score": 4, "reason": ""},
                               {"title": "Mustard Shirt", "score": 7, "reason": ""}]}]
        with mock.patch.object(t.llm, "chat_json", side_effect=replies):
            self.assertEqual(t.pick_title("lyrics", "request"), "Mustard Shirt")

    def test_used_titles_are_avoided(self):
        t.remember("Ferry Dog")
        replies = [cands("Ferry Dog", "Mustard Shirt", "Brown River"),
                   {"best": "Brown River", "scores": []}]
        with mock.patch.object(t.llm, "chat_json", side_effect=replies) as chat:
            self.assertEqual(t.pick_title("lyrics", "request"), "Brown River")
        self.assertIn("Ferry Dog", chat.call_args_list[0].args[0])      # told not to reuse it
        self.assertNotIn("- Ferry Dog", chat.call_args_list[1].args[0])

    def test_failures_never_raise(self):
        with mock.patch.object(t.llm, "chat_json", side_effect=RuntimeError("down")):
            self.assertIsNone(t.pick_title("lyrics", "request"))
        replies = [cands("Ferry Dog", "Mustard Shirt"), RuntimeError("down")]
        with mock.patch.object(t.llm, "chat_json", side_effect=replies):
            self.assertEqual(t.pick_title("lyrics", "request"), "Ferry Dog")


class DetailsUseThePickedTitle(_Temp):
    def test_generate_details_keeps_the_chosen_title(self):
        from bg_process import bg
        details = {"name": "Something Else", "genre": "Outlaw Country", "tagline": "A Line",
                   "tags": ["a"], "description": "d"}
        with mock.patch.object(t, "pick_title", return_value="Two-Dollar Ferry"), \
             mock.patch.object(bg.llm, "chat_json", return_value=details) as chat:
            out = bg.generate_details("lyrics", "request")
        self.assertEqual(out["name"], "Two-Dollar Ferry")
        self.assertIn('exactly "Two-Dollar Ferry"', chat.call_args.args[0])
        self.assertIn("Two-Dollar Ferry", t._load_history())


if __name__ == "__main__":
    unittest.main()
