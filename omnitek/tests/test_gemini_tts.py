import unittest

from voice import gemini_tts as gt


class PickTest(unittest.TestCase):
    def test_only_british_men_calm_first(self):
        voices = [
            {"id": "a", "display_name": "Hype", "gender": "male", "language_code": "en-GB", "description": "energetic announcer"},
            {"id": "b", "display_name": "Calm", "gender": "male", "language_code": "en-GB", "description": "calm, dry narrator"},
            {"id": "c", "display_name": "US", "gender": "male", "language_code": "en-US", "description": "calm narrator"},
            {"id": "d", "display_name": "Her", "gender": "female", "language_code": "en-GB", "description": "calm narrator"},
            {"id": "e", "display_name": "Brit", "gender": "male", "accent": "British", "description": "warm"},
        ]
        self.assertEqual([v["id"] for v in gt.pick(voices, 3)], ["b", "e", "a"])
        self.assertEqual(len(gt.pick(voices, 1)), 1)

    def test_female_is_not_male(self):
        self.assertFalse(gt.is_british_male({"gender": "female", "language_code": "en-GB"}))


class StyleTest(unittest.TestCase):
    def test_jokes_deadpan_others_dry(self):
        self.assertEqual(gt.style("Smug", True), "smug, deadpan, quietly amused")
        self.assertEqual(gt.style("", False), "calm, dry and understated")

    def test_one_item_per_sentence(self):
        lines = [{"text": "One.", "note": "dry"}, {"text": "Two.", "note": "amused", "joke": True}]
        out = gt.items(lines)
        self.assertEqual([i["text"] for i in out], ["One.", "Two."])
        self.assertEqual(out[1]["annotations"][0], {"type": "speech_metadata",
                                                    "style": "amused, deadpan, quietly amused, " + gt.PACE})

    def test_feel_mode_keeps_only_the_feeling(self):
        self.assertEqual(gt.style("Smug", True, "feel"), "smug")
        out = gt.items([{"text": "One.", "note": "amused", "joke": True}], "feel")
        self.assertEqual(out[0]["annotations"][0]["style"], "amused, " + gt.PACE)

    def test_none_mode_sends_only_the_pace(self):
        """The voice's own character is untouched; only its pace is directed (owner, 2026-12-18: lines sounded rushed)."""
        self.assertEqual(gt.items([{"text": "One.", "note": "amused", "joke": True}], "none"),
                         [{"type": "text", "text": "One.", "annotations": [{"type": "speech_metadata", "style": gt.PACE}]}])

    def test_slug(self):
        self.assertEqual(gt.slug("Sir Reginald (UK)"), "sir-reginald-uk")


class NarratorTest(unittest.TestCase):
    def test_cuts_fall_in_the_gaps_between_lines(self):
        lines = [[("One", 0.0, 0.4), ("two.", 0.5, 1.0)], [("Three.", 1.4, 2.0)], [("Four.", 2.6, 3.0)]]
        self.assertEqual(gt.line_cuts(lines), [1.2, 2.3])

    def test_a_backwards_alignment_is_refused(self):
        self.assertIsNone(gt.line_cuts([[("a", 0.0, 2.0)], [("b", 1.0, 1.5)], [("c", 0.5, 0.9)]]))
        self.assertIsNone(gt.line_cuts([[("a", 0.0, 1.0)], []]))

    def test_the_mad_scientist_is_the_default_narrator(self):
        from services import settings
        self.assertEqual(settings.SETTINGS["voice"].default, "gemini")
        self.assertEqual(gt.NARRATOR_MODE, "none")                 # read exactly like its preview, original pitch


if __name__ == "__main__":
    unittest.main()


class Pacing(unittest.TestCase):
    """Owner, 2026-12-18: "some sentences sound rushed"."""

    def test_rushed_lines_are_slowed_to_the_takes_pace_and_never_sped_up(self):
        from voice import gemini_tts as gt
        words = [7, 10, 13, 13, 12, 14, 14, 12, 11, 10, 18, 3]
        secs = [3.47, 3.7, 4.92, 5.12, 4.54, 4.46, 5.02, 4.12, 3.68, 3.36, 4.12, 1.2]
        f = gt.pace_factors(words, secs)
        self.assertAlmostEqual(f[10], gt.MAX_SLOW)             # 4.4 words/s: slowed, but at most 15%
        self.assertLess(f[5], 1.0)                             # 3.1 words/s: a little slower
        self.assertEqual(f[0], 1.0)                            # natural pace: untouched
        self.assertEqual(f[11], 1.0)                           # too short to judge
        self.assertTrue(all(x <= 1.0 for x in f))

    def test_every_line_gets_a_pace_and_the_ending_its_own(self):
        from voice import gemini_tts as gt
        lines = [{"text": "Satellites eat air."}, {"text": "Would you trust one?"}, {"text": "Subscribe for more!"}]
        styles = [i["annotations"][0]["style"] for i in gt.items(lines, "none")]
        self.assertEqual(styles, [gt.PACE, gt.PACE_QUESTION, gt.PACE_CTA])
