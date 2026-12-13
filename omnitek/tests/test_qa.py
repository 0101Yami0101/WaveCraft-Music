"""
Tests for the visual check (growth plan step 5): video/qa.py and script/director.py restage.

    python -m unittest tests.test_qa -v
"""
import json
import unittest

from script import director
from video import qa


def scenes(n, frames=90):
    return [{"start_frame": i * frames, "frames": frames} for i in range(n)]


def beats():
    return [{"say": "A satellite circles the Earth.", "do": [{"add": "sat", "thing": "satellite"}, {"glow": "sat"}]},
            {"say": "Its fuel tank runs dry.", "do": [{"add": "tank", "thing": "fuel tank"}, {"drain": "tank"}]},
            {"say": "Then drag pulls it down.", "do": [{"fall": "sat"}]},
            {"say": "So engineers gave it an air scoop.", "do": [{"glow": "sat"}]}]


class Sheet(unittest.TestCase):
    def test_one_frame_per_sentence_at_most_twelve_spread_out_hook_first(self):
        picks = qa.cells(scenes(5), 30)
        self.assertEqual([n for n, _ in picks], [1, 2, 3, 4, 5])
        self.assertAlmostEqual(picks[0][1], 90 * 0.55 / 30, places=2)
        many = qa.cells(scenes(20), 30)
        self.assertEqual(len(many), qa.MAX_CELLS)
        self.assertEqual((many[0][0], many[-1][0]), (1, 20))

    def test_the_reply_is_read_per_sentence(self):
        sentences = [(1, "a"), (3, "c"), (5, "e")]
        reply = {"items": [{"cell": 2, "problem": "label over the caption", "severity": 2},
                           {"cell": 9, "problem": "nonsense cell", "severity": 3},
                           {"cell": 3, "problem": "", "severity": 3}]}
        seen = []
        found = qa.check(b"jpg", sentences, lambda p, images, **k: seen.append(images) or reply)
        self.assertEqual(found, [{"n": 3, "problem": "label over the caption", "severity": 2}])
        self.assertEqual(seen[0][0][0], "image/jpeg")


class Continuity(unittest.TestCase):
    def test_only_the_changed_sentence_when_the_stage_ends_the_same(self):
        new = [dict(b) for b in beats()]
        new[1] = {**new[1], "do": [{"add": "tank", "thing": "fuel tank"}, {"drain": "tank", "ease": "slow"}, {"highlight": "tank"}]}
        self.assertEqual(qa.fix_ranges(beats(), new, [2]), [(2, 2)])

    def test_the_next_sentences_too_while_the_stage_differs(self):
        new = [dict(b) for b in beats()]
        new[2] = {**new[2], "do": [{"glow": "sat"}]}            # no fall: the satellite isn't down in sentence 4 either
        self.assertEqual(qa.fix_ranges(beats(), new, [3]), [(3, 4)])


class Restage(unittest.TestCase):
    def test_only_flagged_sentences_change_and_nothing_new_gets_drawn(self):
        asked = []

        def chat(prompt, **kw):
            asked.append(prompt)
            return {"beats": [{"n": 2, "picture": "the tank empties", "do_json": json.dumps(
                [{"add": "tank", "thing": "rocket booster"}, {"drain": "tank"}])},
                {"n": 1, "picture": "x", "do_json": "[]"}]}
        out, changed, note = director.restage(beats(), "T", chat, {2: "the tank is cut off at the edge"},
                                              {"satellite", "fuel-tank"})
        self.assertIn("SEEN IN THE VIDEO: the tank is cut off at the edge", asked[0])
        self.assertEqual(changed, [2])
        self.assertNotIn("thing", out[1]["do"][0])                # "rocket booster" wasn't drawn for this video
        self.assertEqual(out[0], beats()[0])                      # unflagged sentences untouched

    def test_a_worse_or_failed_restaging_changes_nothing(self):
        worse = {"beats": [{"n": 2, "picture": "", "do_json": json.dumps([{"add": "a"}, {"add": "b"}, {"add": "c"}])}]}
        out, changed, _ = director.restage(beats(), "T", lambda p, **k: worse, {2: "x"}, set())
        self.assertEqual((out, changed), (beats(), []))
        out, changed, note = director.restage(beats(), "T", lambda p, **k: 1 / 0, {2: "x"}, set())
        self.assertEqual((out, changed), (beats(), []))
        self.assertIn("skipped", note)


class FreshFiles(unittest.TestCase):
    def test_the_fix_reloads_the_volume_before_reading_the_renders_inputs(self):
        """2026-12-13: the render container had just written the file, so this one didn't see it yet."""
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "modal_app.py").read_text(encoding="utf-8")
        body = src[src.index("def _visual_fix("):]
        self.assertLess(body.index("volume.reload()"), body.index("inputs_path.read_text"))


if __name__ == "__main__":
    unittest.main()
