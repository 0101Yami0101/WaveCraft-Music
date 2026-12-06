"""
Tests for wan_loop.py's motion guard: the score, and the re-make on a new
seed. No GPU and no model: synthetic frames stand in for Wan's output.
Needs OpenCV (it is in the Modal image, not requirements.txt), so skips
without it.

    python -m unittest tests.test_wan_loop -v
"""
import unittest
from unittest import mock

import numpy as np

import wan_loop

try:
    import cv2  # noqa: F401
except ImportError:
    cv2 = None

H, W = wan_loop.HEIGHT, wan_loop.WIDTH


def _texture(seed=0):
    """Smooth random texture, so optical flow has something to lock onto."""
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 256, (H // 16, W // 16, 3), dtype=np.uint8)
    import cv2
    return cv2.GaussianBlur(cv2.resize(small, (W, H), interpolation=cv2.INTER_CUBIC), (0, 0), 3)


def _clip(shift_px, area=(slice(None), slice(None)), n=wan_loop.FRAMES):
    """`n` frames in which the region `area` slides right by up to `shift_px`."""
    base = _texture()
    frames = []
    for i in range(n):
        f = base.copy()
        dx = round(shift_px * i / (n - 1))
        if dx:
            region = base[area]
            f[area] = np.roll(region, dx, axis=1)
        frames.append(f)
    return frames


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class MotionScore(unittest.TestCase):
    def test_still_clip_scores_zero(self):
        self.assertLess(wan_loop.motion_score(_clip(0)), 0.01)

    def test_small_local_motion_passes(self):
        # A corner patch (hair, say) drifting a few pixels.
        frames = _clip(6, (slice(0, H // 4), slice(0, W // 4)))
        self.assertLessEqual(wan_loop.motion_score(frames), wan_loop.MOTION_LIMIT)

    def test_big_move_fails(self):
        # Half the picture (an arm, the whole figure) travelling ~7% of the width.
        frames = _clip(60, (slice(None), slice(W // 4, 3 * W // 4)))
        self.assertGreater(wan_loop.motion_score(frames), wan_loop.MOTION_LIMIT)


def _profile(score, over_from=None):
    """A motion profile over FRAMES frames: `score` everywhere from frame `over_from` on, calm before."""
    idx = range(2, wan_loop.FRAMES, 4)
    if over_from is None:
        return [(i, score) for i in idx]
    return [(i, 0.05 if i < over_from else score) for i in idx]


class AnimateCalm(unittest.TestCase):
    def _run(self, profiles):
        made, prompts = [], []

        def generate(pipe, still, recipe, prompt, seed, steps=None):
            made.append(seed)
            prompts.append(prompt)
            return list(range(wan_loop.FRAMES))

        with mock.patch.object(wan_loop, "_load"), mock.patch.object(wan_loop, "_still"), \
                mock.patch.object(wan_loop, "_generate", side_effect=generate), \
                mock.patch.object(wan_loop, "motion_profile", side_effect=profiles), \
                mock.patch("builtins.print"):
            return wan_loop.animate_calm(b"png"), made, prompts

    def test_calm_first_try_is_kept_whole(self):
        (frames, score, seed), made, _ = self._run([_profile(0.05)])
        self.assertEqual((len(frames), score, seed), (wan_loop.FRAMES, 0.05, wan_loop.SEED))
        self.assertEqual(made, [wan_loop.SEED])

    def test_wild_clip_is_remade_on_next_seed(self):
        (frames, score, seed), made, _ = self._run([_profile(0.4), _profile(0.1)])
        self.assertEqual(seed, wan_loop.SEED + 1)
        self.assertEqual(len(frames), wan_loop.FRAMES)

    def test_late_overshoot_keeps_the_calm_opening_without_another_try(self):
        (frames, score, seed), made, _ = self._run([_profile(0.3, over_from=66)])
        self.assertEqual(made, [wan_loop.SEED])
        self.assertEqual(frames, list(range(66)))
        self.assertLessEqual(score, wan_loop.MOTION_LIMIT)

    def test_heads_up_case_ships_an_animation_not_the_still(self):
        # Every try over the limit, as on 2026-12-01, but each calm for a while.
        profiles = [_profile(0.26, 38), _profile(0.21, 46), _profile(0.31, 34), _profile(0.25, 42)]
        (frames, score, seed), made, prompts = self._run(profiles)
        self.assertEqual(len(made), wan_loop.TRIES)
        self.assertEqual(len(frames), 46)                  # the longest calm opening
        self.assertEqual(seed, wan_loop.SEED + 1)
        self.assertEqual(prompts[:wan_loop.STILL_FROM_TRY], [wan_loop.PROMPT] * wan_loop.STILL_FROM_TRY)
        self.assertTrue(all(p == wan_loop.STILL_PROMPT for p in prompts[wan_loop.STILL_FROM_TRY:]))

    def test_every_try_wild_from_the_start_raises(self):
        with self.assertRaises(wan_loop.TooMuchMotion):
            self._run([_profile(0.5)] * wan_loop.TRIES)

    def test_calm_length(self):
        self.assertEqual(wan_loop.calm_length([(2, 0.1), (6, 0.3)], 81), 6)
        self.assertEqual(wan_loop.calm_length([(2, 0.1), (6, 0.1)], 81), 81)


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class MotionProfile(unittest.TestCase):
    def test_motion_that_starts_late_leaves_a_calm_opening(self):
        # Still for the first half, then half the picture slides a long way.
        calm = _clip(0)[: wan_loop.FRAMES // 2]
        moving = _clip(120, (slice(None), slice(W // 4, 3 * W // 4)))[: wan_loop.FRAMES - len(calm)]
        frames = calm + moving
        profile = wan_loop.motion_profile(frames)
        self.assertGreater(wan_loop.motion_score(frames), wan_loop.MOTION_LIMIT)
        self.assertGreaterEqual(wan_loop.calm_length(profile, len(frames)), len(calm))


if __name__ == "__main__":
    unittest.main()
