"""
Tests for video/cast.py and the stage's casting: characters built from the story, the rest rolled per video.

    python -m unittest tests.test_cast -v
"""
import unittest

from video import cast, stage


def compile_one(spec, seed="video A"):
    states, _ = stage.compile_beats([{"say": "s", "do": [spec]}], seed=seed)
    return next(iter(states[0]["actors"].values()))


class Cast(unittest.TestCase):
    def test_a_random_look_is_complete_and_stable_but_differs_per_video(self):
        a = cast.random_look("human", "video A", "hacker")
        self.assertEqual(set(cast.LOOKS["human"]) | set(cast.COLOURS["human"]), set(a))
        self.assertEqual(a, cast.random_look("human", "video A", "hacker"))            # same video, same character
        others = [cast.random_look("human", f"video {i}", "hacker") for i in range(20)]
        self.assertGreater(len({tuple(sorted(o.items())) for o in others}), 15)       # other videos: other looks

    def test_the_scripts_choices_win_and_unknown_parts_are_dropped(self):
        look = cast.look_for("human", {"outfit": "Hoodie", "face": "mask", "wings": "yes", "hat": "spaceship"}, "s", "x")
        self.assertEqual((look["outfit"], look["face"]), ("hoodie", "mask"))
        self.assertNotIn("wings", look)
        self.assertIn(look["hat"], cast.LOOKS["human"]["hat"])                         # bad value -> rolled instead

    def test_stage_dresses_each_role(self):
        hacker = compile_one({"add": "h", "kind": "character", "role": "human", "look": {"outfit": "hoodie", "face": "mask"}})
        self.assertEqual((hacker["role"], hacker["costume"]["outfit"], hacker["costume"]["face"]), ("human", "hoodie", "mask"))
        cat = compile_one({"add": "c", "kind": "character", "role": "animal", "look": {"species": "cat"}})
        self.assertEqual((cat["role"], cat["costume"]["species"]), ("animal", "cat"))
        lock = compile_one({"add": "l", "kind": "character", "role": "creature", "icon": "lock"})
        self.assertEqual((lock["role"], lock["icon"]), ("creature", "lock"))
        bot = compile_one({"add": "b", "kind": "character", "role": "robot"})
        self.assertIn(bot["costume"]["head"], cast.LOOKS["robot"]["head"])
        odd = compile_one({"add": "o", "kind": "character", "role": "dragon"})
        self.assertEqual(odd["role"], "human")                                         # unknown role -> a person

    def test_the_same_story_gets_a_different_cast_in_another_video(self):
        spec = {"add": "boss", "kind": "character", "role": "human"}
        looks = {tuple(sorted(compile_one(spec, f"video {i}")["costume"].items())) for i in range(10)}
        self.assertGreater(len(looks), 7)

    def test_the_lead_is_the_first_character_on_stage(self):
        beats = [{"say": "a", "do": [{"add": "chip", "kind": "icon", "icon": "cpu"}]},
                 {"say": "b", "do": [{"add": "nsa", "kind": "character", "role": "human", "look": {"outfit": "uniform"}},
                                     {"add": "fox", "kind": "character", "role": "animal"}]}]
        lead = stage.lead_character(beats, "seed")
        self.assertEqual((lead["role"], lead["costume"]["outfit"]), ("human", "uniform"))
        self.assertIsNone(stage.lead_character([{"say": "a", "do": [{"add": "chip"}]}], "seed"))

    def test_the_writer_is_told_how_to_cast(self):
        menu = stage.prompt_menu()
        self.assertIn("CAST FROM THE STORY", menu)
        for role in cast.ROLES:
            self.assertIn(role, menu)
        self.assertIn("penguin", menu)


if __name__ == "__main__":
    unittest.main()
