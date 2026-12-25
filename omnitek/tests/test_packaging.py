"""Owner, 2026-12-22 (channel analysis): titles as a picture plus a twist, hooks that open on a picture, easy
closing questions, and topics a scroller would stop for."""
import unittest

from script import reel_writer as rw
from topics import scoring


class Titles(unittest.TestCase):
    def test_the_winners_pass(self):
        for t in ("The Satellite That Eats The Atmosphere", "How Watching an Atom Can Stop It From Decaying",
                  "Why Big Tech Is Storing Your Data in DNA", "The AI That Deleted a Database, Then Panicked"):
            self.assertEqual(rw.title_problems(t), [], t)

    def test_the_losers_fail(self):
        for t in ("Air-Breathing Satellites Explained", "What Is On-Device AI and Why Is It Trending?",
                  "AI's Real Bottleneck Isn't Chips", "Why OpenSSH Changed Its Default Security Key"):
            self.assertTrue(rw.title_problems(t), t)

    def test_the_first_clean_candidate_wins(self):
        self.assertEqual(rw.best_title(["What Is X Explained", "The Fridge That Fights Back"], "Old Title Explained"),
                         "The Fridge That Fights Back")
        self.assertEqual(rw.best_title([], "The Atom That Won't Die"), "The Atom That Won't Die")


class Hooks(unittest.TestCase):
    def beats(self, first, last="Fusion or solar: which wins?"):
        mid = [{"say": f"Line number {i} explains one more part of it.", "do": [], "note": ""} for i in range(6)]
        mid[-1]["say"] = "That means cheaper power for everyone."
        return [{"say": first, "do": [], "note": ""}] + mid + [{"say": last, "do": [], "note": ""}]

    def test_a_correction_opener_is_flagged(self):
        found = "\n".join(rw.hook_problems(self.beats("AI's biggest problem isn't chips, it's electricity.")))
        self.assertIn("correction", found)

    def test_a_picture_opener_passes(self):
        found = "\n".join(rw.hook_problems(self.beats("What if satellites just ate air instead?")))
        self.assertNotIn("correction", found)

    def test_a_long_closing_question_is_flagged(self):
        long_q = "Would you trust a satellite that runs on the very thing trying to kill it?"
        self.assertIn("one-word pick", "\n".join(rw.hook_problems(self.beats("What if satellites ate air?", long_q))))
        self.assertNotIn("one-word pick", "\n".join(rw.hook_problems(self.beats("What if satellites ate air?"))))


class Topics(unittest.TestCase):
    def test_ai_industry_talk_is_marked(self):
        self.assertTrue(scoring.industry_talk("AI's real bottleneck isn't chips", "power for AI data centers market"))
        self.assertTrue(scoring.industry_talk("What is speculative decoding", "a trick to speed up LLM inference"))
        self.assertFalse(scoring.industry_talk("The satellite that eats the atmosphere", "air-breathing thrusters"))
        self.assertFalse(scoring.industry_talk("The robot that can't fold a towel", "why robots are clumsy"))

    def test_wow_weighs_most(self):
        self.assertEqual(max(scoring.WEIGHTS, key=scoring.WEIGHTS.get), "wow")
        self.assertAlmostEqual(sum(scoring.WEIGHTS.values()), 1.0)


if __name__ == "__main__":
    unittest.main()
