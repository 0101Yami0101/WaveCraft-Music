"""
Tests for services/youtube.py (uploading, with YouTube faked) and the episode's publish stage.

    python -m unittest tests.test_youtube -v
"""
import json
import os
import unittest
from unittest import mock

from services import youtube

TOKEN = json.dumps({"client_id": "cid", "client_secret": "cs", "refresh_token": "rt",
                    "token_uri": "https://oauth2.googleapis.com/token"})
SCRIPT = {"title": "Why LLMs are <slow>", "format": "short",
          "beats": [{"say": "Your chip writes like a sloth."}, {"say": "Here's the trick."}, {"say": "Third."}],
          "sources": [{"title": "Paper", "url": "https://arxiv.org/abs/1"}]}


class Resp:
    def __init__(self, status=200, body=None, headers=None, text=""):
        self.status_code, self._body, self.headers, self.text = status, body or {}, headers or {}, text

    def json(self):
        return self._body


class Metadata(unittest.TestCase):
    def test_short_metadata_titles_credits_and_tags(self):
        meta = youtube.short_metadata(SCRIPT)
        self.assertEqual(meta["title"], "Why LLMs are slow #Shorts")                 # < > removed, filed as a Short
        self.assertIn("Your chip writes like a sloth. Here's the trick.", meta["description"])
        self.assertNotIn("arxiv.org", meta["description"])                             # no sources list (owner, 2026-12-09)
        self.assertIn("#Shorts", meta["description"])
        self.assertIn("llms", meta["tags"])
        self.assertNotIn("why", meta["tags"])


class Upload(unittest.TestCase):
    def test_not_connected_until_the_login_is_stored(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(youtube.connected())
            with self.assertRaises(youtube.NotConnected):
                youtube.access_token()

    def test_upload_refreshes_the_login_then_sends_the_video(self):
        calls = []

        def post(url, **kw):
            calls.append(("post", url, kw))
            if "oauth2" in url:
                return Resp(body={"access_token": "at"})
            return Resp(headers={"Location": "https://upload/session"})

        def put(url, **kw):
            calls.append(("put", url, kw))
            return Resp(body={"id": "abc123"})

        with mock.patch.dict(os.environ, {youtube.TOKEN_ENV: TOKEN}):
            out = youtube.upload(b"mp4", "T", "D", ["t"], privacy="unlisted", post=post, put=put)
        self.assertEqual(out, {"id": "abc123", "url": "https://youtube.com/shorts/abc123"})
        self.assertEqual(calls[0][2]["data"]["refresh_token"], "rt")
        meta = calls[1][2]["json"]
        self.assertEqual((meta["status"]["privacyStatus"], meta["snippet"]["categoryId"]), ("unlisted", "28"))
        self.assertFalse(meta["status"]["selfDeclaredMadeForKids"])
        self.assertEqual(calls[2][1], "https://upload/session")
        self.assertEqual(calls[2][2]["headers"]["Authorization"], "Bearer at")

    def test_refused_upload_raises(self):
        post = lambda url, **kw: Resp(body={"access_token": "at"}) if "oauth2" in url else Resp(403, text="quotaExceeded")
        with mock.patch.dict(os.environ, {youtube.TOKEN_ENV: TOKEN}), self.assertRaises(RuntimeError):
            youtube.upload(b"mp4", "T", "D", [], post=post, put=None)


class Thumbnail(unittest.TestCase):
    def test_set_thumbnail_sends_the_jpeg(self):
        calls = []

        def post(url, **kw):
            calls.append((url, kw))
            return Resp(body={"access_token": "at"}) if "oauth2" in url else Resp(200)

        with mock.patch.dict(os.environ, {youtube.TOKEN_ENV: TOKEN}):
            youtube.set_thumbnail("abc", b"jpg", post=post)
        url, kw = calls[1]
        self.assertTrue(url.startswith(youtube.THUMB_URL) and "videoId=abc" in url)
        self.assertEqual((kw["data"], kw["headers"]["Content-Type"]), (b"jpg", "image/jpeg"))

    def test_a_403_is_a_refusal_and_big_images_are_rejected_before_sending(self):
        post = lambda url, **kw: Resp(body={"access_token": "at"}) if "oauth2" in url else Resp(403, text="forbidden")
        with mock.patch.dict(os.environ, {youtube.TOKEN_ENV: TOKEN}):
            with self.assertRaises(youtube.Refused):
                youtube.set_thumbnail("abc", b"jpg", post=post)
            with self.assertRaises(ValueError):
                youtube.set_thumbnail("abc", b"x" * (youtube.THUMB_MAX + 1), post=None)


if __name__ == "__main__":
    unittest.main()
