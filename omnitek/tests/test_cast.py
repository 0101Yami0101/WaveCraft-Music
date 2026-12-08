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


class Origins(unittest.TestCase):
    """People look like where they're from (owner, 2026-12-08: an English scientist was drawn looking Punjabi)."""

    def test_nationality_words_name_a_region(self):
        self.assertEqual(cast.region_of("an English scientist"), "northern_europe")
        self.assertEqual(cast.region_of("Japanese engineers"), "east_asia")
        self.assertEqual(cast.region_of("from Sri Lanka"), "south_asia")
        self.assertIsNone(cast.region_of("an American CEO"))                  # every background: the writer says
        self.assertIsNone(cast.region_of("a German and a Japanese team"))      # two regions: can't tell who's who

    def test_an_english_scientist_always_looks_english(self):
        for seed in range(300):
            look = cast.look_for("human", {"outfit": "labcoat"}, f"video {seed}", "sci", "English Scientist")
            self.assertIn(look["skin"], cast.REGIONS["northern_europe"]["skin"])
            self.assertIn(look["hair_color"], cast.REGIONS["northern_europe"]["hair_color"])
            self.assertEqual(look["outfit"], "labcoat")

    def test_a_real_persons_own_colours_win(self):
        look = cast.look_for("human", {"origin": "british", "skin": "light", "hair_color": "grey", "hair": "side"},
                             "v", "turing")
        self.assertEqual((look["skin"], look["hair_color"], look["hair"]),
                         (cast.SKIN_NAMES.index("light"), cast.HAIR_COLOUR_NAMES.index("grey"), "side"))

    def test_no_topknot_with_a_beard_unless_asked(self):
        for seed in range(600):
            look = cast.look_for("human", None, f"v{seed}", "guy")
            self.assertFalse(look["hair"] == "bun" and look["face"] in ("beard", "moustache"), look)
        asked = cast.look_for("human", {"origin": "punjabi", "hair": "bun", "face": "beard"}, "v", "singh")
        self.assertEqual((asked["hair"], asked["face"]), ("bun", "beard"))

    def test_the_stage_reads_nationality_from_the_label_or_the_sentence(self):
        states, _ = stage.compile_beats([
            {"say": "Scientists proposed this in 1959.", "do": [
                {"add": "sci", "kind": "character", "role": "human", "label": "English Scientist", "look": {"outfit": "labcoat"}}]},
            {"say": "A Japanese engineer built the first one.", "do": [
                {"add": "eng", "kind": "character", "role": "human", "label": "Engineer"}]}], "portrait", seed="t")
        self.assertEqual(states[0]["actors"]["sci"]["costume"]["origin"], "northern_europe")
        self.assertEqual(states[1]["actors"]["eng"]["costume"]["origin"], "east_asia")
        self.assertEqual(states[1]["actors"]["sci"]["costume"]["origin"], "northern_europe")   # keeps its look


if __name__ == "__main__":
    unittest.main()
