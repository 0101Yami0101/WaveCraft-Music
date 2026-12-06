"""
The visualiser border's colour: the most prominent colour in the artwork.

    python -m unittest tests.test_colour -v
"""
import colorsys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from visuals.seewav_standalone import (_dominant_color, _extract_dominant_color,
                                       _extract_dominant_color_from_array)

LIME, BLUE, VIOLET, SKIN = (0.75, 0.95, 0.10), (0.10, 0.20, 0.70), (0.55, 0.35, 0.85), (0.85, 0.62, 0.52)
DULL_PINK = (0.36, 0.23, 0.29)          # skin and cloth in shadow: lots of area, little colour


def pixels(*parts) -> np.ndarray:
    """parts: (rgb, how many pixels)."""
    return np.concatenate([np.tile(np.array(rgb, np.float32), (n, 1)) for rgb, n in parts])


def hue_of(rgb) -> float:
    return colorsys.rgb_to_hsv(*[float(x) for x in rgb])[0] * 360


class DominantColour(unittest.TestCase):
    def test_picks_the_biggest_colour_not_the_average_of_all(self):
        # The case that went wrong: lime + blue + violet + skin averaged out to red-orange.
        flat = pixels((LIME, 300), (BLUE, 180), (VIOLET, 160), (SKIN, 200))
        self.assertAlmostEqual(hue_of(_dominant_color(flat)), hue_of(LIME), delta=8)

    def test_result_is_always_a_colour_that_is_in_the_picture(self):
        flat = pixels((LIME, 100), (BLUE, 90))                       # their average would be green-cyan
        hue = hue_of(_dominant_color(flat))
        self.assertTrue(min(abs(hue - hue_of(LIME)), abs(hue - hue_of(BLUE))) < 8)

    def test_vivid_glow_beats_a_larger_area_of_dull_shadow_tone(self):
        flat = pixels((DULL_PINK, 600), (LIME, 150))
        self.assertAlmostEqual(hue_of(_dominant_color(flat)), hue_of(LIME), delta=8)

    def test_reds_either_side_of_the_hue_wraparound_count_as_one_colour(self):
        flat = pixels(((0.9, 0.1, 0.15), 100), ((0.9, 0.15, 0.1), 100), (BLUE, 150))
        hue = hue_of(_dominant_color(flat))
        self.assertTrue(hue < 12 or hue > 348, hue)

    def test_colour_split_across_two_bins_is_not_beaten_by_a_smaller_one(self):
        a, b = colorsys.hsv_to_rgb(0.2055, 0.9, 0.9), colorsys.hsv_to_rgb(0.2110, 0.9, 0.9)   # straddle a bin edge
        flat = pixels((a, 100), (b, 100), (BLUE, 190))
        self.assertAlmostEqual(hue_of(_dominant_color(flat)), 75, delta=6)

    def test_output_is_vivid_whatever_the_source_shade(self):
        h, s, v = colorsys.rgb_to_hsv(*[float(x) for x in _dominant_color(pixels((DULL_PINK, 100)))])
        self.assertEqual((round(s, 2), round(v, 2)), (0.90, 0.85))

    def test_fallbacks(self):
        np.testing.assert_allclose(_dominant_color(np.zeros((50, 3), np.float32)), [0.72, 0.02, 0.08])  # too dark
        np.testing.assert_allclose(_dominant_color(np.full((50, 3), 0.5, np.float32)), [0.75] * 3)      # grey

    def test_file_and_array_versions_agree(self):
        img = np.zeros((90, 160, 3), np.float32)
        img[:, :90] = LIME
        img[:, 90:] = BLUE
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "art.png"
            Image.fromarray((img * 255).astype(np.uint8)).save(path)
            from_file = _extract_dominant_color(path)
        self.assertAlmostEqual(hue_of(from_file), hue_of(_extract_dominant_color_from_array(img)), delta=3)
        self.assertAlmostEqual(hue_of(from_file), hue_of(LIME), delta=8)


class ShortMatchesTheFullVideo(unittest.TestCase):
    def test_short_takes_its_colour_from_the_full_artwork_not_its_crop(self):
        from services import shorts

        with mock.patch("visuals.render.generate_music_video", return_value="out.mp4") as render, \
             mock.patch("bg_process.video_gen.generate_loop_bg_video", return_value="loop.mp4"), \
             mock.patch.object(shorts, "cut_clip", return_value=Path("clip.mp3")), \
             mock.patch.object(shorts, "vertical_crop", return_value=Path("crop.png")), \
             tempfile.TemporaryDirectory() as tmp:
            shorts.render_short(audio_path="a.mp3", bg_path="full_art.png", start=0, end=20,
                                run_id="r", work_dir=tmp)
        kwargs = render.call_args.kwargs
        self.assertEqual(kwargs["color_from"], "full_art.png")
        self.assertEqual(kwargs["bg_image"], "crop.png")


if __name__ == "__main__":
    unittest.main()
