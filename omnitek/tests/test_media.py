"""
Tests for Phase 4's media: stock search parsing and ranking, the media
gatherer's fallbacks, and the browser's network fence. Offline: searches,
downloads, the painter and the browser are faked.

    python -m unittest tests.test_media -v
"""
import unittest
from unittest import mock

from media import gather, stock
from media.screenshot import blocked

PEXELS = {"videos": [
    {"url": "https://www.pexels.com/video/1", "duration": 14, "user": {"name": "Ana"},
     "video_files": [{"file_type": "video/mp4", "width": 1920, "height": 1080, "link": "https://videos.pexels.com/v/1-hd.mp4"},
                     {"file_type": "video/mp4", "width": 640, "height": 360, "link": "https://videos.pexels.com/v/1-sd.mp4"}]},
    {"url": "https://www.pexels.com/video/2", "duration": 3, "user": {"name": "Bo"},          # too short
     "video_files": [{"file_type": "video/mp4", "width": 1920, "height": 1080, "link": "https://videos.pexels.com/v/2.mp4"}]},
    {"url": "https://www.pexels.com/video/3", "duration": 12, "user": {"name": "Cy"},         # portrait
     "video_files": [{"file_type": "video/mp4", "width": 1280, "height": 2276, "link": "https://videos.pexels.com/v/3.mp4"}]},
]}
PIXABAY = {"hits": [
    {"pageURL": "https://pixabay.com/videos/x", "duration": 20, "user": "Di",
     "videos": {"large": {"url": "https://cdn.pixabay.com/video/x-large.mp4", "width": 1920, "height": 1080}}},
    {"pageURL": "https://pixabay.com/videos/y", "duration": 20, "user": "Ed",
     "videos": {"large": {"url": "https://evil.example/y.mp4", "width": 1920, "height": 1080}}},     # not our CDN
]}


class Stock(unittest.TestCase):
    def test_parse_and_rank(self):
        ranked = stock.rank(stock.parse_pexels(PEXELS) + stock.parse_pixabay(PIXABAY))
        self.assertEqual([c["url"] for c in ranked],
                         ["https://cdn.pixabay.com/video/x-large.mp4", "https://videos.pexels.com/v/1-hd.mp4"])

    def test_no_keys_means_no_search(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(stock.search("server room"), [])


def scene(sid, visual, narration="Some narration here."):
    return {"id": sid, "narration": narration, "visual": visual}


def script(*scenes):
    return {"title": "T", "scenes": list(scenes)}


PNG = b"\x89PNG\r\n\x1a\nfake"


class Gather(unittest.TestCase):
    def test_each_media_type_gets_its_asset(self):
        s = script(scene("N1", {"type": "ai_image", "prompt": "a robot"}),
                   scene("N2", {"type": "screenshot", "url": "https://a.example", "caption": "paper"}),
                   scene("N3", {"type": "broll", "query": "server room"}),
                   scene("N4", {"type": "stat", "value": "2x", "label": "faster"}))
        paint = mock.Mock(side_effect=lambda prompts: [PNG] * len(prompts))
        shoot = mock.Mock(return_value=[{"ok": True, "data": PNG}])
        search = mock.Mock(return_value=[{"url": "https://videos.pexels.com/v/1.mp4", "duration": 14,
                                          "source": "Pexels", "author": "Ana", "page": "https://www.pexels.com/video/1"}])
        fetch = mock.Mock(return_value=[{"ok": True, "data": b"mp4", "duration": 14.0}])
        assets, notes, credits = gather.gather(s, paint=paint, shoot=shoot, fetch_media=fetch, search=search)
        self.assertEqual(sorted(assets), ["N1.png", "N2.png", "N3.mp4"])
        self.assertEqual(s["scenes"][2]["visual"]["asset_seconds"], 14.0)
        self.assertNotIn("asset", s["scenes"][3]["visual"])
        self.assertEqual(credits[0]["author"], "Ana")
        self.assertIn("no letters", paint.call_args.args[0][0])
        self.assertEqual(fetch.call_args.args[0], [{"url": "https://videos.pexels.com/v/1.mp4", "kind": "video"}])

    def test_failed_screenshot_and_missing_stock_become_illustrations(self):
        s = script(scene("N1", {"type": "screenshot", "url": "https://a.example", "caption": "the paper"}),
                   scene("N2", {"type": "broll", "query": "city at night"}))
        paint = mock.Mock(side_effect=lambda prompts: [PNG] * len(prompts))
        assets, notes, _ = gather.gather(s, paint=paint, shoot=lambda u: [{"ok": False, "reason": "timeout"}],
                                         fetch_media=None, search=lambda q: [])
        self.assertEqual(sorted(assets), ["N1.png", "N2.png"])
        self.assertEqual({sc["visual"]["asset_kind"] for sc in s["scenes"]}, {"image"})
        self.assertTrue(any("screenshot failed" in n for n in notes))

    def test_refused_downloads_try_the_next_candidate(self):
        s = script(scene("N1", {"type": "broll", "query": "q"}))
        cands = [{"url": f"https://videos.pexels.com/{i}.mp4", "duration": 10, "source": "Pexels", "author": "a", "page": "p"}
                 for i in range(3)]
        fetch = mock.Mock(side_effect=[[{"ok": False, "reason": "virus scan: infected"}], [{"ok": True, "data": b"v", "duration": 10}]])
        assets, notes, credits = gather.gather(s, paint=lambda p: [], fetch_media=fetch, search=lambda q: cands)
        self.assertEqual(list(assets), ["N1.mp4"])
        self.assertTrue(any("infected" in n for n in notes))

    def test_painter_failure_leaves_placeholders(self):
        s = script(scene("N1", {"type": "ai_image", "prompt": "x"}))
        assets, notes, _ = gather.gather(s, paint=mock.Mock(side_effect=RuntimeError("GPU busy")))
        self.assertEqual(assets, {})
        self.assertNotIn("asset", s["scenes"][0]["visual"])
        self.assertTrue(any("GPU busy" in n for n in notes))


class BrowserFence(unittest.TestCase):
    def test_private_and_odd_destinations_blocked(self):
        for url in ("http://localhost/x", "https://127.0.0.1/", "http://169.254.169.254/latest", "https://10.1.2.3/a",
                    "http://metadata.google.internal/", "file:///etc/passwd", "ftp://x.example/a", "https://printer.local/"):
            self.assertTrue(blocked(url), url)

    def test_normal_page_resources_allowed(self):
        for url in ("https://arxiv.org/abs/1", "https://cdn.example.com/app.js", "data:image/png;base64,xx", "https://8.8.8.8/"):
            self.assertFalse(blocked(url), url)


if __name__ == "__main__":
    unittest.main()


class Thumbnail(unittest.TestCase):
    def test_subject_is_short_and_doesnt_repeat_the_kicker(self):
        from video import thumbnail
        self.assertEqual(thumbnail.subject("What is speculative decoding?"), "SPECULATIVE DECODING")
        self.assertEqual(thumbnail.subject("Speculative Decoding vs Standard LLM Generation Explained"),
                         "SPECULATIVE DECODING")
        self.assertLessEqual(len(thumbnail.subject("How does a very long multi word technology name work in practice?").split()), 4)
        self.assertEqual(thumbnail.kicker("How does RAG work?"), "HOW IT WORKS")

    def test_background_is_a_scene_never_the_topic_words(self):
        from video import thumbnail
        s = {"scenes": [{"visual": {"type": "stat", "value": "2x", "label": "x"}},
                        {"visual": {"type": "ai_image", "prompt": "two robots passing papers"}}]}
        self.assertEqual(thumbnail.background_prompt(s), "two robots passing papers")
        self.assertEqual(thumbnail.background_prompt({"scenes": []}), thumbnail.FALLBACK_SCENE)
