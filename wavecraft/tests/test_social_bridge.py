"""
The pipeline's sharing queue (services/social_bridge.py) and the captions
the WaveCraft profile produces. No network: YouTube's "is it public" check
and the posting itself are faked.

    python -m unittest tests.test_social_bridge -v
"""
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from services import social_bridge
from social import Release, load_profile
from social.platforms import REGISTRY
from social.platforms.base import Context, Platform
from social.runner import Outcome, Report
from social.tokens import TokenStore

FOOTER = "Dive into the sound of emotion with WaveCraft Music.\n\n🔔 Subscribe for new music regularly"
SONG = dict(title="Fingerprints - Alt-Rock Fusion Metal - Damage You Left Behind",
            description="A visceral exploration of taking accountability for past mistakes.",
            tags=["Alternative Rock", "Cathartic", "Regret", "Confrontational", "Metal", "Nu-Metal"],
            full_id="FULLvideo01", name="Fingerprints", genre="Alt-Rock Fusion Metal", tagline="Damage You Left Behind")


class Captions(unittest.TestCase):
    """What actually gets posted, using the real profile."""

    def compose(self, platform):
        profile = load_profile("wavecraft", data_dir=tempfile.mkdtemp())
        release = Release(id="SHORTvideo1", youtube_id="FULLvideo01", short_id="SHORTvideo1", footer=FOOTER,
                          **{k: v for k, v in SONG.items() if k != "full_id"})
        p = REGISTRY[platform](profile.platforms[platform], profile, TokenStore(Path(tempfile.mkdtemp()) / "t.json"))
        # The platform's own compose(), with no clip, so no ffmpeg is needed.
        with mock.patch.object(type(p), "compose", Platform.compose):
            return p.compose(release, Context(profile=profile, work_dir=Path(tempfile.mkdtemp()))).text

    def test_facebook_caption_is_the_shorts_own_text_plus_the_link_line(self):
        self.assertEqual(self.compose("facebook"), "\n".join([
            "Fingerprints - Alt-Rock Fusion Metal - Damage You Left Behind",
            "",
            "A visceral exploration of taking accountability for past mistakes.",
            "",
            "▶ Full song on YouTube: link in the comments",
            "",
            "Dive into the sound of emotion with WaveCraft Music.",
            "",
            "🔔 Subscribe for new music regularly",
            "#AlternativeRock #Cathartic #Regret #Confrontational #Metal #NuMetal",
        ]))

    def test_instagram_caption_says_link_in_bio_and_keeps_to_five_hashtags(self):
        text = self.compose("instagram")
        self.assertIn("▶ Full song on YouTube: link in bio", text)
        self.assertTrue(text.startswith("Fingerprints - Alt-Rock Fusion Metal - Damage You Left Behind\n\nA visceral"))
        self.assertEqual(text.count("#"), 5)
        self.assertTrue(text.endswith("#AlternativeRock #Cathartic #Regret #Confrontational #Metal"))

    def test_nothing_about_ai_and_no_shorts_tag_is_added(self):
        for platform in ("facebook", "instagram"):
            text = self.compose(platform).lower()
            for banned in ("ai-assisted", "aimusic", "ai music", "ai-generated", "#shorts", "animemusic"):
                self.assertNotIn(banned, text, f"{platform}: {banned}")
            self.assertNotIn("youtu.be", text)               # the link itself goes in the comment / bio


class Queue(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.enterContext(mock.patch.object(social_bridge, "DATA_DIR", self.tmp))
        self.clip = self.tmp / "rendered_short.mp4"
        self.clip.write_bytes(b"video")
        self.public = set()                                  # video ids YouTube would call public
        self.enterContext(mock.patch("social.runner.youtube_status", lambda vid: (vid in self.public, "")))
        self.shared, self.fail = [], []

        def fake_share(release, profile, **kw):
            self.shared.append(release)
            outcomes = [Outcome("facebook", "posted", url="https://fb/reel/1"),
                        Outcome("instagram", "failed", detail=self.fail.pop(0)) if self.fail
                        else Outcome("instagram", "posted", url="https://ig/reel/1")]
            return Report(release, outcomes)
        self.enterContext(mock.patch("social.share", fake_share))
        self.told = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def process(self):
        return social_bridge.process(notify=self.told.append, log=lambda *_: None, footer=FOOTER)

    def test_enqueue_keeps_the_clip_and_the_details(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        self.clip.unlink()                                   # the pipeline deletes its own copy afterwards
        item = social_bridge.pending()[0]
        self.assertEqual((item["short_id"], item["full_id"], item["title"]), ("SHORTvideo1", "FULLvideo01", SONG["title"]))
        self.assertTrue((self.tmp / "social" / "queue" / "SHORTvideo1.mp4").is_file())

    def test_private_short_keeps_waiting_and_nothing_is_posted(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        self.assertEqual(self.process(), ["Fingerprints: waiting, the Short isn't public yet"])
        self.assertEqual((self.shared, self.told, len(social_bridge.pending())), ([], [], 1))

    def test_once_public_it_is_posted_once_and_leaves_the_queue(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        self.public = {"SHORTvideo1", "FULLvideo01"}
        self.assertEqual(self.process(), ["Fingerprints: shared"])
        release = self.shared[0]
        self.assertEqual((release.key, release.youtube_id, release.title), ("SHORTvideo1", "FULLvideo01", SONG["title"]))
        self.assertEqual((release.description, release.footer, release.tags), (SONG["description"], FOOTER, SONG["tags"]))
        self.assertTrue(release.clip.endswith("SHORTvideo1.mp4"))
        self.assertEqual(social_bridge.pending(), [])
        self.assertFalse((self.tmp / "social" / "queue" / "SHORTvideo1.mp4").exists())
        self.assertIn("Shared the Short for \"Fingerprints\"", self.told[0])
        self.assertIn("https://fb/reel/1", self.told[0])
        self.process()                                       # a later round has nothing left to do
        self.assertEqual(len(self.shared), 1)

    def test_links_to_the_short_itself_while_the_full_video_is_still_private(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        self.public = {"SHORTvideo1"}
        self.process()
        self.assertEqual((self.shared[0].youtube_id, self.shared[0].key), ("SHORTvideo1", "SHORTvideo1"))

    def test_a_failed_platform_is_retried_and_reported_once(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        self.public = {"SHORTvideo1", "FULLvideo01"}
        self.fail = ["HTTP 500: try later", "HTTP 500: try later"]
        self.assertIn("will retry", self.process()[0])
        self.assertIn("will retry", self.process()[0])
        self.assertEqual(len(self.told), 1)                  # same error twice: one message, not two
        self.assertEqual(social_bridge.pending()[0]["attempts"], 2)
        self.assertEqual(self.process(), ["Fingerprints: shared"])
        self.assertEqual(social_bridge.pending(), [])
        self.assertEqual({r.key for r in self.shared}, {"SHORTvideo1"})   # same ledger key every round: no double post

    def test_gives_up_after_too_many_failed_rounds(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        self.public = {"SHORTvideo1"}
        self.fail = ["login expired"] * social_bridge.MAX_ATTEMPTS
        for _ in range(social_bridge.MAX_ATTEMPTS):
            last = self.process()
        self.assertIn("gave up", last[0])
        self.assertEqual(social_bridge.pending(), [])
        self.assertIn("Giving up", self.told[-1])

    def test_a_short_that_never_goes_public_is_dropped_after_a_month(self):
        social_bridge.enqueue("SHORTvideo1", self.clip, **SONG)
        item = social_bridge.pending()[0]
        item["queued_at"] = time.time() - (social_bridge.GIVE_UP_AFTER_DAYS + 1) * 86400
        (self.tmp / "social" / "queue" / "SHORTvideo1.json").write_text(json.dumps(item), encoding="utf-8")
        self.assertIn("gave up", self.process()[0])
        self.assertEqual((social_bridge.pending(), self.shared), ([], []))

    def test_old_video_short_without_a_full_video_links_to_itself(self):
        social_bridge.enqueue("OLDshort001", self.clip, title="Rollercoaster - Rock", name="Rollercoaster", genre="Rock")
        self.public = {"OLDshort001"}
        self.assertEqual(self.process(), ["Rollercoaster: shared"])
        self.assertEqual(self.shared[0].youtube_id, "OLDshort001")

    def test_empty_queue_does_nothing(self):
        self.assertEqual(self.process(), [])


if __name__ == "__main__":
    unittest.main()
