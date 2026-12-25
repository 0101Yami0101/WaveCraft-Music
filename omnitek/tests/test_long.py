import unittest
from unittest import mock

from script import film_writer, long_film, long_writer

from tests.test_episodes import SHEET                         # a real fact sheet
TOPIC = {"title": "The satellite that eats air"}


class FakeWriter:
    """Answers the outline, then each chapter, then any repair."""

    def __init__(self, chapters=4, invented=False):
        self.prompts = []
        self.n = chapters
        self.invented = invented

    def __call__(self, prompt, **kw):
        self.prompts.append(prompt)
        if prompt.startswith("You plan a"):
            return {"title": "The Satellite That Eats Air", "logline": "A tiny satellite learns to breathe.",
                    "cast": [{"id": "engineer", "role": "builds it"}],
                    "chapters": [{"title": f"Part {i}", "job": f"job {i}", "ends_on": "a cliffhanger"}
                                 for i in range(1, self.n + 1)]}
        if prompt.startswith("This chapter of an OmniteK video breaks"):
            return {"lines": [{"say": "It falls in a few weeks.", "facts": ["F1"]},
                              {"say": "So it learns to breathe.", "facts": ["F2"]}]}
        k = sum(1 for p in self.prompts if p.startswith("You write chapter"))
        say = "It falls 4000 metres every day." if self.invented and k == 1 else f"Chapter {k} starts here."
        return {"lines": [{"say": say, "note": "deadpan", "facts": ["F1"]},
                          {"say": "The engineer frowns at the screen.", "note": "worried"}]}


class LongWriter(unittest.TestCase):
    def test_a_story_in_chapters(self):
        gem = FakeWriter(chapters=5)
        out = long_writer.write_long(TOPIC, SHEET, minutes=6, chat_json=gem)
        self.assertEqual(out["format"], "long")
        self.assertEqual(len(out["chapters"]), 5)
        self.assertTrue(all(c["beats"] for c in out["chapters"]))
        self.assertEqual(out["title"], "The Satellite That Eats Air")
        # each chapter knows the whole plan and how the last one ended
        third = [p for p in gem.prompts if p.startswith("You write chapter 3")][0]
        self.assertIn("Part 5", third)
        self.assertIn("Chapter 2 starts here.", third)
        self.assertIn("LAST chapter", [p for p in gem.prompts if p.startswith("You write chapter 5")][0])

    def test_too_few_chapters_is_refused(self):
        with self.assertRaises(RuntimeError):
            long_writer.write_long(TOPIC, SHEET, chat_json=FakeWriter(chapters=2))

    def test_invented_numbers_get_one_repair(self):
        gem = FakeWriter(invented=True)
        out = long_writer.write_long(TOPIC, SHEET, chat_json=gem)
        self.assertTrue(any(p.startswith("This chapter of an OmniteK video breaks") for p in gem.prompts))
        self.assertNotIn("4000", " ".join(b["say"] for b in out["chapters"][0]["beats"]))

    def test_readable_lists_chapters(self):
        out = long_writer.write_long(TOPIC, SHEET, chat_json=FakeWriter())
        text = long_writer.as_readable(out)
        self.assertIn("CHAPTER 1: Part 1", text)
        self.assertIn("CHAPTER 4: Part 4", text)


class LongFilm(unittest.TestCase):
    def test_each_chapter_is_filmed_with_the_cast_before_it(self):
        prompts = []

        def ask(prompt, **kw):
            prompts.append(prompt)
            n = len(prompts)
            return {"lines": [{"shots": [{"place": "lab", "idea": "x", "beats": []}]}] * 2,
                    "world": {"places": [{"id": "lab", "kind": "room", "style": "lab"}],
                              "objects": [{"id": "sat", "place": "lab"}],
                              "cast": [{"id": f"engineer{n}", "kind": "person", "look": {"hair": "#000"}}]}}
        script = long_writer.write_long(TOPIC, SHEET, chat_json=FakeWriter(chapters=4))
        checks = []

        def repair(s, w, l, a=None, checks_=None, **kw):
            checks.append((kw.get("checks") or checks_, len(l)))
            return s, w, []
        with mock.patch.object(film_writer, "review", return_value=[]), \
                mock.patch.object(film_writer, "repair", side_effect=repair):
            long_film.add_films(script, ask=ask)
        self.assertEqual(len(prompts), 4)
        # every chapter is checked as a wide frame; only the last one is held to the closing-question rule
        self.assertEqual([c for c, _ in checks], [{"frame": "wide", "closing": False}] * 3 + [{"frame": "wide", "closing": True}])
        self.assertIn("does NOT end the video", prompts[0])
        self.assertNotIn("does NOT end the video", prompts[3])
        # the closing subscribe line isn't sent to be filmed: it's OMNI's goodbye
        last = script["chapters"][-1]["beats"]
        self.assertTrue(last[-1].get("cta"))
        self.assertEqual(checks[-1][1], len(last) - 1)
        self.assertNotIn("film", last[-1])
        self.assertNotIn("CONTINUITY", prompts[0])
        self.assertIn('"engineer1"', prompts[1])                 # chapter 2 is told who chapter 1 had
        self.assertIn('"engineer2"', prompts[2])
        self.assertIn("ONE CHAPTER OF A LONGER WIDESCREEN VIDEO", prompts[0])
        for ch in script["chapters"]:
            self.assertIn("film_world", ch)
            self.assertTrue(all("film" in b for b in ch["beats"] if not b.get("cta")))


class LongScript(unittest.TestCase):
    def test_the_video_ends_on_the_comment_and_subscribe_line(self):
        from script.reel_writer import CTA
        out = long_writer.write_long(TOPIC, SHEET, chat_json=FakeWriter())
        self.assertEqual(out["chapters"][-1]["beats"][-1]["say"], CTA)
        self.assertTrue(all(not b.get("cta") for c in out["chapters"][:-1] for b in c["beats"]))

    def test_a_chapter_far_too_short_is_sent_back_for_more(self):
        lines = [{"say": "Short line here.", "note": "", "facts": []}]
        self.assertTrue(any("needs about 150" in p for p in long_writer.problems(lines, SHEET, per=150)))
        self.assertEqual(long_writer.problems(lines, SHEET), [])            # no budget given: no length rule


class WideFrame(unittest.TestCase):
    def _film(self):
        world = {"places": [{"id": "lab", "kind": "room", "style": "lab"}],
                 "objects": [{"id": "desk", "place": "lab", "at": [-1.3, 0, 0],
                              "parts": [{"shape": "box", "size": [0.8, 0.6, 0.9], "at": [0, 0, 0.45]}]},
                             {"id": "rack", "place": "lab", "at": [1.3, 0, 0],
                              "parts": [{"shape": "box", "size": [0.8, 0.6, 0.9], "at": [0, 0, 0.45]}]}],
                 "cast": []}
        shot = {"place": "lab", "idea": "x", "camera": {"shot": "medium", "on": ["desk", "rack"]}, "beats": []}
        return [{"shots": [shot]}], world

    def test_a_wide_frame_holds_more_side_by_side(self):
        from video.three_d import lint
        shots, world = self._film()
        tall = [p for p in lint.problems(shots, world, ["one"]) if "side by side" in p]
        wide = [p for p in lint.problems(shots, world, ["one"], frame="wide") if "side by side" in p]
        self.assertTrue(tall)
        self.assertEqual(wide, [])

    def test_only_the_closing_chapter_needs_the_closing_wide_shot(self):
        from video.three_d import lint
        shots, world = self._film()
        self.assertTrue(any("closing question" in p for p in lint.problems(shots, world, ["one"])))
        self.assertFalse(any("closing question" in p for p in lint.problems(shots, world, ["one"], closing=False)))
        self.assertEqual(lint.autofix(shots, world, closing=False), [n for n in lint.autofix(*self._film())
                                                                    if "closing" not in n])


class HostInChapters(unittest.TestCase):
    def test_omni_says_hello_in_the_first_chapter_and_goodbye_in_the_last(self):
        from video.three_d import plan as film

        def segs():
            return [{"n": n, "beats": [{"who": "bot", "do": "walk"}], "positions": {}, "place": "lab",
                     "camera": {"on": ["bot"]}} for n in (1, 2, 3)]
        kinds = lambda out: [s.get("host") for s in out if s.get("host")]   # noqa: E731
        self.assertEqual(kinds(film.host_inserts(segs(), 3)[0]), ["hello", "bye"])          # a Short, as before
        self.assertEqual(kinds(film.host_inserts(segs(), 3, hello=True, bye=False)[0]), ["hello"])
        self.assertEqual(kinds(film.host_inserts(segs(), 3, hello=False, bye=False)[0]), [])
        self.assertEqual(kinds(film.host_inserts(segs(), 3, hello=False, bye=True)[0]), ["bye"])


class LongMetadata(unittest.TestCase):
    def _script(self):
        script = long_writer.write_long(TOPIC, SHEET, chat_json=FakeWriter())
        script["chapters"][-1]["beats"].insert(-1, {"say": "Would you take the fast draft?", "note": ""})
        return script

    def test_a_regular_video_with_chapters_and_the_question(self):
        from services import youtube
        meta = youtube.long_metadata(self._script(), [70.0, 95.5, 61.0, 3725.0])
        self.assertNotIn("#shorts", meta["title"].lower())
        self.assertNotIn("#Shorts", meta["description"])
        self.assertIn("Chapters:\n0:00 Part 1\n1:10 Part 2\n2:45 Part 3\n3:46 Part 4", meta["description"])
        self.assertIn("Would you take the fast draft? Tell me in the comments", meta["description"])
        self.assertNotIn("shorts", meta["tags"])

    def test_no_chapter_list_youtube_would_reject(self):
        from services import youtube
        meta = youtube.long_metadata(self._script(), [70.0, 5.0, 61.0, 40.0])     # one under 10 s
        self.assertNotIn("Chapters:", meta["description"])

    def test_the_shorts_metadata_is_unchanged(self):
        from services import youtube
        self.assertTrue(youtube.short_metadata({"title": "X", "beats": []})["title"].endswith("#Shorts"))


class WideThumb(unittest.TestCase):
    def test_hero_on_one_half_omni_on_the_other(self):
        from video.three_d import plan as film
        box, mbox = [300, 700, 800, 1300], [200, 900, 900, 1900]
        right = film.poster_layout_wide(box, mbox, look={"flip": False})
        left = film.poster_layout_wide(box, mbox, look={"flip": True})
        cx = lambda p, b: p["x"] + (b[0] + b[2]) / 2 * p["scale"]          # noqa: E731
        self.assertGreater(cx(right["subjectAt"], box), 640)                # the hero on the right half
        self.assertLess(cx(right["mascotAt"], mbox), 640)                   # OMNI under the words on the left
        self.assertLess(cx(left["subjectAt"], box), 640)
        self.assertGreater(cx(left["mascotAt"], mbox), 640)
        h = (box[3] - box[1]) * right["subjectAt"]["scale"]
        self.assertLessEqual(h, 561)                                        # it fits the frame's height
        self.assertEqual(film.poster_layout_wide([], mbox), {})

    def test_the_outline_gives_the_thumbnail_words(self):
        self.assertEqual(long_writer._thumb({"text": "Twice As Fast", "highlight": "fast"}, "x"),
                         {"text": "TWICE AS FAST", "highlight": "FAST"})
        self.assertEqual(long_writer._thumb(None, "How Speculative Decoding Works")["text"], "HOW SPECULATIVE DECODING")


class Chapters(unittest.TestCase):
    def test_a_chapter_is_a_script_the_film_pipeline_reads(self):
        from script import reel_writer
        script = long_writer.write_long(TOPIC, SHEET, chat_json=FakeWriter())
        for ch in script["chapters"]:
            ch["film_world"] = {"places": [], "objects": [], "cast": []}
            for b in ch["beats"]:
                b["film"] = {"shots": []}
        sub = long_film.chapter_script(script, 1)
        self.assertEqual(sub["chapter"], 2)
        self.assertEqual(sub["chapters"], 4)
        self.assertNotIn("thumb", sub)                            # no Shorts hook card on a chapter
        reel = reel_writer.as_reel_script(sub)                    # the voice render's own input
        self.assertEqual(len(reel["scenes"]), len(script["chapters"][1]["beats"]))
        sub["beats"][0]["say"] = "changed"
        self.assertNotEqual(script["chapters"][1]["beats"][0]["say"], "changed")   # a copy, not the long script


class ShortsUntouched(unittest.TestCase):
    def test_the_render_keeps_its_end_card_unless_asked(self):
        import inspect
        import modal_app
        src = inspect.getsource(modal_app.render_episode.get_raw_f())
        self.assertIn("outro if outro is not None else", src)   # Shorts pass no outro: the old end card rule

    def test_the_shorts_brief_has_no_long_notes(self):
        brief = film_writer.brief("T", ["One line."])
        self.assertNotIn("LONGER WIDESCREEN VIDEO", brief)
        self.assertNotIn("CONTINUITY", brief)


if __name__ == "__main__":
    unittest.main()


class StagingChecks(unittest.TestCase):
    """2026-12-25, the smart-glasses film: a judge behind a bench taller than his waist was filmed from behind, and a
    close-up on glasses on a display stand framed the stand. Both are checked for every film (mine and Gemini's)."""

    def _world(self, bench_h, stand_part):
        glasses = [{"name": "frame", "shape": "box", "size": [0.66, 0.06, 0.13], "at": [0, 0, 1.13]},
                   {"name": "lens", "shape": "cylinder", "size": [0.24, 0.24, 0.02], "at": [0, -0.03, 1.13]},
                   {"name": "arm", "shape": "box", "size": [0.03, 0.4, 0.04], "at": [0.3, 0.2, 1.15]}]
        if stand_part:
            glasses.insert(0, {"name": "stand", "shape": "box", "size": [0.34, 0.34, 0.9], "at": [0, 0, 0.45]})
        return {"places": [{"id": "court", "kind": "room", "style": "hall"}],
                "objects": [{"id": "bench", "place": "court", "at": [0, 2.5, 0], "parts": [
                                {"name": "front", "shape": "box", "size": [1.6, 0.1, bench_h], "at": [0, -0.3, bench_h / 2]},
                                {"name": "top", "shape": "box", "size": [1.7, 0.7, 0.05], "at": [0, 0, bench_h]},
                                {"name": "side", "shape": "box", "size": [0.1, 0.7, bench_h], "at": [0.8, 0, bench_h / 2]}]},
                            {"id": "glasses", "place": "court", "at": [-1.5, 1.6, 0], "parts": glasses}],
                "cast": [{"id": "judge", "kind": "person", "place": "court", "at": [0, 2.95]}]}

    def _shots(self):
        return [{"shots": [
            {"place": "court", "idea": "the judge knocks", "camera": {"shot": "close", "on": ["judge"]},
             "beats": [{"at": 0, "who": "judge", "do": "knock", "to": "bench"}], "positions": {"judge": [0, 2.95]}},
            {"place": "court", "idea": "the glasses", "camera": {"shot": "close", "on": ["glasses"]},
             "beats": [{"at": 0, "id": "glasses", "do": "spin"}]}]}]

    def test_working_behind_a_thing_above_the_waist(self):
        from video.three_d import lint
        tall = lint.problems(self._shots(), self._world(1.06, True), ["one"])
        low = lint.problems(self._shots(), self._world(0.8, True), ["one"])
        self.assertTrue(any("works at bench from behind it" in p for p in tall))
        self.assertFalse(any("works at bench from behind it" in p for p in low))

    def test_a_close_up_on_a_thing_on_a_tall_stand(self):
        from video.three_d import lint
        with_stand = lint.problems(self._shots(), self._world(0.8, True), ["one"])
        self.assertTrue(any("frames its stand" in p for p in with_stand))
        without = lint.problems(self._shots(), self._world(0.8, False), ["one"])
        self.assertFalse(any("frames its stand" in p for p in without))


class XrayCheck(unittest.TestCase):
    def test_xray_that_would_leave_only_specks_is_sent_back(self):
        from video.three_d import lint
        thin = {"id": "glasses", "place": "lab", "at": [0, 1.5, 0], "parts": [
            {"name": "frame", "shape": "box", "size": [0.66, 0.06, 0.13], "at": [0, 0, 0.9], "shell": True},
            {"name": "arm", "shape": "box", "size": [0.03, 0.46, 0.04], "at": [0.32, 0.25, 0.92], "shell": True},
            {"name": "chip", "shape": "box", "size": [0.02, 0.05, 0.02], "at": [0.32, 0.2, 0.92]}]}
        roomy = {"id": "phone", "place": "lab", "at": [1, 1.5, 0], "parts": [
            {"name": "case", "shape": "box", "size": [0.3, 0.1, 0.6], "at": [0, 0, 0.3], "shell": True},
            {"name": "battery", "shape": "box", "size": [0.25, 0.08, 0.3], "at": [0, 0, 0.3]},
            {"name": "board", "shape": "box", "size": [0.25, 0.02, 0.2], "at": [0, 0, 0.5]}]}
        world = {"places": [{"id": "lab", "kind": "room", "style": "lab"}], "objects": [thin, roomy], "cast": []}
        film = [{"shots": [{"place": "lab", "idea": "x", "camera": {"shot": "close", "on": ["glasses"]},
                            "beats": [{"at": 0, "id": "glasses", "do": "xray"}]},
                           {"place": "lab", "idea": "y", "camera": {"shot": "close", "on": ["phone"]},
                            "beats": [{"at": 0, "id": "phone", "do": "xray"}]}]}]
        found = [p for p in lint.problems(film, world, ["one"]) if "xray on" in p]
        self.assertEqual(len(found), 1)
        self.assertIn("xray on glasses", found[0])
