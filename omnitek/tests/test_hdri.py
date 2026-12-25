"""Real backgrounds for open places (video/three_d/hdri.py): matching, picking, safe download. No network."""
import unittest
from unittest import mock

from video.three_d import hdri

CAT = {"industrial_sunset": {"name": "Industrial Sunset", "categories": ["outdoor", "urban", "sunrise-sunset"],
                             "tags": ["industrial", "power", "factory"]},
       "green_meadow": {"name": "Green Meadow", "categories": ["outdoor", "nature", "skies"], "tags": ["field", "grass"]},
       "city_night": {"name": "City Night", "categories": ["outdoor", "urban", "night"], "tags": ["street", "city"]},
       "studio_soft": {"name": "Studio Soft", "categories": ["indoor", "studio"], "tags": ["studio"]}}


class Hdri(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(hdri, "catalogue", return_value=CAT)
        p.start()
        self.addCleanup(p.stop)

    def test_open_places_get_the_closest_outdoor_background(self):
        yard = {"id": "power_yard", "kind": "outdoor", "sky": "#7dd3fc"}
        raw = {"backdrop": "industrial power station yard"}
        self.assertEqual(hdri.candidates(hdri.describe(yard, raw))[0][0], "industrial_sunset")
        street = {"id": "neighbourhood_street", "kind": "outdoor", "sky": "#0b1020"}
        self.assertEqual(hdri.candidates(hdri.describe(street, {"backdrop": "city street"}))[0][0], "city_night")
        self.assertNotIn("studio_soft", [h for h, _ in hdri.candidates("studio soft", "outdoor")])

    def test_gemini_picks_from_the_shortlist_only(self):
        places = [{"id": "field", "kind": "outdoor", "sky": "#7dd3fc"}, {"id": "lab", "kind": "room"}]
        pick = hdri.choose(places, {"field": {"backdrop": "green field grass"}},
                           ask=lambda *a, **k: {"pick": {"field": "not_a_real_id", "lab": "studio_soft"}})
        self.assertEqual(pick, {"field": "green_meadow"})                  # a made-up id is ignored; rooms keep walls

    def test_only_real_hdr_files_are_kept(self):
        class Resp:
            def __init__(self, data):
                self.data = data

            def json(self):
                return {"hdri": {"2k": {"hdr": {"url": "https://dl.polyhaven.org/x.hdr"}}}}

            def raise_for_status(self):
                pass

            def iter_content(self, n):
                yield self.data
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d, mock.patch.object(hdri, "CACHE", Path(d)):
            with mock.patch.object(hdri.requests, "get", side_effect=[Resp(b""), Resp(b"<script>bad</script>")]):
                self.assertIsNone(hdri.fetch("evil"))
            with mock.patch.object(hdri.requests, "get", side_effect=[Resp(b""), Resp(b"#?RADIANCE\n" + b"0" * 2000)]):
                self.assertTrue(hdri.fetch("good").is_file())


if __name__ == "__main__":
    unittest.main()
