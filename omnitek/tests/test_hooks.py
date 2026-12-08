"""
Tests for the retention rules in script/reel_writer.py (growth plan step 2): the hook lab (3 candidate openings,
the judge picks one and its big on-screen words), the loop ending, the turn in the middle and the pacing check.

    python -m unittest tests.test_hooks -v
"""
import unittest

from script import reel_writer as rw

LONG = "This sentence is long enough that one quick action leaves the screen frozen for a while after it."


def beats(n=8, turn_at=None):
    out = [{"say": f"Plain line number {i} about satellites.", "note": "", "facts": [], "joke": False,
            "do": [{"add": f"a{i}"}, {"spin": f"a{i}", "dur": 0.9}]} for i in range(1, n + 1)]
    if turn_at:
        out[turn_at - 1]["say"] = "But here's the catch: air is thin up there."
    return out


class Pacing(unittest.TestCase):
    def test_one_quick_action_in_a_long_sentence_leaves_it_frozen(self):
        self.assertGreater(rw.still_seconds(LONG, [{"glow": "x", "dur": 0.2}]), rw.MAX_STILL)
        self.assertTrue(any("nothing new on screen" in p
                            for p in rw._pacing_problems([{"say": LONG, "do": [{"glow": "x", "dur": 0.2}]}])))

    def test_actions_spread_through_it_keep_it_moving(self):
        spread = [{"glow": "x", "at": 0.0, "dur": 0.3}, {"emit": "x", "at": 0.3, "dur": 0.3},
                  {"wobble": "x", "at": 0.6, "dur": 0.4}]
        self.assertLessEqual(rw.still_seconds(LONG, spread), rw.MAX_STILL)


class Turn(unittest.TestCase):
    def test_a_short_without_a_turn_in_the_middle_is_flagged(self):
        self.assertTrue(any("no turn in the middle" in p for p in rw._story_problems(beats())))
        self.assertFalse(any("no turn in the middle" in p for p in rw._story_problems(beats(turn_at=5))))


class HookAndLoop(unittest.TestCase):
    def test_the_picked_hook_replaces_line_one_with_its_big_words(self):
        b = beats(4)
        notes = rw._apply_hook_and_loop(b, {"pick": 2, "words": "Never needs fuel", "why": "stakes"}, {"ok": True},
                                        ["A satellite eats air.", "This satellite never needs fuel.", "Why is space trash?"])
        self.assertEqual(b[0]["say"], "This satellite never needs fuel.")
        self.assertIn({"bigtext": "Never needs fuel"}, b[0]["do"])
        self.assertTrue(any("option 2" in n for n in notes))

    def test_keep_line_one_but_still_add_its_big_words(self):
        b = beats(4)
        rw._apply_hook_and_loop(b, {"pick": 0, "words": "Zero fuel", "why": ""}, {"ok": True}, ["x"])
        self.assertEqual(b[0]["say"], "Plain line number 1 about satellites.")
        self.assertIn({"bigtext": "Zero fuel"}, b[0]["do"])

    def test_the_ending_loops_back_but_never_with_new_numbers(self):
        b = beats(4)
        rw._apply_hook_and_loop(b, {"pick": 0, "words": ""}, {"ok": False, "last": "And that's exactly why", "last_is_joke": False}, [])
        self.assertEqual(b[-1]["say"], "And that's exactly why")
        b = beats(4)
        rw._apply_hook_and_loop(b, {"pick": 0, "words": ""}, {"ok": False, "last": "It saves 400 million dollars", "last_is_joke": False}, [])
        self.assertEqual(b[-1]["say"], "Plain line number 4 about satellites.")

    def test_the_judge_settles_hook_and_loop_in_its_one_call(self):
        b = beats(5)
        calls = []

        def judge(prompt, **kw):
            calls.append(prompt)
            return {"items": [{"n": 1, "trying": False, "score": 0, "why": "", "better": "", "better_is_joke": False}],
                    "thumb": {"text": "Air sats", "highlight": "Air", "icon": "satellite", "mood": "shocked"},
                    "hook": {"pick": 1, "words": "Eats air", "why": "curiosity"},
                    "loop": {"ok": False, "last": "Which is why it never lands", "last_is_joke": False}}
        judged = rw.judge_jokes(b, judge, [], "Air satellites", hooks=["This satellite eats air to stay up."])
        self.assertEqual(len(calls), 1)
        self.assertIn("OPTIONS for line 1", calls[0])
        self.assertIn("This satellite eats air to stay up.", calls[0])
        self.assertEqual(b[0]["say"], "This satellite eats air to stay up.")
        self.assertEqual(b[-1]["say"], "Which is why it never lands")
        self.assertTrue(judged.ok)


if __name__ == "__main__":
    unittest.main()
