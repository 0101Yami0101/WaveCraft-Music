"""
Tests for the continuous stage (video/stage.py): actions in, one full
stage state per beat out.

    python -m unittest tests.test_stage -v
"""
import unittest

from video import demo_reel, stage


def run(*beats):
    return stage.compile_beats([{"say": f"s{i}", "do": list(b)} for i, b in enumerate(beats)])


class Stage(unittest.TestCase):
    def test_things_carry_over_and_make_room(self):
        states, _ = run([{"add": "pc", "icon": "monitor"}], [{"add": "cloud"}])
        a1, a2 = states[0]["actors"], states[1]["actors"]
        self.assertEqual(a1["pc"]["x"], states[0]["camera"]["x"])          # alone: centred
        self.assertLess(a2["pc"]["x"], a2["cloud"]["x"])                   # still there, slid left for the newcomer
        self.assertEqual(a2["cloud"]["icon"], "obj:cloud|cloud")           # drawn from its label (no icons, 2026-12-10)

    def test_boxes_hold_children_and_grow(self):
        states, _ = run([{"add": "pc", "kind": "box"}, {"add": "gpu", "icon": "cpu", "in": "pc"}],
                        [{"add": "ram", "icon": "memory-stick", "in": "pc"}])
        one, two = states[0]["actors"], states[1]["actors"]
        self.assertGreater(two["pc"]["w"], one["pc"]["w"])
        for state in (one, two):
            box = state["pc"]
            for kid in [k for k in state if k != "pc"]:
                c = state[kid]
                self.assertTrue(box["x"] - box["w"] / 2 <= c["x"] - c["w"] / 2 and c["x"] + c["w"] / 2 <= box["x"] + box["w"] / 2)
                self.assertEqual(c["z"], 1)

    def test_remove_takes_children_and_links(self):
        states, _ = run([{"add": "pc", "kind": "box"}, {"add": "gpu", "in": "pc"}, {"add": "web"}, {"link": "gpu", "to": "web"}],
                        [{"remove": "pc"}])
        self.assertEqual(len(states[0]["links"]), 1)
        self.assertEqual(set(states[1]["actors"]), {"web"})
        self.assertEqual(states[1]["links"], [])

    def test_after_places_next_to(self):
        states, _ = run([{"add": "a"}, {"add": "c"}, {"add": "b", "after": "a"}])
        xs = {k: v["x"] for k, v in states[0]["actors"].items()}
        self.assertLess(xs["a"], xs["b"])
        self.assertLess(xs["b"], xs["c"])

    def test_pan_keeps_some_and_drops_the_rest_next_beat(self):
        states, _ = run([{"add": "a"}, {"add": "b"}], [{"pan": True, "keep": ["b"]}, {"add": "c"}], [])
        pan = states[1]
        self.assertIn("a", pan["actors"])                                  # still drawn while the camera pans away
        self.assertGreater(pan["actors"]["b"]["x"], stage.AREA_STEP)        # b travelled to the new area
        self.assertGreater(pan["camera"]["x"], stage.AREA_STEP)
        self.assertNotIn("a", states[2]["actors"])

    def test_no_link_to_things_left_behind_by_a_pan(self):
        states, _ = run([{"add": "a"}, {"add": "b"}, {"link": "a", "to": "b"}], [{"pan": True, "keep": ["b"]}])
        self.assertEqual(len(states[0]["links"]), 1)
        self.assertEqual(states[1]["links"], [])

    def test_focus_zooms_in_and_all_fits_everything(self):
        states, _ = run([{"add": "a"}, {"add": "b"}, {"add": "c"}], [{"focus": "c"}], [{"focus": "all"}])
        self.assertGreater(states[1]["camera"]["zoom"], states[2]["camera"]["zoom"])
        self.assertEqual(states[1]["camera"]["x"], states[1]["actors"]["c"]["x"])
        hosted, _ = run([{"add": "a"}, {"host": "talk"}, {"focus": "a"}])
        self.assertLess(hosted[0]["camera"]["x"], hosted[0]["actors"]["a"]["x"])     # focus leaves room for the host

    def test_host_moves_the_content_right(self):
        without, _ = run([{"add": "a"}])
        withhost, _ = run([{"add": "a"}, {"host": "point"}])
        self.assertLess(withhost[0]["camera"]["x"], without[0]["camera"]["x"])
        self.assertEqual(withhost[0]["host"], "point")

    def test_bad_actions_are_ignored_and_noted(self):
        states, notes = run([{"add": "a"}, {"link": "a", "to": "ghost"}, {"set": "a", "n": "lots"}, "junk", {"move": "a", "in": "a"}], [])
        self.assertEqual(states[0]["links"], [])
        self.assertTrue(any("ignored" in n for n in notes))
        self.assertTrue(any("no action" in n for n in notes))
        self.assertEqual(states[0]["actors"]["a"]["z"], 0)                 # "in" itself refused

    def test_highlight_and_caption_last_one_beat(self):
        states, _ = run([{"add": "a"}, {"highlight": "a"}, {"caption": "a very long caption that goes on"}], [{"set": "a", "label": "x"}])
        self.assertTrue(states[0]["actors"]["a"]["hl"])
        self.assertEqual(states[0]["caption"], "a very long caption that")
        self.assertFalse(states[1]["actors"]["a"]["hl"])
        self.assertIsNone(states[1]["caption"])

    def test_demo_compiles_cleanly(self):
        states, notes = stage.compile_beats(demo_reel.BEATS)
        self.assertEqual(len(states), len(demo_reel.BEATS))
        self.assertEqual(notes, [])
        pan = next(i for i, b in enumerate(demo_reel.BEATS) if any("pan" in a for a in b["do"]))
        self.assertIn("giant", states[pan]["actors"])        # the big robot rides along through the pan
        self.assertNotIn("reply", states[pan + 1]["actors"])  # ...the rest stays behind


class Drama(unittest.TestCase):
    def test_fx_last_one_beat_and_need_a_real_target(self):
        states, _ = run([{"add": "a"}, {"slam": "a"}, {"stamp": "a", "mark": "no"}, {"burst": "ghost"}, {"bigtext": "way faster now ok"}],
                        [{"set": "a", "label": "b"}])
        self.assertEqual(states[0]["fx"], [{"type": "slam", "id": "a"}, {"type": "stamp", "id": "a", "mark": "no"}])
        self.assertEqual(states[0]["bigtext"], "WAY FASTER NOW")
        self.assertEqual((states[1]["fx"], states[1]["bigtext"]), ([], None))

    def test_mood_persists_until_changed(self):
        states, _ = run([{"mood": "danger"}, {"add": "a"}], [{"add": "b"}], [{"mood": "success"}], [{"mood": "purple"}])
        self.assertEqual([s["mood"] for s in states], ["danger", "danger", "success", "success"])

    def test_characters_words_race_and_sizes(self):
        states, _ = run([{"add": "bot", "kind": "character", "role": "robot", "mood": "worried", "size": "big"},
                         {"add": "toks", "kind": "words", "words": ["The", "cat", "sat"]},
                         {"add": "race", "kind": "race", "lanes": [{"label": "one by one", "speed": 2}, {"label": "guess ahead", "speed": 99}]}],
                        [{"set": "bot", "mood": "happy", "pose": "celebrate"}])
        a = states[0]["actors"]
        self.assertEqual((a["bot"]["role"], a["bot"]["mood"]), ("robot", "worried"))
        self.assertGreater(a["bot"]["h"], 700)                                   # big
        self.assertEqual(a["toks"]["words"], ["The", "cat", "sat"])
        self.assertEqual([l["speed"] for l in a["race"]["lanes"]], [2.0, 10.0])  # capped
        self.assertEqual((states[1]["actors"]["bot"]["mood"], states[1]["actors"]["bot"]["pose"]), ("happy", "celebrate"))

    def test_neighbours_get_different_colours(self):
        states, _ = run([{"add": "a"}, {"add": "b"}, {"add": "c"}])
        self.assertEqual([states[0]["actors"][k]["tone"] for k in "abc"], [1, 2, 3])

    def test_characters_never_share_a_colour(self):
        things = [{"add": f"x{i}"} for i in range(5)]
        states, _ = run([{"add": "big", "kind": "character"}, *things, {"add": "small", "kind": "character"}])
        a = states[0]["actors"]
        self.assertEqual((a["big"]["tone"], a["small"]["tone"]), (0, 1))
        self.assertTrue(all(1 <= a[f"x{i}"]["tone"] <= 4 for i in range(5)))

    def test_background_sets(self):
        states, _ = run([{"add": "a"}], [{"backdrop": "city"}], [{"pan": True}], [{"pan": True, "backdrop": "space"}], [{"backdrop": "moon"}])
        self.assertEqual([s["set"] for s in states], ["circuit", "city", "datacenter", "space", "scene:moon|space"])
        self.assertEqual([s["area"] for s in states], [0, 0, 1, 2, 2])

    def test_things_sliced_by_the_frame_are_marked(self):
        states, _ = run([{"add": "a", "kind": "words", "words": ["alpha", "bravo", "charlie", "delta"]}, {"add": "b"},
                         {"add": "d", "kind": "box"}, {"add": "e", "in": "d"}],
                        [{"focus": "b"}], [{"focus": "all"}])
        self.assertFalse(any(a["cut"] for a in states[0]["actors"].values()))      # the "all" view fits everything
        focus = states[1]["actors"]
        self.assertFalse(focus["b"]["cut"])
        self.assertTrue(focus["a"]["cut"])                                         # the wide word row is half in view
        if focus["d"]["cut"]:
            self.assertTrue(focus["e"]["cut"])                                     # a sliced box takes its contents
        self.assertFalse(any(a["cut"] for a in states[2]["actors"].values()))

    def test_camera_leaves_room_for_captions_and_big_words(self):
        plain, _ = run([{"add": "a"}])
        cap, _ = run([{"add": "a"}, {"caption": "hello there"}])
        big, _ = run([{"add": "a"}, {"bigtext": "wow"}])
        self.assertGreater(cap[0]["camera"]["y"], plain[0]["camera"]["y"])        # content moves up
        self.assertLess(big[0]["camera"]["y"], plain[0]["camera"]["y"])           # content moves down

    def test_spotlight_points_the_camera_unless_a_focus_is_given(self):
        states, _ = run([{"add": "a"}, {"add": "b"}, {"add": "c"}], [{"spotlight": "c"}], [{"spotlight": "c"}, {"focus": "all"}])
        c = states[1]["actors"]["c"]
        self.assertEqual(states[1]["camera"]["x"], c["x"])
        self.assertGreater(states[1]["camera"]["zoom"], states[0]["camera"]["zoom"])
        self.assertEqual(states[2]["camera"], states[0]["camera"])

    def test_send_moves_something_between_two_things_for_one_beat(self):
        states, notes = run([{"add": "mem", "icon": "memory-stick"}, {"add": "bot", "kind": "character", "role": "robot"},
                             {"send": "brain", "from": "mem", "to": "bot", "style": "haul", "label": "the weights"}], [])
        act = states[0]["acts"][0]
        self.assertEqual((act["type"], act["from"], act["to"], act["style"], act["icon"]), ("send", "mem", "bot", "haul", "obj:the-weights|brain"))   # drawn, not an icon
        self.assertEqual(states[1]["acts"], [])                              # lasts one beat
        self.assertFalse([n for n in notes if "send" in n])

    def test_bad_sends_and_checks_are_noted_not_drawn(self):
        states, notes = run([{"add": "a"}, {"send": "x", "from": "a", "to": "nowhere"}, {"check": "a"},
                             {"send": "x", "from": "a", "to": "a", "style": "teleport"}])
        self.assertEqual(states[0]["acts"], [])
        self.assertEqual(len(notes), 3)

    def test_check_marks_every_word(self):
        states, _ = run([{"add": "g", "kind": "words", "words": ["mat", "and", "purred"]},
                         {"add": "bot", "kind": "character"}, {"check": "g", "marks": ["yes", "no"], "by": "bot"}])
        act = states[0]["acts"][0]
        self.assertEqual(act["marks"], ["yes", "no", "yes"])                 # missing marks default to "yes"
        self.assertEqual(act["by"], "bot")

    def test_props_and_new_moods_and_poses(self):
        states, _ = run([{"add": "bot", "kind": "character", "prop": "coffee", "mood": "smug", "pose": "facepalm"}],
                        [{"set": "bot", "prop": "none", "mood": "strained", "pose": "pull"}], [{"set": "bot", "prop": "lightsaber"}])
        a0, a1, a2 = (s["actors"]["bot"] for s in states)
        self.assertEqual((a0["prop"], a0["mood"], a0["pose"]), ("coffee", "smug", "facepalm"))
        self.assertNotIn("prop", a1)
        self.assertEqual((a1["mood"], a1["pose"]), ("strained", "pull"))
        self.assertNotIn("prop", a2)                                          # unknown props are ignored

    def test_portrait_stacks_things_to_fit_a_tall_screen(self):
        beats = [[{"add": "bot", "kind": "character", "role": "robot", "size": "big"},
                  {"add": "w", "kind": "words", "words": ["The", "cat", "sat", "on", "the"]}]]
        wide, _ = run(*beats)
        tall, _ = stage.compile_beats([{"say": "s0", "do": beats[0]}], "portrait")
        a, b = tall[0]["actors"]["bot"], tall[0]["actors"]["w"]
        self.assertNotEqual(a["y"], b["y"])                                    # stacked, not side by side
        bot, w = wide[0]["actors"]["bot"], wide[0]["actors"]["w"]
        self.assertEqual(bot["y"] + bot["h"] / 2, w["y"] + w["h"] / 2)          # side by side, standing on one floor
        self.assertFalse(any(x.get("cut") for x in tall[0]["actors"].values()))

    def test_link_speed(self):
        states, _ = run([{"add": "a"}, {"add": "b"}, {"link": "a", "to": "b", "speed": "fast"}, {"link": "b", "to": "a", "speed": "warp"}])
        self.assertEqual(sorted(l["speed"] for l in states[0]["links"]), ["fast", "normal"])

    def test_talking_characters_get_a_visible_connection_when_planner_is_sparse(self):
        states, _ = run([{"add": "a", "kind": "character", "role": "robot"},
                         {"add": "b", "kind": "character", "role": "robot"}],
                        [{"mood": "calm"}])
        # The sentence helper is intentionally generic; the test's first beat is named s0, so use a direct
        # compile call with a talking sentence to exercise it.
        states, _ = stage.compile_beats([{"say": "the robots communicate", "do": [
            {"add": "a", "kind": "character", "role": "robot"},
            {"add": "b", "kind": "character", "role": "robot"}]},
            {"say": "they communicate", "do": [{"mood": "calm"}]}], "portrait")
        self.assertEqual((states[0]["links"][0]["from"], states[0]["links"][0]["to"]), ("a", "b"))
        self.assertEqual(states[0]["motions"][0]["type"], "emit")


class Effects(unittest.TestCase):
    def test_cues_follow_the_beats(self):
        from voice import sfx
        states, _ = stage.compile_beats([{"say": "a", "do": [{"add": "x"}, {"add": "y"}]},
                                         {"say": "b", "do": [{"pan": True}, {"add": "z"}, {"stamp": "z", "mark": "no"}]}])
        beats = [{"start_frame": 0, "state": states[0]}, {"start_frame": 90, "state": states[1]}]
        cues = sfx.cues(beats, 30)
        kinds = [k for _, k in cues]
        # the opening's two things are already popping at frame 0 (one pop sound for both); the next sentence's one
        self.assertEqual(kinds.count("pop"), 2)
        self.assertIn("whoosh", kinds)
        self.assertIn("buzz", kinds)
        self.assertEqual(cues[0], (0.0, "pop"))
        self.assertIn((round((90 + 4) / 30, 3), "pop"), cues)                 # later sentences: 4 frames in, as before

    def test_sends_and_checks_have_sounds_at_the_right_moments(self):
        from voice import sfx
        state = {"actors": {}, "camera": {"x": 0, "y": 0, "zoom": 1}, "fx": [],
                 "acts": [{"type": "send", "style": "haul", "from": "a", "to": "b"},
                          {"type": "check", "id": "w", "marks": ["yes", "no"]}]}
        cues = sfx.cues([{"start_frame": 0, "frames": 100, "state": state}], 30)
        start, arrive = sfx.send_timing("haul", 100)
        self.assertIn((round(start / 30, 3), "whoosh"), cues)
        self.assertIn((round(arrive / 30, 3), "impact"), cues)
        self.assertIn((round((sfx.CHECK_START + sfx.CHECK_STEP) / 30, 3), "buzz"), cues)

    def test_end_card_gets_a_whoosh_and_a_ding(self):
        from voice import sfx
        cues = sfx.cues([], 30, outro_at=40.0)
        self.assertEqual(cues, [(40.0, "whoosh"), (40.45, "ding")])

    def test_track_is_a_wav_of_the_right_length(self):
        import io
        import wave
        from voice import sfx
        data = sfx.track([(0.1, "pop"), (0.5, "impact"), (1.9, "ding"), (5.0, "whoosh")], 2.0)
        with wave.open(io.BytesIO(data)) as w:
            self.assertEqual((w.getframerate(), w.getnchannels()), (sfx.RATE, 1))
            self.assertAlmostEqual(w.getnframes() / sfx.RATE, 2.0, places=2)


class Narration(unittest.TestCase):
    def test_voice_and_tone_are_settings(self):
        import tempfile
        from unittest import mock
        import config
        from services import settings
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DATA_DIR", tmp),                 mock.patch.dict("os.environ", {}, clear=False):
            self.assertEqual((settings.get("voice"), settings.get("tone")), ("gemini", "deadpan"))   # Mad Scientist, 2026-12-09
            self.assertEqual(settings.set_value("voice", "Aiden"), "aiden")
            with self.assertRaises(ValueError):
                settings.set_value("voice", "morgan freeman")

    def test_each_line_gets_its_delivery_note(self):
        from voice import qwen
        lines = [{"id": "B1", "text": "a", "note": "Wry."}, {"id": "B2", "text": "b"}]
        kind, speaker, feelings = qwen.plan(lines, "ryan", "sarcastic")
        self.assertEqual((kind, speaker), ("custom", "Ryan"))
        self.assertEqual(feelings, ["Wry", qwen.TONES["sarcastic"]["default_note"]])
        self.assertEqual(qwen.direction(["Wry"], "ryan", "sarcastic", "custom"), f"{qwen.STEADY} Wry")
        two = qwen.direction(["Wry", "Wry", "Annoyed"], "ryan", "sarcastic", "custom")
        self.assertTrue(two.endswith("Sentence by sentence: Wry; then Annoyed"))       # one take, several feelings
        self.assertTrue(qwen.direction(["Wry"], "designed", "sarcastic", "design").startswith(qwen.SARCASTIC_PERSONA))

    def test_directions_keep_the_feeling_and_drop_voice_descriptions(self):
        from voice import qwen
        self.assertEqual(qwen.clean_note("Low and conspiratorial, leaning in; land 'absolutely nothing' flat."), "conspiratorial")
        self.assertEqual(qwen.clean_note("Wry and amused, with a little chuckle on the last two words."), "Wry and amused")
        self.assertEqual(qwen.clean_note("Whispered."), "")
        self.assertEqual(qwen.clean_note("Satisfied, a bit mean."), "Satisfied, a bit mean")    # feelings untouched
        for b in __import__("video.demo_reel", fromlist=["BEATS"]).BEATS:                     # the demo is already clean
            self.assertEqual(qwen.clean_note(b["note"]), b["note"].rstrip("."))

    def test_lines_are_voiced_a_few_at_a_time(self):
        from voice import qwen
        self.assertEqual(qwen.chunk_lines(["one two"] * 7, most=3), [[0, 1, 2], [3, 4, 5], [6]])
        long = " ".join(["word"] * 40)
        self.assertEqual(qwen.chunk_lines([long, long, "short"], words=45), [[0], [1, 2]])

    def test_staccato_runs_are_voiced_on_their_own(self):
        from voice import qwen
        segs = qwen.segments(["Here's the deal. It writes one word at a time. The. Cat. Sat. On. The. Riveting stuff.", "Next line."])
        self.assertEqual([(s["line"], s["text"], s["alone"]) for s in segs], [
            (0, "Here's the deal. It writes one word at a time.", False),
            (0, "The. Cat. Sat. On. The.", True),
            (0, "Riveting stuff.", False),
            (1, "Next line.", False)])
        self.assertEqual(qwen.chunk_segments(segs), [[0], [1], [2, 3]])      # the staccato run gets its own take
        self.assertEqual([s["alone"] for s in qwen.segments(["Every. Single. Day."])], [True])
        self.assertEqual([s["alone"] for s in qwen.segments(["No. Way."])], [False])     # two words isn't a run

    def test_takes_are_cut_where_the_words_were_heard_not_at_any_pause(self):
        from voice import qwen
        heard = [("Here's", 0.0, 0.3), ("the", 0.3, 0.4), ("deal.", 0.4, 0.7), ("It", 1.0, 1.1), ("writes", 1.1, 1.4),
                 ("one", 1.4, 1.6), ("word", 1.6, 1.8), ("at", 1.8, 1.9), ("a", 1.9, 2.0), ("time.", 2.0, 2.4),
                 ("Congrats,", 3.0, 3.4), ("humanity!", 3.9, 4.4)]          # the comma pause is longer than the real break
        self.assertEqual(qwen.cut_times(heard, ["Here's the deal. It writes one word at a time.", "Congrats humanity!"]), [2.7])
        garbled = [("Something", 0.0, 1.0), ("else", 1.0, 2.0), ("entirely", 2.0, 3.0)]
        self.assertIsNone(qwen.cut_times(garbled, ["Here's the deal.", "Congrats humanity!"]))   # not trusted

    def test_a_take_is_cut_at_the_pauses_nearest_each_sentence_end(self):
        from voice import qwen
        gaps = [(1.0, 0.15), (2.1, 0.40), (2.5, 0.12), (4.0, 0.30)]
        self.assertEqual(qwen.choose_splits(gaps, [2.0, 3.9]), [2.1, 4.0])
        self.assertEqual(qwen.choose_splits(gaps, [0.1, 0.2, 0.3]), [1.0, 2.1, 2.5])      # stays in order
        self.assertIsNone(qwen.choose_splits([(1.0, 0.2)], [1.0, 2.0]))                     # not enough pauses

    def test_speed_is_a_setting(self):
        import tempfile
        from unittest import mock
        import config
        from services import settings
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DATA_DIR", tmp):
            self.assertEqual(settings.get("voice_speed"), 100)
            with self.assertRaises(ValueError):
                settings.set_value("voice_speed", "300")

    def test_tempo_filter_chains_past_ffmpegs_limit(self):
        from voice import qwen
        self.assertEqual(qwen.tempo_filter(1.1), "atempo=1.1000")
        self.assertEqual(qwen.tempo_filter(3.0), "atempo=2.0,atempo=1.5000")
        self.assertEqual(qwen.faster(b"RIFF", 1.0), b"RIFF")          # no change: no ffmpeg call

    def test_slow_lines_are_lifted_to_the_typical_pace_and_fast_ones_left_alone(self):
        from unittest import mock
        from voice import qwen
        self.assertEqual(qwen.pace_factors([4.0, 2.0], 1.0), [1.0, 1.0])          # off by default (natural pace)
        mock.patch.object(qwen, "PACE_MAX", 1.35).start()
        self.addCleanup(mock.patch.stopall)
        factors = qwen.pace_factors([4.0, 4.0, 4.0, 2.0, 5.0], speed=1.15)
        self.assertEqual(factors[0], 1.15)                               # typical pace: just the global speed
        self.assertEqual(factors[4], 1.15)                               # faster than typical: never slowed down
        self.assertAlmostEqual(factors[3], round(1.15 * qwen.PACE_MAX, 3))   # a dragging whisper: lifted, capped
        self.assertAlmostEqual(qwen.pace_factors([4.0, 3.5, 4.0], 1.0)[1], round(4.0 * qwen.PACE_SLACK / 3.5, 3))
        self.assertEqual(qwen.pace_factors([]), [])

    def test_locked_voice_reference(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from voice import qwen
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(qwen, "REF_DIR", Path(tmp)):
            self.assertIsNone(qwen.locked_ref("ryan"))
            (Path(tmp) / "ryan.wav").write_bytes(b"RIFF")
            self.assertIsNone(qwen.locked_ref("ryan"))                       # needs its words too
            (Path(tmp) / "ryan.txt").write_text(" Hello there. ", encoding="utf-8")
            self.assertEqual(qwen.locked_ref("ryan"), (b"RIFF", "Hello there."))
        self.assertEqual(qwen.pick_take([6.1, 5.2, 7.4]), 0)                 # the median-length take

    def test_pitch_correction_only_for_real_outliers_and_capped(self):
        from voice import qwen
        self.assertAlmostEqual(qwen.semitones(220.0, 110.0), 12.0)
        self.assertEqual(qwen.semitones(0, 110.0), 0.0)                       # no pitch found: leave it
        self.assertEqual(qwen.pitch_fix(1.2), 0.0)                             # close enough
        self.assertEqual(qwen.pitch_fix(-5.0), -qwen.PITCH_MAX)                # capped
        self.assertEqual(qwen.best_take([0.71, 0.86, 0.80]), 1)

    def test_takes_are_chosen_for_the_voice_and_the_episodes_usual_pitch(self):
        from voice import qwen
        self.assertEqual(qwen.pitch_centre([110.0, 0.0, 120.0, 100.0]), 110.0)    # unvoiced takes ignored
        centre = 110.0
        on_pitch, off_pitch = qwen.take_score(0.98, 110.0, centre), qwen.take_score(0.99, 140.0, centre)
        self.assertGreater(on_pitch, off_pitch)                              # 4 semitones off loses to 1% less alike
        self.assertEqual(qwen.take_score(0.9, 0.0, centre), 0.9)

    def test_pitch_shift_filter_keeps_the_overall_speed(self):
        from voice import qwen
        self.assertEqual(qwen.shift_filter(24000, 0.0, 1.15), qwen.tempo_filter(1.15))
        f = qwen.shift_filter(24000, 12.0, 1.0)                                # an octave up: resample x2, tempo back /2
        self.assertTrue(f.startswith("asetrate=48000,aresample=24000,"))
        self.assertIn("atempo=0.5000", f)

    def test_voice_lock_is_a_setting(self):
        import tempfile
        from unittest import mock
        import config
        from services import settings
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DATA_DIR", tmp):
            self.assertEqual(settings.get("voice_lock"), "acted")
            self.assertEqual(settings.set_value("voice_lock", "clone"), "clone")

    def test_caption_timing_uses_the_scripts_spelling(self):
        from voice import qwen
        heard = [("Right", 0.1, 0.3), ("now,", 0.3, 0.5), ("a", 0.5, 0.6), ("30,000", 0.6, 1.2), ("dollar", 1.2, 1.5), ("chip.", 1.5, 1.9)]
        words = qwen.word_times(heard, "Right now, a thirty-thousand-dollar chip.")
        self.assertEqual([w for w, _, _ in words], ["Right", "now,", "a", "thirty-thousand-dollar", "chip."])
        self.assertEqual(words[3][1:], (0.6, 1.5))                             # misheard start: begins after "a"
        self.assertEqual([w for w, _, _ in qwen.word_times([], "two words")], ["two", "words"])   # nothing heard: spread

    def test_deadpan_keeps_the_feeling_but_calms_the_delivery(self):
        from voice import qwen
        self.assertEqual(qwen.calm_note("Excited reveal, then aggressive"), "quietly amused reveal, then flatly dismissive")
        self.assertEqual(qwen.calm_note("Dry and amused"), "Dry and amused")              # calm already: untouched
        d = qwen.direction(["Mock-dramatic, then flat"], "ryan", "deadpan", "custom")
        self.assertTrue(d.startswith(qwen.CALM) and d.endswith("mock-serious, then flat"))
        calm, jumpy = qwen.take_score(0.98, 110, 110, spread=1.0), qwen.take_score(0.99, 110, 110, spread=3.0)
        self.assertGreater(calm, jumpy)                                                 # the steadier take wins

    def test_each_feeling_picks_a_mood_clip(self):
        from voice import qwen
        self.assertEqual(qwen.mood_for("deadpan, mildly unimpressed"), "unimpressed")
        self.assertEqual(qwen.mood_for("quietly smug"), "smug")
        self.assertEqual(qwen.mood_for("mock-serious, then flat"), "mock_serious")
        self.assertEqual(qwen.mood_for("mildly surprised"), "surprised")
        self.assertEqual(qwen.mood_for("quietly amused"), "amused")
        self.assertEqual(qwen.mood_for("matter-of-fact"), "calm")             # nothing fits: the locked clip itself
        self.assertEqual(qwen.mood_for(qwen.calm_note("Excited reveal")), "amused")   # deadpan-calmed first

    def test_acted_lines_get_the_same_direction_as_their_mood_clip(self):
        from voice import qwen
        d = qwen.acting(qwen.VOICE_PERSONAS["british"], "amused")
        self.assertTrue(d.startswith(qwen.VOICE_PERSONAS["british"]))
        self.assertIn(qwen.MOODS["amused"][1], d)
        self.assertIn("acted", qwen.LOCKS)

    def test_laughs_are_caught_in_what_the_recogniser_heard(self):
        from voice import qwen
        line = "Nuke it. Flush that garbage."
        clean = [("Nuke", 0, .2), ("it.", .2, .4), ("Flush", .5, .7), ("that", .7, .8), ("garbage.", .8, 1.2)]
        self.assertFalse(qwen.laughs(clean, line))
        self.assertTrue(qwen.laughs(clean + [("Haha.", 1.3, 1.6)], line))
        self.assertTrue(qwen.laughs([("(laughs)", 0, .5)] + clean, line))
        self.assertFalse(qwen.laughs([("Ha!", 0, .2)], "Ha! Gotcha."))                 # the script says it: fine
        self.assertIn("Never laugh", qwen.acting(qwen.VOICE_PERSONAS["british"], "amused"))

    def test_jokes_never_go_out_calm(self):
        from voice import qwen
        self.assertEqual(qwen.line_mood("deadpan", joke=True), "unimpressed")     # a dry punchline: dry sarcasm
        self.assertEqual(qwen.line_mood("light", joke=True), "amused")
        self.assertEqual(qwen.line_mood("deadpan", joke=False), "calm")           # plain explaining stays calm
        self.assertEqual(qwen.line_mood("quietly smug", joke=True), "smug")       # a named feeling wins
        self.assertEqual(qwen.line_mood("mildly surprised", joke=False), "calm")  # no joke, no acting
        self.assertFalse(qwen.MOOD_SWAP)                                            # mood clips keep their own acting

    def test_mood_clips_are_read_from_the_voices_folder(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from voice import qwen
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(qwen, "REF_DIR", Path(tmp)):
            self.assertEqual(qwen.mood_refs("british"), {})
            folder = qwen.mood_dir("british")
            folder.mkdir()
            (folder / "smug.wav").write_bytes(b"RIFF")
            (folder / "smug.txt").write_text("Naturally.", encoding="utf-8")
            (folder / "amused.wav").write_bytes(b"RIFF")                       # no words: not usable
            self.assertEqual(qwen.mood_refs("british"), {"smug": (b"RIFF", "Naturally.")})

    def test_syllables(self):
        from voice import qwen
        self.assertEqual(qwen.syllables("The cat sat on the mat"), 6)
        self.assertEqual(qwen.syllables("Unresolved memory issues"), 8)
        self.assertGreater(qwen.syllables("a thirty-thousand-dollar typewriter"), qwen.syllables("a typewriter"))

    @unittest.skipUnless(__import__("importlib").util.find_spec("numpy"), "numpy is only in the cloud images")
    def test_a_take_splits_into_its_sentences(self):
        import numpy as np
        from voice import qwen
        sr = 1000
        speech = lambda s: np.sin(np.arange(int(s * sr))) * 0.5
        take = np.concatenate([speech(1.0), np.zeros(300), speech(2.0), np.zeros(250), speech(1.0)])
        pieces = qwen.split_take(take, sr, [1, 2, 1])
        self.assertEqual(len(pieces), 3)
        self.assertAlmostEqual(len(pieces[1]) / sr, 2.0 + 0.3 / 2 + 0.25 / 2, delta=0.1)
        self.assertIsNone(qwen.split_take(speech(4.0), sr, [1, 1]))                        # no pause: can't split

    @unittest.skipUnless(__import__("importlib").util.find_spec("numpy"), "numpy is only in the cloud images")
    def test_long_pauses_inside_a_line_are_cut(self):
        import numpy as np
        from voice import qwen
        sr = 1000
        line = np.concatenate([np.ones(300) * 0.5, np.zeros(1500), np.ones(300) * 0.5])
        self.assertLess(len(qwen.tighten(line, sr)), 300 + 300 + int(qwen.MAX_PAUSE * sr) + 60)

    @unittest.skipUnless(__import__("importlib").util.find_spec("numpy"), "numpy is only in the cloud images")
    def test_trim_cuts_dead_air_but_keeps_a_little(self):
        import numpy as np
        from voice import qwen
        sr = 1000
        line = np.concatenate([np.zeros(500), np.ones(300) * 0.5, np.zeros(700)])
        out = qwen.trim(line, sr)
        self.assertEqual(len(out), 300 + 2 * int(sr * qwen.EDGE_PAD))


if __name__ == "__main__":
    unittest.main()
