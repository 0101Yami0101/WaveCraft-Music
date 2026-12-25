"""
Tests for growth plan step 3: sounds that sell each action (voice/sfx.py) and caption punch (video/props.py).

    python -m unittest tests.test_sfx -v
"""
import io
import unittest
import wave

from video import props, stage
from voice import sfx


class ActionSounds(unittest.TestCase):
    def test_every_verb_has_a_sound_that_exists(self):
        from video import motions
        for verb in motions.VERBS:
            self.assertIn(verb, sfx.VERB_SOUNDS, verb)
            self.assertIn(sfx.VERB_SOUNDS[verb][0], sfx.SOUNDS)
        for sound in sfx.STUFF_SOUNDS.values():
            self.assertIn(sound, sfx.SOUNDS)

    def test_every_sound_synthesizes_without_clipping(self):
        for name, make in sfx.SOUNDS.items():
            samples = make()
            self.assertTrue(samples, name)
            self.assertLessEqual(max(abs(v) for v in samples), 1.0, name)
            self.assertGreater(max(abs(v) for v in samples), 0.02, name)       # audible

    def test_a_fall_lands_with_a_thud_where_it_lands(self):
        cues = sfx._action_cues([{"type": "fall", "at": 0.5, "dur": 0.4}], f0=300, frames=100, fps=30)
        (t, sound), = cues
        self.assertEqual(sound, "thud")
        self.assertAlmostEqual(t, (300 + 50 + 0.6 * 40) / 30, places=3)       # 60% into its window: the landing

    def test_what_streams_out_decides_the_sound(self):
        cues = sfx._action_cues([{"type": "emit", "stuff": "sparks", "at": 0, "dur": 0.5},
                                 {"type": "emit", "stuff": "air", "at": 0.5, "dur": 0.5}], 0, 90, 30)
        self.assertEqual([s for _, s in cues], ["zap", "hiss"])

    def test_a_sentence_with_actions_gets_their_sounds_in_the_track(self):
        states, _ = stage.compile_beats([{"say": "a", "do": [{"add": "cup"}, {"break": "cup"}]}], "portrait")
        cues = sfx.cues([{"start_frame": 0, "frames": 90, "state": states[0]}], 30)
        self.assertIn("shatter", [k for _, k in cues])
        data = sfx.track(cues, 3.0)
        with wave.open(io.BytesIO(data)) as w:
            self.assertEqual(w.getframerate(), sfx.RATE)


class SoundsFitTheScene(unittest.TestCase):
    """Owner, 2026-12-17: "sounds as per scene. Variations, styles, types... not reuse again and again", softer, and
    never dulling a sentence's first word."""

    def test_no_two_events_sound_the_same(self):
        a = sfx.take("impact", {"stuff": "metal", "size": 0.4}, None, 1)
        b = sfx.take("impact", {"stuff": "metal", "size": 0.4}, None, 2)
        self.assertNotEqual(a[:3000], b[:3000])

    def test_stuff_size_and_place_change_the_sound(self):
        metal = sfx.take("thud", {"stuff": "metal", "size": 0.3}, None, 5)
        soft = sfx.take("thud", {"stuff": "organic", "size": 0.3}, None, 5)
        self.assertGreater(len(metal), len(soft))                     # metal rings on, organic stops dead
        room = sfx.take("pop", {"place": "room"}, None, 5)
        space = sfx.take("pop", {"place": "space"}, None, 5)
        self.assertGreater(len(room), len(space))                     # a room echoes, space doesn't
        self.assertLess(max(map(abs, space)), max(map(abs, room)) + 1e-9)

    def test_style_follows_the_topic(self):
        self.assertEqual(sfx.style_for("How satellites stay in orbit")["name"], "cosmic")
        self.assertEqual(sfx.style_for("How a GPU chip runs AI code")["name"], "digital")
        self.assertEqual(sfx.style_for("Why your brain needs sleep")["name"], "organic")
        self.assertEqual(sfx.style_for("A short story")["name"], "neutral")

    def test_every_take_stays_in_range_and_starts_softly(self):
        for name in sfx.SOUNDS:
            x = sfx.take(name, {"stuff": "metal", "size": 0.2, "place": "room"}, sfx.style_for("ai chip"), 3)
            self.assertLessEqual(max(map(abs, x)), 1.6, name)
            self.assertLess(abs(x[0]), 0.01, name)                   # a gentle attack, no click

    def test_first_words_keep_effects_down(self):
        loud = sfx.track([(1.0, {"kind": "impact", "seed": 4})], 2.0)
        quiet = sfx.track([(1.0, {"kind": "impact", "seed": 4})], 2.0, quiet=[0.95])
        peak = lambda d: max(abs(v) for v in __import__("array").array("h", d[44:]))
        self.assertLess(peak(quiet), peak(loud) * 0.5)
        self.assertEqual(sfx.first_words({"fps": 30, "scenes": [{"audio_start": 0.4}, {"start_frame": 60}]}), [0.4, 2.0])


class CaptionPunch(unittest.TestCase):
    def test_the_key_word_is_the_writers_pick_else_a_number_else_the_meaningful_word(self):
        self.assertEqual(props.key_word("It eats the thin air up there.", "air"), "air")
        self.assertEqual(props.key_word("Satellites below 400 kilometers burn out.", None), "400")
        self.assertEqual(props.key_word("This satellite never needs refuelling.", "rocket"), "refuelling")   # not in it
        self.assertIsNone(props.key_word("It is what it is.", None))

    def test_only_the_first_time_the_key_word_is_said_is_marked(self):
        script = {"scenes": [{"id": "B1", "narration": "Air in, air out.", "key": "air"}]}
        placed = {"B1": {"audio_start": 1.0}}
        caps = props._captions(script, placed, {"B1": [["Air", 0.0, 0.2], ["in,", 0.2, 0.4], ["air", 0.5, 0.7], ["out.", 0.7, 0.9]]})
        self.assertEqual([c.get("k") for c in caps], [1, None, None, None])
        self.assertEqual(caps[0]["s"], 1.0)


if __name__ == "__main__":
    unittest.main()


class FilmSoundTest(unittest.TestCase):
    """Brainstorm E: footsteps by floor, camera whooshes and risers, comic stings, symbol sounds, cartoon voices."""

    def test_every_new_sound_makes_a_take(self):
        from voice import sfx
        for kind in ("whip", "riser", "boom", "zoom_hit", "scratch", "tada", "fail", "shock", "blip_up", "question",
                     "grumble", "snore"):
            x = sfx.take(kind, {}, None, 3)
            self.assertGreater(len(x), 1000, kind)
            self.assertLess(max(abs(v) for v in x), 2.0, kind)
        for floor in sfx.FLOORS:
            self.assertGreater(len(sfx.take("step", {"floor": floor, "stuff": "metal"}, None, 1)), 500, floor)

    def test_a_character_keeps_its_voice_and_two_differ(self):
        from voice import sfx
        a1 = sfx.take("babble", {"voice": 11, "robot": False, "words": 3}, None, 5)
        a2 = sfx.take("babble", {"voice": 11, "robot": False, "words": 3}, None, 5)
        b = sfx.take("babble", {"voice": 4000, "robot": True, "words": 3}, None, 5)
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1[:2000], b[:2000])

    def test_engine_and_mixer_agree(self):
        import re
        from voice import sfx
        src = open("video/three_d/verbs.py", encoding="utf-8").read()
        m = re.search(r"EMOTE_SOUNDS = (\{[^}]*\})", src, re.S)
        import ast
        self.assertEqual(ast.literal_eval(m.group(1)), sfx.EMOTE_SOUNDS)
        for v in sfx.EMOTE_SOUNDS.values():
            self.assertIn(v, sfx.SOUNDS)
        b = open("video/three_d/build.py", encoding="utf-8").read()
        floors = ast.literal_eval(re.search(r"FLOOR_OF = (\{[^}]*\})", b, re.S).group(1))
        for v in set(floors.values()) | {"grass", "sand", "asphalt"}:
            self.assertIn(v, sfx.FLOORS)
        for s in ("tada", "fail", "shock", "scratch"):
            self.assertIn(s, sfx.SOUNDS)
