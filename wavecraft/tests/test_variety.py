"""
Tests for services/variety.py: every aspect of the look is rolled, nothing
repeats between neighbouring songs, and modern outfits get a gothic touch.

    python -m unittest tests.test_variety -v
"""
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services import variety as v


class Roll(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(v, "HISTORY_PATH", Path(self._tmp.name) / "variety.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def test_every_aspect_is_rolled_and_described(self):
        look = v.roll({}, random.Random(1))
        text = v.describe(look)
        for axis in v.AXES:
            self.assertIn(look[axis], text, axis)
        self.assertIn(look["outfit"], text)

    def test_neighbouring_songs_share_no_pose_face_camera_or_outfit(self):
        rng = random.Random(4)
        looks = []
        for _ in range(v.AVOID_RECENT + 1):
            look = v.roll(None, rng)
            v.remember(look)
            looks.append(look)
        for axis in ("pose", "face", "eyes", "camera_angle", "outfit", "setting", "prop"):
            values = [look[axis] for look in looks[-v.AVOID_RECENT:]]
            self.assertEqual(len(values), len(set(values)), axis)

    def test_gothic_touch_only_on_non_gothic_outfits(self):
        rng = random.Random(7)
        for _ in range(200):
            look = v.roll({}, rng)
            self.assertIn(look["outfit"], v.OUTFIT_KINDS[look["outfit_kind"]][1])
            if look["outfit_kind"] == "gothic":
                self.assertEqual(look["gothic_touch"], "")
            else:
                self.assertIn(look["gothic_touch"], v.GOTHIC_TOUCHES)
                self.assertIn("gothic touch", v.describe(look))

    def test_modern_is_common_and_no_kind_runs_three_times(self):
        rng = random.Random(0)
        history, kinds = {}, []
        for _ in range(600):
            look = v.roll(history, rng)
            history.setdefault("outfit_kind", []).append(look["outfit_kind"])
            kinds.append(look["outfit_kind"])
        self.assertTrue(0.35 < kinds.count("modern") / len(kinds) < 0.6)
        for a, b, c in zip(kinds, kinds[1:], kinds[2:]):
            self.assertFalse(a == b == c, (a, b, c))


if __name__ == "__main__":
    unittest.main()
