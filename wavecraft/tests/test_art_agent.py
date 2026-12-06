"""
Tests for art_agent.py: snoozing, what each answer in the popup leads to,
failures, and the scheduled task's definition. No windows, no browser, no
network: the queue, the popup, ChatGPT and the upload are faked.

    python -m unittest tests.test_art_agent -v
"""
import datetime as dt
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import art_agent
import local_art

OLD = {"run_id": "run-old", "song_name": "Old Song", "genre": "Fado", "scene": "s", "created_at": 100}
NEW = {"run_id": "run-new", "song_name": "New Song", "genre": "Dub", "scene": "s", "created_at": 200}


class SnoozeTests(unittest.TestCase):
    def test_later_is_two_hours(self):
        now = dt.datetime(2026, 11, 27, 9, 0)
        self.assertEqual(art_agent.snooze_until("later", now), (now + dt.timedelta(hours=2)).timestamp())

    def test_not_today_is_tomorrow_morning(self):
        now = dt.datetime(2026, 11, 27, 23, 30)
        self.assertEqual(art_agent.snooze_until("skip", now), dt.datetime(2026, 11, 28, 6, 0).timestamp())


class CheckAndRunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.patches = [
            mock.patch.object(art_agent, "STATE_PATH", Path(tmp.name) / "state.json"),
            mock.patch.object(art_agent, "notify"),
            # The popup: Go with everything ticked, unless a test says otherwise.
            mock.patch.object(art_agent, "ask", side_effect=lambda songs: ("go", list(songs))),
            mock.patch.object(art_agent, "ART_BATCH", 5),
            mock.patch.object(art_agent, "trigger_publish", return_value=None),
            mock.patch.object(local_art, "fetch_queue", return_value=[NEW, OLD]),
            mock.patch.object(local_art, "make_art", side_effect=self._fake_art),
            mock.patch.object(local_art, "upload_art"),
        ]
        self.tmp = Path(tmp.name)
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def _fake_art(self, song):
        bg, thumb = self.tmp / f"{song['run_id']}_bg.png", self.tmp / f"{song['run_id']}_th.png"
        bg.write_bytes(b"x")
        thumb.write_bytes(b"x")
        return bg, thumb

    def test_go_makes_art_in_the_clouds_order_and_cleans_up(self):
        self.assertEqual(art_agent.check_and_run(), 0)
        order = [c.args[0]["run_id"] for c in local_art.make_art.call_args_list]
        self.assertEqual(order, ["run-new", "run-old"])          # as the queue arrived (newest first)
        self.assertEqual(local_art.upload_art.call_count, 2)
        self.assertEqual(list(self.tmp.glob("*.png")), [])
        art_agent.notify.assert_called_once()
        self.assertEqual(art_agent.load_state()["snooze_until"], 0)

    def test_publish_starts_after_art_and_is_mentioned(self):
        art_agent.check_and_run()
        art_agent.trigger_publish.assert_called_once()
        self.assertIn("Publishing has started", art_agent.notify.call_args.args[0])
        self.assertFalse(art_agent.notify.call_args.kwargs["warning"])

    def test_no_publish_when_nothing_was_uploaded(self):
        local_art.upload_art.side_effect = RuntimeError("down")
        art_agent.check_and_run()
        art_agent.trigger_publish.assert_not_called()

    def test_publish_that_cannot_start_falls_back_to_schedule(self):
        art_agent.trigger_publish.return_value = "not logged in to Modal"
        art_agent.check_and_run()
        text = art_agent.notify.call_args.args[0]
        self.assertIn("not logged in to Modal", text)
        self.assertIn("daily scheduled publish", text)
        self.assertTrue(art_agent.notify.call_args.kwargs["warning"])

    def test_go_does_exactly_the_ticked_songs(self):
        art_agent.ask.side_effect = lambda songs: ("go", [OLD])
        art_agent.check_and_run()
        self.assertEqual([c.args[0]["run_id"] for c in local_art.make_art.call_args_list], ["run-old"])
        self.assertEqual(len(art_agent.ask.call_args.args[0]), 2)     # but every waiting song was offered

    def test_go_with_nothing_ticked_does_nothing(self):
        art_agent.ask.side_effect = lambda songs: ("go", [])
        art_agent.check_and_run()
        local_art.make_art.assert_not_called()
        self.assertGreater(art_agent.load_state()["snooze_until"], time.time())

    def test_now_does_the_default_pick_first_in_the_clouds_order(self):
        with mock.patch.object(art_agent, "ART_BATCH", 1):
            art_agent.check_and_run(now=True)
        self.assertEqual([c.args[0]["run_id"] for c in local_art.make_art.call_args_list], ["run-new"])

    def test_default_tick_is_the_first_song(self):
        with mock.patch.object(art_agent, "ART_BATCH", 1):
            lines = art_agent._summary([dict(NEW, pinned=True), OLD])[1].splitlines()
        self.assertTrue(lines[0].startswith("☑") and "New Song" in lines[0] and "next" in lines[0])
        self.assertTrue(lines[1].startswith("☐") and "Old Song" in lines[1])

    def test_later_snoozes_and_makes_nothing(self):
        art_agent.ask.side_effect = lambda songs: ("later", [])
        art_agent.check_and_run()
        local_art.make_art.assert_not_called()
        self.assertGreater(art_agent.load_state()["snooze_until"], time.time() + 3600)

    def test_snoozed_does_not_even_check_the_queue(self):
        art_agent.save_state({"snooze_until": time.time() + 600})
        art_agent.check_and_run()
        local_art.fetch_queue.assert_not_called()

    def test_now_ignores_snooze_and_skips_the_question(self):
        art_agent.save_state({"snooze_until": time.time() + 600})
        art_agent.check_and_run(now=True)
        art_agent.ask.assert_not_called()
        self.assertEqual(local_art.upload_art.call_count, 2)

    def test_run_by_hand_ignores_the_snooze_but_still_asks(self):
        art_agent.save_state({"snooze_until": time.time() + 600})
        art_agent.check_and_run(ignore_snooze=True)
        art_agent.ask.assert_called_once()

    def test_empty_queue_asks_nothing(self):
        local_art.fetch_queue.return_value = []
        art_agent.check_and_run()
        art_agent.ask.assert_not_called()
        art_agent.notify.assert_not_called()

    def test_offline_is_quiet(self):
        local_art.fetch_queue.side_effect = OSError("no network")
        self.assertEqual(art_agent.check_and_run(), 0)
        art_agent.ask.assert_not_called()
        art_agent.notify.assert_not_called()

    def test_one_failure_does_not_stop_the_other_and_snoozes(self):
        local_art.upload_art.side_effect = [RuntimeError("volume busy"), None]
        self.assertEqual(art_agent.check_and_run(), 1)
        self.assertEqual(local_art.upload_art.call_count, 2)
        text = art_agent.notify.call_args.args[0]
        self.assertIn("New Song", text)                  # the first one, which failed
        self.assertIn("volume busy", text)
        self.assertTrue(art_agent.notify.call_args.kwargs["warning"])
        self.assertGreater(art_agent.load_state()["snooze_until"], time.time())


class TaskXmlTests(unittest.TestCase):
    def test_valid_never_elevated_single_instance(self):
        xml = art_agent.task_xml("PC\\Yami & Co", Path(r"C:\v\pythonw.exe"),
                                 Path(r"D:\p\art_agent.py"), Path(r"D:\p"))
        root = ET.fromstring(xml.split("?>", 1)[1])
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertEqual(root.find(".//t:RunLevel", ns).text, "LeastPrivilege")
        self.assertEqual(root.find(".//t:LogonType", ns).text, "InteractiveToken")
        self.assertEqual(root.find(".//t:MultipleInstancesPolicy", ns).text, "IgnoreNew")
        self.assertEqual(root.find(".//t:UserId", ns).text, "PC\\Yami & Co")
        self.assertEqual(root.find(".//t:Arguments", ns).text, '"D:\\p\\art_agent.py"')
        self.assertIsNotNone(root.find(".//t:SessionStateChangeTrigger", ns))


if __name__ == "__main__":
    unittest.main()
