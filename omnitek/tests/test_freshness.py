"""
Tests for script/freshness.py and the comedy judge (script/reel_writer.py judge_jokes): jokes and lines don't come
back from earlier videos, stock formats rest, and only jokes that are actually funny stay jokes.

    python -m unittest tests.test_freshness -v
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
from script import freshness, reel_writer


def video(title, *lines):
    return {"date": title, "title": title, "lines": [{"say": l, "joke": True} for l in lines]}


class Freshness(unittest.TestCase):
    def test_formulas_are_recognised(self):
        self.assertEqual(freshness.formulas("This chip is so slow, yo mama finishes first."), {"a 'yo mama' joke"})
        self.assertIn("a dad-joke riddle (\"Why did...? Because...\")",
                      freshness.formulas("Why did the GPU go to therapy? Memory issues."))
        self.assertIn("'congrats, humanity'", freshness.formulas("Congrats, humanity. Nailed it."))
        self.assertEqual(freshness.formulas("The model checks five words in one pass."), set())

    def test_lines_and_resting_formats_from_earlier_videos_are_caught(self):
        history = [video("Old", "It hauls its whole brain out of memory every time.", "Congrats humanity, nailed it.")]
        beats = [{"say": "The chip hauls its whole brain out again."}, {"say": "Congrats, humanity."},
                 {"say": "A brand new way to say things."}]
        found = freshness.stale(beats, history)
        self.assertTrue(any("sentence 1" in f and "hauls its whole brain" in f for f in found))
        self.assertTrue(any("sentence 2" in f and "congrats" in f for f in found))
        self.assertFalse(any("sentence 3" in f for f in found))

    def test_a_format_may_come_back_after_resting(self):
        history = [video("Old", "Yo mama's router is faster.")] + [video(f"v{i}", f"fresh line number {i}") for i in range(freshness.REST)]
        self.assertFalse(any("yo mama" in f for f in freshness.stale([{"say": "Yo mama could do it faster."}], history)))

    def test_only_one_stock_format_per_short(self):
        found = freshness.stale([{"say": "Yo mama is slower."}, {"say": "Why did the CPU cry? Too many cores."}], [])
        self.assertTrue(any("more than one stock joke format" in f for f in found))

    def test_published_lines_are_remembered(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(config, "DATA_DIR", Path(tmp.name)):
            freshness.record({"title": "T", "beats": [{"say": "a joke", "joke": True}, {"say": "a fact"}]}, "2026-12-05")
            freshness.record({"title": "T2", "beats": [{"say": "again", "joke": True}]}, "2026-12-05")   # same day: replaced
            history = freshness.recent()
        self.assertEqual(len(history), 1)
        self.assertEqual(freshness.used_jokes(history), ["again"])


class Judge(unittest.TestCase):
    def beats(self):
        return [{"say": "The draft model guesses five words ahead.", "joke": False},
                {"say": "Yo mama guesses faster than this model.", "joke": True},
                {"say": "It approves the good guesses in one pass, like a bored bouncer.", "joke": True},
                {"say": "Toss that in the bin.", "joke": True}]

    def test_weak_jokes_are_rewritten_or_straightened_and_good_ones_stay(self):
        reply = {"items": [{"n": 1, "trying": False, "score": 0, "why": "", "better": ""},
                           {"n": 2, "trying": True, "score": 3, "why": "stale format",
                            "better": "The giant model reads all five guesses at once, then picks a winner."},
                           {"n": 3, "trying": True, "score": 8, "why": "specific", "better": ""},
                           {"n": 4, "trying": True, "score": 4, "why": "meh", "better": "It wastes 99 guesses."}]}
        beats = self.beats()
        seen = []
        notes = reel_writer.judge_jokes(beats, lambda p, **k: seen.append(p) or reply,
                                        [video("Old", "Congrats humanity, we did it.")])
        self.assertEqual(beats[1]["say"], "The giant model reads all five guesses at once, then picks a winner.")
        self.assertFalse(beats[1]["joke"])
        self.assertTrue(beats[2]["joke"])                                      # a real smirk stays a joke
        self.assertEqual(beats[3]["say"], "Toss that in the bin.")             # rewrite added a number: refused
        self.assertEqual(len(notes), 2)
        self.assertIn("Congrats humanity, we did it.", seen[0])                # the judge knows what was already used

    def test_the_judge_also_settles_jokes_and_the_thumbnail(self):
        reply = {"items": [{"n": 1, "trying": False, "score": 0, "why": "", "better": "", "better_is_joke": False},
                           {"n": 2, "trying": True, "score": 3, "why": "stale", "better": "A sharper new line.",
                            "better_is_joke": True},
                           {"n": 3, "trying": True, "score": 8, "why": "", "better": "", "better_is_joke": False},
                           {"n": 4, "trying": False, "score": 0, "why": "", "better": "", "better_is_joke": False}],
                 "thumb": {"text": "AI types faster", "highlight": "AI", "icon": "bot", "mood": "excited"}}
        beats = self.beats()
        judged = reel_writer.judge_jokes(beats, lambda p, **k: reply, [], "Speculative decoding")
        self.assertTrue(judged.ok)
        self.assertEqual([b["joke"] for b in beats], [False, True, True, False])   # only real jokes get acted
        self.assertEqual(judged.thumb["text"], "AI types faster")

    def test_a_judge_failure_changes_nothing(self):
        beats = self.beats()
        self.assertEqual(reel_writer.judge_jokes(beats, mock.Mock(side_effect=RuntimeError)), [])
        self.assertEqual(beats, self.beats())


if __name__ == "__main__":
    unittest.main()
