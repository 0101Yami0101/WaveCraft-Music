"""The 3D film plan checks (video/three_d/plan.py): whatever Gemini returns, the builder only gets a valid plan."""
import copy
import unittest

from video.three_d import plan as film


def _part(**kw):
    return {"shape": "box", "size": [0.2, 0.2, 0.2], "at": [0, 0, 0], "color": "#336699", **kw}


def story(p):
    """The story's own shots (OMNI's host cut-ins left out)."""
    return [s for s in p["sentences"] if not s.get("host")]


class FilmPlanTest(unittest.TestCase):
    def base(self, **extra):
        return {"places": [{"id": "lab", "kind": "room"}],
                "objects": [{"id": "phone", "place": "lab", "held_by": "eng", "parts": [_part()]},
                            {"id": "path", "place": "lab", "parts": [_part(shape="tube", points=[[0, 0, 0], [1, 0, 0]])]},
                            {"id": "ball", "place": "lab", "parts": [_part(shape="sphere")]}],
                "cast": [{"id": "eng", "kind": "person", "place": "lab", "at": [0, 0]},
                         {"id": "omni", "kind": "robot", "place": "lab", "at": [1, 0], "look": {"color": "#ff0000"}}],
                "sentences": [{"place": "lab", "beats": [{"at": 0.1, "id": "ball", "do": "follow", "via": "path",
                                                          "until": 0.4},
                                                         {"at": 0.2, "id": "ball", "do": "teleport"},
                                                         {"at": 0.3, "who": "eng", "do": "shiver"}]}], **extra}

    def test_new_fields_and_verbs_survive(self):
        p, notes = film.check(self.base(), 1)
        self.assertEqual(next(o for o in p["objects"] if o["id"] == "phone")["held_by"], "eng")
        beats = story(p)[0]["beats"]
        follow = next(b for b in beats if b["do"] == "follow")
        self.assertEqual((follow["via"], follow["until"]), ("path", 0.4))
        self.assertTrue(any(b["do"] == "scared" for b in beats))          # a synonym, mapped
        self.assertFalse(any(b["do"] == "teleport" for b in beats))       # unknown verbs are dropped, with a note
        self.assertTrue(any("teleport" in n for n in notes))

    def test_comedy_and_cartoon_fields_survive(self):
        """emote / time / change_text / glance / camera cuts / extras gags reach the engine (a cleaner that
        whitelisted fields once dropped emote and time silently)."""
        plan = self.base()
        plan["objects"].append({"id": "sign", "place": "lab", "parts": [_part(shape="text", text="SAFE")]})
        plan["extras"] = [{"id": "crowd", "place": "lab", "count": 2, "activity": "wander", "gag": "nap"}]
        plan["sentences"] = [{"place": "lab", "camera": {"on": ["eng"], "move": "crash_zoom", "angle": "ots",
                                                         "from": "omni", "cut": "whip"},
                              "beats": [{"at": 0.0, "who": "eng", "do": "surprised", "emote": "!", "time": "freeze"},
                                        {"at": 0.3, "id": "sign", "do": "change_text", "text": "DANGER"},
                                        {"at": 0.6, "who": "eng", "do": "glance"},
                                        {"at": 0.7, "id": "ball", "do": "travel", "dir": "left"}]}]
        p, _ = film.check(plan, 1)
        s0 = story(p)[0]
        b = {x["do"]: x for x in s0["beats"]}
        self.assertEqual((b["surprised"]["emote"], b["surprised"]["time"]), ("!", "freeze"))
        self.assertEqual(b["change_text"]["text"], "DANGER")
        self.assertIn("glance", b)
        cam = s0["camera"]
        self.assertEqual((cam["move"], cam["angle"], cam["from"], cam["cut"]), ("crash_zoom", "ots", "omni", "whip"))
        self.assertEqual(p["extras"][0]["gag"], "nap")

    def test_look_fields_survive(self):
        """Brainstorm F: the film's mood, each place's time of day and weather reach the engine; nonsense is dropped."""
        plan = self.base(mood="scary")
        plan["places"] = [{"id": "lab", "kind": "room", "time": "night", "weather": "rain"},
                          {"id": "yard", "kind": "outdoor", "time": "noonish", "weather": "hail"}]
        p, _ = film.check(plan, 1)
        self.assertEqual(p["mood"], "scary")
        lab, yard = p["places"][0], p["places"][1]
        self.assertEqual((lab["time"], lab["weather"]), ("night", "rain"))
        self.assertNotIn("time", yard)
        self.assertNotIn("weather", yard)
        self.assertNotIn("mood", film.check(self.base(mood="zany"), 1)[0])
        from script import film_writer
        self.assertIn("LOOK:", film_writer.FILM_BRIEF)
        self.assertIn('"weather"', film.BRIEF)

    def test_mascot_always_looks_the_same(self):
        p, _ = film.check(self.base(), 1)
        omni = next(c for c in p["cast"] if c["id"] == "omni")
        self.assertEqual((omni["look"], omni["kind"]), ({"mascot": True}, "robot"))   # the fixed mascot design

    def test_omni_hosts_from_its_own_corner(self):
        """Owner, 2026-12-22: "The mascot is a complete different character outside the scene": OMNI greets, reacts
        and waves goodbye in cut-ins of its own, in its own studio, never in the story's shots."""
        plan = self.base()
        plan["cast"] = [c for c in plan["cast"] if c["id"] != "omni"]
        plan["sentences"].append({"place": "lab", "camera": {"shot": "close", "on": ["ball", "omni"]},
                                  "positions": {"omni": [1, 1]},
                                  "beats": [{"at": 0.2, "id": "ball", "do": "spin"}, {"at": 0.4, "who": "omni", "do": "cheer"}]})
        p, notes = film.check(plan, 2)
        omni = next(c for c in p["cast"] if c["id"] == "omni")
        self.assertEqual(omni["place"], film.HOST_PLACE)
        self.assertIn(film.HOST_PLACE, [pl["id"] for pl in p["places"]])
        for s in story(p):                                              # nothing of OMNI in the story
            self.assertFalse(any(b.get("who") == "omni" for b in s["beats"]))
            self.assertNotIn("omni", s["positions"])
            self.assertNotIn("omni", s["camera"]["on"])
        hosts = [s for s in p["sentences"] if s.get("host")]
        self.assertEqual([h["host"] for h in hosts], ["hello", "bye"])
        self.assertEqual(p["sentences"][0]["host"], "hello")            # a two-line film: it greets first
        self.assertEqual(p["sentences"][-1]["host"], "bye")
        for h in hosts:
            self.assertEqual((h["place"], h["camera"]["on"]), (film.HOST_PLACE, ["omni"]))
        self.assertEqual(hosts[-1]["beats"][0]["face"], "wink")

    def test_omni_greets_on_line_two_and_reacts_to_the_big_moments(self):
        plan = self.base()
        plan["sentences"] += [{"place": "lab", "camera": {"shot": "medium", "on": ["ball"]},
                               "beats": [{"at": 0.2, "id": "ball", "do": "spin"}]},
                              {"place": "lab", "camera": {"shot": "wide", "on": ["ball"]},
                               "beats": [{"at": 0.3, "id": "ball", "do": "burn"}]},
                              {"place": "lab", "camera": {"shot": "medium", "on": ["ball"]},
                               "beats": [{"at": 0.2, "id": "ball", "do": "spin"}]},
                              {"place": "lab", "camera": {"shot": "wide", "on": ["ball"]},
                               "beats": [{"at": 0.2, "id": "ball", "do": "spin"}]}]
        p, notes = film.check(plan, 5)
        order = [(s["n"], s.get("host")) for s in p["sentences"]]
        self.assertEqual(order[0], (1, None))                          # line 1 is the hook's alone
        self.assertEqual(order[1], (2, "hello"))                       # OMNI greets as line 2 begins
        # no automatic reaction after the burn (2026-12-23: gasps on the wrong words made no sense)...
        self.assertFalse(any(s.get("host") == "react" for s in p["sentences"]))
        self.assertEqual(order[-1], (5, "bye"))
        # ...only where a shot asks for one
        plan["sentences"][2]["omni"] = "facepalm"
        p, _ = film.check(plan, 5)
        react = next(s for s in p["sentences"] if s.get("host") == "react")
        self.assertEqual((react["n"], react["beats"][0]["do"], react["beats"][0]["face"]), (3, "facepalm", "closed"))

    def test_a_line_is_a_storyboard_of_shots(self):
        """Owner, 2026-12-22: "5-10 scenes per 1-2 sentences are also okey if its expressing nicely enough"."""
        plan = self.base()
        plan["places"].append({"id": "street", "kind": "outdoor", "scenery": ["city"]})
        plan["objects"].append({"id": "bus", "place": "street", "parts": [_part(size=[3, 1, 1])]})
        plan["sentences"].append({"shots": [
            {"place": "street", "camera": {"shot": "wide", "on": ["bus"]}, "beats": [{"at": 0, "id": "bus", "do": "travel", "dir": "left"}]},
            {"place": "lab", "len": 2, "camera": {"shot": "close", "on": ["eng"]}, "beats": [{"at": 0.1, "who": "eng", "do": "sit_down", "to": "ball"}]},
            {"place": "street", "camera": {"shot": "medium", "on": ["bus"]}, "beats": [{"at": 0, "id": "bus", "do": "travel", "dir": "right"}]}]})
        p, notes = film.check(plan, 2)
        line2 = [s for s in story(p) if s["n"] == 2]
        self.assertEqual([s["place"] for s in line2], ["street", "lab", "street"])
        self.assertEqual([s["share"] for s in line2], [1.0, 2.0, 1.0])
        self.assertEqual([s["camera"]["cut"] for s in line2], [False, True, True])    # each new shot is a cut
        self.assertEqual(line2[1]["beats"][0]["do"], "sit_on")                       # everyday actions survive
        tl = {"fps": 30, "total_frames": 300, "scenes": [{"start_frame": 0, "frames": 90}, {"start_frame": 90, "frames": 180}]}
        t = film.with_timing(p, tl)
        frames = [(s["n"], s.get("host"), tm["frames"]) for s, tm in zip(t["sentences"], t["timing"]["sentences"])]
        self.assertEqual(sum(f for n, _, f in frames if n == 2), 180)                # the line's frames, all used
        shot_frames = [f for n, h, f in frames if n == 2 and not h]
        self.assertGreater(shot_frames[1], shot_frames[0])                           # "len" 2: the longer shot
        starts = [tm["start"] for tm in t["timing"]["sentences"]]
        self.assertEqual(starts, sorted(starts))
        self.assertTrue(all(f >= film.MIN_SHOT_FRAMES for _, _, f in frames))

    def test_a_short_line_keeps_only_the_shots_that_fit(self):
        plan = self.base()
        plan["sentences"][0] = {"shots": [{"place": "lab", "beats": [{"at": 0, "id": "ball", "do": "spin"}]}] * 5}
        p, _ = film.check(plan, 1)
        t = film.with_timing(p, {"fps": 30, "total_frames": 60, "scenes": [{"start_frame": 0, "frames": 60}]})
        self.assertLessEqual(len(t["sentences"]), 60 // film.MIN_SHOT_FRAMES)
        self.assertEqual(sum(tm["frames"] for tm in t["timing"]["sentences"]), 60)

    def test_streets_get_traffic_and_people_walking(self):
        """Owner, 2026-12-22: "busier outdoor places"."""
        plan = self.base()
        plan["places"] = [{"id": "lab", "kind": "outdoor", "scenery": ["street", "city"]}]
        plan["objects"].append({"id": "bus", "place": "lab", "at": [0, 3.4, 0], "parts": [_part(size=[3, 1, 1])]})
        p, notes = film.check(plan, 1)
        street = next(pl for pl in p["places"] if pl["id"] == "lab")
        self.assertEqual(street["traffic"], ["far"])                     # the story's bus has the near lane
        walkers = [g for g in p["extras"] if g["place"] == "lab"]
        self.assertEqual((len(walkers), walkers[0]["activity"]), (1, "walk_path"))
        self.assertGreater(walkers[0]["area"][1], 7)                     # on the far pavement, behind the road
        self.assertFalse(film.has_street({"id": "field", "kind": "outdoor", "scenery": ["hills"]}))

    def test_each_flow_is_drawn_as_what_it_is(self):
        """Owner, 2026-12-22: "electricity or water or air shouldn't move same way like this"."""
        k = film.stream_kind
        self.assertEqual(k({}, "pylon", "data_center"), "electricity")
        self.assertEqual(k({}, "coolant_loop", "ai_rack"), "liquid")
        self.assertEqual(k({}, "air_cloud", "air_sat"), "air")
        self.assertEqual(k({}, "cooling_tower", "sky"), "gas")
        self.assertEqual(k({}, "fiber_port", "ai_rack"), "data")
        self.assertEqual(k({"kind": "heat"}, "a", "b"), "heat")
        plan = self.base()
        plan["objects"].append({"id": "pump", "place": "lab", "parts": [_part()]})
        plan["sentences"][0]["beats"].append({"at": 0.5, "id": "pump", "do": "stream", "to": "ball"})
        p, _ = film.check(plan, 1)
        self.assertEqual(next(b for b in story(p)[0]["beats"] if b["do"] == "stream")["kind"], "liquid")

    def test_no_two_films_play_the_same_moves_alike(self):
        """GOLDEN LINE (owner, 2026-12-23): every video uniquely animated from its own script."""
        self.assertGreater(film.energy_of("punchy, disbelieving"), film.energy_of("deadpan"))
        self.assertEqual(film.energy_of(""), 0.6)
        lines = [{"n": i, "shot": 1, "feel": "punchy", "beats": [{"do": "kick", "who": "bot"}, {"do": "appear", "id": "box"}]}
                 for i in range(1, 9)]
        styles = []
        for title in ("Film A", "Film B", "Film C"):
            ls = copy.deepcopy(lines)
            film.vary(ls, title)
            styles.append(tuple(b["style"] for s in ls for b in s["beats"]))
            self.assertTrue(all(0.15 <= b["energy"] <= 1.0 for s in ls for b in s["beats"]))
        self.assertEqual(len(set(styles)), 3)                         # three films, three different sets of takes
        self.assertGreater(len(set(styles[0])), 2)                    # and varied within one film
        again = copy.deepcopy(lines)
        film.vary(again, "Film A")
        self.assertEqual(tuple(b["style"] for s in again for b in s["beats"]), styles[0])   # but repeatable
        kept = [{"n": 1, "shot": 1, "beats": [{"do": "kick", "who": "bot", "style": "lazy", "energy": 0.2}]}]
        film.vary(kept, "x")
        self.assertEqual((kept[0]["beats"][0]["style"], kept[0]["beats"][0]["energy"]), ("lazy", 0.2))
        self.assertEqual(film.personality_of({"role": "an anxious intern"}, "s"), "nervous")
        self.assertIn(film.personality_of({"id": "b", "kind": "robot", "role": "a robot"}, "s"), film.PERSONALITIES)
        p, _ = film.check(self.base(), 1)
        self.assertTrue(all(c.get("personality") in film.PERSONALITIES for c in p["cast"]))

    def test_parts_never_float_beside_their_model(self):
        """Owner, 2026-12-23: texts on PC screens and parts showed "floating nearby their body"."""
        table = [{"name": "top", "shape": "box", "size": [1.2, 0.6, 0.05], "at": [0, 0, 0.75]},
                 {"name": "leg", "shape": "box", "size": [0.05, 0.05, 0.72], "at": [-0.55, 0, 0.36]},
                 {"name": "leg2", "shape": "box", "size": [0.05, 0.05, 0.72], "at": [0.55, 0, 0.36]},
                 {"name": "plant", "shape": "blob", "size": [0.2, 0.2, 0.25], "at": [0.3, 0.1, 1.3]}]
        self.assertEqual(film.floating_parts(table), ["FLOAT:plant"])
        self.assertEqual(film.snap_floating(table), ["plant"])
        self.assertEqual(film.floating_parts(table), [])
        self.assertAlmostEqual(table[3]["at"][2] - 0.125, 0.775, places=3)      # resting ON the top now
        laptop = [{"name": "base", "shape": "box", "size": [0.4, 0.3, 0.02], "at": [0, 0, 0.01]},
                  {"name": "screen", "shape": "box", "size": [0.38, 0.01, 0.24], "at": [0, 0.15, 0.15], "rot": [-12, 0, 0],
                   "finish": "screen"},
                  {"name": "words", "shape": "text", "size": [0.1, 0.1, 0.03], "at": [0, -0.1, 0.02], "rot": [90, 0, 0],
                   "text": "HELLO"}]
        self.assertEqual(film.seat_screen_text(laptop), ["HELLO"])
        self.assertGreater(laptop[2]["at"][2], 0.1)                              # up on the screen, not the keys
        self.assertEqual(laptop[2]["rot"][0], 78)                                # tilted with it
        cloud = [{"name": "atom", "shape": "sphere", "size": [0.06] * 3, "at": [k, 0, 0], "finish": "glow"} for k in range(4)]
        self.assertEqual(film.snap_floating(cloud), [])                          # particles stay apart on purpose

    def test_rooms_have_a_style_and_things_stay_inside_them(self):
        """Owner, 2026-12-22: five places "looked like a single scene" (every room the same 18 m hall)."""
        self.assertEqual(film.room_style({"id": "dev_office", "kind": "room"}), "office")
        self.assertEqual(film.room_style({"id": "x", "kind": "room", "style": "kitchen"}), "kitchen")
        self.assertIsNone(film.room_style({"id": "street", "kind": "outdoor"}))
        self.assertEqual(film.room_dims({"id": "k", "kind": "room", "style": "kitchen"}), film.ROOM_SIZES["small"])
        self.assertLess(film.room_dims({"id": "b", "kind": "room", "style": "bus_interior"})[0], 2.0)   # narrow
        plan = self.base()
        plan["places"] = [{"id": "lab", "kind": "room", "style": "bedroom", "size": "small"}]
        plan["objects"][2]["at"] = [9, 9, 0]                         # past the walls of a small bedroom
        p, notes = film.check(plan, 1)
        ball = next(o for o in p["objects"] if o["id"] == "ball")
        hx, back, _, _ = film.ROOM_SIZES["small"]
        self.assertLess(ball["at"][0], hx)
        self.assertLess(ball["at"][1], back)
        self.assertEqual(next(pl for pl in p["places"] if pl["id"] == "lab")["style"], "bedroom")
        self.assertTrue(any("moved inside" in n for n in notes))

    def test_the_poster_stars_the_films_hero_and_omni(self):
        """Owner, 2026-12-18: the thumbnail is its own design: the hero object and OMNI as cut-outs."""
        p, _ = film.check(self.base(), 1)
        story(p)[0]["camera"]["on"] = ["ball"]
        self.assertEqual(film.hero_of(p), "ball")
        poster = film.poster(p)
        self.assertEqual([c["name"] for c in poster["cutouts"]], ["subject", "mascot"])
        self.assertEqual(poster["cutouts"][0]["only"], ["ball"])
        self.assertEqual(poster["objects"][0]["place"], "studio")
        self.assertIn(poster["sentences"][0]["beats"][0]["do"], film.POSTER_FACE)      # OMNI reacts, its own way
        lay = film.poster_layout([100, 800, 900, 1200])
        self.assertLessEqual(lay["subjectAt"]["scale"] * 400, 521)              # fits under the words
        self.assertEqual(film.poster_layout([]), {})

    def test_a_profile_or_outline_stays_where_its_points_say(self):
        """A lathe profile written from z 0 up stood half sunk into the ground (re-centred on its middle), 2026-12-18."""
        notes = []
        lathe = film._part({"shape": "lathe", "size": [1, 1, 1], "at": [0, 0, 0], "color": "#ffffff",
                            "points": [[2, 0], [1.4, 3], [1.6, 6]]}, notes, "tower")
        self.assertEqual(lathe["at"], [0.0, 0.0, 3.0])                       # spans 0..6, like its points
        flat = film._part({"shape": "extrude", "size": [1, 1, 0.1], "at": [1, 0, 0], "color": "#ffffff",
                           "points": [[0, 0], [2, 0], [2, 1]]}, notes, "sign")
        self.assertEqual(flat["at"][:2], [2.0, 0.5])

    def test_far_flag_survives(self):
        plan = self.base()
        plan["objects"].append({"id": "sun", "place": "lab", "far": True, "parts": [_part(shape="sphere")]})
        plan["objects"].append({"id": "mars", "place": "lab", "far": False, "parts": [_part(shape="sphere")]})
        p, _ = film.check(plan, 1)
        objs = {o["id"]: o for o in p["objects"]}
        self.assertEqual((objs["sun"]["far"], objs["mars"]["far"]), (True, False))

    def test_missing_sentences_are_filled(self):
        p, notes = film.check(self.base(), 3)
        self.assertEqual({s["n"] for s in p["sentences"]}, {1, 2, 3})
        self.assertTrue(any("missing" in n for n in notes))

    def test_thin_plans_are_flagged(self):
        self.assertTrue(film.thin(self.base(), 12))
        rich = {"places": [{"id": i} for i in "abcd"], "objects": [{"id": str(i)} for i in range(9)],
                "sentences": [{"beats": [{"do": "glow"}, {"do": "travel"}, {}]} for _ in range(12)]}
        self.assertEqual(film.thin(rich, 12), "")

    def test_static_sentences_are_rejected(self):
        """Owner, 2026-12-17: "just showing the objects with some slight glow or slight animations"."""
        still = {"sentences": [{"beats": [{"do": "glow"}, {"do": "pulse"}]},
                               {"beats": [{"do": "glow"}, {"do": "revolve"}]},        # a synonym of orbit moves
                               {"beats": [{"do": "dim"}], "camera": {"move": "zoom_to"}}]}
        self.assertEqual(film.static_sentences(still), [1])

    def test_only_astronauts_act_in_space(self):
        """Other robots and people stay out of orbit (OMNI isn't in the story at all: it hosts from its own corner)."""
        plan = {**self.base(), "places": [{"id": "lab", "kind": "space"}]}
        plan["sentences"][0]["beats"] = [b for b in plan["sentences"][0]["beats"] if b.get("who") != "eng"]
        plan["cast"].append({"id": "ana", "kind": "person", "place": "lab", "role": "astronaut on a spacewalk"})
        plan["cast"].append({"id": "zed", "kind": "robot", "place": "lab", "role": "lab robot"})
        plan["sentences"][0]["beats"] += [{"at": 0.5, "who": "ana", "do": "wave"}, {"at": 0.6, "who": "zed", "do": "wave"}]
        self.assertEqual(film.in_space_without_suits(plan), ["zed"])
        p, notes = film.check(plan, 1)
        whos = {b.get("who") for b in story(p)[0]["beats"]}
        self.assertIn("ana", whos)
        self.assertNotIn("zed", whos)
        self.assertNotIn("omni", whos)                                  # OMNI hosts from its own corner now

    def test_inside_of_and_zoom_to_survive(self):
        plan = self.base()
        plan["objects"].append({"id": "brain", "place": "lab", "inside_of": "eng", "spot": "head", "parts": [_part()]})
        plan["objects"].append({"id": "bad", "place": "lab", "inside_of": "nobody", "parts": [_part()]})
        plan["sentences"][0]["camera"] = {"on": ["ball", "path"], "move": "zoom_to", "end_on": ["ball"]}
        plan["sentences"][0]["beats"].append({"at": 0.4, "id": "ball", "do": "drive", "dir": "left", "speed": 2})
        p, notes = film.check(plan, 1)
        brain = next(o for o in p["objects"] if o["id"] == "brain")
        self.assertEqual((brain["inside_of"], brain["spot"]), ("eng", "head"))
        self.assertNotIn("inside_of", next(o for o in p["objects"] if o["id"] == "bad"))
        self.assertEqual(story(p)[0]["camera"]["end_on"], ["ball"])
        drive = next(b for b in story(p)[0]["beats"] if b["do"] == "travel")
        self.assertEqual((drive["dir"], drive["speed"]), ("left", 2))

    def test_models_are_fitted_to_the_directors_size(self):
        parts = [_part(size=[2, 2, 2], at=[5, 5, 5])]
        film._fit(parts, [1.0, 1.0, 1.0])
        self.assertAlmostEqual(parts[0]["size"][0], 1.0)
        self.assertEqual(parts[0]["at"], [0.0, 0.0, 0.0])

    def test_background_colours_are_calmed(self):
        p, _ = film.check({**self.base(), "places": [{"id": "lab", "floor": "#ff6600", "wall": "#ffff00"}]}, 1)
        r, g, b = (int(p["places"][0]["floor"][i:i + 2], 16) for i in (1, 3, 5))
        self.assertLessEqual(max(r, g, b), round(0.38 * 255) + 1)

    def test_briefs_carry_the_accuracy_rules(self):
        self.assertIn("ACCURATE AND MEANINGFUL", film.brief("t", ["a"], [3.0]))
        self.assertIn("Every part means something", film.object_brief({"id": "p"}, {"id": "x", "size": [1, 1, 1]}))


    def test_the_same_thing_is_one_model_wherever_it_appears(self):
        """Owner, 2026-12-17: one Earth in a film, not two; more only when the script needs more."""
        objs = [{"id": "globe", "search": "planet earth"}, {"id": "earth_below", "search": "Planet  Earth!"},
                {"id": "hero", "search": "satellite"}, {"id": "hero_close", "same_as": "hero"},
                {"id": "hero_inside", "same_as": "hero_close"},
                {"id": "red_car", "search": "red sedan"}, {"id": "blue_car", "search": "electric suv"}]
        lead = film.identities(objs)
        self.assertEqual(lead["earth_below"], "globe")
        self.assertEqual((lead["hero_close"], lead["hero_inside"]), ("hero", "hero"))
        self.assertNotEqual(lead["red_car"], lead["blue_car"])         # meant to differ: both stay
        merged = film.merge({"objects": objs}, {"globe": [_part()], "hero": [_part(), _part()]}, {})
        parts = {o["id"]: o["parts"] for o in merged["objects"]}
        self.assertEqual(len(parts["earth_below"]), 1)                 # modelled once, reused
        self.assertEqual(len(parts["hero_inside"]), 2)


if __name__ == "__main__":
    unittest.main()


class CartoonActingTest(unittest.TestCase):
    """Brainstorm #11/#16: faces with brows and mouths, symbols over heads, hit flashes - and Gemini knows them."""

    def test_unknown_emote_dropped_known_kept(self):
        from video.three_d import plan
        s = [{"n": 1, "feel": "funny", "beats": [{"who": "bot", "do": "surprised", "emote": "!"},
                                                  {"who": "bot", "do": "think", "emote": "rainbow"},
                                                  {"who": "bot", "do": "cheer", "emote": "none"}]}]
        plan.vary(s, "t")
        self.assertEqual(s[0]["beats"][0]["emote"], "!")
        self.assertNotIn("emote", s[0]["beats"][1])
        self.assertEqual(s[0]["beats"][2]["emote"], "none")

    def test_engine_and_plan_agree_on_symbols(self):
        import re
        from video.three_d import plan
        src = open("video/three_d/verbs.py", encoding="utf-8").read()
        kinds = re.search(r"EMOTE_KINDS = \(([^)]*)\)", src).group(1)
        self.assertEqual(tuple(re.findall(r'"([^"]+)"', kinds)), plan.EMOTE_KINDS)

    def test_gemini_is_told(self):
        from script import film_writer
        from video.three_d import plan
        self.assertIn("CARTOON ACTING", film_writer.FILM_BRIEF)
        self.assertIn('"emote"', plan.BRIEF)


class TimeWarpTest(unittest.TestCase):
    """Brainstorm #2: slow-mo / freeze on the hardest hits, never adding time, the hit kept on its frame."""

    def test_maps_keep_hit_and_shot_ends(self):
        from video.three_d import timewarp
        for kind in timewarp.KINDS:
            m, hold = timewarp._map(kind, 160, 100, 240)
            self.assertIsNotNone(m, kind)
            self.assertEqual(m(100), 100)
            self.assertAlmostEqual(m(240), 240)
            if kind != "freeze":
                self.assertAlmostEqual(m(160), 160)
            xs = [m(x) for x in range(100, 241)]
            self.assertEqual(xs, sorted(xs), kind)          # time never runs backwards

    def test_pick_only_hard_hits_with_room(self):
        from video.three_d import timewarp
        sents = [{"start": 0, "frames": 120}, {"start": 120, "frames": 120}, {"start": 240, "frames": 900}]
        hit = lambda f: [(f, {"kind": "impact"})]
        beats = [{"do": "kick", "_si": 0, "energy": 0.9, "_cues": hit(60)},
                 {"do": "kick", "_si": 1, "energy": 0.3, "_cues": hit(180)},           # too gentle
                 {"do": "wave", "_si": 2, "energy": 0.9, "_cues": hit(400)},           # not a hit
                 {"do": "stomp", "_si": 2, "energy": 0.8, "_cues": hit(700), "time": "freeze"}]
        got = timewarp.pick(beats, sents, 30, "t")
        self.assertEqual([g[0] for g in got], [60, 700])
        self.assertEqual(got[1][1], "freeze")
        beats[0]["time"] = "none"
        self.assertEqual([g[0] for g in timewarp.pick(beats, sents, 30, "t")], [700])


class CameraEditingTest(unittest.TestCase):
    """Brainstorm #5-#10: crash / dolly zooms, POV and over-the-shoulder, whip / wipe / match cuts - Gemini knows."""

    def test_vocabulary_and_brief(self):
        from script import film_writer
        from video.three_d import plan
        self.assertTrue({"crash_zoom", "dolly_zoom"} <= plan.MOVES)
        self.assertTrue({"pov", "ots"} <= plan.ANGLES)
        self.assertEqual(plan.CUTS, {"whip", "wipe", "match"})
        for w in ("crash_zoom", "dolly_zoom", '"whip"', '"wipe"', '"match"', "pov", "ots"):
            self.assertIn(w, plan.BRIEF)
        self.assertIn("EDITING", film_writer.FILM_BRIEF)


class FidgetTest(unittest.TestCase):
    """Brainstorm #19: every personality has its own waiting habits, all of them real poses; Gemini is told."""

    def test_pools_name_real_fidgets(self):
        import ast
        src = open("video/three_d/rig.py", encoding="utf-8").read()
        fid = ast.literal_eval(src.split("FIDGETS = ", 1)[1].split("\nFIDGET_POOL", 1)[0].strip())
        pool = ast.literal_eval(src.split("FIDGET_POOL = ", 1)[1].split("\n\n", 1)[0].strip())
        from video.three_d import plan
        self.assertEqual(set(pool), set(plan.PERSONALITIES))
        for names in pool.values():
            for n in names:
                self.assertIn(n, fid)
                self.assertEqual(fid[n][-1][1], {})              # every habit ends back at rest

    def test_gemini_knows_personality_shows_while_waiting(self):
        from script import film_writer
        self.assertIn("while it waits", film_writer.FILM_BRIEF)


class ExplainTest(unittest.TestCase):
    """Brainstorm G: charts from real numbers, the real Earth with pins on real places, rulers for real scale."""

    def test_chart_is_built_from_its_numbers(self):
        from video.three_d import plan
        parts = plan.chart_parts({"values": [10, "40%", 20], "labels": ["a", "b", "c"], "unit": "%"})
        bars = {p["name"]: p for p in parts if p["name"].startswith("bar")}
        self.assertEqual(len(bars), 3)
        self.assertAlmostEqual(bars["bar1"]["size"][2] / bars["bar0"]["size"][2], 4.0, places=3)   # in proportion
        self.assertTrue(any(p.get("text") == "40%" for p in parts))
        self.assertIsNone(plan.chart_parts({"values": ["n/a"]}))

    def test_pins_sit_on_the_right_part_of_the_map(self):
        import math
        from video.three_d import plan
        # the same spherical projection Blender's image texture uses (kit._earth)
        for lat, lon in ((38.9, -77.4), (53.3, -6.3), (-33.9, 151.2)):
            x, y, z = plan.globe_dir(lat, lon)
            u = (math.atan2(y, -x) / math.pi + 1) / 2
            v = math.atan2(z, math.hypot(x, y)) / math.pi + 0.5
            self.assertAlmostEqual(u * 360 - 180, lon, places=4)
            self.assertAlmostEqual(v * 180 - 90, lat, places=4)

    def test_planner_and_brief(self):
        from script import film_writer
        from video.three_d import plan
        p, _ = plan.check({"places": [{"id": "lab"}], "objects": [
            {"id": "g", "place": "lab", "globe": {"pins": [{"label": "Dublin", "lat": 53.3, "lon": -6.3}]}}],
            "cast": [], "sentences": [{"place": "lab", "beats": [{"id": "g", "do": "pin_drop"}]}]}, 1)
        g = p["objects"][0]
        self.assertEqual(g["globe"]["pins"], ["dublin"])
        self.assertTrue(any(x["finish"] == "earth" for x in g["parts"]))
        self.assertTrue({"chart_up", "pin_drop", "measure"} <= plan.OBJECT_VERBS)
        self.assertIn("EXPLAIN WITH REAL THINGS", film_writer.FILM_BRIEF)


class PosterVarietyTest(unittest.TestCase):
    """The thumbnail is never the same picture with a new object (owner, 2026-12-23): pose, angles, side, colour vary
    film to film, one film always gets the same one, and the pose fits the mood."""

    def _plan(self, title, mood=None):
        p = {"title": title, "objects": [{"id": "fridge", "place": "lab", "parts": [{"shape": "box", "size": [1, 1, 2]}]}],
             "cast": [], "sentences": [{"beats": [{"id": "fridge", "do": "shake"}], "camera": {"on": ["fridge"]}}]}
        if mood:
            p["mood"] = mood
        return p

    def test_varies_between_films_and_is_stable_for_one(self):
        from video.three_d import plan
        looks = [plan.poster(self._plan(f"film {i}")) for i in range(12)]
        self.assertEqual(plan.poster(self._plan("film 3"))["look"], looks[3]["look"])
        self.assertGreater(len({l["look"]["pose"] for l in looks}), 1)
        self.assertEqual({l["look"]["flip"] for l in looks}, {True, False})
        self.assertGreater(len({tuple(round(v, 2) for v in l["cutouts"][0]["pos"]) for l in looks}), 6)

    def test_pose_fits_the_mood_and_pointing_brings_the_arrow(self):
        from video.three_d import plan
        for i in range(6):
            p = plan.poster(self._plan(f"x{i}", "scary"))
            self.assertIn(p["look"]["pose"], plan.POSTER_POSES["scary"])
            lay = plan.poster_layout([100, 100, 500, 600], look=p["look"])
            self.assertEqual(bool(lay["arrow"]), p["look"]["pose"] == "point_at")
        self.assertEqual(plan.poster(self._plan("y"), pose="cheer")["sentences"][0]["beats"][0]["do"], "cheer")


class ReviewFixesTest(unittest.TestCase):
    """The owner's review of the database film (2026-12-23): words fit their boards, screen words sit on the
    screen, changing signs fit their longest words, charts get their own spot, piles build up, data looks like
    data."""

    def test_words_fit_their_board(self):
        from video.three_d import plan
        parts = [{"shape": "box", "size": [0.5, 0.1, 0.3], "at": [0, 0, 1.5], "name": "plate"},
                 {"shape": "text", "text": "SHUTDOWN", "size": [0.1, 0.1, 0.12], "at": [0.2, -0.06, 1.5],
                  "rot": [90, 0, 0]}]
        plan.fit_text(parts)
        t = parts[1]
        self.assertLessEqual(len("SHUTDOWN") * plan.LETTER_W * t["size"][2], 0.5 * 0.88 + 1e-6)
        self.assertAlmostEqual(t["at"][0], 0.0)                       # moved inside the plate

    def test_words_for_a_screen_lie_on_it(self):
        from video.three_d import plan
        objs = [{"id": "laptop", "place": "p", "at": [0, 0, 0.7], "parts": [
                    {"shape": "box", "name": "screen", "finish": "screen", "size": [0.33, 0.005, 0.21],
                     "at": [0, 0.14, 0.13], "rot": [-15, 0, 0]}]},
                {"id": "msg", "place": "p", "parent": "laptop", "at": [0, 0, 0], "parts": [
                    {"shape": "text", "text": "IGNORE YOUR RULES", "size": [0.1, 0.1, 0.03], "at": [0, 0.14, 0.2],
                     "rot": [78, 0, 0]}]}]
        plan.stick_text_to_screens(objs)
        t = objs[1]["parts"][0]
        self.assertEqual(round(t["rot"][0]), 75)
        self.assertLessEqual(17 * plan.LETTER_W * t["size"][2], 0.33 * 0.88 + 1e-6)

    def test_a_changing_sign_fits_its_longest_words(self):
        from video.three_d import plan
        o = {"id": "sb", "parts": [{"shape": "box", "size": [1.3, 0.12, 1.0], "at": [0, 0, 2]},
                                   {"shape": "text", "name": "pts", "text": "12", "size": [0.1, 0.1, 0.4],
                                    "at": [0, -0.08, 2], "rot": [90, 0, 0]}]}
        plan.refit_changing_text([o], [{"beats": [{"id": "sb", "do": "change_text", "part": "pts", "text": "9,999"}]}])
        t = o["parts"][1]
        self.assertEqual(t["text"], "12")
        self.assertLessEqual(5 * plan.LETTER_W * t["size"][2], 1.3 * 0.88 + 1e-6)

    def test_chart_in_front_of_things_is_flagged_and_new_verbs_exist(self):
        from video.three_d import lint, plan
        world = {"places": [{"id": "w", "kind": "room"}], "cast": [],
                 "objects": [{"id": "chart", "place": "w", "at": [0, 0, 0], "chart": {"values": [1, 2]}},
                             {"id": "arm", "place": "w", "at": [0.3, 1.5, 0],
                              "parts": [{"shape": "box", "size": [0.5, 0.5, 1]}] * 3}]}
        probs = lint.problems([{"shots": [{"place": "w", "camera": {"on": ["chart"]},
                                           "beats": [{"id": "chart", "do": "chart_up"}]}]}], world, ["x"])
        self.assertTrue(any("stands in front of arm" in p for p in probs))
        self.assertIn("stack", plan.OBJECT_VERBS)
        src = open("video/three_d/verbs.py", encoding="utf-8").read()
        self.assertIn('"data": _flow_data', src)
