"""
Tests for video/motions.py (the action grammar) and what the stage does with it: verbs timed inside the sentence,
and the lasting changes (who holds what, fill levels, sizes, lids, broken things, transformed things, places).

    python -m unittest tests.test_motions -v
"""
import unittest

from video import motions, objects, stage


def run(*beats, aspect="portrait"):
    states, notes = stage.compile_beats([{"say": f"s{i}", "do": list(b)} for i, b in enumerate(beats)], aspect)
    return states, notes


MAN = {"add": "man", "kind": "character", "role": "human"}


class Grammar(unittest.TestCase):
    def test_clean_keeps_known_keys_in_range(self):
        m = motions.clean({"spin": "x", "turns": 99, "color": "javascript:alert(1)", "evil": 1, "at": 5}, "spin")
        self.assertEqual(m, {"type": "spin", "id": "x", "turns": 5, "at": 0.95})
        self.assertEqual(motions.clean({"grow": "x", "by": 9}, "grow")["by"], 3)
        self.assertEqual(motions.clean({"emit": "x"}, "emit")["stuff"], "sparks")
        self.assertEqual(motions.clean({"bubble": "x", "text": "one two three four five six"}, "bubble")["text"], "one two three four")
        self.assertEqual(motions.clean({"collide": "a", "with": "b", "color": "#00ffee"}, "collide")["with"], "b")

    def test_unset_verbs_play_one_after_another_inside_the_sentence(self):
        ms = motions.schedule([{"type": "hold", "id": "a"}, {"type": "pour", "id": "a"}, {"type": "spin", "id": "b"}])
        starts = [m["at"] for m in ms]
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(all(m["at"] + m["dur"] <= 1.0001 for m in ms))

    def test_the_writer_gets_every_verb(self):
        menu = stage.prompt_menu()
        for verb in motions.VERBS:
            self.assertIn(f'"{verb}"', menu)
        self.assertIn("backdrop", menu)


class Lasting(unittest.TestCase):
    def test_hold_pour_and_fill(self):
        states, _ = run([MAN, {"add": "pot", "thing": "teapot"}, {"add": "cup", "thing": "tea cup"}],
                        [{"hold": "pot", "by": "man"}, {"pour": "pot", "into": "cup", "stuff": "drops", "color": "#8a5a2b"}])
        actors = states[1]["actors"]
        self.assertEqual(actors["pot"]["held_by"], "man")
        self.assertEqual((actors["pot"]["x"], actors["pot"]["y"]), (actors["man"]["x"], actors["man"]["y"]))
        self.assertLess(actors["pot"]["w"], actors["man"]["h"])                  # small, in the hand
        self.assertEqual((actors["cup"]["fill"], actors["cup"]["fill_color"]), (0.6, "#8a5a2b"))
        self.assertEqual([m["type"] for m in states[1]["motions"]], ["hold", "pour"])

    def test_a_character_pours_what_it_holds_not_itself(self):
        states, _ = run([MAN, {"add": "pot", "thing": "teapot"}, {"add": "cup", "thing": "tea cup"}],
                        [{"hold": "pot", "by": "man"}, {"pour": "man", "into": "cup", "stuff": "drops"}])
        pour = [m for m in states[1]["motions"] if m["type"] == "pour"][0]
        self.assertEqual(pour["id"], "pot")                 # the teapot tips, the man doesn't

    def test_a_held_thing_takes_no_stage_slot_and_can_be_dropped_or_given(self):
        states, _ = run([MAN, {"add": "pal", "kind": "character", "role": "human"}, {"add": "box"}],
                        [{"hold": "box", "by": "man"}], [{"give": "box", "to": "pal"}], [{"drop": "box"}])
        self.assertEqual(states[2]["actors"]["box"]["held_by"], "pal")
        self.assertNotIn("held_by", states[3]["actors"]["box"])
        self.assertEqual(run([MAN, {"add": "box"}], [{"hold": "box", "by": "box"}])[1][0], "hold needs a character: {'hold': 'box', 'by': 'box'}")

    def test_what_someone_holds_leaves_and_comes_back_with_them(self):
        states, _ = run([MAN, {"add": "pot"}], [{"hold": "pot", "by": "man"}], [{"add": "a"}], [{"add": "b"}],
                        [{"add": "c"}], [{"set": "man", "mood": "happy"}])
        self.assertNotIn("man", states[4]["actors"])
        self.assertNotIn("pot", states[4]["actors"])                          # not left floating on its own
        self.assertEqual(states[5]["actors"]["man"]["mood"], "happy")

    def test_grow_open_transform_break(self):
        states, _ = run([{"add": "chest"}], [{"grow": "chest", "by": 2}, {"open": "chest"}],
                        [{"transform": "chest", "into": "gold coin"}], [{"break": "chest"}], [{"add": "z"}])
        self.assertGreater(states[1]["actors"]["chest"]["w"], states[0]["actors"]["chest"]["w"] * 1.8)
        self.assertTrue(states[1]["actors"]["chest"]["open"])
        self.assertEqual(states[2]["actors"]["chest"]["icon"], "obj:gold-coin|sparkles")
        self.assertIn("chest", states[3]["actors"])                              # breaks during its sentence...
        self.assertNotIn("chest", states[4]["actors"])                           # ...and is gone after it

    def test_a_motion_on_nothing_is_dropped_with_a_note(self):
        states, notes = run([MAN], [{"spin": "ghost"}])
        self.assertEqual(states[1]["motions"], [])
        self.assertTrue(any("spin needs a thing" in n for n in notes))

    def test_any_place_can_be_a_backdrop_and_is_drawn(self):
        states, _ = run([{"backdrop": "a cosy kitchen at night"}, {"add": "x"}], [{"backdrop": "lab"}])
        self.assertEqual(states[0]["set"], "scene:a-cosy-kitchen-at-night|lab")
        self.assertEqual(states[1]["set"], "lab")
        self.assertEqual(objects.needed_scenes([{"do": [{"backdrop": "a cosy kitchen at night"}, {"backdrop": "lab"}]}]),
                         ["a cosy kitchen at night"])


class Story(unittest.TestCase):
    """What made the first acted Short read wrong (owner, 2026-12-07)."""

    def test_the_solution_is_named_once(self):
        from script import reel_writer
        beats = [{"say": "Speculative decoding makes chatbots fast.", "do": []},
                 {"say": "Enter speculative decoding: a tiny draft model.", "do": []}]
        self.assertTrue(any("introduces" in f for f in reel_writer._story_problems(beats)))
        fine = [{"say": "Chatbots are slow.", "do": []}, {"say": "Enter speculative decoding.", "do": []}]
        self.assertEqual(reel_writer._story_problems(fine), [])

    def test_word_tiles_stay_the_example_text(self):
        from script import reel_writer
        beats = [{"say": "a", "do": [{"add": "w", "kind": "words", "words": ["The", "cat", "sat"]}]},
                 {"say": "b", "do": [{"set": "w", "words": ["The", "cat", "sat", "on"]}]},
                 {"say": "c.", "do": [{"set": "w", "words": ["Exact", "Match"]},
                                     {"send": "x", "from": "a", "to": "b", "words": ["zip", "zap"]}]}]
        found = [f for f in reel_writer._story_problems(beats) if "ASK THE VIEWER" not in f]
        self.assertEqual(len(found), 1)
        self.assertIn("Exact", found[0])

    def test_decorative_moves_are_rare_and_sentences_not_overloaded(self):
        from script import reel_writer
        beats = [{"say": str(i), "do": [{"spin": "a"}]} for i in range(3)] + \
                [{"say": "a full scene", "do": [{"hold": "a", "by": "b"}, {"pour": "a"}, {"glow": "a"}, {"emit": "a"}]},
                 {"say": "too much", "do": [{"glow": "a"}, {"emit": "a"}, {"scan": "a"}, {"grow": "a"}, {"fly": "a"},
                                            {"open": "a"}, {"fall": "a"}]}]
        found = reel_writer._story_problems(beats)
        self.assertTrue(any("3 decorative moves" in f for f in found))
        self.assertFalse(any("sentence 4" in f for f in found))                 # several actions for one sentence: fine
        self.assertTrue(any("sentence 5: 7 actions" in f for f in found))


class NewVerbs(unittest.TestCase):
    def test_real_stuff_is_drawn_and_builtins_are_kept(self):
        states, _ = run([{"add": "sat", "thing": "satellite"}],
                        [{"emit": "sat", "stuff": "wind"}, {"emit": "sat", "stuff": "xenon fuel droplets"}])
        stuff = [m["stuff"] for m in states[1]["motions"]]
        self.assertEqual(stuff[0], "air")                                       # an alias of a built-in
        self.assertTrue(stuff[1].startswith("obj:xenon-fuel-droplets|"))         # drawn for the story
        self.assertIn("xenon fuel droplets", objects.needed([{"do": [{"emit": "sat", "stuff": "xenon fuel droplets"}]}]))

    def test_orbit_launch_and_entrances(self):
        states, notes = run([{"add": "earth", "thing": "planet earth"}, {"add": "sat", "thing": "satellite", "enter": "left"}],
                            [{"orbit": "sat", "around": "earth", "turns": 2}, {"orbit": "sat"}], [{"launch": "sat"}], [{"add": "x"}])
        self.assertEqual(states[0]["actors"]["sat"]["enter"], "left")
        self.assertNotIn("enter", states[1]["actors"]["sat"])                  # only in the sentence it arrives
        self.assertEqual([m["type"] for m in states[1]["motions"]], ["orbit"])  # the orbit with nothing to circle: dropped
        self.assertTrue(any("orbit needs something" in n for n in notes))
        self.assertNotIn("sat", states[3]["actors"])                           # launched: gone


class OneMachine(unittest.TestCase):
    """Air into a satellite's intake, thrust out of its back: on the satellite, not on parts floating apart."""

    def test_absorb_and_a_jet_out_of_one_side(self):
        states, _ = run([{"add": "sat", "thing": "satellite with a front air scoop and a rear ion thruster"}],
                        [{"absorb": "sat", "stuff": "atmosphere", "side": "left"}, {"emit": "sat", "stuff": "light", "dir": "right"}])
        ms = states[1]["motions"]
        self.assertEqual((ms[0]["type"], ms[0]["stuff"], ms[0]["side"]), ("absorb", "air", "left"))
        self.assertEqual(ms[1]["dir"], "right")
        self.assertEqual(motions.clean({"absorb": "x", "side": "sideways"}, "absorb")["side"], "left")

    def test_parts_apart_from_their_machine_are_flagged(self):
        from script import reel_writer
        apart = [{"say": "a", "do": [{"add": "sat", "kind": "character", "thing": "satellite"}]},   # as the real scripts had it
                 {"say": "b", "do": [{"add": "th", "kind": "icon", "thing": "ion thruster"}, {"glow": "th"}]}]
        self.assertTrue(any("ONE thing" in f for f in reel_writer._story_problems(apart)))
        whole = [{"say": "a", "do": [{"add": "sat", "thing": "satellite with a rear ion thruster"}, {"glow": "sat"}]},
                 {"say": "b", "do": [{"add": "earth", "thing": "planet earth"}]}]
        self.assertFalse(any("ONE thing" in f for f in reel_writer._story_problems(whole)))

    def test_one_big_number_per_short(self):
        from script import reel_writer
        beats = [{"say": str(i), "do": [{"add": f"n{i}", "kind": "number", "value": str(i)}]} for i in range(2)]
        self.assertTrue(any("big numbers" in f for f in reel_writer._story_problems(beats)))
        self.assertFalse(any("big numbers" in f for f in reel_writer._story_problems(beats[:1])))


class FallsForcesAndEasing(unittest.TestCase):
    """Owner, 2026-12-08: a satellite "pulled down" snapped up first; forces need arrows; motions need fitting easing."""

    def test_a_fall_leaves_it_down_and_a_float_lifts_it_back(self):
        states, _ = run([{"add": "sat"}], [{"fall": "sat"}], [{"set": "sat", "label": "x"}], [{"fall": "sat"}],
                        [{"float": "sat"}])
        self.assertNotIn("sunk", states[0]["actors"]["sat"])
        self.assertTrue(states[1]["actors"]["sat"]["sunk"])
        self.assertTrue(states[2]["actors"]["sat"]["sunk"])                  # stays down in later sentences
        self.assertTrue(states[3]["motions"][0].get("again"))                # already down: only a bump
        self.assertFalse(states[4]["actors"]["sat"]["sunk"])                  # floated back up

    def test_a_force_is_an_arrow_with_a_direction_and_a_short_label(self):
        m = motions.clean({"force": "sat", "label": "atmospheric drag force", "dir": "DOWN"}, "force")
        self.assertEqual((m["dir"], m["label"]), ("down", "atmospheric drag"))
        self.assertEqual(motions.clean({"force": "sat"}, "force")["dir"], "down")
        self.assertIn("FORCES", motions.menu())

    def test_easing_is_kept_only_when_it_is_a_known_one(self):
        self.assertEqual(motions.clean({"grow": "x", "ease": "Elastic"}, "grow")["ease"], "elastic")
        self.assertNotIn("ease", motions.clean({"grow": "x", "ease": "wobbly"}, "grow"))
        self.assertIn('"ease"', motions.menu())


class NoPointlessSpins(unittest.TestCase):
    """Owner, 2026-12-09: explaining a thing got a 360 spin; a highlight is enough."""

    def test_only_sentences_about_turning_count(self):
        for s in ("The wheel spins faster.", "It rotates once a day.", "Flip it over.", "The drone turns around.",
                  "It goes round and round."):
            self.assertTrue(motions.says_turning(s), s)
        for s in ("This is the cloud server.", "It turns out the drag pulls it down.", "The engine turns air into thrust."):
            self.assertFalse(motions.says_turning(s), s)

    def test_a_spin_the_sentence_does_not_call_for_becomes_a_highlight(self):
        states, notes = stage.compile_beats([{"say": "This is the cloud server.", "do": [{"add": "srv"}, {"spin": "srv"}]},
                                             {"say": "The fan spins up.", "do": [{"spin": "srv"}]}], "portrait")
        self.assertEqual(states[0]["motions"], [])
        self.assertTrue(states[0]["actors"]["srv"]["hl"])
        self.assertEqual([m["type"] for m in states[1]["motions"]], ["spin"])
        self.assertTrue(any("became a highlight" in n for n in notes))


class Choreography(unittest.TestCase):
    """The rebuild's verbs describe contact and reaction, not just object arrival."""

    def test_timed_character_choreography_survives_compilation(self):
        states, notes = run(
            [{"add": "a", "kind": "character", "role": "robot"},
             {"add": "b", "kind": "character", "role": "robot"},
             {"add": "packet", "thing": "message packet"}],
            [{"walk": "a", "to": "b", "at": 0.0, "dur": 0.35},
             {"reach": "a", "to": "packet", "at": 0.25, "dur": 0.2},
             {"throw": "packet", "by": "a", "to": "b", "stuff": "bits", "at": 0.45, "dur": 0.4}])
        self.assertEqual(notes, [])
        self.assertEqual([m["type"] for m in states[1]["motions"]], ["walk", "reach", "throw"])
        self.assertEqual(states[1]["motions"][0]["at"], 0.0)
        self.assertGreater(states[1]["motions"][2]["dur"], 0)

    def test_merge_and_split_leave_visible_state_changes(self):
        states, notes = run(
            [{"add": "core", "thing": "core"}, {"add": "shell", "thing": "shell"}],
            [{"merge": "core", "with": "shell", "into": "shared core"}],
            [{"split": "core", "n": 4, "stuff": "bits"}])
        self.assertEqual(notes, [])
        self.assertTrue(states[1]["actors"]["core"]["icon"].startswith("obj:fused-core-and-shell"))
        self.assertEqual(states[2]["actors"]["core"]["n"], 4)


class ShortEndings(unittest.TestCase):
    def test_a_short_has_no_end_card_and_no_end_sting(self):
        from voice import sfx, timeline
        script = {"scenes": [{"id": "B1"}, {"id": "B2"}]}
        tl = timeline.build(script, {"B1": 2.0, "B2": 2.0}, lead_in=timeline.REEL_LEAD_IN, gap=timeline.REEL_GAP,
                            outro=timeline.SHORT_OUTRO, tail=timeline.SHORT_TAIL)
        self.assertEqual(tl["outro_frames"], 0)
        self.assertLess(tl["seconds"], 0.3 + 2 + 0.18 + 2 + 1.5)        # a short hold on the last picture, no end card
        self.assertNotIn("ding", [k for _, k in sfx.cues([], 30, outro_at=None)])


class TallScreen(unittest.TestCase):
    def test_three_things_on_a_phone_screen_are_arranged_to_stay_big(self):
        beats = [MAN, {"add": "pot"}, {"add": "cup"}]
        tall, _ = run(beats)
        one_row = stage.Stage("portrait")._arrange
        actors = tall[0]["actors"]
        self.assertGreater(len({a["y"] for a in actors.values()}), 1)           # not squeezed into one row
        width = max(a["x"] + a["w"] / 2 for a in actors.values()) - min(a["x"] - a["w"] / 2 for a in actors.values())
        self.assertLess(width, 1080 + 200)                                       # fits the phone's width
        self.assertGreater(tall[0]["camera"]["zoom"], 0.7)
        self.assertTrue(callable(one_row))


class Director(unittest.TestCase):
    BEATS = [{"say": "Satellites run out of fuel.", "note": "", "facts": [], "joke": False,
              "do": [{"add": "sat", "thing": "satellite"}, {"drain": "sat"}]},
             {"say": "So this one breathes air instead.", "note": "", "facts": [], "joke": False,
              "do": [{"add": "n", "kind": "number", "value": "400km"}]}]

    def test_a_better_staging_is_kept_with_its_picture(self):
        from script import director
        reply = {"beats": [{"n": 2, "picture": "Air streams into the satellite's scoop and it surges ahead.",
                            "do_json": '[{"emit": "sat", "stuff": "air"}, {"fly": "sat", "dir": "right", "at": 0.5}]'}]}
        out, note = director.direct([dict(b) for b in self.BEATS], "T", lambda p, **k: reply)
        self.assertEqual(out[1]["do"][1]["fly"], "sat")
        self.assertIn("scoop", out[1]["picture"])
        self.assertEqual(out[0]["do"], self.BEATS[0]["do"])                    # not restaged: kept
        self.assertIn("staged 1", note)

    def test_a_worse_or_broken_staging_is_refused(self):
        from script import director
        worse = {"beats": [{"n": 1, "picture": "", "do_json": '[{"add": "a"}, {"add": "b"}, {"add": "c"}]'}]}
        out, note = director.direct([dict(b) for b in self.BEATS], "T", lambda p, **k: worse)
        self.assertEqual(out[0]["do"], self.BEATS[0]["do"])
        self.assertIn("kept the writer", note)
        out, note = director.direct([dict(b) for b in self.BEATS], "T", lambda p, **k: 1 / 0)
        self.assertEqual(out, self.BEATS)


if __name__ == "__main__":
    unittest.main()
