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

        def chat(prompt, **kw):                                   # one call draws every object asked for
            drawn.append(prompt)
            svg = '<svg viewBox="0 0 200 200"><rect x="1" y="1" width="9" height="9"/><circle r="3"/></svg>'
            return {"items": [{"n": n, "plan": "p", "svg": svg} for n in range(1, 9)]}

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

    def test_several_new_objects_are_drawn_in_one_call(self):
        out, drawn, _ = self.run_ensure(["stolen data bag", "rocket engine", "padlock"],
                                        [{"items": [{"n": 1, "score": 8, "shows_it": True, "problem": ""},
                                                    {"n": 2, "score": 9, "shows_it": True, "problem": ""}]}])
        self.assertEqual(len(drawn), 1)                                    # 2 new objects, 1 drawing call
        self.assertIn("1. stolen data bag", drawn[0])
        self.assertIn("2. rocket engine", drawn[0])
        self.assertEqual(set(out), {"padlock", "stolen-data-bag", "rocket-engine"})

    def test_every_plain_item_is_drawn_never_an_icon(self):
        beats = [{"do": [{"add": "toy", "kind": "icon", "icon": "box", "label": "Toy duck"},
                         {"add": "cup", "kind": "icon", "icon": "box", "thing": "ceramic coffee mug"},
                         {"add": "kid", "kind": "character", "role": "human"},
                         {"send": "data", "from": "a", "to": "b"}]}]
        self.assertEqual(objects.needed(beats), ["Toy duck", "ceramic coffee mug", "data"])   # owner, 2026-12-10

    def test_a_weak_drawing_is_redrawn_with_the_feedback_then_its_best_try_is_used(self):
        bad = {"items": [{"n": 1, "score": 4, "shows_it": False, "problem": "looks like a potato"}]}
        out, drawn, notes = self.run_ensure(["quantum computer"], [bad] * objects.TRIES)
        self.assertIn("quantum-computer", out)                             # any drawing beats an icon (2026-12-10)
        self.assertEqual(len(drawn), objects.TRIES)
        self.assertIn("looks like a potato", drawn[1])                     # the redraw is told what was wrong
        self.assertIn("SIMPLEST", drawn[-1])                               # the last try asks for a simpler one
        self.assertIn("used its best drawing", notes[-1])

    def test_a_decent_best_attempt_is_used_instead_of_an_icon(self):
        meh = {"items": [{"n": 1, "score": 6, "shows_it": True, "problem": "a bit busy"}]}
        out, drawn, notes = self.run_ensure(["ion thruster"], [meh] * objects.TRIES)
        self.assertIn("ion-thruster", out)
        self.assertIn("best drawing", notes[0])

    def test_without_a_library_everything_is_drawn_fresh(self):
        reviews = [{"items": [{"n": 1, "score": 8, "shows_it": True, "problem": ""}]}]
        notes = []
        chat = lambda p, **k: {"items": [{"n": 1, "plan": "p", "svg": '<svg viewBox="0 0 200 200"><rect x="1" y="1" width="9" height="9"/><circle r="3"/></svg>'}]}
        out = objects.ensure(["padlock"], chat, lambda *a, **k: reviews.pop(0), lambda items: b"png", None, None, notes)
        self.assertIn("padlock", out)
        self.assertNotEqual(out["padlock"], "<svg>cached</svg>")

    def test_no_check_means_not_kept(self):
        def see(*a, **k):
            raise RuntimeError("busy")
        notes = []
        out = objects.ensure(["bag"], lambda p, **k: {"items": [{"n": 1, "plan": "", "svg": '<svg><rect/><rect/><rect/></svg>'}]}, see,
                             lambda items: b"png", lambda n: None, lambda *a: self.fail("saved unchecked"), notes)
        self.assertEqual(out, {})
        self.assertIn("check failed", notes[0])


class SpinningParts(unittest.TestCase):
    """Each wheel turns round its own axle (owner, 2026-12-08: a train's wheels all orbited one point)."""

    @staticmethod
    def spins(svg):
        import re
        out = objects.sanitize(svg, "train")
        return [tuple(map(float, m)) for m in re.findall(r'data-spin="([-\d.]+) ([-\d.]+)"', out)], out

    def test_wheels_in_one_group_each_get_their_own_centre_and_the_axle_stays_still(self):
        centres, out = self.spins(
            '<svg viewBox="0 0 200 200"><rect x="20" y="40" width="160" height="80"/><g id="wheels">'
            '<rect x="40" y="148" width="120" height="6"/>'                     # an axle bar across both: stays still
            '<circle cx="50" cy="150" r="20"/><circle cx="50" cy="150" r="6"/><line x1="50" y1="132" x2="50" y2="168"/>'
            '<circle cx="150" cy="150" r="20"/><circle cx="150" cy="150" r="6"/></g></svg>')
        self.assertEqual(sorted(centres), [(50.0, 150.0), (150.0, 150.0)])
        self.assertRegex(out, r'<g id="train-wheels"><rect')                  # the axle isn't in a spinning group

    def test_a_fan_turns_round_its_hub(self):
        centres, _ = self.spins(
            '<svg viewBox="0 0 200 200"><rect x="90" y="120" width="20" height="70"/><g id="fan">'
            '<circle cx="100" cy="80" r="12"/><path d="M100 80 L100 20 L120 30 Z"/><path d="M100 80 L160 80 L150 100 Z"/>'
            '<path d="M100 80 L40 90 L50 60 Z"/></g></svg>')
        self.assertEqual(len(centres), 1)
        self.assertAlmostEqual(centres[0][1], 80, delta=12)

    def test_wheels_drawn_as_paths_and_moved_by_a_transform(self):
        centres, _ = self.spins(
            '<svg viewBox="0 0 200 200"><rect x="1" y="1" width="9" height="9"/><g id="wheel-front" transform="translate(10 0)">'
            '<path d="M30 160 a20 20 0 1 0 40 0 a20 20 0 1 0 -40 0"/><path d="M45 160 h10"/></g></svg>')
        self.assertEqual(len(centres), 1)
        self.assertAlmostEqual(centres[0][0], 50, delta=2)                   # in the group's own coordinates

    def test_fan_blades_turn_on_the_hub_even_when_a_blade_fits_a_square(self):
        centres, _ = self.spins(                         # the blades that swung round the wrong point (2026-12-08)
            '<svg viewBox="0 0 200 200"><rect x="92" y="110" width="16" height="60"/><g id="fan-blades">'
            '<path d="M100 80 Q85 45 100 32 Q118 45 100 80 Z"/><path d="M100 80 Q135 72 145 88 Q128 103 100 80 Z"/>'
            '<path d="M100 80 Q80 112 62 104 Q66 84 100 80 Z"/><circle cx="100" cy="80" r="9"/></g></svg>')
        self.assertEqual(centres, [(100.0, 80.0)])

    def test_a_propeller_without_a_hub_circle_turns_where_its_blades_meet(self):
        centres, _ = self.spins(
            '<svg viewBox="0 0 200 200"><rect x="1" y="1" width="9" height="9"/><g id="propeller">'
            '<path d="M120 60 L110 20 L130 20 Z"/><path d="M120 60 L160 70 L160 90 Z"/></g></svg>')
        self.assertEqual(centres, [(120.0, 60.0)])

    def test_the_demo_drawings_all_get_their_pivots(self):
        """data/test_scripts/moving-parts-test.json: the broken train layout, a chest, a fan, double doors."""
        import json
        import pathlib
        import re
        given = json.loads((pathlib.Path(__file__).parent.parent / "data/test_scripts/moving-parts-test.json")
                           .read_text(encoding="utf-8"))["objects"]
        marks = {n: re.findall(r'data-(spin|hinge)="([^"]+)"', objects.sanitize(svg, objects.slug(n))) for n, svg in given.items()}
        self.assertEqual(marks["toy train"], [("spin", "50.0 150.0"), ("spin", "100.0 150.0"), ("spin", "155.0 150.0")])
        self.assertEqual(marks["desk fan"], [("spin", "100.0 80.0")])
        self.assertEqual([m[1].split()[:2] for m in marks["treasure chest"]], [["lid", "l"]])
        self.assertEqual(sorted(m[1].split()[1] for m in marks["cupboard"]), ["l", "r"])

    def test_any_naming_of_any_moving_part_is_found(self):
        for name, kind in (("wheel-front", "spin"), ("rear_wheels", "spin"), ("fan2", "spin"), ("propeller", "spin"),
                           ("rotor-blades", "spin"), ("gear", "spin"), ("box-lid", "lid"), ("hatch", "lid"),
                           ("doors", "door"), ("left-door", "door"), ("flap", "door"), ("body", None), ("laptop", None)):
            self.assertEqual(objects.part_kind(name), kind, name)

    def test_double_doors_each_swing_on_their_own_outer_edge(self):
        import re
        out = objects.sanitize('<svg viewBox="0 0 200 200"><rect x="20" y="20" width="160" height="170"/><g id="doors">'
                               '<rect x="30" y="30" width="68" height="150"/><circle cx="90" cy="100" r="4"/>'
                               '<rect x="102" y="30" width="68" height="150"/><circle cx="110" cy="100" r="4"/></g></svg>', "cupboard")
        hinges = sorted(re.findall(r'data-hinge="door ([lr]) ([-\d.]+) ([-\d.]+)"', out))
        self.assertEqual([(s, float(x)) for s, x, _ in hinges], [("l", 30.0), ("r", 170.0)])

    def test_a_lid_hinges_on_its_own_bottom_edge(self):
        import re
        out = objects.sanitize('<svg viewBox="0 0 200 200"><rect x="40" y="90" width="120" height="90"/><g id="lid">'
                               '<rect x="35" y="70" width="130" height="20"/><rect x="90" y="62" width="20" height="8"/></g></svg>', "chest")
        (side, hx, hy), = re.findall(r'data-hinge="lid ([lr]) ([-\d.]+) ([-\d.]+)"', out)
        self.assertEqual((side, float(hx), float(hy)), ("l", 35.0, 90.0))

    def test_a_part_as_big_as_the_whole_drawing_is_the_body_and_stays_still(self):
        out = objects.sanitize('<svg viewBox="0 0 200 200"><g id="wheel"><rect x="2" y="2" width="196" height="190"/>'
                               '<rect x="10" y="10" width="20" height="20"/></g><circle r="3"/></svg>', "car")
        self.assertNotIn("data-spin", out)
        out = objects.sanitize('<svg viewBox="0 0 200 200"><g id="lid"><rect x="0" y="0" width="200" height="200"/></g>'
                               '<circle r="3"/><circle r="4"/></svg>', "box")
        self.assertNotIn("data-hinge", out)

    def test_parts_that_look_wrong_when_moved_are_frozen_not_redrawn(self):
        svg = ('<svg viewBox="0 0 200 200"><rect x="20" y="40" width="160" height="80"/><g id="wheels">'
               '<circle cx="50" cy="150" r="20"/><circle cx="150" cy="150" r="20"/></g></svg>')
        reviews = [{"items": [{"n": 1, "score": 8, "shows_it": True, "problem": "", "parts_ok": False}]}]
        notes, drawn = [], []
        out = objects.ensure(["train"], lambda p, **k: drawn.append(p) or {"items": [{"n": 1, "plan": "", "svg": svg}]},
                             lambda *a, **k: reviews.pop(0), lambda items: b"png", None, None, notes)
        self.assertEqual(len(drawn), 1)                                     # no redraw spent on it
        self.assertNotIn("data-spin", out["train"])                         # the wheels just stay still
        self.assertIn("stay still", notes[0])

    def test_nested_wheel_groups_turn_once(self):
        centres, _ = self.spins(
            '<svg viewBox="0 0 200 200"><rect x="1" y="1" width="9" height="9"/><g id="wheels">'
            '<g id="wheel-1"><circle cx="50" cy="150" r="20"/><circle cx="50" cy="150" r="5"/></g>'
            '<g id="wheel-2"><circle cx="150" cy="150" r="20"/><circle cx="150" cy="150" r="5"/></g></g></svg>')
        self.assertEqual(sorted(centres), [(50.0, 150.0), (150.0, 150.0)])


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
        self.assertTrue(any("nothing is ACTED" in f for f in found))
        self.assertTrue(any("2 things at once" in f for f in found))
        self.assertTrue(any("is a thing" in f for f in
                            reel_writer._staging_problems(2, [{"add": "browser", "kind": "character", "role": "human"},
                                                              {"send": "x", "from": "a", "to": "b"}])))
        self.assertEqual(reel_writer._staging_problems(2, [{"send": "x", "from": "a", "to": "b"}]), [])


if __name__ == "__main__":
    unittest.main()
