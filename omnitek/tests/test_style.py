"""
Tests for script/style.py: hook and swearing rules that code enforces whatever the model writes.

    python -m unittest tests.test_style -v
"""
import unittest

from script import style
from video import demo_reel

FILLER = {"narration": " ".join(["word"] * style.OPENING_WORDS)}


class Swearing(unittest.TestCase):
    def test_strong_words_are_swapped_everywhere(self):
        lines = [dict(FILLER), {"narration": "This is fucking slow. Bullshit, honestly. Shit."}]
        notes = style.clean(lines)
        self.assertEqual(lines[1]["narration"], "This is freaking slow. Nonsense, honestly. Crap.")
        self.assertTrue(any("too strong" in n for n in notes))

    def test_mild_words_are_fine_after_the_opening_but_softened_inside_it(self):
        lines = [{"narration": "Damn, this chip is slow as hell."}, dict(FILLER), {"narration": "It sits on its ass all day."}]
        notes = style.clean(lines)
        self.assertEqual(lines[0]["narration"], "Dang, this chip is slow as heck.")
        self.assertEqual(lines[2]["narration"], "It sits on its ass all day.")
        self.assertTrue(any("opening" in n for n in notes))

    def test_normal_tone_has_no_swearing_at_all(self):
        lines = [dict(FILLER), {"narration": "What the hell."}]
        style.clean(lines, tone="normal")
        self.assertEqual(lines[1]["narration"], "What the heck.")

    def test_words_that_only_contain_a_swear_are_left_alone(self):
        lines = [{"narration": "Hello, class: pass the assignment, Shelly."}]
        self.assertEqual(style.clean(lines), [])
        self.assertEqual(lines[0]["narration"], "Hello, class: pass the assignment, Shelly.")

    def test_too_much_mild_swearing_is_flagged(self):
        lines = [dict(FILLER)] + [{"narration": "damn " * 3}]
        self.assertTrue(any("mild swear" in n for n in style.clean(lines)))

    def test_the_demo_follows_the_rules(self):
        lines = [{"narration": b["say"]} for b in demo_reel.BEATS]
        self.assertEqual(style.clean(lines), [])
        self.assertEqual(style.check_hook(lines), [])


class Hook(unittest.TestCase):
    def test_weak_openers_are_flagged(self):
        self.assertTrue(style.check_hook([{"narration": "Hey guys, welcome back to OmniteK."}]))
        self.assertEqual(style.check_hook([{"narration": "Right now, a chip is doing nothing."}]), [])

    def test_deadpan_may_swear_after_the_opening_like_sarcastic(self):
        lines = [dict(FILLER), {"narration": "It sits on its ass all day."}]
        style.clean(lines, tone="deadpan")
        self.assertEqual(lines[1]["narration"], "It sits on its ass all day.")
        self.assertIn("calm", style.humour("deadpan"))

    def test_prompts_carry_the_tone(self):
        self.assertIn("yo mama", style.humour("sarcastic"))
        self.assertIn("No swearing", style.humour("normal"))
        self.assertEqual(style.humour("unknown"), style.humour("normal"))


if __name__ == "__main__":
    unittest.main()
