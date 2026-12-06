"""
Tests for services/lyric_writer.py: the sheet checks, the fallbacks, the
pass-through of your own lyrics, language picking, and the music step
keeping supplied lyrics word for word. The LLM is mocked throughout.

    python -m unittest tests.test_lyric_writer -v
"""
import random
import unittest
from unittest import mock

from services import lyric_writer as lw
from services import song_brief as sb

GOOD = """[INTRO - PIANO]
[Solo piano, two bars, then the kick enters.]

[VERSE 1 - LOW]
Line one of the verse,
Line two of the verse,
Line three of the verse,
Line four of the verse.

[CHORUS - OPEN]
Hold the door,
Hold the door for me,
Hold the door,
I'm carrying three.

[VERSE 2 - CLOSER]
Line five,
Line six,
Line seven,
Line eight.

[CHORUS - OPEN]
Hold the door,
Hold the door for me,
Hold the door,
I'm carrying three.

[FINAL CHORUS - FULL]
Hold the door,
Hold the door for me,
Hold the door,
I'm carrying three.

[OUTRO - FADING]
[Piano alone again.]"""

CONCEPT = {"persona": "a removals man", "listener": "his boss", "situation": "a fourth-floor flat",
           "details": ["a sofa", "a lift that's broken", "tea", "a dog", "rain"],
           "central_image": "a door held open", "hook": "Hold the door", "register": "plain",
           "arc": "he stops carrying"}


def sheet(lyrics=GOOD, style="Piano pop at 100 BPM. Keep it warm.", **extra):
    return {"style": style, "lyrics": lyrics, **extra}


class SheetChecks(unittest.TestCase):
    def test_good_sheet_passes(self):
        self.assertEqual(lw.problems(GOOD), [])

    def test_every_example_sheet_passes_its_own_rules(self):
        for name, text in lw._examples():
            cleaned = lw._clean({"style": "", "lyrics": text})
            self.assertTrue(cleaned["style"], name)
            self.assertEqual(lw.problems(cleaned["lyrics"]), [], name)

    def test_changed_chorus_is_caught(self):
        bad = GOOD.replace("I'm carrying three.\n\n[FINAL", "I'm carrying four.\n\n[FINAL")
        self.assertIn("the chorus changes between repeats", lw.problems(bad))

    def test_single_chorus_is_caught(self):
        one = GOOD.split("[VERSE 2")[0] + "[OUTRO - END]\n[Stop.]"
        self.assertTrue(any("never comes back" in p or "headers" in p or "sung lines" in p
                            for p in lw.problems(one)))

    def test_cliche_is_caught(self):
        self.assertTrue(any(p.startswith("clichés: neon")
                            for p in lw.problems(GOOD.replace("Line five", "Neon lights"))))

    def test_style_block_inside_lyrics_is_moved_out(self):
        cleaned = lw._clean({"style": "", "lyrics": "[STYLE]\nSlow soul, 70 BPM.\n\n" + GOOD})
        self.assertEqual(cleaned["style"], "Slow soul, 70 BPM.")
        self.assertTrue(cleaned["lyrics"].startswith("[INTRO"))

    def test_direction_lines_are_not_headers(self):
        headers = [h for h, _ in lw._blocks(GOOD)]
        self.assertNotIn("Solo piano, two bars, then the kick enters.", headers)
        self.assertIn("CHORUS - OPEN", headers)


class Prepare(unittest.TestCase):
    def test_your_lyrics_pass_through_untouched(self):
        with mock.patch.object(lw, "write_song") as write:
            self.assertEqual(lw.prepare("idea", "my words"), ("idea", "my words"))
        write.assert_not_called()

    def test_a_pasted_full_sheet_is_used_as_written(self):
        pasted = "[STYLE]\nRap metal.\n\n" + GOOD
        with mock.patch.object(lw, "write_song") as write:
            self.assertEqual(lw.prepare(pasted), (pasted, None))
        write.assert_not_called()

    def test_short_idea_is_written_up(self):
        song = {"style": "Piano pop at 100 BPM.", "lyrics": GOOD}
        with mock.patch.object(lw, "write_song", return_value=song) as write:
            request, lyrics = lw.prepare("song about moving house")
        write.assert_called_once()
        self.assertEqual(lyrics, GOOD)
        self.assertTrue(request.startswith("Piano pop at 100 BPM."))
        self.assertIn("song about moving house", request)

    def test_writer_failure_falls_back_to_the_old_path(self):
        with mock.patch.object(lw, "write_song", side_effect=RuntimeError("gemini down")):
            self.assertEqual(lw.prepare("idea"), ("idea", None))


class WriteSong(unittest.TestCase):
    def run_with(self, draft_reply, edit_reply):
        replies = [CONCEPT, draft_reply, edit_reply]
        with mock.patch.object(lw.llm, "chat_json", side_effect=replies) as chat:
            return lw.write_song("moving house", rng=random.Random(1)), chat

    def test_edited_sheet_is_used_with_the_configured_model(self):
        edited = sheet(GOOD.replace("Line five", "The lift's been broken since May"), changes=["x"])
        song, chat = self.run_with(sheet(), edited)
        self.assertIn("The lift's been broken since May", song["lyrics"])
        self.assertTrue(all(c.kwargs["model"] == lw.LYRICS_MODEL for c in chat.call_args_list))

    def test_broken_edit_falls_back_to_the_draft(self):
        broken = sheet(GOOD.replace("I'm carrying three.\n\n[FINAL", "I'm done.\n\n[FINAL"), changes=[])
        song, _ = self.run_with(sheet(), broken)
        self.assertEqual(song["lyrics"], GOOD)

    def test_passes_share_one_budget_and_a_slow_day_skips_the_edit(self):
        now = [0.0]
        replies = iter([(CONCEPT, 100), (sheet(), lw.BUDGET_SECONDS - 130)])   # (reply, seconds it took)

        def slow_gemini(*args, **kwargs):
            reply, took = next(replies)
            now[0] += took
            return reply

        with mock.patch.object(lw.time, "monotonic", lambda: now[0]), \
             mock.patch.object(lw.llm, "chat_json", side_effect=slow_gemini) as chat:
            song = lw.write_song("moving house", rng=random.Random(1))
        budgets = [c.kwargs["budget"] for c in chat.call_args_list]
        self.assertEqual(budgets, [lw.BUDGET_SECONDS, lw.BUDGET_SECONDS - 100])
        self.assertEqual(song["lyrics"], GOOD)      # 30s left: not enough to edit, so the draft is used

    def test_both_broken_raises(self):
        broken = sheet("[VERSE 1 - X]\nOne line.")
        with self.assertRaises(ValueError):
            self.run_with(broken, {**broken, "changes": []})

    def test_draft_prompt_carries_examples_language_and_concept(self):
        roll = sb.roll({}, random.Random(4))
        roll["language"] = "English with Korean"
        replies = [CONCEPT, sheet(), {**sheet(), "changes": []}]
        with mock.patch.object(lw.llm, "chat_json", side_effect=replies) as chat:
            lw.write_song("brief text", roll=roll, rng=random.Random(2))
        draft_prompt = chat.call_args_list[1].args[0]
        self.assertIn("EXAMPLE SHEET", draft_prompt)
        self.assertIn("Korean", draft_prompt)
        self.assertIn("a removals man", draft_prompt)
        self.assertIn(roll["genres"][0], draft_prompt)


class RolledSoundIsBinding(unittest.TestCase):
    def setUp(self):
        self.roll = sb.roll({}, random.Random(9))
        self.roll["language"] = "English"

    def faithful_style(self):
        r = self.roll
        return (f"{sb.family_label(r)}: {' and '.join(r['genres'])} at {r['bpm']} BPM in {r['key']}, "
                f"{r['time_signature']}, led by {r['instrument'][0]} and {r['instrument'][1]}. "
                f"Keep it tight.")

    def test_style_missing_the_family_word_is_drift(self):
        r = {**self.roll, "family": "country", "genres": ["outlaw country"]}
        self.assertEqual(lw.style_problems(
            f"Outlaw country at {r['bpm']} BPM, {r['time_signature']}, "
            f"{r['instrument'][0]} and {r['instrument'][1]}.", r), [])
        r = {**self.roll, "family": "rock", "genres": ["math rock"]}
        self.assertIn("the family 'rock'", lw.style_problems("Math at 140 BPM.", r))

    def test_prompts_give_the_bar_length_and_ask_for_a_delivery(self):
        replies = [CONCEPT, sheet(style=self.faithful_style()),
                   {**sheet(style=self.faithful_style()), "changes": []}]
        with mock.patch.object(lw.llm, "chat_json", side_effect=replies) as chat:
            lw.write_song("brief", roll=self.roll, rng=random.Random(1))
        concept_prompt, draft_prompt = (c.args[0] for c in chat.call_args_list[:2])
        self.assertIn("delivery:", concept_prompt)
        self.assertIn("one bar lasts about", concept_prompt)
        self.assertIn("THE DELIVERY", draft_prompt)
        self.assertIn("words per line", draft_prompt)
        self.assertEqual(draft_prompt.count("EXAMPLE SHEET"), 1)

    def write(self, style):
        replies = [CONCEPT, sheet(style=style), {**sheet(style=style), "changes": []}]
        with mock.patch.object(lw.llm, "chat_json", side_effect=replies) as chat:
            return lw.write_song("brief", roll=self.roll, rng=random.Random(1)), chat

    def test_style_that_follows_the_roll_is_kept(self):
        song, _ = self.write(self.faithful_style())
        self.assertEqual(song["style"], self.faithful_style())

    def test_style_that_drifts_is_replaced_by_the_roll(self):
        song, chat = self.write("Soft folk at 82 BPM in 4/4 on acoustic guitar.")
        self.assertEqual(song["style"], lw.rolled_style(self.roll))
        self.assertIn(str(self.roll["bpm"]), song["style"])
        edit_prompt = chat.call_args_list[2].args[0]
        self.assertIn("left out or changed", edit_prompt)

    def test_telegram_idea_has_no_roll_to_drift_from(self):
        self.assertEqual(lw.style_problems("anything at all", None), [])


class Languages(unittest.TestCase):
    def test_mostly_english(self):
        rng = random.Random(0)
        picks = [sb.roll_language(rng=rng) for _ in range(2000)]
        share = picks.count("English") / len(picks)
        self.assertTrue(0.70 < share < 0.80, share)

    def test_genre_home_language_is_preferred(self):
        rng = random.Random(0)
        with mock.patch.dict(sb.GENRE_LANGUAGE, {"UK drill rap": "Korean"}):
            mixed = [l for l in (sb.roll_language(["UK drill rap"], rng=rng) for _ in range(400))
                     if l != "English"]
        self.assertTrue(mixed and all(l == "English with Korean" for l in mixed))

    def test_bilingual_song_sees_a_bilingual_example(self):
        for seed in range(20):
            names = [n for n, _ in lw.pick_examples("English with Hindi", random.Random(seed))]
            self.assertTrue(any(lw._is_bilingual_example(n) for n in names), names)


class MusicStepKeepsLyrics(unittest.TestCase):
    def test_supplied_lyrics_are_sung_verbatim_and_sized(self):
        from acestep.generate_music import AceStepGenerator

        reply = {"caption": "piano pop", "bpm": 100, "key": "C Major",
                 "time_signature": "4/4", "duration_seconds": 200}
        gen = AceStepGenerator.__new__(AceStepGenerator)
        with mock.patch("services.llm.chat_json", return_value=reply) as chat:
            meta = gen.generate_metadata("Piano pop at 100 BPM.", GOOD)
        self.assertEqual(meta["lyrics"], GOOD)
        self.assertEqual(meta["duration"], 200)
        self.assertIn("do not change them", chat.call_args.args[0])
        self.assertNotIn("lyrics", chat.call_args.kwargs["schema"]["properties"])


if __name__ == "__main__":
    unittest.main()
