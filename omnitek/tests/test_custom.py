import tempfile
import unittest
from unittest import mock

from script import custom

PLAIN = """# Why Your Phone Knows Where You Are
Your phone knows where you are, even indoors. It listens for Wi-Fi signals around you.
[joke] Every router is basically gossiping about you.

- GPS gives the rough spot.
- Wi-Fi fixes the rest."""

EDITED = """My Title
~50 s, 40 words, 3 beats
Thumbnail: X (icon zap, robot shocked)

 1. First line I rewrote.
    feel: smug
    show: [{"add": "bot", "kind": "character", "role": "robot"}]
 2. [joke] Second line stays a joke.
    feel: amused
    show: not json
 3. Third line.
    feel: dry
    show: []

Issues for review:
- something"""


class Parse(unittest.TestCase):
    def test_plain_text_becomes_sentences(self):
        p = custom.parse(PLAIN)
        self.assertEqual(p["title"], "Why Your Phone Knows Where You Are")
        self.assertEqual([b["say"] for b in p["beats"]][:2], ["Your phone knows where you are, even indoors.",
                                                              "It listens for Wi-Fi signals around you."])
        self.assertTrue(p["beats"][2]["joke"])
        self.assertEqual(p["beats"][3]["say"], "GPS gives the rough spot.")              # bullet removed
        self.assertTrue(all(b["do"] == [] for b in p["beats"]))                         # staged later

    def test_the_bots_own_file_keeps_its_feel_and_staging(self):
        p = custom.parse(EDITED)
        self.assertEqual(p["title"], "My Title")
        self.assertEqual(len(p["beats"]), 3)
        self.assertEqual(p["beats"][0]["note"], "smug")
        self.assertEqual(p["beats"][0]["do"], [{"add": "bot", "kind": "character", "role": "robot"}])
        self.assertEqual(p["beats"][1]["do"], [])                                       # broken staging is redone
        self.assertTrue(p["beats"][1]["joke"])
        self.assertNotIn("something", " ".join(b["say"] for b in p["beats"]))           # review notes ignored

    def test_too_little_is_refused_with_a_hint(self):
        with self.assertRaises(ValueError):
            custom.parse("Just one line.")


    def test_details_above_or_below_the_narration(self):
        p = custom.parse("**Title:** My Phone Spies\nQuestion: Is yours on?\nMusic:\n\nOne is here. Two is here.\n"
                         "Music: the universal language.\nThree is here.\n\n#Wifi #Phones")
        self.assertEqual(p["details"], {"title": "My Phone Spies", "question": "Is yours on?", "hashtags": "#Wifi #Phones"})
        self.assertEqual([b["say"] for b in p["beats"]],
                         ["One is here.", "Two is here.", "Music: the universal language.", "Three is here."])

    def test_notepad_utf16_and_too_many_sentences(self):
        self.assertEqual(len(custom.parse(custom.decode(PLAIN.encode("utf-16")))["beats"]), 5)
        with self.assertRaisesRegex(ValueError, "at most 40"):
            custom.parse("Hello there.\n" * 41)


DETAILS = {"title": "Why Your Phone Never Gets Lost", "question": "Is your Wi-Fi on right now?", "hashtags": ["#WiFi", "#GPS"],
           "music": "playful", "series": "how-it-works",
           "thumb": {"text": "WIFI KNOWS", "highlight": "WIFI", "icon": "wifi", "mood": "shocked"}}
SHOW = [{"add": "bot", "kind": "character", "role": "robot"}]


def stage(beats, title, chat):
    return [dict(b, do=SHOW) for b in beats], ""


class Build(unittest.TestCase):
    def build(self, text, old=None, reply=DETAILS):
        calls = []

        def chat(prompt, **kw):
            calls.append(prompt)
            if reply is None:
                raise RuntimeError("busy")
            return dict(reply)
        return custom.build(text, "Fallback title", old, [], chat, stage), calls

    def test_gemini_makes_the_rest_and_never_touches_the_words(self):
        s, calls = self.build("Your phone knows. It listens. It tells everyone.")
        self.assertEqual([b["say"] for b in s["beats"]], ["Your phone knows.", "It listens.", "It tells everyone."])
        self.assertEqual((s["title"], s["question"], s["music"], s["series"]),
                         (DETAILS["title"], DETAILS["question"], "playful", "how-it-works"))
        self.assertEqual((s["hashtags"], s["yours"], len(calls)), (["#WiFi", "#GPS"], [], 1))

    def test_what_you_write_wins(self):
        s, _ = self.build("Title: My own title\nMusic: calm\nYour phone knows. It listens. It tells everyone.")
        self.assertEqual((s["title"], s["music"], s["question"]), ("My own title", "calm", DETAILS["question"]))
        self.assertEqual(sorted(s["yours"]), ["music", "title"])

    def test_the_bots_file_sent_back_changes_only_what_was_edited(self):
        from script import reel_writer
        old, _ = self.build("Your phone knows. It listens. It tells everyone.")
        text = reel_writer.as_readable(old)
        same, calls = self.build(text, old)
        self.assertEqual(calls, [])                                                     # nothing to ask Gemini
        for k in ("title", "question", "hashtags", "music", "thumb", "series", "beats", "yours"):
            self.assertEqual(same[k], old[k], k)
        edited = text.replace(DETAILS["title"], "A Better Title").replace(f"Question: {DETAILS['question']}\n", "")
        new, calls = self.build(edited, old, dict(DETAILS, question="Would you turn it off?"))
        self.assertEqual((new["title"], new["question"], new["yours"]), ("A Better Title", "Would you turn it off?", ["title"]))
        self.assertEqual(len(calls), 1)                                                 # the deleted line is made again

    def test_a_full_3d_script_needs_no_gemini_and_round_trips(self):
        """Owner, 2026-12-18: a manual script carrying its own 3D film skips Gemini (all but the voice)."""
        import json
        from script import reel_writer
        world = {"places": [{"id": "hall", "kind": "room"}],
                 "objects": [{"id": "rack", "place": "hall", "at": [0, 0, 0],
                              "parts": [{"shape": "box", "size": [0.6, 1.0, 2.0], "at": [0, 0, 1], "color": "#334155"}]}],
                 "cast": [{"id": "omni", "kind": "robot", "place": "hall", "at": [-1, -1]}]}
        shot = lambda do: json.dumps({"place": "hall", "camera": {"shot": "medium", "on": ["rack"]},
                                      "beats": [{"at": 0.2, "id": "rack", "do": do}]})
        text = "\n".join([
            "Title: Racks Run Hot", "Question: Would you work in a data hall?", "Hashtags: #AI #DataCenters",
            "Music: tense", "Thumbnail: RACKS RUN HOT", "Series: behind-the-headline", "",
            " 1. One AI rack pulls a hundred kilowatts.", "    feel: deadpan", f"    film: {shot('glow')}",
            " 2. [joke] That's a small neighbourhood in one box.", "    feel: amused", f"    film: {shot('shake')}",
            " 3. Would you work in a data hall?", "    feel: curious", f"    film: {shot('pulse')}",
            "", "Film:", json.dumps(world)])

        def no_gemini(*a, **k):
            raise AssertionError("Gemini was asked")
        s = custom.build(text, "Fallback", None, [], no_gemini, no_gemini)
        self.assertEqual(s["film_world"]["objects"][0]["id"], "rack")
        self.assertEqual(s["beats"][1]["film"]["beats"][0]["do"], "shake")
        self.assertEqual((s["series"], s["beats"][-1]["say"], s["beats"][-1].get("cta")),
                         ("behind-the-headline", reel_writer.CTA, True))        # the goodbye line, added once
        again = custom.build(reel_writer.as_readable(s), "Fallback", s, [], no_gemini, no_gemini)
        self.assertEqual([b["say"] for b in again["beats"]], [b["say"] for b in s["beats"]])
        self.assertEqual([b.get("film") for b in again["beats"]], [b.get("film") for b in s["beats"]])
        self.assertEqual(again["film_world"], s["film_world"])

    def test_a_broken_film_block_is_explained(self):
        with self.assertRaises(ValueError) as e:
            custom.parse("One. Two. Three.\nFilm:\n{broken")
        self.assertIn("Film:", str(e.exception))

    def test_a_new_narration_keeps_the_title_you_set_but_not_geminis(self):
        old, _ = self.build("Your phone knows. It listens. It tells everyone.")
        old.update(title="Set with /title", yours=["title"], question="Old one?")
        new, _ = self.build("Ships float. Steel sinks. Shape wins.", old)
        self.assertEqual((new["title"], new["question"]), ("Set with /title", DETAILS["question"]))

    def test_gemini_busy_still_gives_a_usable_script_with_a_note(self):
        s, _ = self.build("Your phone knows. It listens. It tells everyone.", reply=None)
        self.assertEqual(s["title"], "Fallback title")
        self.assertTrue(s["thumb"]["text"])
        self.assertTrue(any("Gemini didn't make" in i for i in s["issues"]))

    def test_a_bad_detail_is_reported_not_used(self):
        s, _ = self.build("Music: heavy metal\nYour phone knows. It listens. It tells everyone.")
        self.assertEqual(s["music"], "playful")
        self.assertTrue(any("music wasn't used" in i for i in s["issues"]))


NOW = 1_797_000_000.0


class BotFile(unittest.TestCase):
    def setUp(self):
        import config
        from services import telegram
        self.tmp = tempfile.TemporaryDirectory()
        self.file = PLAIN.encode()
        self.sent = []
        for p in (mock.patch.object(config, "DATA_DIR", self.tmp.name),
                  mock.patch.object(telegram, "download", lambda *a: self.file),
                  mock.patch.object(telegram, "edit", lambda *a: self.sent.append(a) or {}),
                  mock.patch("script.director.direct", stage)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        from topics import picker
        self.day = picker.day_key(NOW)

    def send(self, name="mine.md", reply=None):
        import bot
        msg = {"document": {"file_name": name, "file_id": "F", "file_size": 500}, "chat": {"id": 7}}
        if reply:
            msg["reply_to_message"] = reply
        return bot.custom_script(msg, NOW)

    def episode(self, key, status, **kw):
        from services import store
        store.write(f"episodes/{key}.json", {"date": key, "status": status, "topic": {"title": "T"}, **kw})

    def produce(self, key):
        from episodes import runner
        self.assertIn(key, runner.due(NOW))
        self.assertTrue(runner.claim(key, NOW))
        self.assertEqual(runner.episode(key)["status"], "scripting")                    # no research for your script
        return runner.produce(key, None, now=NOW, chat_json=lambda *a, **k: dict(DETAILS))

    def test_a_file_starts_its_own_short(self):
        from services import store
        out = self.send()
        self.assertIn("Starting a new Short", out)
        ep = self.produce(self.day)
        self.assertEqual((ep["status"], ep["title"], ep["custom_script"], ep["custom_pending"]),
                         ("script_ready", "Why Your Phone Knows Where You Are", True, False))
        self.assertEqual(store.read(f"episodes/{self.day}/script.json")["question"], DETAILS["question"])
        self.assertEqual(store.read(f"topics/days/{self.day}.json")["status"], "picked")

    def test_a_second_file_is_an_extra_short_and_the_waiting_one_stays(self):
        from episodes import runner
        self.episode(self.day, "script_ready")
        self.assertIn(f"{self.day}-2", self.send())
        self.assertEqual(runner.episode(self.day)["status"], "script_ready")
        self.assertEqual(runner.episode(f"{self.day}-2")["status"], "script_sent")

    def test_the_daily_cap_holds(self):
        from episodes import runner
        for k in (self.day, f"{self.day}-2", f"{self.day}-3", f"{self.day}-4"):
            self.episode(k, "published")
        self.assertIn("daily cap", self.send())
        self.assertIsNone(runner.episode(f"{self.day}-5"))

    def test_a_reply_replaces_that_shorts_script(self):
        from episodes import runner
        self.episode("2026-12-01", "script_ready", message_ids=[41, 55])
        self.episode("2026-12-02", "script_ready", message_ids=[60])
        self.assertIn("replacing the script of 2026-12-01", self.send(reply={"message_id": 41}))
        self.assertEqual(runner.episode("2026-12-01")["status"], "script_sent")
        self.assertEqual(runner.episode("2026-12-02")["status"], "script_ready")
        self.assertEqual(self.produce("2026-12-01")["status"], "script_ready")
        self.assertIsNone(runner.episode(self.day))

    def test_the_bots_file_sent_back_finds_its_short(self):
        self.episode("2026-12-01-2", "video_ready", video="old.mp4")
        self.assertIn("2026-12-01-2", self.send("omnitek-2026-12-01-2-script (1).txt"))
        from episodes import runner
        self.assertNotIn("video", runner.episode("2026-12-01-2"))

    def test_nothing_happens_when_unsure_unusable_busy_or_published(self):
        from episodes import runner
        self.assertIn("can't tell", self.send(reply={"message_id": 999}))
        self.assertIn(".txt or .md", self.send("photo.jpg"))
        self.episode("2026-12-01", "published", message_ids=[1])
        self.episode("2026-12-02", "rendering", message_ids=[2])
        self.assertIn("is published", self.send(reply={"message_id": 1}))
        self.assertIn("is rendering", self.send(reply={"message_id": 2}))
        self.file = b"One line."
        self.assertIn("fewer than 3", self.send())
        self.file = b""
        self.assertIn("couldn't download", self.send())
        self.assertIsNone(runner.episode(self.day))

    def test_retry_and_restart_keep_your_script(self):
        from episodes import runner
        self.send()
        runner.claim(self.day, NOW)
        with mock.patch("script.custom.build", side_effect=RuntimeError("boom")):
            self.assertEqual(runner.produce(self.day, None, now=NOW)["status"], "failed")
        runner.retry_now(self.day)
        self.assertEqual(self.produce(self.day)["status"], "script_ready")
        self.assertIn("the script you sent", runner.restart(self.day, NOW))
        self.assertEqual(self.produce(self.day)["title"], "Why Your Phone Knows Where You Are")

    def test_one_part_can_be_overwritten(self):
        import bot
        from services import store
        self.send()
        ep = self.produce(self.day)
        ep.update(message={"chat_id": 7, "message_id": 5}, message_ids=[5])
        store.write(f"episodes/{self.day}.json", ep)
        msg = {"chat": {"id": 7}}
        self.assertIn("✅", bot.set_detail(msg, "title", "title", "Brand New Title"))
        self.assertIn("Not changed", bot.set_detail(msg, "music", "music", "dubstep"))
        self.assertIn("playful", bot.set_detail(msg, "music", "music", ""))
        self.assertIn("✅", bot.set_detail(msg, "thumb", "thumbtext", "phone spy"))
        s = store.read(f"episodes/{self.day}/script.json")
        self.assertEqual((s["title"], s["thumb"]["text"]), ("Brand New Title", "PHONE SPY"))
        self.assertIn("Title: Brand New Title", store.path(f"episodes/{self.day}/script.txt").read_text(encoding="utf-8"))
        self.assertIn("Brand New Title (yours)", self.sent[-1][2])


if __name__ == "__main__":
    unittest.main()
