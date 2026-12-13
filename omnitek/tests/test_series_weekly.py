"""
Tests for growth plan step 7: recurring series, the comment question, and the weekly compilation.

    python -m unittest tests.test_series_weekly -v
"""
import unittest
from datetime import datetime
from unittest import mock

import bot
from episodes import weekly
from script import series
from services import settings, store, youtube
from tests.test_episodes import TempData

SUNDAY_7PM = datetime(2026, 12, 13, 19, 0, tzinfo=weekly.IST).timestamp()
SUNDAY_9AM = datetime(2026, 12, 13, 9, 0, tzinfo=weekly.IST).timestamp()


class Series(unittest.TestCase):
    def test_the_writers_pick_else_the_least_used_lately(self):
        self.assertEqual(series.pick("myth-or-fact", []), "myth-or-fact")
        recent = ["how-it-works", "myth-or-fact", "older-than-you-think", "what-happens-if"]
        self.assertEqual(series.pick("nonsense", recent), "behind-the-headline")
        self.assertIn("Used in the last Shorts", series.menu(recent))

    def test_the_description_leads_with_the_question_and_carries_the_series_tag(self):
        meta = youtube.short_metadata({"title": "Do magnets wipe phones?", "beats": [{"say": "A myth."}], "sources": [],
                                       "question": "Ever kept a magnet near your phone?", "series": "myth-or-fact"})
        self.assertTrue(meta["description"].startswith("Ever kept a magnet near your phone? Tell me in the comments"))
        self.assertIn("#MythOrFact", meta["description"])


class Description(unittest.TestCase):
    """Owner, 2026-12-09: no sources in the description; a few topic-specific hashtags instead."""

    def test_topic_hashtags_from_the_judge_cleaned_and_capped_without_sources(self):
        script = {"title": "Air-breathing satellites", "beats": [{"say": "Hook."}], "series": "how-it-works",
                  "sources": [{"title": "Paper", "url": "https://arxiv.org/abs/1"}],
                  "hashtags": ["#Satellites", "Space Tech", "#ESA!", "#satellites"] + [f"#Tag{i}" for i in range(12)]}
        tags = youtube.hashtags(script)
        self.assertEqual(tags[:5], ["#Shorts", "#HowItActuallyWorks", "#Satellites", "#SpaceTech", "#ESA"])
        self.assertLessEqual(len(tags), youtube.MAX_HASHTAGS)
        meta = youtube.short_metadata(script)
        self.assertNotIn("arxiv", meta["description"])
        self.assertNotIn("Sources", meta["description"])
        self.assertIn("space tech", meta["tags"])

    def test_without_the_judges_hashtags_the_titles_key_words_are_used(self):
        tags = youtube.hashtags({"title": "How Quantum Computers Actually Work"})
        self.assertEqual(tags, ["#Shorts", "#Quantum", "#Computers", "#tech", "#explained"])


class Weekly(TempData):
    def setUp(self):
        super().setUp()
        for i, day in enumerate((8, 10, 12)):
            store.write(f"episodes/2026-12-{day:02d}.json", {
                "date": f"2026-12-{day:02d}", "status": "published", "title": f"Short {i + 1}",
                "video": f"renders/episodes/2026-12-{day:02d}/video.mp4", "youtube_url": f"https://youtu.be/s{i}",
                "published_at": datetime(2026, 12, day, 12, 0, tzinfo=weekly.IST).timestamp(),
                "music": {"credit": "Morning Kevin MacLeod (incompetech.com)\\nLicensed under Creative Commons: By Attribution 4.0"}})
        store.write("episodes/2026-12-05.json", {"date": "2026-12-05", "status": "published", "title": "Last week",
                                                 "video": "x.mp4", "published_at": datetime(2026, 12, 5, 12, tzinfo=weekly.IST).timestamp()})
        ep = store.read("episodes/2026-12-10.json")
        store.write("episodes/2026-12-10.json", {**ep, "fixes": [{"path": "renders/episodes/2026-12-10/video.fix1.mp4"}]})

    def test_due_on_sunday_evening_once(self):
        self.assertFalse(weekly.due(SUNDAY_9AM))
        self.assertTrue(weekly.due(SUNDAY_7PM))
        weekly.mark(weekly.week_of(SUNDAY_7PM), status="building")
        self.assertFalse(weekly.due(SUNDAY_7PM + 1800))
        with mock.patch.object(settings, "get", return_value="off"):
            store.write(f"compilations/{weekly.week_of(SUNDAY_7PM)}.json", {})
            self.assertFalse(weekly.due(SUNDAY_7PM))

    def test_this_weeks_shorts_oldest_first_with_their_fixed_videos(self):
        eps = weekly.shorts(SUNDAY_7PM)
        self.assertEqual([e["title"] for e in eps], ["Short 1", "Short 2", "Short 3"])     # not last week's
        self.assertEqual(weekly.video_of(eps[1]), "renders/episodes/2026-12-10/video.fix1.mp4")

    def test_chapters_links_and_each_music_credit_once(self):
        meta = weekly.metadata(weekly.shorts(SUNDAY_7PM), [52.0, 49.5, 55.0])
        self.assertEqual(meta["title"], "OmniteK Weekly: Short 1 + 2 more")
        d = meta["description"]
        self.assertIn("0:00 Short 1\n0:52 Short 2\n1:41 Short 3", d)
        self.assertIn("- Short 2: https://youtu.be/s1", d)
        self.assertEqual(d.count("Morning Kevin MacLeod"), 1)

    def test_weekly_commands(self):
        calls = []

        def say(text):
            bot.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 42}, "text": text}},
                              hooks={"weekly": lambda action, chat: calls.append(action)}, now=SUNDAY_7PM)
            return [p.get("text", "") for m, p in self.sent if m == "sendMessage"][-1]
        week = weekly.week_of(SUNDAY_7PM)
        self.assertIn("isn't built yet", say("/weekly"))
        say("/weekly approve")
        self.assertEqual(calls, [])                                # nothing built: nothing to upload
        say("/weekly now")
        self.assertEqual((calls, weekly.record(week)["status"]), (["now"], "building"))
        weekly.mark(week, status="built")
        say("/weekly approve")
        self.assertEqual(calls, ["now", "approve"])
        weekly.mark(week, status="built")
        say("/weekly skip")
        self.assertEqual(weekly.record(week)["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
