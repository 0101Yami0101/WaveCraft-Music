"""Gemini's 3D film written like the hand-written ones (script/film_writer.py) and checked against the same habits
(video/three_d/lint.py); the writer's film mode (script/reel_writer.py); repeat rows (video/three_d/plan.py).
A fake Gemini, so no network or key.

    python -m unittest tests.test_film_writer -v
"""
import copy
import json
import unittest

from script import custom, film_writer, reel_writer
from video.three_d import lint
from video.three_d import plan as film


def box(size, z=None, **kw):
    """A part standing on its object's floor spot (its centre at half its height)."""
    return {"shape": "box", "size": size, "at": [0, 0, size[2] / 2 if z is None else z], "color": "#64748b", **kw}


def world():
    leg = {"repeat": {"grid": [2, 2], "step": [1.4, 0.6, 0]}}
    return {"places": [{"id": "lab", "kind": "room", "style": "lab", "size": "medium"},
                       {"id": "yard", "kind": "outdoor", "scenery": ["industrial"]},
                       {"id": "kitchen", "kind": "room", "style": "kitchen", "size": "small"},
                       {"id": "office", "kind": "room", "style": "office", "size": "medium"}],
            "objects": [{"id": "table", "place": "lab", "at": [-2, 1, 0],
                         "parts": [box([1.6, 0.8, 0.05], z=0.75), box([0.06, 0.06, 0.73], z=0.365, **leg),
                                   box([1.5, 0.02, 0.1], z=0.68), box([1.4, 0.6, 0.03], z=0.2),
                                   box([0.4, 0.02, 0.12], z=0.6), box([0.1, 0.02, 0.02], z=0.6)]},
                        {"id": "cup", "place": "lab", "at": [-2, 1, 0.78],
                         "parts": [box([0.08, 0.08, 0.1]), box([0.02, 0.04, 0.06], z=0.05), box([0.07, 0.07, 0.01]),
                                   box([0.06, 0.06, 0.01], z=0.09)]},
                        {"id": "socket", "place": "lab", "at": [1.5, 3, 0],
                         "parts": [box([0.2, 0.04, 0.3], z=1.2), box([0.03, 0.02, 0.06], z=1.2),
                                   box([0.05, 0.02, 0.02], z=1.32), box([0.03, 0.02, 0.06], z=1.1),
                                   box([0.18, 0.01, 0.28], z=1.2)]},
                        {"id": "rack", "place": "lab", "at": [2, 1, 0],
                         "parts": [box([0.6, 1.0, 2.0]), box([0.5, 0.02, 0.1], z=0.3, repeat={"grid": [1, 8],
                                                                                              "step": [0, 0, 0.2]}),
                                   box([0.04, 0.02, 0.03], z=0.3), box([0.56, 0.02, 1.9], z=1.0),
                                   box([0.2, 0.2, 0.05], z=2.0), box([0.62, 1.02, 0.05], z=0.025),
                                   box([0.1, 0.1, 0.1], z=1.9), box([0.05, 0.9, 0.05], z=1.95)]},
                        {"id": "truck", "place": "yard", "at": [-3, 2, 0], "front": "+x",
                         "parts": [box([2.0, 1.0, 1.0]), box([0.6, 1.0, 0.6], z=1.3),
                                   dict(box([0.4, 0.1, 0.4], z=0.2), name="wheel"), box([0.5, 0.02, 0.3], z=1.3),
                                   box([0.1, 0.9, 0.1], z=0.6), box([0.3, 0.05, 0.1], z=0.9),
                                   box([0.2, 0.9, 0.2], z=0.1), box([1.8, 0.02, 0.4], z=0.6)]},
                        {"id": "pylon", "place": "yard", "at": [3, 3, 0],
                         "parts": [box([0.3, 0.3, 5.0]), box([2.0, 0.1, 0.1], z=4.5), box([0.1, 0.1, 0.3], z=4.3),
                                   box([0.8, 0.8, 0.1], z=0.05), box([1.4, 0.1, 0.1], z=3.8), box([0.1, 0.1, 0.3], z=3.6)]}],
            "cast": [{"id": "omni", "kind": "robot", "place": "lab", "at": [0, -1]},
                     {"id": "tech", "kind": "person", "place": "lab", "at": [-1, -0.5], "role": "technician"}],
            "extras": []}


def shots():
    return [{"place": "lab", "idea": "the hungry rack pulls power from the table", "camera": {"shot": "wide", "on": ["rack", "table"]},
             "beats": [{"at": 0, "id": "rack", "do": "stream", "to": "table"}, {"at": 0.4, "id": "cup", "do": "shake"},
                       {"at": 0.7, "who": "tech", "do": "point_at", "to": "rack"}]},
            {"place": "yard", "idea": "the power truck drives to the pylon", "camera": {"shot": "wide", "on": ["truck"]},
             "beats": [{"at": 0, "id": "truck", "do": "travel", "dir": "right"},
                       {"at": 0.5, "id": "pylon", "do": "sparks", "label": "POWER"}]}]


LINES = ["The rack is hungry.", "Drive the power truck?"]


class RepeatRows(unittest.TestCase):
    def test_rows_go_up_when_the_step_climbs(self):
        trays = film.repeat_offsets({"repeat": {"grid": [1, 8], "step": [0, 0, 0.2]}})
        self.assertEqual(len(trays), 8)
        self.assertEqual(sorted(round(o[2], 2) for o in trays), [round(0.2 * k, 2) for k in range(8)])  # not stacked

    def test_columns_and_rows(self):
        leds = film.repeat_offsets({"repeat": {"grid": [7, 6], "step": [0.9, 0, 0.25]}})
        self.assertEqual(len(set(leds)), 42)                                 # every LED its own spot
        self.assertEqual({round(o[0], 1) for o in leds}, {round(0.9 * k, 1) for k in range(7)})
        self.assertEqual({round(o[2], 2) for o in leds}, {round(0.25 * k, 2) for k in range(6)})
        legs = film.repeat_offsets({"repeat": {"grid": [2, 2], "step": [0.8, -0.5, 0]}})
        self.assertEqual(sorted(legs), sorted([(0, 0, 0), (0.8, 0, 0), (0, -0.5, 0), (0.8, -0.5, 0)]))
        row = film.repeat_offsets({"repeat": {"grid": [3, 1], "step": [0.9, 0.2, 0]}})
        self.assertEqual(row[-1], (1.8, 0.4, 0))
        self.assertEqual(film.repeat_offsets({}), [(0.0, 0.0, 0.0)])


class Lint(unittest.TestCase):
    def test_the_example_film_follows_every_rule(self):
        parsed = custom.parse(film_writer.EXAMPLE.read_text(encoding="utf-8"))
        spoken = [b for b in parsed["beats"] if b.get("film")]
        self.assertEqual(lint.problems([b["film"] for b in spoken], parsed["film"], [b["say"] for b in spoken]), [])

    def test_a_clean_film_passes(self):
        self.assertEqual(lint.problems(shots(), world(), LINES), [])

    def test_things_on_a_table_or_a_wall_are_held_up(self):
        w = world()
        mates = w["objects"]
        self.assertTrue(lint.supported(mates[1], mates))                    # the cup on the table
        self.assertTrue(lint.supported(mates[2], mates))                    # the socket on the wall
        w["objects"][1]["at"] = [0, -2, 0.78]                               # the cup in mid-air
        self.assertFalse(lint.supported(w["objects"][1], w["objects"]))

    def test_what_went_wrong_in_geminis_film_is_named(self):
        w, s = world(), shots()
        w["places"].append({"id": "inside_brain", "kind": "inside"})        # an abstract space
        w["objects"].append({"id": "core", "place": "inside_brain", "at": [0, 2, 0.8], "parts": [box([0.4, 0.4, 0.4])]})
        w["objects"].append({"id": "rack2", "place": "lab", "at": [2.3, 1.2, 0], "parts": [box([0.6, 1.0, 2.0])]})
        s[0]["beats"] += [{"at": 0.5, "id": "rack", "do": "travel", "to": [0, 2, 0]},
                          {"at": 0.6, "id": "table", "do": "move_to", "to": [0, 2, 0]}]
        s[1]["camera"]["shot"] = "close"
        found = "\n".join(lint.problems(s, w, LINES))
        self.assertIn("abstract \"inside\"", found)
        self.assertIn("core floats", found)
        self.assertIn("rack and rack2 stand in each other", found)
        self.assertNotIn("OMNI is the host", found)
        self.assertIn("rack can't \"travel\"", found)
        self.assertIn("both move to [0, 2, 0]", found)
        self.assertIn("closing question", found)
        self.assertNotIn("truck can't", found)                              # a vehicle may drive

    def test_what_went_wrong_in_geminis_second_film_is_named(self):
        w, s = world(), shots()
        w["objects"].append({"id": "robot_arm", "place": "lab", "at": [0, 3, 0], "front": "+y",   # a "front" to dodge
                             "parts": [box([0.3, 0.3, 0.15]), box([0.14, 0.14, 0.6], z=0.45), box([0.1, 0.1, 0.4], z=0.9)]})
        w["objects"].append({"id": "brain_split", "place": "lab", "at": [-1, 4, 0],
                             "parts": [box([1.0, 0.4, 0.9]),
                                       {"shape": "sphere", "size": [0.6] * 3, "at": [-0.4, 0, 1.2], "finish": "glow"},
                                       {"shape": "sphere", "size": [0.4] * 3, "at": [0.4, 0, 1.2], "finish": "glow"}]})
        w["objects"].append({"id": "coffee_maker", "place": "lab", "at": [0.5, -2, 0],
                             "parts": [box([0.35, 0.35, 0.5]), box([0.18, 0.18, 0.25])]})
        s[0]["beats"].append({"at": 0.8, "id": "robot_arm", "do": "travel", "to": "rack"})
        found = "\n".join(lint.problems(s, w, LINES))
        self.assertIn("robot_arm can't \"travel\"", found)
        self.assertIn("brain_split is glowing balls", found)
        self.assertIn("coffee_maker has 2 parts", found)                   # owner, 2026-12-22: "very basic"
        self.assertNotIn("cup has", found)                                  # a small thing may be simple
        w["objects"] = [dict(o, parts=o["parts"][:3]) for o in w["objects"]]
        self.assertIn("models average", "\n".join(lint.problems(s, w, LINES)))

    def test_a_flat_rhythm_is_named(self):
        w, s = world(), shots()
        extra = {"place": "lab", "idea": "", "camera": {"shot": "wide", "on": ["rack"]},
                 "beats": [{"at": 0, "id": "rack", "do": "highlight"}, {"at": 0.5, "id": "rack", "do": "pulse"}]}
        s = [s[0], copy.deepcopy(extra), copy.deepcopy(extra), copy.deepcopy(extra), s[1]]
        w["objects"].append({"id": "tech_unit", "place": "lab", "at": [0, 5, 0], "parts": w["objects"][3]["parts"]})
        found = "\n".join(lint.problems(s, w, LINES + ["a", "b", "c"]))
        self.assertIn("line 2 and line 3 are the same picture", found)
        self.assertNotIn("line 4 and line 5", found)                      # a new place is a cut of its own
        self.assertIn("line 2 only lights up", found)
        self.assertIn("line 2 has no \"idea\"", found)
        self.assertIn("lines 1-3 all stay in lab", found)                 # owner, 2026-12-22: "way more locations"
        self.assertIn("\"highlight\" is used", "\n".join(lint.problems(s + [copy.deepcopy(extra)], w, LINES + list("abcd"))))
        self.assertIn("object tech_unit and character tech are the same thing twice", found)
        for x in s:
            x["camera"]["shot"] = "close"
        self.assertIn("only 0 of 5 shots are wide", "\n".join(lint.problems(s, w, LINES + ["a", "b", "c"])))

    def test_real_glowing_things_and_single_parts_are_fine(self):
        sun = {"id": "sun", "place": "lab", "at": [0, 6, 3], "float": True,
               "parts": [{"shape": "sphere", "size": [1.4] * 3, "finish": "glow"}, {"shape": "torus", "size": [1.9, 1.9, 0.1],
                                                                                   "finish": "glow"}]}
        atoms = {"id": "air", "place": "lab", "at": [0, 6, 1], "float": True,
                 "parts": [{"shape": "sphere", "size": [0.07] * 3, "finish": "glow"}] * 6}
        rail = {"id": "rail", "place": "lab", "parts": [{"shape": "box", "size": [8, 0.5, 0.01], "at": [0, 0, 0.005]}]}
        self.assertFalse(lint.symbol(sun) or lint.symbol(atoms))
        self.assertTrue(lint.single(rail))
        self.assertFalse(lint.single(sun))

    def test_safe_fixes(self):
        w, s = world(), shots()
        w["objects"][3]["at"] = [2, 1, 0.9]                                 # the rack hovers
        s[0]["beats"] += [{"at": 0.5, "id": "rack", "do": "travel", "to": [0, 2, 0]},
                          {"at": 0.6, "id": "pylon", "do": "glow"}]          # the pylon isn't in the lab
        s[1]["camera"]["shot"] = "close"
        notes = lint.autofix(s, w)
        self.assertAlmostEqual(lint.bottom(w["objects"][3]), 0, places=3)
        self.assertEqual([b["do"] for b in s[0]["beats"] if b.get("id") == "rack"], ["stream", "highlight"])
        self.assertNotIn("pylon", [b.get("id") for b in s[0]["beats"]])
        self.assertEqual(s[1]["camera"]["shot"], "wide")
        self.assertTrue(any("set on it" in n for n in notes))


class Acting(unittest.TestCase):
    """Owner, 2026-12-19: the bot just pushed the fridge away; play it big (kick, stomp, hurl), within physics."""

    def _with(self, beat):
        s = shots()
        s[0]["beats"].append(beat)
        return s

    def test_a_polite_push_is_asked_to_be_dramatic(self):
        found = "\n".join(lint.problems(self._with({"at": 0.8, "who": "tech", "do": "push", "to": "rack"}), world(), LINES))
        self.assertIn("make the big moment dramatic", found)

    def test_a_kick_passes(self):
        found = "\n".join(lint.problems(self._with({"at": 0.8, "who": "tech", "do": "kick", "to": "rack"}), world(), LINES))
        self.assertNotIn("dramatic", found)
        self.assertNotIn("can't kick", found)

    def test_nobody_stomps_on_a_pylon(self):
        s = shots()
        s[1]["beats"].append({"at": 0.8, "who": "tech", "do": "stomp", "to": "pylon"})
        w = world()
        w["cast"][1]["place"] = "yard"
        self.assertIn("can't stomp pylon", "\n".join(lint.problems(s, w, LINES)))

    def test_the_words_people_use_map_to_the_actions(self):
        for word, verb in (("punt", "kick"), ("crush", "stomp"), ("jump_on", "stomp"), ("toss", "hurl"),
                           ("throw_out", "hurl")):
            self.assertEqual(film.SYNONYMS[word], verb)
        self.assertTrue({"kick", "stomp", "hurl"} <= film.CHARACTER_VERBS)
        self.assertTrue({"kick", "stomp", "hurl"} <= film.MOTION)

    def test_one_move_at_a_time_in_story_order(self):
        # owner, 2026-12-19: the robot headed for the socket, turned back to kick the fridge, and it all glitched
        s = shots()
        s[0]["beats"] += [{"at": 0.0, "who": "tech", "do": "walk_to", "to": "pylon"},
                          {"at": 0.3, "who": "tech", "do": "kick", "to": "rack"}]
        self.assertIn("heads for pylon and then kicks rack", "\n".join(lint.problems(s, world(), LINES)))
        s = shots()
        s[0]["beats"] += [{"at": 0.0, "who": "tech", "do": "kick", "to": "rack"},
                          {"at": 0.5, "who": "tech", "do": "walk_to", "to": "pylon"}]
        self.assertNotIn("heads for", "\n".join(lint.problems(s, world(), LINES)))

    def test_a_kicked_thing_doesnt_jitter_either(self):
        s = [{"n": 1, "beats": [{"at": 0.3, "who": "tech", "do": "kick", "to": "rack"},
                                {"at": 0.4, "id": "rack", "do": "shake"}]}]
        film.calm_shoves(s)
        self.assertEqual([b["do"] for b in s[0]["beats"]], ["kick"])


class Staging(unittest.TestCase):
    def building(self, oid, x):
        return {"id": oid, "place": "yard", "at": [x, 2.4, 0], "parts": [box([3.2, 2.2, 1.6])]}

    def test_things_entering_a_row_never_pass_through_each_other(self):
        objs = [self.building("dc_one", -4.4), self.building("dc_two", -0.9), self.building("dc_three", 2.6)]
        shots = [{"n": 1, "beats": [{"at": 0.0, "id": "dc_one", "do": "slide_in", "from": "left"},
                                    {"at": 0.1, "id": "dc_two", "do": "slide_in", "from": "left"},
                                    {"at": 0.2, "id": "dc_three", "do": "slide_in", "from": "left"}]}]
        film.clear_entrances(shots, objs)
        b = shots[0]["beats"]
        self.assertEqual((b[0]["do"], b[0]["from"]), ("slide_in", "left"))   # nothing to its left yet
        self.assertEqual(b[1].get("from"), "right")                          # dc_one blocks the left
        self.assertEqual(b[2].get("from"), "right")
        objs.append(self.building("substation", 7.0))                         # both sides taken: it drops in
        shots[0]["beats"] = [{"at": 0.0, "id": "dc_one", "do": "slide_in"},
                             {"at": 0.1, "id": "dc_three", "do": "slide_in", "from": "left"}]
        film.clear_entrances(shots, objs)
        self.assertEqual(shots[0]["beats"][1]["do"], "drop_in")

    def test_a_pushed_thing_doesnt_jitter(self):
        shots = [{"n": 5, "beats": [{"at": 0.35, "id": "fridge", "do": "wobble"},
                                    {"at": 0.55, "who": "bot", "do": "push", "to": "fridge"},
                                    {"at": 0.62, "id": "fridge", "do": "shake"},
                                    {"at": 0.8, "id": "socket", "do": "sparks"}]}]
        film.calm_shoves(shots)
        self.assertEqual([b["do"] for b in shots[0]["beats"]], ["push", "sparks"])


class Examples(unittest.TestCase):
    def test_every_example_passes_the_rules(self):
        for path in sorted(film_writer.EXAMPLES.glob("*.txt")):
            parsed = custom.parse(path.read_text(encoding="utf-8"))
            spoken = [b for b in parsed["beats"] if b.get("film")]
            self.assertEqual(lint.problems([b["film"] for b in spoken], parsed["film"], [b["say"] for b in spoken]), [],
                             path.stem)

    def test_a_short_never_sees_a_finished_film_of_its_own_topic(self):
        power = ["Every AI answer burns electricity in a data center.", "The power grid can't keep up.",
                 "So tech giants are buying nuclear reactors for their data centers."]
        self.assertNotIn("ai-power", [p.stem for p in film_writer.pick_examples("AI is running out of power", power)])
        self.assertEqual(len(film_writer.pick_examples("Why cats purr", ["A cat purrs.", "Its throat buzzes."])),
                         len(list(film_writer.EXAMPLES.glob("*.txt"))))


class FakeFilm:
    """The film writer's Gemini: `replies` in order (the film, then the repair)."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def __call__(self, prompt, **kw):
        self.prompts.append(prompt)
        return copy.deepcopy(self.replies.pop(0))


class FilmWriter(unittest.TestCase):
    def test_one_pass_like_the_example_then_one_repair(self):
        bad = {"shots": shots(), "world": world()}
        bad["world"]["objects"][3]["at"] = [2, 1, 1.5]                      # floats
        gem = FakeFilm(bad, {"fixes": []}, {"shots": shots(), "world": world()})
        got_shots, got_world, notes = film_writer.write(LINES, "Power", ask=gem)
        self.assertEqual(len(gem.prompts), 3)                               # film, storyboard review, repair
        self.assertIn("editor", gem.prompts[1])
        self.assertIn('"The rack is hungry."', gem.prompts[1])
        self.assertIn("EXAMPLE", gem.prompts[0])
        self.assertTrue(any(line in gem.prompts[0] for line in ("Every chatbot answer heats a server somewhere.",
                                                                "What if satellites just ate air instead?")))  # a film that worked
        self.assertIn("1. The rack is hungry.", gem.prompts[0])
        self.assertIn("OBJECT VERBS", gem.prompts[0])
        self.assertIn("rack floats", gem.prompts[2])                       # the repair names the problem
        self.assertEqual(lint.bottom(got_world["objects"][3]), 0)
        self.assertEqual(notes, [])

    def test_the_storyboard_review_redraws_a_line_that_leaves_things_unseen(self):
        """Owner, 2026-12-22: a pass that checks Gemini's storyboard against the line, word by word."""
        s, w = shots(), world()
        redrawn = [{"place": "yard", "idea": "the power truck drives up", "camera": {"shot": "wide", "on": ["truck"]},
                    "beats": [{"at": 0, "id": "truck", "do": "travel", "dir": "right"}]},
                   {"place": "yard", "idea": "a worker climbs into the truck", "camera": {"shot": "medium", "on": ["truck"]},
                    "beats": [{"at": 0, "who": "driver", "do": "get_in", "to": "truck"}]}]
        gem = FakeFilm({"fixes": [{"line": 2, "missing": ["drive"], "shots": redrawn}],
                        "cast": [{"id": "driver", "kind": "person", "place": "yard", "role": "truck driver"}]})
        film_writer.review(s, w, LINES, ask=gem)
        self.assertEqual(len(film.line_shots(s[1])), 2)
        self.assertEqual(film.line_shots(s[1])[1]["beats"][0]["do"], "get_in")
        self.assertIn("driver", [c["id"] for c in w["cast"]])
        self.assertEqual(s[0]["idea"], shots()[0]["idea"])                    # a good line is left alone
        self.assertEqual(film_writer.review(s, w, LINES, ask=FakeFilm()), ["storyboard review failed (IndexError)"])

    def test_a_failed_repair_still_gives_a_fixed_film(self):
        bad = {"shots": shots(), "world": world()}
        bad["world"]["objects"][3]["at"] = [2, 1, 1.5]
        gem = FakeFilm(bad, {"shots": [], "world": {}})
        _, got_world, notes = film_writer.write(LINES, "Power", ask=gem)
        self.assertAlmostEqual(lint.bottom(got_world["objects"][3]), 0, places=3)     # code set it down
        self.assertTrue(any("set on it" in n for n in notes))

    def test_an_empty_film_is_retried_later(self):
        with self.assertRaises(RuntimeError):
            film_writer.write(LINES, "Power", ask=FakeFilm({"shots": [], "world": {}}))

    def test_the_script_gets_the_owners_3d_format(self):
        script = {"title": "Power", "beats": [{"say": LINES[0], "note": "dry", "do": []},
                                              {"say": LINES[1], "note": "curious", "do": []},
                                              {"say": reel_writer.CTA, "note": "warm", "do": [], "cta": True}]}
        film_writer.add_film(script, ask=FakeFilm({"shots": shots(), "world": world()}))
        self.assertEqual([bool(b.get("film")) for b in script["beats"]], [True, True, False])
        self.assertEqual(script["film_world"]["objects"][0]["id"], "table")
        script.update(issues=[], words=9, est_seconds=4)
        back = custom.parse(reel_writer.as_readable(script))               # the file the owner gets reads back
        self.assertEqual(back["film"], script["film_world"])
        self.assertEqual(back["beats"][1]["film"], script["beats"][1]["film"])


class Detail(unittest.TestCase):
    def test_plain_models_are_rebuilt_by_a_focused_pass(self):
        w, s = world(), shots()
        w["objects"][3]["parts"] = w["objects"][3]["parts"][:1]                        # the rack: a bare box
        w["objects"][4]["parts"] = w["objects"][4]["parts"][:1]                        # the truck: a bare box
        w["objects"][5]["parts"] = w["objects"][5]["parts"][:2]
        s[0]["beats"].append({"at": 0.8, "id": "rack", "do": "fill", "part": "power_bar", "level": 1})
        self.assertIn("rack", [o["id"] for o in film_writer.plain(w)])
        rack = [dict(box([0.6, 1.0, 2.0]), name="cabinet"), dict(box([0.05, 0.02, 1.7]), name="power_bar"),
                dict(box([0.5, 0.02, 0.1], z=0.3), name="tray"), dict(box([0.2, 0.2, 0.05], z=2.0), name="fan")]
        truck = [dict(box([2.0, 1.0, 1.0]), name="body"), dict(box([0.4, 0.1, 0.4], z=0.2), name="wheel"),
                 dict(box([0.6, 1.0, 0.6], z=1.3), name="cab")]
        gem = FakeFilm({"objects": [{"id": "rack", "parts": rack}, {"id": "truck", "parts": truck[:1]},
                                    {"id": "pylon", "parts": truck}]})
        film_writer.detail(s, w, ask=gem)
        self.assertIn("power_bar", gem.prompts[0])                         # it's told the parts the beats need
        self.assertIn("REFERENCE MODELS", gem.prompts[0])
        by_id = {o["id"]: o for o in w["objects"]}
        self.assertEqual(len(by_id["rack"]["parts"]), 4)
        self.assertEqual(len(by_id["truck"]["parts"]), 1)                  # not more detailed: kept as it was
        self.assertEqual(film_writer.plain(world()), [])                    # a detailed film is left alone

    def test_labels_lose_dates_and_brackets(self):
        s, w = shots(), world()
        s[1]["beats"][1]["label"] = "+170% BY 2030"
        self.assertIn("carries a date", "\n".join(lint.problems(s, w, LINES)))
        lint.autofix(s, w)
        self.assertEqual(s[1]["beats"][1]["label"], "+170%")

    def test_3d_scripts_are_sized_for_geminis_slower_voice(self):
        self.assertEqual(reel_writer._pace(True), 2.0)
        self.assertLess(reel_writer._word_range(130, reel_writer._pace(True))[1],
                        reel_writer._word_range(130)[1])


class WriterFilmMode(unittest.TestCase):
    def test_the_lines_are_written_for_the_film_with_no_2d_stage(self):
        from tests.test_reel_writer import GOOD, SHEET, TOPIC, FakeGemini
        lines = [dict(b, do_json="[]") for b in GOOD]
        gem = FakeGemini(lines)
        out = reel_writer.write_short(TOPIC, SHEET, seconds=10, chat_json=gem, film=True)
        first = gem.prompts[0]
        self.assertIn("a camera can FILM in the real world", first)
        self.assertIn(reel_writer.INTRO_FILM, first)
        self.assertNotIn("STAGING:", first)
        self.assertNotIn("haul something out", first)
        self.assertIn("Speculative decoding can make generation 2-3 times faster.", first)   # the facts stay
        self.assertFalse(any("had no stage action" in i or "nothing happens on stage" in i or "nothing new on screen" in i
                             for i in out["issues"]), out["issues"])
        self.assertEqual(len(out["beats"]), len(GOOD))


if __name__ == "__main__":
    unittest.main()


class Scenery(unittest.TestCase):
    def test_outdoor_needs_scenery_and_plan_keeps_it(self):
        from video.three_d import lint, plan as film
        w = world()
        w["places"][1].pop("scenery")
        self.assertTrue(any("scenery" in p for p in lint.problems(shots(), w, LINES)))
        kept = film.check({"places": [{"id": "yard", "kind": "outdoor", "scenery": ["sea", "bogus", "hills"]}],
                           "objects": [], "sentences": [{"camera": {}, "beats": []}]}, 1)[0]["places"][0]["scenery"]
        self.assertEqual(kept, ["sea", "hills"])

    def test_labels_lose_dates_on_every_film(self):
        from video.three_d import plan as film
        s = [{"beats": [{"do": "highlight", "label": "UP TO 12% (2028)"}, {"do": "highlight", "label": "PEAK IN 2030"}]}]
        film.clean_labels(s)
        self.assertEqual([b["label"] for b in s[0]["beats"]], ["UP TO 12%", "PEAK"])
