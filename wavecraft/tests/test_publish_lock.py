"""
Tests for the publish lock in modal_app.py: two publish passes must never run
at once, or the same song could be uploaded to YouTube twice. The Modal Dict
is replaced by an in-memory one with the same put-if-absent behaviour, and
the publishing itself is faked.

    python -m unittest tests.test_publish_lock -v
"""
import time
import unittest
from unittest import mock

try:
    import modal_app
except Exception as exc:                                      # modal/fastapi not installed
    modal_app = None
    _why = str(exc)


class FakeDict:
    def __init__(self):
        self.data = {}

    def put(self, key, value, *, skip_if_exists=False):
        if skip_if_exists and key in self.data:
            return False
        self.data[key] = value
        return True

    def get(self, key, default=None):
        return self.data.get(key, default)

    def pop(self, key, default=None):
        return self.data.pop(key, default)


@unittest.skipIf(modal_app is None, "modal_app not importable here")
class PublishLockTests(unittest.TestCase):
    def setUp(self):
        self.locks = FakeDict()
        for p in (mock.patch.object(modal_app, "publish_locks", self.locks),
                  mock.patch.object(modal_app, "_publish_pass_unlocked", return_value=[{"video_id": "v"}])):
            p.start()
            self.addCleanup(p.stop)

    def test_lock_is_released_after_a_pass(self):
        self.assertEqual(modal_app._publish_pass_impl(1), [{"video_id": "v"}])
        self.assertNotIn(modal_app.PUBLISH_LOCK_KEY, self.locks.data)

    def test_lock_is_released_when_a_pass_fails(self):
        modal_app._publish_pass_unlocked.side_effect = RuntimeError("render failed")
        with self.assertRaises(RuntimeError):
            modal_app._publish_pass_impl(1)
        self.assertNotIn(modal_app.PUBLISH_LOCK_KEY, self.locks.data)

    def test_second_pass_is_refused_while_one_runs(self):
        self.locks.put(modal_app.PUBLISH_LOCK_KEY, time.time())
        with self.assertRaises(modal_app.PublishBusy):
            modal_app._publish_pass_impl(1)
        modal_app._publish_pass_unlocked.assert_not_called()
        self.assertIn(modal_app.PUBLISH_LOCK_KEY, self.locks.data)     # the running pass keeps it

    def test_stale_lock_from_a_crashed_pass_is_taken_over(self):
        self.locks.put(modal_app.PUBLISH_LOCK_KEY, time.time() - modal_app.PUBLISH_LOCK_STALE_SECONDS - 60)
        self.assertEqual(modal_app._publish_pass_impl(1), [{"video_id": "v"}])

    def test_cron_waits_for_a_running_pass_then_publishes(self):
        self.locks.put(modal_app.PUBLISH_LOCK_KEY, time.time())
        release = lambda _s: self.locks.pop(modal_app.PUBLISH_LOCK_KEY)  # the other pass finishes
        with mock.patch("time.sleep", side_effect=release), \
             mock.patch.object(modal_app, "_owner_chat_id", return_value=None):
            results = modal_app.publish_pass.get_raw_f()(limit=1, wait_minutes=45)
        self.assertEqual(results, [{"video_id": "v"}])

    def test_without_waiting_a_busy_cron_just_skips(self):
        self.locks.put(modal_app.PUBLISH_LOCK_KEY, time.time())
        with mock.patch.object(modal_app, "_owner_chat_id", return_value=None):
            self.assertEqual(modal_app.publish_pass.get_raw_f()(limit=1), [])
        modal_app._publish_pass_unlocked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
