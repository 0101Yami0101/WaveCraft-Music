"""
Tests for scheduling a Short to go public hours after its video: the status
YouTube is sent, the cases that publish at once instead, the delay setting,
and the Telegram note. YouTube itself is faked.

    python -m unittest tests.test_short_schedule -v
"""
import os
import unittest
from unittest import mock

from upload import upload_vid as uv

NOW = 1_800_000_000.0


class ScheduledStatus(unittest.TestCase):
    def test_no_time_means_publish_as_usual(self):
        self.assertEqual(uv.scheduled_status(None, now=NOW), {})

    def test_future_time_is_private_with_publish_at(self):
        status = uv.scheduled_status(NOW + 6 * 3600, now=NOW)
        self.assertEqual(status["privacyStatus"], "private")
        self.assertEqual(status["publishAt"], "2027-01-15T14:00:00Z")

    def test_time_already_due_publishes_now(self):
        self.assertEqual(uv.scheduled_status(NOW + 60, now=NOW), {})
        self.assertEqual(uv.scheduled_status(NOW - 3600, now=NOW), {})

    def test_never_schedules_public_when_uploads_are_meant_to_be_private(self):
        with mock.patch.object(uv, "PRIVACY_STATUS", "private"):
            self.assertEqual(uv.scheduled_status(NOW + 6 * 3600, now=NOW), {})


class UploadSendsTheSchedule(unittest.TestCase):
    def upload(self, publish_at):
        yt = mock.MagicMock()
        yt.videos().insert().execute.return_value = {"id": "vid123"}
        with mock.patch.object(uv, "authenticate_youtube", return_value=yt), \
             mock.patch.object(uv.googleapiclient.http, "MediaFileUpload"), \
             mock.patch.object(uv, "PRIVACY_STATUS", "public"):
            vid = uv.upload_video("v.mp4", "t", "d", ["x"], publish_at=publish_at)
        body = [c.kwargs["body"] for c in yt.videos().insert.call_args_list if "body" in c.kwargs][-1]
        return vid, body["status"]

    def test_scheduled_short(self):
        import time
        vid, status = self.upload(time.time() + 6 * 3600)
        self.assertEqual(vid, "vid123")
        self.assertEqual(status["privacyStatus"], "private")
        self.assertIn("publishAt", status)

    def test_ordinary_video_is_public_straight_away(self):
        _, status = self.upload(None)
        self.assertEqual(status["privacyStatus"], "public")
        self.assertNotIn("publishAt", status)


try:
    import modal_app
except Exception:                       # modal/fastapi not installed
    modal_app = None


@unittest.skipIf(modal_app is None, "modal_app not importable here")
class CloudSide(unittest.TestCase):
    def test_default_delay_is_six_hours(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("YTAUTO_SHORT_DELAY_HOURS", None)
            self.assertEqual(modal_app._short_delay_hours(), 6)

    def test_telegram_note_says_when_the_short_goes_public(self):
        import time
        text = modal_app._published_text([
            {"video_id": "full1", "kind": "video"},
            {"video_id": "short1", "kind": "short", "public_at": time.time() + 6 * 3600},
        ])
        self.assertIn("https://youtu.be/full1", text)
        self.assertIn("goes public in 6.0 h", text)


if __name__ == "__main__":
    unittest.main()
