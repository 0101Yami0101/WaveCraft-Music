"""
Tests for video/redo.py (re-render part of a finished video and stitch it back) and the /fix command.

    python -m unittest tests.test_redo -v
"""
import unittest

import bot
from services import store
from tests.test_episodes import TempData
from video import redo

SCENES = [{"start_frame": 0, "frames": 100}, {"start_frame": 100, "frames": 80}, {"start_frame": 180, "frames": 120}]


class Sentences(unittest.TestCase):
    def test_one_or_a_run_of_sentences(self):
        self.assertEqual(redo.parse_sentences("8", 9), (8, 8))
        self.assertEqual(redo.parse_sentences("7-9", 9), (7, 9))
        self.assertEqual(redo.parse_sentences("9 to 7", 9), (7, 9))
        self.assertEqual(redo.parse_sentences("3,4,5", 9), (3, 5))
        for bad in ("", "0", "10", "2,5,7"):
            with self.assertRaises(ValueError):
                redo.parse_sentences(bad, 9)


class Plan(unittest.TestCase):
    def test_a_middle_sentence_fades_in_and_hands_back_just_after_the_next_starts(self):
        p = redo.plan(SCENES, 2, 2, 300)
        self.assertEqual(p, {"start": 100, "end": 180 + redo.HANDOFF, "fade_in": redo.FADE_IN, "fade_out": redo.FADE_OUT})

    def test_the_first_and_the_last_sentence_have_nothing_to_blend_with_on_their_open_side(self):
        self.assertEqual(redo.plan(SCENES, 1, 1, 300)["fade_in"], 0)
        last = redo.plan(SCENES, 2, 3, 300)
        self.assertEqual((last["end"], last["fade_out"]), (300, 0))

    def test_the_stitch_keeps_the_original_captions_during_the_fades(self):
        f = redo.splice_filter(redo.plan(SCENES, 2, 2, 300), 30)
        self.assertIn("crop=iw:200:0:1350[band]", f)                      # the caption band from the original...
        self.assertEqual(f.count("between(t,"), 2)                         # ...over both fades only
        self.assertIn("fade=t=in", f)
        self.assertIn("fade=t=out", f)
        self.assertTrue(f.endswith("[v]"))

    def test_only_a_box_can_be_replaced(self):
        p = {**redo.plan(SCENES, 2, 2, 300), "region": [100, 700, 300, 400]}
        f = redo.splice_filter(p, 30)
        self.assertIn("crop=300:400:100:700", f)
        self.assertIn("alphamerge", f)                                    # feathered edges
        self.assertIn("overlay=100:700", f)


class RebuiltTiming(unittest.TestCase):
    def test_overlapping_stretches_count_each_word_once(self):
        parts = redo.chunks(60.0)
        self.assertEqual(parts[0], (0.0, redo.CHUNK))
        self.assertGreaterEqual(parts[-1][1], 60.0)
        heard = redo.merge_heard([((0.0, 28.0), [["a", 1.0, 1.2], ["b", 26.5, 26.8]]),
                                  ((24.0, 52.0), [["b", 26.5, 26.8], ["c", 30.0, 30.3]])])
        self.assertEqual([w[0] for w in heard], ["a", "b", "c"])

    def test_sentence_starts_snap_to_the_pause_before_them(self):
        log = ("[silencedetect] silence_start: 45.754229\n[silencedetect] silence_end: 46.022292 | silence_duration: 0.27\n"
               "[silencedetect] silence_start: 51.265\n[silencedetect] silence_end: 51.551938 | silence_duration: 0.29\n")
        pauses = redo.silences(log)
        self.assertEqual(len(pauses), 2)
        # the recogniser heard sentence 8 begin at 45.3 (it swallowed the end of sentence 7) and 9 at 51.5
        self.assertEqual(redo.line_starts(pauses, [45.5, 51.5]), [46.022292, 51.551938])
        self.assertEqual(redo.line_starts([], [0.31, 5.0], first_at=0.3), [0.3, 5.0])


class FixCommand(TempData):
    def setUp(self):
        super().setUp()
        store.write("episodes/2026-12-07-2.json", {"date": "2026-12-07-2", "status": "published",
                                                   "video": "renders/episodes/2026-12-07-2/video.mp4"})
        store.write("episodes/2026-12-07-2/script.json", {"title": "Air-breathing satellites",
                                                          "beats": [{"say": f"Sentence {i}."} for i in range(1, 10)]})
        self.started = []

    def say(self, text):
        bot.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 42}, "text": text}},
                          hooks={"fix": lambda *a: self.started.append(a)})
        return [p.get("text", "") for m, p in self.sent if m == "sendMessage"][-1]

    def test_fix_alone_lists_the_numbered_sentences(self):
        reply = self.say("/fix")
        self.assertIn("8. Sentence 8.", reply)
        self.assertEqual(self.started, [])

    def test_fix_starts_the_rerender_of_those_sentences(self):
        reply = self.say("/fix 7-8")
        self.assertEqual(self.started, [("2026-12-07-2", 7, 8, 42)])
        self.assertIn("sentences 7-8", reply)
        self.assertIn("/fix: the video has sentences 1 to 9", self.say("/fix 12"))
        self.say("/fix 3 2026-12-07-2")                                   # an episode named: its date isn't a sentence
        self.assertEqual(self.started[-1], ("2026-12-07-2", 3, 3, 42))


if __name__ == "__main__":
    unittest.main()
