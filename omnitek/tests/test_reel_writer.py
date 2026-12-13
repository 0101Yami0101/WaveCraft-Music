"""
Tests for script/reel_writer.py: a Short as reel beats, with the code checks on
top of whatever the model writes (a fake Gemini, so no network or key).

    python -m unittest tests.test_reel_writer -v
"""
import json
import unittest
from unittest import mock

from script import reel_writer

SHEET = {
    "topic": "Speculative decoding", "summary": "A small model drafts tokens; the big one checks them. 2-3x faster.",
    "facts": [{"id": "F1", "text": "Speculative decoding can make generation 2-3 times faster.", "sources": ["S1"], "kind": "x"},
              {"id": "F2", "text": "A small draft model guesses several tokens.", "sources": ["S1"], "kind": "x"}],
    "misconceptions": [], "glossary": [], "uncertain": [],
    "sources": [{"id": "S1", "url": "https://example.org/a", "title": "A", "origin": "test"}],
}
TOPIC = {"title": "What is speculative decoding?"}


def beat(say, do, note="Dry.", facts=("F1",)):
    return {"say": say, "note": note, "do_json": json.dumps(do), "facts": list(facts)}


GOOD = [
    beat("Right now a chip is sitting in a data centre doing nothing.", [{"add": "bot", "kind": "character", "role": "robot"}]),
    beat("It writes one word at a time.", [{"add": "w", "kind": "words", "words": ["The"]}]),
    beat("A tiny model guesses ahead.", [{"add": "tiny", "kind": "character", "role": "robot", "size": "small"}]),
    beat("The big one checks every guess.", [{"check": "w", "by": "bot"}]),
    beat("Wrong ones go in the bin.", [{"add": "bin", "icon": "trash-2"}, {"send": "x", "from": "w", "to": "bin", "style": "throw"}]),
    beat("Right ones stay.", [{"stamp": "w", "mark": "yes"}]),
    beat("Same answer, two to three times faster.", [{"bigtext": "2-3x faster"}]),
    beat("And the intern gets zero credit.", [{"set": "tiny", "mood": "tired", "pose": "facepalm"}]),
]


class FakeGemini:
    """Answers the write pass with `write`, the fact check with `check` (default: the same beats), the repair with `repair`."""

    def __init__(self, write, check=None, repair=None, title="Speculative decoding in 50 seconds", punch=None):
        self.write, self.check, self.repair, self.title, self.punch = write, check, repair, title, punch
        self.prompts = []

    def __call__(self, prompt, temperature=0.8, schema=None, **_):
        self.prompts.append(prompt)
        if prompt.startswith("You write YouTube Shorts"):
            return {"title": self.title, "beats": self.write}
        if prompt.startswith("You are OmniteK's comedy writer"):
            return {"title": self.title, "beats": self.punch or []}
        if prompt.startswith("You are OmniteK's fact checker"):
            return {"title": self.title, "beats": self.check if self.check is not None else self.write}
        return {"title": self.title, "beats": self.repair or []}


def write(beats, **kw):
    gem = FakeGemini(beats, **kw)
    out = reel_writer.write_short(TOPIC, SHEET, seconds=10, chat_json=gem)
    return out, gem


class Writer(unittest.TestCase):
    def test_a_short_comes_back_as_beats_the_stage_can_play(self):
        out, gem = write(GOOD)
        self.assertEqual(out["title"], "Speculative decoding in 50 seconds")
        self.assertEqual(len(out["beats"]), len(GOOD))
        self.assertEqual(out["beats"][4]["do"][1]["style"], "throw")
        script = reel_writer.as_reel_script(out)
        self.assertTrue(script["reel"])
        self.assertEqual(script["scenes"][0]["id"], "B1")
        self.assertIn("stage", " ".join(gem.prompts[0].split()[:400]).lower())     # the stage menu is in the prompt
        self.assertIn("haul", gem.prompts[0])

    def test_the_prompt_carries_the_style_rules(self):
        _, gem = write(GOOD)
        first = gem.prompts[0]
        for rule in ("HOOK", "PUNCTUATE FOR THE VOICE", "DELIVERY NOTE", "yo mama"):
            self.assertIn(rule, first)

    def test_sentences_with_nothing_on_stage_get_an_action(self):
        empty = GOOD[:2] + [beat("Then nothing visible happens here.", [])] + GOOD[3:]
        out, _ = write(empty)
        self.assertTrue(out["beats"][2]["do"])
        self.assertTrue(any("no stage action" in i for i in out["issues"]))

    def test_directions_are_feelings_only_and_swearing_rules_hold(self):
        rude = [beat("Damn, this chip sits there doing nothing.", GOOD[0]["do_json"] and json.loads(GOOD[0]["do_json"]),
                     note="Low whisper, then a chuckle.")] + GOOD[1:]
        out, _ = write(rude)
        self.assertNotIn("whisper", out["beats"][0]["note"].lower())
        self.assertTrue(out["beats"][0]["say"].startswith("Dang"))            # no swearing in the opening

    def test_numbers_not_in_the_fact_sheet_are_flagged(self):
        made_up = GOOD[:6] + [beat("Same answer, 17 times faster.", [{"bigtext": "17x"}])] + GOOD[7:]
        out, _ = write(made_up)
        self.assertTrue(any("17" in i for i in out["issues"]))

    def test_numbers_shown_on_screen_are_checked_too(self):
        priced = [beat("Right now a chip is sitting in a data centre doing nothing.",
                       [{"add": "price", "kind": "number", "value": "$30,000", "label": "One chip"}])] + GOOD[1:]
        out, _ = write(priced)
        self.assertTrue(any("shown on screen" in i and "30000" in i for i in out["issues"]))

    def test_a_fact_check_that_drops_beats_is_ignored(self):
        out, _ = write(GOOD, check=GOOD[:3])
        self.assertEqual(len(out["beats"]), len(GOOD))

    def test_a_repair_is_kept_only_if_it_fixes_more_than_it_breaks(self):
        broken = GOOD[:3] + [beat("The big one checks every guess.", [{"check": "nothing-here", "by": "bot"}])] + GOOD[4:]
        out, _ = write(broken, repair=[beat("Too short.", [])])
        self.assertEqual(len(out["beats"]), len(GOOD))                         # the bad repair was refused
        self.assertTrue(any("check needs a words thing" in i for i in out["issues"]))

    def test_unknown_fact_ids_are_dropped(self):
        out, _ = write([beat(b["say"], json.loads(b["do_json"]), facts=("F1", "F99")) for b in GOOD])
        self.assertEqual(out["beats"][0]["facts"], ["F1"])

    def test_comedy_pass_rewrites_the_words_but_not_the_staging(self):
        funny = [dict(b, say=b["say"] + " Classic.", joke=True, do_json="[]") for b in GOOD]
        out, gem = write(GOOD, punch=funny, check=funny)
        self.assertTrue(out["beats"][1]["say"].endswith("Classic."))
        self.assertEqual(out["beats"][4]["do"][1]["style"], "throw")              # staging kept from the writer
        self.assertTrue(all(b["joke"] for b in out["beats"]))
        comedy = next(p for p in gem.prompts if p.startswith("You are OmniteK's comedy writer"))
        checker = next(p for p in gem.prompts if p.startswith("You are OmniteK's fact checker"))
        self.assertIn("yo mama", comedy)                                            # the comedy brief is in that pass
        self.assertIn("leave them alone", checker)                                  # and the fact checker spares jokes

    def test_jokes_copied_from_the_examples_are_caught(self):
        self.assertEqual(reel_writer.borrowed_phrase("The intern gets zero credit. Welcome to the job market, kid."),
                         "welcome to the job")
        self.assertEqual(reel_writer.borrowed_phrase("It hauls its brain. Congrats humanity. We did it."), "congrats humanity we did")
        self.assertEqual(reel_writer.borrowed_phrase("Why don't models get cold? They're surrounded by drafts."), "")

    def test_a_draft_that_misses_the_length_gets_a_second_try(self):
        long_enough = GOOD + GOOD[1:3]                                               # 10 beats (MIN_BEATS 10 since 2026-12-10)
        gem = FakeGemini(GOOD)
        drafts = iter([GOOD[:4], long_enough])                                      # the first draft is too short
        original = gem.__call__

        def call(prompt, **kw):
            if prompt.startswith("You write YouTube Shorts"):
                gem.prompts.append(prompt)
                return {"title": "T", "beats": next(drafts)}
            return original(prompt, **kw)
        with mock.patch.object(reel_writer, "_staging_problems", return_value=[]):     # this test is about length only
            out = reel_writer.write_short(TOPIC, SHEET, seconds=22, chat_json=call)    # ~64 words fit the 22 s test range
        self.assertEqual(len(out["beats"]), len(long_enough))

    def test_only_lines_judged_real_jokes_are_marked(self):
        beats = [{"say": "There is a trick to make AI faster.", "joke": True},
                 {"say": "Yo mama's flip phone is faster.", "joke": False},
                 {"say": "Outputs stay identical.", "joke": True}]
        reel_writer.mark_jokes(beats, chat_json=lambda prompt, **kw: {"jokes": [2]})
        self.assertEqual([b["joke"] for b in beats], [False, True, False])
        kept = [dict(b) for b in beats]
        reel_writer.mark_jokes(beats, chat_json=lambda prompt, **kw: {})            # a broken reply changes nothing
        self.assertEqual(beats, kept)

    def test_too_few_jokes_is_flagged(self):
        out, _ = write(GOOD)                                                        # GOOD has no joke lines
        self.assertTrue(any("joke" in i for i in out["issues"]))

    def test_readable_version_for_approval(self):
        out, _ = write(GOOD)
        text = reel_writer.as_readable(out)
        self.assertIn("feel:", text)
        self.assertIn("show:", text)


if __name__ == "__main__":
    unittest.main()
