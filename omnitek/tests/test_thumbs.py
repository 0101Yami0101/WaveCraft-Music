"""
Tests for script/thumbs.py: a Short thumbnail's words, icon and robot mood (the layout itself is fixed,
render/src/ShortThumb.tsx).

    python -m unittest tests.test_thumbs -v
"""
import unittest

from script import thumbs
from script.scenes import ICONS


class Thumbs(unittest.TestCase):
    TITLE = "Why Big Tech wants new encryption"

    def test_a_good_pick_is_kept_and_cleaned(self):
        out = thumbs.clean({"text": "Encryption is doomed ?", "highlight": "encryption", "icon": "lock",
                            "mood": "Worried"}, self.TITLE)
        self.assertEqual(out, {"text": "ENCRYPTION IS DOOMED?", "highlight": "ENCRYPTION", "icon": "lock",
                               "mood": "worried", "pose": thumbs.POSE_FOR["worried"]})

    def test_long_text_falls_back_to_the_topic_name(self):
        out = thumbs.clean({"text": "This is a very long sentence for a thumbnail", "highlight": "x", "icon": "lock",
                            "mood": "shocked"}, "What is speculative decoding?")
        self.assertEqual(out["text"], "SPECULATIVE DECODING")
        self.assertLessEqual(len(out["text"]), thumbs.MAX_CHARS)

    def test_unknown_icon_mood_and_highlight_are_repaired(self):
        out = thumbs.clean({"text": "GPU shortage", "highlight": "banana", "icon": "not-an-icon", "mood": "sleepy"},
                           self.TITLE)
        self.assertIn(out["icon"], ICONS)
        self.assertEqual(out["mood"], thumbs.DEFAULT_MOOD)
        self.assertEqual(out["highlight"], "SHORTAGE")                    # the longest word, when the pick isn't in it

    def test_pick_asks_the_model_and_survives_a_broken_reply(self):
        short = {"title": self.TITLE, "beats": [{"say": "Your password is still password123."}]}
        seen = []

        def chat(prompt, **kw):
            seen.append(prompt)
            return {"text": "AI vs encryption", "highlight": "encryption", "icon": "lock", "mood": "shocked"}
        self.assertEqual(thumbs.pick(short, chat)["text"], "AI VS ENCRYPTION")
        self.assertIn("password123", seen[0])
        self.assertTrue(thumbs.pick(short, lambda p, **k: 1 / 0)["text"])   # an error -> the fallback, never a crash


if __name__ == "__main__":
    unittest.main()
