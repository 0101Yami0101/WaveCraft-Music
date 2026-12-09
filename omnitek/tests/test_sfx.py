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
