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
        self.assertEqual(out[1]["annotations"][0], {"type": "speech_metadata", "style": "amused, deadpan, quietly amused"})

    def test_feel_mode_keeps_only_the_feeling(self):
        self.assertEqual(gt.style("Smug", True, "feel"), "smug")
        out = gt.items([{"text": "One.", "note": "amused", "joke": True}], "feel")
        self.assertEqual(out[0]["annotations"][0]["style"], "amused")

    def test_none_mode_sends_no_direction(self):
        self.assertEqual(gt.items([{"text": "One.", "note": "amused", "joke": True}], "none"), [{"type": "text", "text": "One."}])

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
