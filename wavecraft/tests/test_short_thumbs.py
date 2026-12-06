"""
Tests for the Short thumbnail: the queue that sets it once YouTube has
processed the Short (services/short_thumbs.py), and render_still matching
the real video frame it stands in for (visuals/render.py).

    python -m unittest tests.test_short_thumbs -v
"""
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from services import short_thumbs


class HttpError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.resp = mock.Mock(status=status)


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        p = mock.patch.object(short_thumbs, "DATA_DIR", self.root)
        p.start()
        self.addCleanup(p.stop)
        self.png = self.root / "thumb.png"
        Image.new("RGB", (9, 16)).save(self.png)
        short_thumbs.enqueue("vid1", self.png, now=1000)

    def left(self):
        return sorted(p.name for p in short_thumbs.queue_dir().iterdir())

    def test_waits_for_processing_before_trying(self):
        setter = mock.Mock()
        short_thumbs.process(setter, now=1000 + short_thumbs.WAIT_SECONDS - 1)
        setter.assert_not_called()
        self.assertEqual(self.left(), ["vid1.json", "vid1.png"])

    def test_sets_it_then_forgets_it(self):
        setter = mock.Mock()
        lines = short_thumbs.process(setter, now=1000 + short_thumbs.WAIT_SECONDS)
        setter.assert_called_once()
        self.assertEqual(setter.call_args.args[0], "vid1")
        self.assertIn("custom thumbnail set", lines[0])
        self.assertEqual(self.left(), [])

    def test_refused_outright_stops_trying(self):
        lines = short_thumbs.process(mock.Mock(side_effect=HttpError(403)), now=99999)
        self.assertIn("403", lines[0])
        self.assertEqual(self.left(), [])

    def test_transient_failures_retry_then_give_up(self):
        setter = mock.Mock(side_effect=HttpError(500))
        now = 1000 + short_thumbs.WAIT_SECONDS
        for i in range(short_thumbs.MAX_ATTEMPTS - 1):
            short_thumbs.process(setter, now=now + i)
            self.assertEqual(self.left(), ["vid1.json", "vid1.png"])
        lines = short_thumbs.process(setter, now=now + 99)
        self.assertIn("gave up", lines[0])
        self.assertEqual(self.left(), [])


def _ffmpeg():
    try:
        from config import FFMPEG_PATH
        subprocess.run([FFMPEG_PATH, "-version"], capture_output=True, check=True)
        return FFMPEG_PATH
    except Exception:
        return None


@unittest.skipIf(_ffmpeg() is None, "needs FFmpeg")
class StillMatchesVideo(unittest.TestCase):
    def test_still_is_the_video_frame_without_the_encode(self):
        from config import LOGO_PATH
        from visuals import render as R

        W, H, rate = 216, 384, 30
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            rng = np.random.default_rng(3)
            art = Image.fromarray(rng.integers(0, 255, (H // 8, W // 8, 3), dtype=np.uint8)).resize((W, H))
            art.save(work / "art.png")
            sr = 22050
            t = np.arange(sr * 2) / sr
            sig = (0.2 + 0.8 * np.sin(2 * np.pi * 1.3 * t) ** 2) * np.sin(2 * np.pi * 220 * t)
            with wave.open(str(work / "a.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes((sig * 30000).astype(np.int16).tobytes())
            logo = str(LOGO_PATH) if Path(LOGO_PATH).exists() else None

            video = R.generate_music_video(audio_path=str(work / "a.wav"), output_path=str(work / "v.mp4"),
                                           bg_image=str(work / "art.png"), logo_path=logo, width=W, height=H)
            still = R.render_still(audio_path=str(work / "a.wav"), output_path=str(work / "s.png"),
                                   bg_image=str(work / "art.png"), logo_path=logo, width=W, height=H)

            wav, s = R.read_audio(work / "a.wav")
            amps = np.asarray(R._amplitude_curve(wav, s, int(rate * wav.shape[-1] / s), rate), dtype=np.float32)
            idx = R._still_moment(amps)
            raw = subprocess.run([_ffmpeg(), "-v", "error", "-i", video, "-vf", f"select=eq(n\\,{idx})",
                                  "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                                 capture_output=True, check=True).stdout
            frame = np.frombuffer(raw, np.uint8).reshape(H, W, 3).astype(np.float64)
            mine = np.asarray(Image.open(still).convert("RGB"), dtype=np.float64)
            psnr = 10 * np.log10(255 ** 2 / np.mean((frame - mine) ** 2))
            # Noise art is the worst case for x264; real artwork measured 41.7 dB.
            self.assertGreater(psnr, 30.0)


if __name__ == "__main__":
    unittest.main()
