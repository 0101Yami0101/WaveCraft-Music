"""
Tests for video/objects.py (objects drawn on the fly, cleaned, checked by eye, kept in a library) and the stage
rules that keep a Short readable (at most a few things on stage, used ones only).

    python -m unittest tests.test_objects -v
"""
import unittest

from script import reel_writer
from video import objects, stage

GOOD = ('<svg viewBox="0 0 100 100" width="300" onload="alert(1)"><script>alert(1)</script>'
        '<defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs>'
        '<rect x="10" y="10" width="80" height="80" fill="url(#g)" style="x" />'
        '<circle cx="50" cy="50" r="20" fill="url(http://evil/x)"/><text>hi</text>'
        '<image href="http://evil/x.png"/><path d="M10 10 L90 90" stroke="#1b2130"/></svg>')


class Sanitize(unittest.TestCase):
    def test_only_plain_shapes_survive(self):
        out = objects.sanitize(GOOD, "bag")
        for bad in ("script", "onload", "alert", "<text", "<image", "http://evil", "style=", 'width="300"'):
            self.assertNotIn(bad, out)
        self.assertIn('viewBox="0 0 200 200"', out)
        self.assertIn('id="bag-g"', out)
        self.assertIn("url(#bag-g)", out)                      # internal references renamed with the object
        self.assertIn("<path", out)

    def test_junk_is_refused(self):
        for junk in ("", "not svg", "<svg>" + "<rect/>" * 500 + "</svg>", "<svg><g/></svg>"):
            with self.assertRaises(objects.Unsafe):
                objects.sanitize(junk, "x")

    def test_slug_and_needed(self):
        self.assertEqual(objects.slug("Stolen  Data Bag!"), "stolen-data-bag")
        beats = [{"do": [{"add": "bag", "thing": "stolen data bag"}, {"send": "x", "thing": "Stolen data bag"}]},
                 {"do": [{"add": "qc", "kind": "character", "role": "creature", "thing": "quantum computer"}]}]
        self.assertEqual(objects.needed(beats), ["stolen data bag", "quantum computer"])


class Ensure(unittest.TestCase):
    def setUp(self):
        self.lib, self.sheets = {"padlock": "<svg>cached</svg>"}, []

    def run_ensure(self, concepts, reviews):
        drawn = []

        def chat(prompt, **kw):
            drawn.append(prompt)
            return {"svg": '<svg viewBox="0 0 200 200"><rect x="1" y="1" width="9" height="9"/><circle r="3"/></svg>'}

        def see(prompt, images, **kw):
            return reviews.pop(0)
        notes = []
        out = objects.ensure(concepts, chat, see, lambda items: self.sheets.append(items) or b"png",
                             lambda n: self.lib.get(n), lambda n, svg, meta: self.lib.__setitem__(n, svg), notes)
        return out, drawn, notes

    def test_library_first_then_draw_check_and_keep(self):
        out, drawn, _ = self.run_ensure(["padlock", "stolen data bag"],
                                        [{"items": [{"n": 1, "score": 8, "shows_it": True, "problem": ""}]}])
        self.assertEqual(out["padlock"], "<svg>cached</svg>")              # reused, not redrawn
        self.assertIn("stolen-data-bag", out)
        self.assertEqual(len(drawn), 1)
        self.assertIn("stolen-data-bag", self.lib)                         # kept for later videos

    def test_a_weak_drawing_is_redrawn_with_the_feedback_then_given_up(self):
        bad = {"items": [{"n": 1, "score": 4, "shows_it": False, "problem": "looks like a potato"}]}
        out, drawn, notes = self.run_ensure(["quantum computer"], [bad, bad, bad])
        self.assertNotIn("quantum-computer", out)
        self.assertEqual(len(drawn), objects.TRIES)
        self.assertIn("looks like a potato", drawn[1])                     # the redraw is told what was wrong
        self.assertIn("used an icon", notes[0])

    def test_no_check_means_not_kept(self):
        def see(*a, **k):
            raise RuntimeError("busy")
        notes = []
        out = objects.ensure(["bag"], lambda p, **k: {"svg": '<svg><rect/><rect/><rect/></svg>'}, see,
                             lambda items: b"png", lambda n: None, lambda *a: self.fail("saved unchecked"), notes)
        self.assertEqual(out, {})
        self.assertIn("check failed", notes[0])


class StageStaysReadable(unittest.TestCase):
    def test_at_most_three_things_and_unused_ones_leave_then_come_back(self):
        beats = [{"say": "a", "do": [{"add": "a"}]}, {"say": "b", "do": [{"add": "b"}]},
                 {"say": "c", "do": [{"add": "c"}, {"set": "a", "label": "x"}]}, {"say": "d", "do": [{"add": "d"}]},
                 {"say": "e", "do": [{"add": "e"}]}, {"say": "f", "do": [{"set": "a", "label": "back"}]}]
        states, _ = stage.compile_beats(beats, "portrait")
        for st in states:
            self.assertLessEqual(len(st["actors"]), stage.LIMIT["portrait"])
        self.assertNotIn("b", states[4]["actors"])                        # unused for a while: gone
        self.assertEqual(states[5]["actors"]["a"]["label"], "back")       # mentioned again: back on stage

    def test_a_thing_named_by_the_story_is_drawn_with_an_icon_fallback(self):
        st, _ = stage.compile_beats([{"say": "a", "do": [{"add": "bag", "thing": "stolen data bag", "icon": "database"}]}])
        self.assertEqual(st[0]["actors"]["bag"]["icon"], "obj:stolen-data-bag|database")

    def test_a_browser_is_never_a_person(self):
        st, _ = stage.compile_beats([{"say": "a", "do": [{"add": "browser", "kind": "character", "role": "human"}]}])
        self.assertEqual(st[0]["actors"]["browser"]["role"], "creature")

    def test_writer_checks_staging(self):
        found = reel_writer._staging_problems(3, [{"add": "x"}, {"add": "y"}])
        self.assertTrue(any("only brings things on" in f for f in found))
        self.assertTrue(any("2 things at once" in f for f in found))
        self.assertTrue(any("is a thing" in f for f in
                            reel_writer._staging_problems(2, [{"add": "browser", "kind": "character", "role": "human"},
                                                              {"send": "x", "from": "a", "to": "b"}])))
        self.assertEqual(reel_writer._staging_problems(2, [{"send": "x", "from": "a", "to": "b"}]), [])


if __name__ == "__main__":
    unittest.main()
