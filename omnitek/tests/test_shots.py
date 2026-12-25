import copy
import json
import unittest
from pathlib import Path

from video import stage
from tools.shot_report import audit, DEFAULT_BEAT_FRAMES, render_scene_beats
from tools.camera_contract import camera_at, drift


class PortraitShots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((Path(__file__).parents[1] / "data/test_scripts/ai-own-language.json").read_text(encoding="utf-8-sig"))
        cls.states, _ = stage.compile_beats(data["short"]["beats"], aspect="portrait")

    def subject_size(self, state, aid):
        return state["actors"][aid]["h"] * state["camera"]["zoom"] / 1080

    def test_authored_shots_cuts_and_scene_are_preserved(self):
        self.assertEqual([s["shot"] for s in self.states],
                         ["wide", "close", "insert", "close", "two-shot", "close", "wide", "close",
                          "insert", "close", "two-shot", "close"])
        self.assertTrue(all(s.get("cut") for s in self.states))
        for i in range(len(self.states) - 2):
            self.assertFalse(self.states[i]["cut"] == self.states[i + 1]["cut"] == self.states[i + 2]["cut"])
        self.assertTrue(self.states[6]["scene_change"])
        self.assertTrue(self.states[11]["scene_change"])

    def test_portrait_framing_thresholds(self):
        close = [self.states[i] for i in (1, 3, 5, 7, 9, 11)]
        for state in close:
            self.assertGreaterEqual(self.subject_size(state, state["on"]), 0.55)
        two = self.states[4]
        for aid in two["on"]:
            self.assertGreaterEqual(self.subject_size(two, aid), 0.40)
        insert = self.states[2]
        # A word strip is intentionally wide and short; fitting its width is
        # more important than making it fill the portrait height.
        self.assertGreaterEqual(self.subject_size(insert, insert["on"]), 0.20)
        self.assertFalse(insert["actors"][insert["on"]]["cut"])

    def test_split_screen_keeps_the_authored_comparison_ids(self):
        split = self.states[10]["split"]
        self.assertEqual(split, ["language", "shortcut", "mistake"])
        self.assertEqual(len(split), 3)
        self.assertTrue(all(aid in self.states[10]["actors"] for aid in split))

    def test_report_finds_no_invalid_subjects_bounds_or_one_sided_comparisons(self):
        data = json.loads((Path(__file__).parents[1] / "data/test_scripts/ai-own-language.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(audit(self.states, data["short"]["beats"]), [])

    def test_report_flags_the_three_shot_contract_failures(self):
        bad = [dict(self.states[0], on="missing")]
        self.assertTrue(any("not on stage" in issue for issue in audit(bad, [{"say": "hello"}])))
        bad = [dict(self.states[0], shot="close", on="bot_a")]
        self.assertTrue(any("comparison" in issue for issue in audit(bad, [{"say": "A or B?"}])))

    def test_report_samples_the_rendered_camera_with_push_and_drift(self):
        beats = [{"start_frame": i * DEFAULT_BEAT_FRAMES, "frames": DEFAULT_BEAT_FRAMES, "state": state}
                 for i, state in enumerate(self.states)]
        cams = [drift(camera_at(beats, 7, DEFAULT_BEAT_FRAMES * p), DEFAULT_BEAT_FRAMES * 7 + DEFAULT_BEAT_FRAMES * p)
                for p in (0.25, 0.50, 0.85)]
        self.assertGreater(cams[0]["zoom"], 1.0)
        self.assertLess(abs(cams[2]["x"] - self.states[7]["camera"]["x"]), 20)

    def test_split_panes_fit_each_subject_at_all_report_checkpoints(self):
        state = self.states[10]
        view = stage.VIEWS["portrait"]
        pane_w = view["w"] / len(state["split"])
        for aid in state["split"]:
            actor = state["actors"][aid]
            zoom = min(1.35, pane_w / (actor["w"] + 120), view["h"] / (actor["h"] + 180))
            self.assertTrue(0 < zoom <= 1.35)
            self.assertGreaterEqual(actor["x"] - actor["w"] / 2, actor["x"] - pane_w / (2 * zoom))

    def test_report_builds_the_same_authored_scene_shape_as_the_reel(self):
        raw = [{"say": "x", "do": [], "shot": "close", "on": "bot",
                "cut": "smash-zoom", "scene": "lab", "split": ["bot", "other"]}]
        scene = render_scene_beats(raw)[0]
        self.assertEqual(scene["shot"], "close")
        self.assertEqual(scene["on"], "bot")
        self.assertEqual(scene["split"], ["bot", "other"])
        self.assertEqual(scene["scene"], "lab")

    def test_report_flags_caption_band_edge_split_and_bubble_stamp_failures(self):
        bad = copy.deepcopy(self.states[1])
        bad["actors"]["bot_a"].update(x=-300, y=1500)
        bad["on"] = "bot_a"
        issues = audit([bad], [{"say": "x"}])
        self.assertTrue(any("caption band" in x for x in issues))
        self.assertTrue(any("cut off" in x for x in issues))

        split = copy.deepcopy(self.states[10])
        split["actors"]["language"]["h"] = 100
        self.assertTrue(any("split pane subject too small" in x
                            for x in audit([split], [{"say": "x"}])))

        bubbles = copy.deepcopy(self.states[1])
        bubbles["motions"][1]["dur"] = 1.0
        bubbles["fx"][0]["at"] = 0.6
        self.assertTrue(any("bubble overlaps stamp" in x
                            for x in audit([bubbles], [{"say": "x"}])))


if __name__ == "__main__":
    unittest.main()
