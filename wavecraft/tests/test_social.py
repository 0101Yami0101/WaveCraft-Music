"""
Tests for the social package. No network and no real accounts: each
platform talks to a fake HTTP session that answers the way its API does.

    python -m unittest tests.test_social -v
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from social import captions, http, media, runner
from social.hub import Hub
from social.ledger import Ledger
from social.platforms import REGISTRY
from social.platforms.base import Context, Limits, Platform, Posted
from social.profile import PlatformConfig, Profile, load_profile
from social.release import Release, parse_title, video_id
from social.tokens import TokenStore

REL = Release(
    youtube_id="AbCdEfGhIjK", name="Veil of Devotion", genre="Fusion Metal",
    tagline="Absolute Loyalty Becomes Absolute Ruin",
    title="Veil of Devotion - Fusion Metal - Absolute Loyalty Becomes Absolute Ruin",
    description="A heavy song about loyalty.", tags=["anime music", "dark fantasy", "metal"],
)
HAS_FFMPEG = bool(media._find("ffmpeg") and media._find("ffprobe"))
TMP = None
CLIP = None          # a small vertical test clip with sound, made once


def setUpModule():
    global TMP, CLIP
    TMP = Path(tempfile.mkdtemp(prefix="social_test_"))
    if HAS_FFMPEG:
        CLIP = TMP / "clip.mp4"
        subprocess.run([media.tool("ffmpeg"), "-y", "-v", "error",
                        "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                        "-t", "6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-shortest", str(CLIP)], check=True)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


# ---------- fakes ----------

class FakeResponse:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code = status
        self._body = body
        self.content = content or (json.dumps(body).encode() if body is not None else b"")
        self.text = self.content.decode("utf-8", "replace")
        self.reason = "reason"
        self.ok = 200 <= status < 300

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeHTTP:
    """Answers by (method, url substring), first match wins. A list of answers is used in turn; the last repeats."""

    def __init__(self, routes):
        self.routes = [(m, part, list(a) if isinstance(a, list) else [a]) for m, part, a in routes]
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for m, part, answers in self.routes:
            if m == method and part in url:
                answer = answers.pop(0) if len(answers) > 1 else answers[0]
                return answer if isinstance(answer, FakeResponse) else FakeResponse(*answer)
        raise AssertionError(f"unexpected {method} {url}")

    def find(self, method, part):
        return [c for c in self.calls if c[0] == method and part in c[1]]


def make_profile(platforms=None, hub=None) -> Profile:
    data = Path(tempfile.mkdtemp(dir=TMP))
    return Profile(
        name="test", channel="Test Channel", youtube_channel="https://www.youtube.com/@test",
        disclosure="🎧 AI-assisted music", hashtags=["AnimeMusic", "AIMusic"], teaser_seconds=45,
        language="en", data_dir=data / "test",
        hub=PlatformConfig("test", "hub", hub or {}),
        platforms={k: PlatformConfig("test", k, {"mode": "auto", **v}) for k, v in (platforms or {}).items()},
    )


def build(name, settings=None):
    profile = make_profile({name: settings or {}})
    tokens = TokenStore(profile.data_dir / "tokens.json")
    return REGISTRY[name](profile.platforms[name], profile, tokens, log=lambda *_: None), profile


class Quiet(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(http, "SLEEP", lambda s: None))

    def fake(self, routes) -> FakeHTTP:
        f = FakeHTTP(routes)
        self.enterContext(mock.patch.object(http, "SESSION", f))
        return f

    def env(self, **values):
        self.enterContext(mock.patch.dict(os.environ, values))

    def ctx(self, profile, clip=True, clip_url=""):
        work = profile.data_dir / "work"
        teaser = media.normalize(CLIP, 45, work) if clip and CLIP else None
        return Context(profile=profile, work_dir=work, teaser=teaser, clip_url=clip_url)


# ---------- text ----------

class Text(unittest.TestCase):
    def test_hashtags_and_labels(self):
        self.assertEqual(captions.hashtag("dark fantasy"), "DarkFantasy")
        self.assertEqual(captions.hashtag("lo-fi"), "LoFi")
        self.assertEqual(captions.hashtag("#AnimeMusic"), "AnimeMusic")
        self.assertEqual(captions.hashtag("!!"), "")
        self.assertEqual(captions.label("AnimeMusic"), "anime music")
        self.assertEqual(captions.label("AIMusic"), "ai music")

    def test_tags_genre_first_no_repeats(self):
        # "anime music" (the song's tag) repeats the channel's AnimeMusic, so it's dropped.
        self.assertEqual(captions.pick_tags(REL, make_profile(), 4),
                         ["FusionMetal", "AnimeMusic", "AIMusic", "DarkFantasy"])

    def test_render_sheds_extras_to_fit(self):
        t = "{name} · {genre}\n{tagline}\n\n{description}\n\n▶ Full song: {youtube}\n{hashtags}"
        p = make_profile()
        full = captions.render(t, REL, p, limit=1000, hashtags=3)
        self.assertIn("#FusionMetal #AnimeMusic #AIMusic", full)
        self.assertIn(REL.description, full)
        tight = captions.render(t, REL, p, limit=110, hashtags=3)
        self.assertLessEqual(len(tight), 110)
        self.assertIn(REL.youtube_url, tight)
        self.assertNotIn(REL.description, tight)

    def test_blank_fields_leave_no_dangling_separator(self):
        r = Release(youtube_id="AbCdEfGhIjK", name="Song")
        text = captions.render("{name} · {genre}\n{tagline}\n\n{youtube}", r, make_profile(), limit=300)
        self.assertEqual(text, "Song\n\nhttps://youtu.be/AbCdEfGhIjK")

    def test_titles_and_ids(self):
        self.assertEqual(parse_title(REL.title), ("Veil of Devotion", "Fusion Metal", REL.tagline))
        self.assertEqual(parse_title("Dream Chaser | Punk Rock | WaveCraft Music"), ("Dream Chaser", "Punk Rock", ""))
        self.assertEqual(parse_title("Pact - Heavy Metal - The Cost - Of It #Shorts"),
                         ("Pact", "Heavy Metal", "The Cost - Of It"))
        self.assertEqual(video_id("https://youtu.be/BlyXUutrq2I"), "BlyXUutrq2I")
        self.assertEqual(video_id("https://www.youtube.com/shorts/ToplV9RCENk?feature=share"), "ToplV9RCENk")
        self.assertEqual(video_id("nope"), "")
        self.assertEqual(REL.slug, "veil-of-devotion")

    def test_bluesky_facets_are_utf8_byte_offsets(self):
        from social.platforms.bluesky import facets

        text = "🎵 Song · Metal\n▶ Full song: https://youtu.be/AbCdEfGhIjK\n#FusionMetal #AnimeMusic"
        raw = text.encode("utf-8")
        got = {raw[f["index"]["byteStart"]:f["index"]["byteEnd"]].decode(): f["features"][0]
               for f in facets(text)}
        self.assertEqual(got["https://youtu.be/AbCdEfGhIjK"]["uri"], "https://youtu.be/AbCdEfGhIjK")
        self.assertEqual(got["#FusionMetal"]["tag"], "FusionMetal")
        self.assertEqual(got["#AnimeMusic"]["tag"], "AnimeMusic")


# ---------- settings and state ----------

class Settings(unittest.TestCase):
    def test_env_names_and_shared_logins(self):
        self.assertEqual(PlatformConfig("wavecraft", "facebook").env_name("page_token"),
                         "SOCIAL_WAVECRAFT_FACEBOOK_PAGE_TOKEN")
        ig = PlatformConfig("wavecraft", "instagram", {"access_token_env": "SOCIAL_WAVECRAFT_FACEBOOK_PAGE_TOKEN"})
        with mock.patch.dict(os.environ, {"SOCIAL_WAVECRAFT_FACEBOOK_PAGE_TOKEN": " tok "}):
            self.assertEqual(ig.secret("access_token"), "tok")

    def test_the_real_profile_loads(self):
        p = load_profile("wavecraft", data_dir=TMP / "real")
        self.assertEqual(list(p.platforms), ["telegram", "discord", "bluesky", "mastodon", "tumblr",
                                             "threads", "facebook", "instagram", "youtube"])
        self.assertTrue(set(p.platforms) <= set(REGISTRY))
        self.assertEqual(set(p.platforms["youtube"].get("playlists")),
                         {"RAP", "METAL", "ROCK", "HIP-HOP", "COUNTRY"})
        self.assertEqual(p.data_dir, TMP / "real" / "wavecraft")

    def test_refreshed_token_wins_until_you_replace_it(self):
        path = TMP / "tokens.json"
        TokenStore(path).put("threads", "access_token", "fresh", env_value="old", expires_in=5184000)
        store = TokenStore(path)                                    # read back from disk
        self.assertEqual(store.get("threads", "access_token", "old"), "fresh")
        self.assertEqual(store.get("threads", "access_token", "typed-in-new"), "typed-in-new")

    def test_missing_lists_what_to_set(self):
        p, _ = build("bluesky")
        with mock.patch.dict(os.environ, {"SOCIAL_TEST_BLUESKY_APP_PASSWORD": ""}):
            gaps = p.missing()
        self.assertIn("SOCIAL_TEST_BLUESKY_APP_PASSWORD", gaps)
        self.assertTrue(any(g.startswith("handle") for g in gaps))


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
class Media(unittest.TestCase):
    def test_normalize_then_fit(self):
        work = TMP / "media"
        teaser = media.normalize(CLIP, 4, work)
        info = media.probe(teaser)
        self.assertAlmostEqual(info.seconds, 4, delta=0.25)
        self.assertEqual((info.width, info.height), (360, 640))
        self.assertEqual(media.fit(teaser, 10, 50, work), teaser)          # already fits: no copy
        short = media.fit(teaser, 2, 50, work)
        self.assertAlmostEqual(media.probe(short).seconds, 2, delta=0.25)


# ---------- the fan-out ----------

class FakePlatform(Platform):
    name = "fake"
    label = "Fake"
    limits = Limits(text=300, hashtags=2)
    texts, contexts, failures = [], [], []

    def check(self):
        return "ok"

    def publish(self, post, release, ctx):
        FakePlatform.texts.append(post.text)
        FakePlatform.contexts.append(ctx)
        if FakePlatform.failures:
            raise FakePlatform.failures.pop(0)
        return Posted(url="https://fake/post/1")


class FanOut(Quiet):
    def setUp(self):
        super().setUp()
        FakePlatform.texts, FakePlatform.contexts, FakePlatform.failures = [], [], []
        self.enterContext(mock.patch.dict(REGISTRY, {"fake": FakePlatform}))
        self.enterContext(mock.patch.object(runner, "youtube_status", lambda vid: (True, "title")))
        self.profile = make_profile({"fake": {}})

    def share(self, **kw):
        return runner.share(REL, self.profile, log=lambda *_: None, **kw)

    def test_posts_once_then_skips(self):
        self.assertEqual([o.status for o in self.share().outcomes], ["posted"])
        self.assertEqual([o.status for o in self.share().outcomes], ["already"])
        self.assertEqual(len(FakePlatform.texts), 1)

    def test_temporary_failure_is_retried(self):
        FakePlatform.failures = [http.PlatformError("HTTP 503", retryable=True)]
        self.assertEqual([o.status for o in self.share().outcomes], ["posted"])
        self.assertEqual(len(FakePlatform.texts), 2)

    def test_failure_is_recorded_and_tried_again_next_run(self):
        FakePlatform.failures = [http.PlatformError("login expired")]
        first = self.share()
        self.assertEqual(first.failed[0].detail, "login expired")
        ledger = Ledger(self.profile.data_dir / "ledger.json")
        self.assertEqual(ledger.status(REL.key, "fake")["status"], "failed")
        self.assertEqual([o.status for o in self.share().outcomes], ["posted"])

    def test_unexpected_crash_is_contained(self):
        FakePlatform.failures = [KeyError("id")]
        self.assertEqual(self.share().failed[0].detail, "KeyError: 'id'")

    def test_private_video_waits(self):
        with mock.patch.object(runner, "youtube_status", lambda vid: (False, "the video is private")):
            report = self.share()
        self.assertEqual(report.waiting, "the video is private")
        self.assertEqual(FakePlatform.texts, [])

    def test_dry_run_sends_and_records_nothing(self):
        report = self.share(dry_run=True)
        self.assertEqual([o.status for o in report.outcomes], ["dry-run"])
        self.assertIn("Veil of Devotion", report.outcomes[0].detail)
        self.assertEqual(FakePlatform.texts, [])
        self.assertFalse((self.profile.data_dir / "ledger.json").exists())

    def test_platform_not_set_up_is_skipped(self):
        profile = make_profile({"bluesky": {}})
        with mock.patch.dict(os.environ, {"SOCIAL_TEST_BLUESKY_APP_PASSWORD": ""}):
            report = runner.share(REL, profile, log=lambda *_: None)
        self.assertEqual(report.outcomes[0].status, "skipped")
        self.assertIn("not set up", report.outcomes[0].detail)

    @unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
    def test_hub_goes_first_and_hands_over_the_clip_url(self):
        profile = make_profile({"fake": {}}, hub={"mode": "auto", "url": "https://wave.pages.dev", "project": "wave"})
        self.env(SOCIAL_TEST_HUB_API_TOKEN="t", SOCIAL_TEST_HUB_ACCOUNT_ID="a")
        self.fake([("HEAD", "wave.pages.dev/c/", (200, None))])
        deploys = []
        self.enterContext(mock.patch.object(Hub, "deploy", lambda self, site: deploys.append(site)))
        real_which = shutil.which
        self.enterContext(mock.patch("social.hub.shutil.which",
                                     lambda name, *a, **k: "npx" if name == "npx" else real_which(name, *a, **k)))
        release = Release(**{**REL.to_dict(), "clip": str(CLIP)})

        report = runner.share(release, profile, log=lambda *_: None)
        self.assertEqual([o.platform for o in report.outcomes], ["hub", "fake"])
        self.assertEqual(FakePlatform.contexts[0].clip_url, "https://wave.pages.dev/c/AbCdEfGhIjK.mp4")
        runner.share(release, profile, force=True, log=lambda *_: None)
        self.assertEqual(len(deploys), 1)                   # already on the hub: not redeployed


# ---------- platforms against fake APIs ----------

@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
class Platforms(Quiet):
    def test_telegram_sends_the_clip_with_a_button(self):
        f = self.fake([("POST", "/sendVideo", (200, {"ok": True, "result": {"message_id": 42}}))])
        p, profile = build("telegram", {"chat": "@wavecraftmusic", "bot_token_env": "X_TG"})
        self.env(X_TG="123:abc")
        ctx = self.ctx(profile)
        done = p.publish(p.compose(REL, ctx), REL, ctx)
        self.assertEqual(done.url, "https://t.me/wavecraftmusic/42")
        _, url, kw = f.calls[0]
        self.assertIn("bot123:abc/sendVideo", url)
        self.assertIn(REL.youtube_url, kw["data"]["reply_markup"])
        self.assertIn("#FusionMetal", kw["data"]["caption"])

    def test_discord_posts_the_link(self):
        f = self.fake([("POST", "hooks/1/x", (200, {"id": "m1", "channel_id": "c1"})),
                       ("GET", "hooks/1/x", (200, {"guild_id": "g1", "name": "releases"}))])
        p, profile = build("discord")
        self.env(SOCIAL_TEST_DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/1/x")
        ctx = self.ctx(profile, clip=False)
        done = p.publish(p.compose(REL, ctx), REL, ctx)
        self.assertEqual(done.url, "https://discord.com/channels/g1/c1/m1")
        self.assertIn(REL.youtube_url, f.find("POST", "hooks")[0][2]["json"]["content"])

    def test_bluesky_video(self):
        blob = {"$type": "blob", "ref": {"$link": "bafy"}, "mimeType": "video/mp4", "size": 9}
        f = self.fake([
            ("POST", "createSession", (200, {"accessJwt": "jwt", "did": "did:plc:abc", "handle": "wave.bsky.social",
                                             "didDoc": {"service": [{"id": "#atproto_pds",
                                                                     "serviceEndpoint": "https://pds.example.com"}]}})),
            ("GET", "getServiceAuth", (200, {"token": "svc"})),
            ("POST", "uploadVideo", (200, {"jobId": "job1", "state": "JOB_STATE_CREATED"})),
            ("GET", "getJobStatus", [(200, {"jobStatus": {"state": "JOB_STATE_ENCODING"}}),
                                     (200, {"jobStatus": {"state": "JOB_STATE_COMPLETED", "blob": blob}})]),
            ("POST", "createRecord", (200, {"uri": "at://did:plc:abc/app.bsky.feed.post/3kxyz", "cid": "c"})),
        ])
        p, profile = build("bluesky", {"handle": "wave.bsky.social"})
        self.env(SOCIAL_TEST_BLUESKY_APP_PASSWORD="pw")
        ctx = self.ctx(profile)
        done = p.publish(p.compose(REL, ctx), REL, ctx)

        self.assertEqual(done.url, "https://bsky.app/profile/wave.bsky.social/post/3kxyz")
        self.assertEqual(f.find("GET", "getServiceAuth")[0][2]["params"]["aud"], "did:web:pds.example.com")
        self.assertEqual(f.find("POST", "uploadVideo")[0][2]["headers"]["Authorization"], "Bearer svc")
        method, url, kw = f.find("POST", "createRecord")[0]
        self.assertTrue(url.startswith("https://pds.example.com/"))
        record = kw["json"]["record"]
        self.assertEqual(record["embed"]["video"], blob)
        self.assertEqual(record["embed"]["aspectRatio"], {"width": 360, "height": 640})
        self.assertLessEqual(len(record["text"]), 300)
        self.assertTrue(any(ft["features"][0].get("uri") == REL.youtube_url for ft in record["facets"]))

    def test_bluesky_link_card_without_a_clip(self):
        f = self.fake([
            ("POST", "createSession", (200, {"accessJwt": "jwt", "did": "did:plc:abc", "handle": "w.bsky.social"})),
            ("GET", "plc.directory", (200, {"service": [{"id": "#atproto_pds", "serviceEndpoint": "https://pds.x"}]})),
            ("GET", "i.ytimg.com", FakeResponse(200, None, content=b"\xff\xd8jpeg")),
            ("POST", "uploadBlob", (200, {"blob": {"ref": "img"}})),
            ("POST", "createRecord", (200, {"uri": "at://did:plc:abc/app.bsky.feed.post/3k", "cid": "c"})),
        ])
        p, profile = build("bluesky", {"handle": "w.bsky.social"})
        self.env(SOCIAL_TEST_BLUESKY_APP_PASSWORD="pw")
        ctx = self.ctx(profile, clip=False)
        p.publish(p.compose(REL, ctx), REL, ctx)
        external = f.find("POST", "createRecord")[0][2]["json"]["record"]["embed"]["external"]
        self.assertEqual(external["uri"], REL.youtube_url)
        self.assertEqual(external["thumb"], {"ref": "img"})

    def test_mastodon_waits_for_the_video(self):
        f = self.fake([
            ("POST", "/api/v2/media", (202, {"id": "m1", "url": None})),
            ("GET", "/api/v1/media/m1", [(206, {"id": "m1", "url": None}), (200, {"id": "m1", "url": "https://f/x.mp4"})]),
            ("POST", "/api/v1/statuses", (200, {"id": "s1", "url": "https://mastodon.social/@w/s1"})),
        ])
        p, profile = build("mastodon", {"instance": "mastodon.social"})
        self.env(SOCIAL_TEST_MASTODON_ACCESS_TOKEN="tok")
        ctx = self.ctx(profile)
        done = p.publish(p.compose(REL, ctx), REL, ctx)
        self.assertEqual(done.url, "https://mastodon.social/@w/s1")
        _, url, kw = f.find("POST", "/api/v1/statuses")[0]
        self.assertEqual(url, "https://mastodon.social/api/v1/statuses")
        self.assertEqual(kw["json"]["media_ids"], ["m1"])
        self.assertEqual(kw["headers"]["Idempotency-Key"], "AbCdEfGhIjK-mastodon")
        self.assertEqual(len(f.find("GET", "/api/v1/media/m1")), 2)

    def test_tumblr_video_post_with_link_and_tags(self):
        f = self.fake([("POST", "/blog/wavecraftmusic/posts", (201, {"meta": {"status": 201},
                                                                    "response": {"id_string": "123"}}))])
        p, profile = build("tumblr", {"blog": "wavecraftmusic.tumblr.com"})
        self.env(**{f"SOCIAL_TEST_TUMBLR_{k}": "x" for k in ("CONSUMER_KEY", "CONSUMER_SECRET", "TOKEN", "TOKEN_SECRET")})
        ctx = self.ctx(profile)
        done = p.publish(p.compose(REL, ctx), REL, ctx)
        self.assertEqual(done.url, "https://www.tumblr.com/wavecraftmusic/123")
        payload = json.loads(f.calls[0][2]["files"]["json"][1])
        self.assertEqual(payload["content"][0], {"type": "video", "media": {"type": "video/mp4", "identifier": "clip"}})
        self.assertEqual(payload["content"][-1]["url"], REL.youtube_url)
        self.assertTrue(payload["tags"].startswith("fusion metal,anime music,ai music"))
        self.assertNotIn("#", " ".join(b.get("text", "") for b in payload["content"]))

    def test_threads_refreshes_then_posts_the_link(self):
        f = self.fake([
            ("GET", "refresh_access_token", (200, {"access_token": "fresh", "expires_in": 5184000})),
            ("GET", "/v1.0/me", (200, {"id": "USER1"})),
            ("POST", "/USER1/threads_publish", (200, {"id": "POST1"})),
            ("POST", "/USER1/threads", (200, {"id": "BOX1"})),
            ("GET", "/BOX1", [(200, {"status": "IN_PROGRESS"}), (200, {"status": "FINISHED"})]),
            ("GET", "/POST1", (200, {"permalink": "https://www.threads.net/@w/post/abc"})),
        ])
        p, profile = build("threads")
        self.env(SOCIAL_TEST_THREADS_ACCESS_TOKEN="old")
        ctx = self.ctx(profile, clip=False)
        done = p.publish(p.compose(REL, ctx), REL, ctx)
        self.assertEqual(done.url, "https://www.threads.net/@w/post/abc")
        data = f.find("POST", "/USER1/threads")[0][2]["data"]
        self.assertEqual((data["media_type"], data["link_attachment"], data["access_token"]),
                         ("TEXT", REL.youtube_url, "fresh"))
        self.assertEqual(data["text"].count("#"), 1)                  # Threads: one topic tag
        self.assertEqual(TokenStore(profile.data_dir / "tokens.json").get("threads", "access_token", "old"), "fresh")

    def test_threads_video_comes_from_the_hub(self):
        f = self.fake([
            ("GET", "refresh_access_token", (400, {"error": {"message": "too new"}})),
            ("POST", "/U/threads_publish", (200, {"id": "P"})),
            ("POST", "/U/threads", (200, {"id": "B"})),
            ("GET", "/B", (200, {"status": "FINISHED"})),
            ("GET", "/P", (200, {"permalink": "https://www.threads.net/@w/post/v"})),
        ])
        p, profile = build("threads", {"user_id": "U"})
        self.env(SOCIAL_TEST_THREADS_ACCESS_TOKEN="tok")
        ctx = self.ctx(profile, clip_url="https://wave.pages.dev/c/AbCdEfGhIjK.mp4")
        p.publish(p.compose(REL, ctx), REL, ctx)
        data = f.find("POST", "/U/threads")[0][2]["data"]
        self.assertEqual((data["media_type"], data["video_url"]), ("VIDEO", "https://wave.pages.dev/c/AbCdEfGhIjK.mp4"))

    def test_facebook_reel_then_link_comment(self):
        f = self.fake([
            ("POST", "/PAGE1/video_reels", [(200, {"video_id": "VID1",
                                                   "upload_url": "https://rupload.facebook.com/video-upload/v25.0/VID1"}),
                                            (200, {"success": True})]),
            ("POST", "rupload.facebook.com", (200, {"success": True})),
            ("GET", "/VID1", [(200, {"status": {"video_status": "processing", "publishing_phase": {"status": "not_started"}}}),
                              (200, {"status": {"video_status": "ready", "publishing_phase": {"status": "complete"}}})]),
            ("POST", "/VID1/comments", (200, {"id": "cm1"})),
        ])
        p, profile = build("facebook", {"page_id": "PAGE1"})
        self.env(SOCIAL_TEST_FACEBOOK_PAGE_TOKEN="PT")
        ctx = self.ctx(profile)
        post = p.compose(REL, ctx)
        done = p.publish(post, REL, ctx)
        self.assertEqual(done.url, "https://www.facebook.com/reel/VID1")
        up = f.find("POST", "rupload.facebook.com")[0][2]["headers"]
        self.assertEqual((up["Authorization"], up["offset"], up["file_size"]),
                         ("OAuth PT", "0", str(post.clip.stat().st_size)))
        finish = f.find("POST", "/PAGE1/video_reels")[1][2]["data"]
        self.assertEqual((finish["upload_phase"], finish["video_state"]), ("finish", "PUBLISHED"))
        self.assertIn("link in the comments", finish["description"])
        self.assertIn(REL.youtube_url, f.find("POST", "/VID1/comments")[0][2]["data"]["message"])

    def test_instagram_reel_through_the_page(self):
        f = self.fake([
            ("GET", "/PAGE1", (200, {"instagram_business_account": {"id": "IG1"}})),
            ("POST", "/IG1/media_publish", (200, {"id": "MEDIA1"})),
            ("POST", "/IG1/media", (200, {"id": "BOX1", "uri": "https://rupload.facebook.com/ig-api-upload/v25.0/BOX1"})),
            ("POST", "rupload.facebook.com", (200, {"success": True})),
            ("GET", "/BOX1", [(200, {"status_code": "IN_PROGRESS"}), (200, {"status_code": "FINISHED"})]),
            ("GET", "/MEDIA1", (200, {"permalink": "https://www.instagram.com/reel/abc/"})),
        ])
        p, profile = build("instagram", {"page_id": "PAGE1", "access_token_env": "SOCIAL_TEST_FACEBOOK_PAGE_TOKEN"})
        self.env(SOCIAL_TEST_FACEBOOK_PAGE_TOKEN="PT")
        ctx = self.ctx(profile)
        done = p.publish(p.compose(REL, ctx), REL, ctx)
        self.assertEqual(done.url, "https://www.instagram.com/reel/abc/")
        box = f.find("POST", "/IG1/media")[0][2]["data"]
        self.assertEqual((box["media_type"], box["upload_type"], box["share_to_feed"]), ("REELS", "resumable", "true"))
        self.assertIn("link in bio", box["caption"])
        self.assertLessEqual(box["caption"].count("#"), 5)
        self.assertEqual(f.find("POST", "rupload.facebook.com")[0][1],
                         "https://rupload.facebook.com/ig-api-upload/v25.0/BOX1")

    def test_instagram_needs_a_clip_and_says_so(self):
        p, profile = build("instagram", {"page_id": "PAGE1"})
        with self.assertRaises(http.Skip):
            p.compose(REL, self.ctx(profile, clip=False))

    def test_instagram_login_route_needs_the_hub(self):
        self.fake([])
        p, profile = build("instagram", {"login": "instagram", "user_id": "IG1"})
        self.env(SOCIAL_TEST_INSTAGRAM_ACCESS_TOKEN="tok")
        ctx = self.ctx(profile)
        with mock.patch("social.platforms.instagram.refresh_weekly"):
            with self.assertRaisesRegex(http.PlatformError, "public URL"):
                p.publish(p.compose(REL, ctx), REL, ctx)

    def test_youtube_playlist_rules(self):
        p, _ = build("youtube", {"all": "All Songs", "other": "Misc",
                                 "playlists": {"Metal": ["metal"], "Rock": ["rock", "punk"]}})
        self.assertEqual(p.playlists_for(REL), ["Metal", "All Songs"])
        self.assertEqual(p.playlists_for(Release("AbCdEfGhIjK", "x", genre="Punk Rock")), ["Rock", "All Songs"])
        self.assertEqual(p.playlists_for(Release("AbCdEfGhIjK", "x", genre="Jazz")), ["Misc", "All Songs"])


# ---------- the hub page ----------

class HubPage(unittest.TestCase):
    def test_page_and_redirects(self):
        profile = make_profile(hub={"mode": "auto", "url": "https://wave.pages.dev", "project": "wave"})
        hub = Hub(profile)
        hub._save(hub.with_release(REL))
        newest = Release("ZyXwVuTsRqP", name="Burnt <Horizon>", genre="Industrial Metal", tagline="Leaving")
        site = hub.build(hub.with_release(newest), clip=CLIP if HAS_FFMPEG else None)

        page = (site / "index.html").read_text(encoding="utf-8")
        self.assertIn("Burnt &lt;Horizon&gt;", page)                 # escaped
        self.assertIn("Veil of Devotion", page)                       # listed under earlier songs
        self.assertIn("🎧 AI-assisted music", page)
        routes = (site / "_redirects").read_text(encoding="utf-8")
        self.assertIn("/latest https://youtu.be/ZyXwVuTsRqP 302", routes)
        self.assertIn("/subscribe https://www.youtube.com/@test?sub_confirmation=1 302", routes)
        self.assertIn("/s/veil-of-devotion https://youtu.be/AbCdEfGhIjK 302", routes)
        if HAS_FFMPEG:
            self.assertIn('src="c/ZyXwVuTsRqP.mp4"', page)
            self.assertTrue((site / "c" / "ZyXwVuTsRqP.mp4").is_file())

    def test_same_name_songs_get_different_links(self):
        hub = Hub(make_profile(hub={"mode": "auto"}))
        hub._save(hub.with_release(REL))
        again = hub.with_release(Release("QqQqQqQqQqQ", name="Veil of Devotion"))
        self.assertEqual([r["slug"] for r in again], ["veil-of-devotion-qqqqqq", "veil-of-devotion"])


if __name__ == "__main__":
    unittest.main()
