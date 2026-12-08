"""
Tests for services/analytics.py (how the Shorts do) and /stats, with a fake YouTube.

    python -m unittest tests.test_analytics -v
"""
import json
import time
import unittest
from datetime import datetime, timezone

import bot
from services import analytics, store
from tests.test_episodes import TempData

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc).timestamp()      # a Monday, 11:30 IST
SAYS = ["Satellites burn fuel.", "So this one breathes air instead.", "It never runs out.", "Neat."]


class Resp:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.content = body, status, b"x"

    def json(self):
        return self.body


def curve():
    """A 40 s Short: 90% at 3 s, a sharp fall around 20 s (sentence 3), then flat."""
    pts = []
    for i in range(101):
        r = i / 100
        t = r * 40
        pts.append([r, 1.0 if t < 1 else 0.9 if t < 19 else 0.9 - min(0.3, (t - 19) * 0.2)])
    return pts


def fake_youtube(blocked=False):
    def get(url, params=None, headers=None, timeout=None):
        if url == analytics.DATA:
            return Resp({"items": [{"id": "vid1", "statistics": {"viewCount": "120", "likeCount": "7", "commentCount": "2"},
                                    "contentDetails": {"duration": "PT40S"}}]})
        if blocked:
            return Resp({"error": {"message": "YouTube Analytics API has not been used in project 1 before or it is "
                                              "disabled. Enable it by visiting https://console.example/api?project=1 then retry."}}, 403)
        if params.get("dimensions") == "video":
            return Resp({"columnHeaders": [{"name": "video"}] + [{"name": m} for m in analytics.METRICS],
                         "rows": [["vid1", 118, 50, 24, 61.5, 7, 2, 3, 4]]})
        return Resp({"rows": curve()})
    return get


class Analytics(TempData):
    def setUp(self):
        super().setUp()
        store.write("episodes/2026-12-10.json", {"date": "2026-12-10", "status": "published", "youtube_id": "vid1",
                                                 "youtube_url": "https://youtu.be/vid1", "title": "Air-breathing satellites",
                                                 "published_at": NOW - 4 * 86400, "video": "renders/episodes/2026-12-10/video.mp4"})
        store.write("episodes/2026-12-10/script.json", {"beats": [{"say": s} for s in SAYS]})
        tl = {"scenes": [{"audio_start": t} for t in (0.3, 8.0, 18.5, 30.0)]}
        path = store.path("renders/episodes/2026-12-10/video.inputs.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"timeline": tl}), encoding="utf-8")

    def test_durations_read(self):
        self.assertEqual(analytics.seconds_of("PT1M2S"), 62)
        self.assertEqual(analytics.seconds_of("PT55S"), 55)

    def test_where_people_leave_is_tied_to_the_sentence(self):
        recs = analytics.refresh(NOW, token="t", get=fake_youtube())
        self.assertEqual(len(recs), 1)
        f = analytics.findings(recs[0])
        self.assertEqual((f["views"], f["watched_pct"], f["subs"]), (120, 61.5, 4))
        self.assertAlmostEqual(f["hook"], 0.9)
        self.assertTrue(f["drops"])
        t, lost, said = f["drops"][0]
        self.assertTrue(18 <= t <= 21, t)
        self.assertEqual(said, "It never runs out.")
        text = analytics.report(recs, "This week", NOW, days=7)
        self.assertIn("90% still watching at 3 s", text)
        self.assertIn("“It never runs out.”", text)
        self.assertIn("62% watched", text)
        self.assertTrue(store.read("analytics/videos/vid1.json")["history"])

    def test_without_the_analytics_api_the_counts_still_come_with_the_link(self):
        recs = analytics.refresh(NOW, token="t", get=fake_youtube(blocked=True))
        self.assertEqual(analytics.findings(recs[0])["views"], 120)
        text = analytics.report(recs, "This week", NOW, days=7)
        self.assertIn("https://console.example/api?project=1", text)
        self.assertIn("120 views", text)

    def test_the_weekly_report_is_due_once_on_monday_morning(self):
        self.assertEqual(analytics.due(NOW), (True, True))
        analytics.mark(NOW, refreshed=True, reported=True)
        self.assertEqual(analytics.due(NOW + 3600), (False, False))
        self.assertEqual(analytics.due(NOW + 86400)[1], False)                # Tuesday: no report
        sunday_night = datetime(2026, 12, 14, 3, 0, tzinfo=timezone.utc).timestamp()   # 08:30 IST Monday: too early
        store.write("analytics/state.json", {})
        self.assertFalse(analytics.due(sunday_night)[1])

    def test_stats_command(self):
        asked = []
        bot.handle_update({"message": {"from": {"id": 42}, "chat": {"id": 42}, "text": "/stats"}},
                          hooks={"stats": lambda chat: asked.append(chat)})
        self.assertEqual(asked, [42])


if __name__ == "__main__":
    unittest.main()
