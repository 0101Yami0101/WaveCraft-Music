"""
Tests for background music (growth plan step 4): choosing tracks from Incompetech's catalogue, picking one per
Short, the credit its licence requires, and mixing it under the voice.

    python -m unittest tests.test_music -v
"""
import random
import unittest

from services import youtube
from voice import music

CATALOG = [
    {"title": "Curious Cat", "filename": "Curious Cat.mp3", "length": "00:02:30", "feel": "Mysterious, Bouncy",
     "uploaded": "2025-01-01", "instruments": "Piano", "description": "A sneaky little tune.", "isrc": "X1"},
    {"title": "Spooky Night", "filename": "Spooky Night.mp3", "length": "00:02:30", "feel": "Mysterious, Eerie",
     "uploaded": "2025-01-02", "instruments": "Strings", "description": "", "isrc": "X2"},
    {"title": "Jingle Time", "filename": "Jingle Time.mp3", "length": "00:02:30", "feel": "Humorous, Bright",
     "uploaded": "2025-01-03", "instruments": "Bells", "description": "A Christmas romp.", "isrc": "X3"},
    {"title": "Silly Walk", "filename": "Silly Walk.mp3", "length": "00:03:10", "feel": "Humorous, Bouncy",
     "uploaded": "2025-01-04", "instruments": "Tuba", "description": "", "isrc": "X4"},
    {"title": "Tiny Loop", "filename": "Tiny Loop.mp3", "length": "00:00:40", "feel": "Uplifting, Bright",
     "uploaded": "2025-01-05", "instruments": "Synth", "description": "", "isrc": "X5"},
    {"title": "Edge of Seat", "filename": "Edge of Seat.mp3", "length": "00:02:05", "feel": "Suspenseful, Driving",
     "uploaded": "2025-01-06", "instruments": "Drums", "description": "", "isrc": "X6"},
]


class Library(unittest.TestCase):
    def test_tracks_are_chosen_by_mood_and_unsuitable_ones_left_out(self):
        picked = {t["title"]: t["mood"] for t in music.select(CATALOG)}
        self.assertEqual(picked, {"Curious Cat": "curious", "Silly Walk": "playful", "Edge of Seat": "tense"})
        # Spooky (eerie), Jingle (Christmas) and Tiny Loop (40 s, too short) are left out

    def test_a_short_gets_its_moods_track_and_not_a_recent_one(self):
        lib = [{"slug": "a", "mood": "tense", "title": "A"}, {"slug": "b", "mood": "tense", "title": "B"},
               {"slug": "c", "mood": "calm", "title": "C"}]
        self.assertEqual(music.pick(lib, "tense", ["a"], random.Random(1))["slug"], "b")
        self.assertEqual(music.pick(lib, "tense", ["a", "b"], random.Random(1))["mood"], "tense")   # all used: still its mood
        self.assertEqual(music.pick(lib, "nonsense", [], random.Random(1))["mood"] in ("tense", "calm"), True)
        self.assertIsNone(music.pick([], "calm", []))


class Credit(unittest.TestCase):
    def test_the_description_carries_incompetechs_exact_credit(self):
        track = {"title": "Curious Cat"}
        meta = youtube.short_metadata({"title": "How X works", "beats": [{"say": "Hi."}], "sources": []},
                                      music={"credit": music.credit(track)})
        self.assertIn("Curious Cat Kevin MacLeod (incompetech.com)\nLicensed under Creative Commons: By Attribution 4.0\n"
                      "https://creativecommons.org/licenses/by/4.0/", meta["description"])
        plain = youtube.short_metadata({"title": "How X works", "beats": [{"say": "Hi."}], "sources": []})
        self.assertNotIn("Music:", plain["description"])


if __name__ == "__main__":
    unittest.main()
