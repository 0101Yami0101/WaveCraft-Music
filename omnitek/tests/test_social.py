import tempfile
import unittest
from unittest import mock

from services import social


META = {"title": "Why AI Forgets Everything #Shorts",
        "description": "Does your chatbot forget things? Tell me in the comments 👇\n\nMusic: Kevin MacLeod\n"
                       "#AI #MachineLearning #Tech #Science #Learning #Robots #Future"}


class Captions(unittest.TestCase):
    def test_facebook_gets_the_link_in_a_comment_and_instagram_points_to_the_bio(self):
        c = social.captions(META, "https://youtube.com/shorts/abc")
        self.assertIn("Why AI Forgets Everything", c["facebook"])
        self.assertNotIn("#Shorts", c["facebook"])
        self.assertIn("link in the comments", c["facebook"])
        self.assertEqual(c["facebook_comment"], "▶ Watch it on YouTube: https://youtube.com/shorts/abc")
        self.assertIn("link in bio", c["instagram"])
        self.assertIn("Music: Kevin MacLeod", c["instagram"])                 # the music credit stays

    def test_instagram_keeps_five_hashtags(self):
        tags = [w for w in social.captions(META, "u")["instagram"].split() if w.startswith("#")]
        self.assertEqual(len(tags), 5)


class Queue(unittest.TestCase):
    def eps(self):
        return [
            {"date": "a", "status": "published", "video": "v", "published_at": 3, "share": True},
            {"date": "b", "status": "published", "video": "v", "published_at": 1, "share": True,
             "social": {"facebook": {"url": "f"}, "instagram": {"url": "i"}}},
            {"date": "c", "status": "published", "video": "v", "published_at": 2},
            {"date": "d", "status": "video_ready", "video": "v", "share": True},
            {"date": "e", "status": "published", "video": "v", "published_at": 4, "share": True,
             "social": {"facebook": {"url": "f"}, "instagram": {"tries": 3, "error": "x"}}},
        ]

    def test_only_asked_and_unfinished_published_shorts_wait(self):
        self.assertEqual([e["date"] for e in social.pending(self.eps())], ["a"])

    def test_unshared_lists_every_published_short_never_shared_oldest_first(self):
        self.assertEqual([e["date"] for e in social.unshared(self.eps())], ["c", "a"])

    def test_the_page_token_is_never_shown_in_errors(self):
        with mock.patch.dict("os.environ", {social.TOKEN_ENV: "SECRET123"}):
            self.assertEqual(social._clean("bad token SECRET123 here"), "bad token *** here")


class InstagramRetry(unittest.TestCase):
    def test_a_failed_upload_is_tried_again_on_the_same_container(self):
        calls = {"upload": 0}

        def fake_call(method, url, **kw):
            if url.endswith("/media"):
                return {"id": "c1", "uri": "https://up/c1"}
            if "media_publish" in url:
                return {"id": "m1"}
            if "fields" in (kw.get("params") or {}):
                f = kw["params"]["fields"]
                return {"instagram_business_account": {"id": "ig"}} if "instagram" in f else (
                    {"status_code": "FINISHED"} if "status" in f else {"permalink": "https://ig/reel/x"})
            return {}

        def fake_upload(url, tok, data):
            calls["upload"] += 1
            if calls["upload"] == 1:
                raise social.SocialError("Meta said 400: ProcessingFailedError")
            return {"success": True}
        with mock.patch.dict("os.environ", {social.TOKEN_ENV: "t"}), mock.patch.object(social, "_call", fake_call), \
                mock.patch.object(social, "_upload", fake_upload), mock.patch.object(social, "UPLOAD_WAIT", 0), \
                mock.patch.object(social.time, "sleep", lambda s: None):
            out = social.post_instagram("page", b"video", "caption")
        self.assertEqual(calls["upload"], 2)
        self.assertEqual(out["url"], "https://ig/reel/x")


class Covers(unittest.TestCase):
    """Owner, 2026-12-18: YouTube won't take our custom thumbnail yet; Facebook and Instagram get it as the cover."""

    def fake(self, calls):
        def fake_call(method, url, **kw):
            calls.append((method, url, kw))
            f = (kw.get("params") or {}).get("fields", "")
            if url.endswith("/photos"):
                return {"id": "ph1"}
            if "images" in f:
                return {"images": [{"width": 100, "height": 100, "source": "https://cdn/small.jpg"},
                                   {"width": 1080, "height": 1920, "source": "https://cdn/cover.jpg"}]}
            if "instagram" in f:
                return {"instagram_business_account": {"id": "ig"}}
            if "status_code" in f:
                return {"status_code": "FINISHED"}
            if "permalink" in f:
                return {"permalink": "https://ig/reel/x"}
            if "status" in f:
                return {"status": {"publishing_phase": {"status": "complete"}}}
            if url.endswith("/video_reels") and kw["data"].get("upload_phase") == "start":
                return {"video_id": "v1", "upload_url": "https://up"}
            if url.endswith("/media") and "media_type" in (kw.get("data") or {}):
                return {"id": "c1", "uri": "https://up"}
            if url.endswith("/media_publish"):
                return {"id": "m1"}
            return {}
        return fake_call

    def patched(self, calls):
        return [mock.patch.dict("os.environ", {social.TOKEN_ENV: "t"}), mock.patch.object(social, "_call", self.fake(calls)),
                mock.patch.object(social, "_upload", lambda url, tok, data: {"success": True}),
                mock.patch.object(social, "UPLOAD_WAIT", 0), mock.patch.object(social.time, "sleep", lambda s: None)]

    def test_instagram_gets_the_cover_by_link_and_facebook_as_its_thumbnail(self):
        calls = []
        ctx = self.patched(calls)
        for c in ctx:
            c.start()
        try:
            social.post_instagram("page", b"video", "caption", cover=b"jpg")
            box = next(kw["data"] for m, u, kw in calls if u.endswith("/media") and "media_type" in (kw.get("data") or {}))
            self.assertEqual(box["cover_url"], "https://cdn/cover.jpg")              # the biggest copy
            photo = next(kw for m, u, kw in calls if u.endswith("/photos"))
            self.assertEqual(photo["data"]["published"], "false")                    # never shown on the Page
            calls.clear()
            out = social.post_facebook("page", b"video", "text", cover=b"jpg")
            thumb = next(kw for m, u, kw in calls if u.endswith("/v1/thumbnails"))
            self.assertEqual(thumb["data"]["is_preferred"], "true")
            self.assertEqual(out["note"], "")
        finally:
            for c in ctx:
                c.stop()

    def test_a_refused_cover_never_stops_the_reel(self):
        calls = []
        ctx = self.patched(calls)
        for c in ctx:
            c.start()
        real = social._call

        def refuse_photos(method, url, **kw):
            if url.endswith(("/photos", "/thumbnails")):
                raise social.SocialError("Meta said 403: no")
            return real(method, url, **kw)
        try:
            with mock.patch.object(social, "_call", refuse_photos):
                ig = social.post_instagram("page", b"video", "caption", cover=b"jpg")
                fb = social.post_facebook("page", b"video", "text", cover=b"jpg")
            self.assertEqual(ig["url"], "https://ig/reel/x")
            self.assertIn("own cover", ig["note"])
            self.assertIn("cover wasn't set", fb["note"])
        finally:
            for c in ctx:
                c.stop()


class ShareCommand(unittest.TestCase):
    def test_share_all_queues_every_unshared_short(self):
        import config
        from services import store
        import bot
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DATA_DIR", tmp):
            store.write("episodes/2026-12-08.json", {"date": "2026-12-08", "status": "published", "video": "v",
                                                     "title": "One", "published_at": 1})
            store.write("episodes/2026-12-09.json", {"date": "2026-12-09", "status": "script_ready"})
            store.write("episodes/2026-12-05.json", {"date": "2026-12-05", "status": "published", "video": "v",
                                                     "title": "Gone one", "published_at": 0})
            ran = []
            live = {"2026-12-08": "public", "2026-12-05": "gone"}      # deleted on YouTube: never shared (2026-12-10)
            with mock.patch.object(social, "on_youtube", lambda eps: {e["date"]: live[e["date"]] for e in eps}):
                out = bot.share("all", {"share_now": lambda: ran.append(1)})
            self.assertIn("Queued 1", out)
            self.assertIn("Gone one", out)                                     # named as not queued
            self.assertTrue(store.read("episodes/2026-12-08.json")["share"])
            self.assertFalse(store.read("episodes/2026-12-05.json").get("share"))
            self.assertEqual(ran, [1])


class ShareOne(unittest.TestCase):
    def test_share_date_posts_that_short_now(self):
        import config
        from services import store
        import bot
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DATA_DIR", tmp):
            store.write("episodes/2026-12-09.json", {"date": "2026-12-09", "status": "published", "video": "v"})
            asked = []
            bot.share("2026-12-09", {"share_now": lambda key="": asked.append(key)})
            self.assertEqual(asked, ["2026-12-09"])                      # that one, not the oldest waiting


class PrivateUploads(unittest.TestCase):
    def test_a_private_short_waits_without_blocking_the_others(self):
        from services import social
        a, b, c = ({"date": d} for d in "abc")
        self.assertEqual(social.next_up([a, b], {"a": "private", "b": "public"}), (b, [a]))
        self.assertEqual(social.next_up([a], {"a": "unlisted"}), (None, [a]))
        self.assertEqual(social.next_up([a], {"a": "public"}), (a, []))                 # made public: it goes
        self.assertEqual(social.next_up([c], {"c": "gone"}), (c, []))                   # _social_post drops it, with a note


if __name__ == "__main__":
    unittest.main()
