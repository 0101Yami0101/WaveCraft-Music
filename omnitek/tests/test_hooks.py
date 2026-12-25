"""
Tests for the retention rules in script/reel_writer.py (growth plan step 2): the hook lab (3 candidate openings,
the judge picks one and its big on-screen words), the question ending, the turn in the middle and the pacing check.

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


class HookAndEnding(unittest.TestCase):
    def test_the_picked_hook_replaces_line_one_with_its_big_words(self):
        b = beats(4)
        notes = rw._apply_hook(b, {"pick": 2, "words": "Never needs fuel", "why": "stakes"},
                                 ["A satellite eats air.", "This satellite never needs fuel.", "Why is space trash?"])
        self.assertEqual(b[0]["say"], "This satellite never needs fuel.")
        self.assertIn({"bigtext": "Never needs fuel"}, b[0]["do"])
        self.assertTrue(any("option 2" in n for n in notes))

    def test_keep_line_one_but_still_add_its_big_words(self):
        b = beats(4)
        rw._apply_hook(b, {"pick": 0, "words": "Zero fuel", "why": ""}, ["x"])
        self.assertEqual(b[0]["say"], "Plain line number 1 about satellites.")
        self.assertIn({"bigtext": "Zero fuel"}, b[0]["do"])

    def test_every_short_ends_on_a_question_then_subscribe(self):
        b = beats(4)
        b[-1]["say"] = "Would you trust a satellite that eats air?"
        rw.close_with_question(b, "Other question?")
        # "Subscribe for more!" is its own short line after the question (owner, 2026-12-18: in one breath with the
        # question the last line sounded rushed)
        self.assertEqual([x["say"] for x in b[-2:]], ["Would you trust a satellite that eats air?", rw.CTA])
        self.assertTrue(b[-1]["cta"])
        self.assertEqual(rw.ending_question(rw.question_line(b)["say"]), "Would you trust a satellite that eats air?")
        rw.close_with_question(b)                                   # never twice
        self.assertEqual(sum(x["say"].lower().count("subscribe") for x in b), 1)
        self.assertFalse([x for x in rw.hook_problems(b) if "ASK THE VIEWER" in x])   # the question is still found
        b = beats(4)                                                # no question written: the judge's is added
        notes = rw.close_with_question(b, "Would you ride in it?")
        self.assertEqual(len(b), 6)
        self.assertEqual([x["say"] for x in b[-2:]], ["Would you ride in it?", rw.CTA])
        self.assertTrue(notes)

    def test_the_judge_settles_hook_and_loop_in_its_one_call(self):
        b = beats(5)
        calls = []

        def judge(prompt, **kw):
            calls.append(prompt)
            return {"items": [{"n": 1, "trying": False, "score": 0, "why": "", "better": "", "better_is_joke": False}],
                    "thumb": {"text": "Air sats", "highlight": "Air", "icon": "satellite", "mood": "shocked"},
                    "hook": {"pick": 1, "words": "Eats air", "why": "curiosity"},
                    "question": "Would you fly one?"}
        judged = rw.judge_jokes(b, judge, [], "Air satellites", hooks=["This satellite eats air to stay up."])
        self.assertEqual(len(calls), 1)
        self.assertIn("OPTIONS for line 1", calls[0])
        self.assertIn("This satellite eats air to stay up.", calls[0])
        self.assertEqual(b[0]["say"], "This satellite eats air to stay up.")
        self.assertEqual(judged.question, "Would you fly one?")
        self.assertNotIn("LOOP", calls[0])
        self.assertTrue(judged.ok)


class TwoSecondHooks(unittest.TestCase):
    """Owner, 2026-12-09: grab anyone in the first 1-2 seconds; the ending molded around the hook."""

    def short(self, hook, last):
        middle = [{"say": "Middle line about orbits.", "do": []} for _ in range(4)]
        return [{"say": hook, "do": []}, *middle, {"say": last, "do": []}]

    def test_a_long_or_warmed_up_hook_is_flagged(self):
        found = rw.hook_problems(self.short("So today we are going to look at why satellites fall out of the sky", "x."))
        self.assertTrue(any("is 15 words" in f for f in found))
        self.assertTrue(any("warm-up word" in f for f in found))
        self.assertFalse(any("words" in f or "warm-up" in f
                             for f in rw.hook_problems(self.short("This satellite never runs out of fuel.", "So what keeps it up there?"))))

    def test_the_last_line_must_ask_the_viewer(self):
        hook = "This satellite never runs out of fuel."
        for last in ("Would you trust a satellite that eats air?", "Would you ride in it? Subscribe for more!"):
            self.assertFalse(any("ASK THE VIEWER" in f for f in rw.hook_problems(self.short(hook, last))), last)
        for last in ("Pretty neat engineering overall.", "And that's exactly why", "Here's the catch."):
            self.assertTrue(any("ASK THE VIEWER" in f for f in rw.hook_problems(self.short(hook, last))), last)

    def test_hard_words_are_flagged(self):
        easy = "Your phone has a tiny brain. It thinks very fast. It helps you call your friends. " * 3
        hard = ("Atmospheric drag incinerates decommissioned satellites automatically, eliminating orbital debris "
                "accumulation through aerodynamic deceleration and subsequent combustion. Propulsion engineers "
                "ionise rarefied molecules electromagnetically, accelerating particles continuously, generating "
                "sustainable thrust indefinitely without conventional propellant reservoirs or refuelling logistics. "
                "Consequently, operational longevity improves considerably for constellations positioned exceptionally low.")
        self.assertLess(rw.reading_grade(easy), rw.READING_GRADE)
        found = rw.reading_problems([{"say": hard, "do": []}])
        self.assertTrue(found and "too hard to follow" in found[0])
        self.assertIn("electromagnetically", found[0])                    # the hardest words are named

    def test_the_voice_keeps_its_jokes_and_mild_swearing_after_the_hook(self):
        self.assertIn("yo mama", rw.SHORT_HUMOUR)                          # the owner kept the feel (2026-12-09)
        self.assertIn("Mild swearing", rw.SHORT_HUMOUR)
        self.assertIn("SIMPLE EXPLANATIONS", rw.PLAIN_WORDS)


class YouTubeAnalysis(unittest.TestCase):
    """YouTube's own analysis of the channel (owner, 2026-12-09)."""

    @staticmethod
    def beats(*says):
        return [{"say": s, "do": []} for s in says]

    def test_history_or_dates_in_the_opening_are_flagged(self):
        self.assertTrue(rw.tight_problems(self.beats("Back in 1995, Telnet sent passwords in plain text.", "a", "b")))
        self.assertTrue(rw.tight_problems(self.beats("Your key just changed.", "It started decades ago.", "b")))
        self.assertEqual(rw.tight_problems(self.beats("Your SSH key just changed overnight.", "a", "b", "In 1995 it began.")), [])

    def test_extra_years_and_acronyms_are_flagged(self):
        found = rw.tight_problems(self.beats("a", "b", "c", "In 2019 RSA and DSA.", "By 2024 ECDSA won.", "AI is fine."))
        self.assertTrue(any("different years" in f for f in found))
        self.assertTrue(any("acronyms" in f for f in found))

    def test_a_payoff_that_stops_mid_sentence_is_flagged(self):
        hook = "Teaching an AI something new can erase what it knows."
        for payoff in ("Without real-time updates, every attempt at", "...and so", "It works because the"):
            self.assertTrue(any("PAYOFF" in f for f in rw.hook_problems(self.beats(hook, "a", payoff, "Would you?"))), payoff)
        self.assertFalse(any("PAYOFF" in f for f in rw.hook_problems(self.beats(hook, "a", "It never forgets now.", "Would you?"))))

    def test_wrap_up_questions_are_flagged(self):
        hook = "This satellite never runs out of fuel."
        self.assertTrue(any("wrap-up" in f for f in rw.hook_problems(self.beats(hook, "a", "b.", "Pretty cool, right?"))))

    def test_lecture_titles_are_not_taken(self):
        self.assertTrue(rw._LECTURE_TITLE.search("What Is On-Device AI?"))
        self.assertTrue(rw._LECTURE_TITLE.search("Quantum Diamonds Explained"))
        self.assertFalse(rw._LECTURE_TITLE.search("Why Your Phone Stopped Asking the Cloud"))

    def test_shorter_shorts_keep_the_simple_explanations(self):
        import inspect
        src = inspect.getsource(rw.write_short)
        self.assertIn("{PLAIN_WORDS}", src)                                  # the plain-words brief is still sent
        self.assertIn("SHORTER NEVER MEANS DENSER", src)
        self.assertLessEqual(rw.READING_GRADE, 8.0)
        self.assertLessEqual(rw.BEAT_WORDS, 18)

    def test_shorts_stay_under_a_minute_at_a_natural_pace(self):
        self.assertTrue(rw.SHORT_SECONDS <= rw.SHORT_MAX_SECONDS < 60)      # not squeezed to 40 s (owner, 2026-12-09)
        self.assertGreaterEqual(rw.SHORT_MIN_SECONDS, 40)                  # never ~30 s again (owner, 2026-12-10)

    def test_a_closing_statement_is_not_an_ending(self):
        hook = "Teaching an AI something new can cause it to overwrite its existing knowledge."
        last = "Now it can learn something new without overwriting its existing knowledge."
        self.assertTrue(any("ASK THE VIEWER" in f for f in rw.hook_problems(self.beats(hook, "a", "b", last))))

if __name__ == "__main__":
    unittest.main()
