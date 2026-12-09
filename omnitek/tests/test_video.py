"""
Tests for Phase 3's Python side: the timeline, YouTube chapters, theme
rotation, the renderer's props, model-file pinning and the narration mix.
(The Remotion render itself runs in the cloud: `modal run modal_app.py::video_test`.)

    python -m unittest tests.test_video -v
"""
import io
import random
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import config
from video import props, themes
from voice import mix, speak, timeline

SCRIPT = {"title": "T", "scenes": [
    {"id": "N1", "beat": "Hook", "narration": "a", "visual": {"type": "title", "text": "x"}},
    {"id": "N2", "beat": "Hook", "narration": "b", "visual": {"type": "stat", "value": "2x", "label": "y"}},
    {"id": "N3", "beat": "How", "narration": "c", "visual": {"type": "bullets", "heading": "h", "items": ["1", "2"]}},
]}
DUR = {"N1": 4.0, "N2": 3.0, "N3": 5.0}


class Timeline(unittest.TestCase):
    def test_scenes_follow_the_audio_with_gaps(self):
        tl = timeline.build(SCRIPT, DUR)
        s = tl["scenes"]
        self.assertEqual(s[0]["audio_start"], timeline.LEAD_IN)
        self.assertAlmostEqual(s[1]["audio_start"], timeline.LEAD_IN + 4 + timeline.SCENE_GAP, places=3)
        self.assertAlmostEqual(s[2]["audio_start"], s[1]["audio_start"] + 3 + timeline.CHAPTER_GAP, places=3)
        self.assertAlmostEqual(tl["seconds"], s[2]["audio_start"] + 5 + timeline.TAIL, places=2)

    def test_reels_use_a_shorter_gap_between_sentences(self):
        tl = timeline.build(SCRIPT, DUR, gap=timeline.REEL_GAP)
        s = tl["scenes"]
        self.assertAlmostEqual(s[1]["audio_start"], timeline.LEAD_IN + 4 + timeline.REEL_GAP, places=3)
        self.assertAlmostEqual(s[2]["audio_start"], s[1]["audio_start"] + 3 + timeline.CHAPTER_GAP, places=3)

    def test_reel_outro_adds_an_end_card_after_the_last_line(self):
        plain, with_card = timeline.build(SCRIPT, DUR), timeline.build(SCRIPT, DUR, outro=timeline.OUTRO)
        self.assertEqual(with_card["outro_frames"], round(timeline.OUTRO * timeline.FPS))
        self.assertAlmostEqual(with_card["total_frames"] - plain["total_frames"], with_card["outro_frames"], delta=1)
        last = with_card["scenes"][-1]
        self.assertEqual(last["start_frame"] + last["frames"], with_card["total_frames"])   # the stage stays under the card

    def test_reel_goes_quickly_from_the_last_word_to_the_end_card(self):
        tl = timeline.build(SCRIPT, DUR, outro=timeline.OUTRO, tail=timeline.REEL_TAIL)
        last = tl["scenes"][-1]
        self.assertAlmostEqual(tl["seconds"], last["audio_start"] + last["audio_seconds"] + timeline.REEL_TAIL + timeline.OUTRO, places=2)

    def test_short_props_are_portrait_with_captions_on_the_timeline(self):
        reel = {"title": "T", "reel": True, "scenes": [
            {"id": "B1", "narration": "Hello there.", "do": [{"add": "a"}], "beat": ""},
            {"id": "B2", "narration": "Bye now.", "do": [{"add": "b"}], "beat": ""}]}
        tl = timeline.build(reel, {"B1": 1.0, "B2": 1.0}, lead_in=0.3, outro=timeline.SHORT_OUTRO)
        built = props.build_reel(reel, tl, {}, aspect="portrait",
                                 words={"B1": [["Hello", 0.0, 0.4], ["there.", 0.4, 0.9]], "B2": [["Bye", 0.1, 0.3]]})
        self.assertEqual(built["view"]["screen"], (1080, 1920))
        b2 = next(s for s in tl["scenes"] if s["id"] == "B2")
        self.assertEqual(built["captions"][0], {"w": "Hello", "s": 0.3, "e": 0.7, "k": 1})   # its sentence's key word
        self.assertAlmostEqual(built["captions"][2]["s"], b2["audio_start"] + 0.1, places=3)
        self.assertEqual(props.build_reel(reel, tl, {})["captions"], [])         # widescreen without words: none

    def test_frames_cover_the_whole_video_without_gaps_or_overlap(self):
        tl = timeline.build(SCRIPT, DUR)
        s = tl["scenes"]
        self.assertEqual(s[0]["start_frame"], 0)
        for a, b in zip(s, s[1:]):
            self.assertEqual(a["start_frame"] + a["frames"], b["start_frame"])
        self.assertEqual(s[-1]["start_frame"] + s[-1]["frames"], tl["total_frames"])

    def test_chapters(self):
        tl = timeline.build(SCRIPT, DUR)
        self.assertEqual([c["title"] for c in tl["chapters"]], ["Hook", "How"])
        long = {"title": "T", "scenes": [{"id": f"N{i}", "beat": f"Part {i}", "narration": "x", "visual": {}} for i in range(4)]}
        text = timeline.youtube_chapters(timeline.build(long, {f"N{i}": 20.0 for i in range(4)}))
        self.assertTrue(text.startswith("0:00 Part 0"))
        self.assertEqual(len(text.splitlines()), 4)
        self.assertEqual(timeline.youtube_chapters(timeline.build(SCRIPT, DUR)), "")     # too few/short: none


class ThemesAndProps(unittest.TestCase):
    def test_consecutive_episodes_look_different(self):
        rng = random.Random(3)
        recent = []
        for _ in range(30):
            t = themes.roll(recent, rng)
            if recent:
                self.assertNotIn(t["name"], [r["name"] for r in recent[-2:]])
                self.assertNotEqual(t["motif"], recent[-1]["motif"])
            self.assertEqual(t["accent"], themes.BRAND["accent"])            # always the brand cyan
            recent.append(t)

    def test_props_place_scenes(self):
        tl = timeline.build(SCRIPT, DUR)
        p = props.build(SCRIPT, tl, themes.roll(rng=random.Random(1)))
        self.assertEqual([s["id"] for s in p["scenes"]], ["N1", "N2", "N3"])
        self.assertEqual(p["timeline"]["total_frames"], tl["total_frames"])
        self.assertEqual(p["scenes"][1]["visual"]["value"], "2x")
        self.assertEqual(p["audio"], "voice.wav")


class ModelPinning(unittest.TestCase):
    def test_mismatched_model_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in speak.MODEL_FILES:
                (Path(tmp) / name).write_bytes(b"model")
            good = speak.sha256(Path(tmp) / "kokoro-v1.0.onnx")
            pins = {n: (u, good) for n, (u, _) in speak.MODEL_FILES.items()}
            with mock.patch.object(speak, "MODEL_FILES", pins):
                speak.verify_model_files(Path(tmp))
                (Path(tmp) / "voices-v1.0.bin").write_bytes(b"tampered")
                with self.assertRaisesRegex(RuntimeError, "doesn't match"):
                    speak.verify_model_files(Path(tmp))


def tone(seconds: float, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x10\x00\xf0\xff" * int(seconds * rate / 2))
    return buf.getvalue()


@unittest.skipUnless(config.FFMPEG and config.FFPROBE, "needs ffmpeg")
class Mix(unittest.TestCase):
    def test_track_is_as_long_as_the_timeline(self):
        tl = timeline.build(SCRIPT, DUR)
        wavs = {k: tone(v) for k, v in DUR.items()}
        with tempfile.TemporaryDirectory() as tmp:
            out = mix.narration_track(wavs, tl, Path(tmp) / "voice.wav")
            seconds = float(subprocess.run([config.FFPROBE, "-v", "error", "-show_entries", "format=duration",
                                            "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
        self.assertAlmostEqual(seconds, tl["seconds"], delta=0.1)


if __name__ == "__main__":
    unittest.main()
