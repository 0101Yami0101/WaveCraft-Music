import tempfile
import time
import unittest
from unittest import mock


class RetryNow(unittest.TestCase):
    def test_a_failed_upload_is_due_at_once(self):
        import config
        from episodes import runner
        from services import store
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(config, "DATA_DIR", tmp):
            now = time.time()
            store.write("episodes/2026-12-12.json", {"date": "2026-12-12", "status": "failed", "failed_at": now,
                                                     "failed_stage": "video_approved", "attempts": 3,
                                                     "title": "T", "topic": {"title": "T"}})
            self.assertNotIn("2026-12-12", runner.due(now))              # normally waits an hour
            self.assertIn("Retrying 2026-12-12", runner.retry_now())
            self.assertIn("2026-12-12", runner.due(now))                 # now it's due straight away


if __name__ == "__main__":
    unittest.main()
