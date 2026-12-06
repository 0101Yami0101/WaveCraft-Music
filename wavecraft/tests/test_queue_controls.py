"""
Tests for the queue controls: the settings registry (defaults, changes,
resets, bad values, the older per-knob files), the order songs are taken in
(/next pins, /hold, newest or oldest), and the Telegram helpers built on
them. No cloud: the settings live in a temp folder, songs are dicts.

    python -m unittest tests.test_queue_controls -v
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services import settings, songstore


class SettingsRegistry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(settings, "_DIR", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ, {})
        env.start()
        self.addCleanup(env.stop)
        for s in settings.SETTINGS.values():
            os.environ.pop(s.env, None)

    def test_defaults_run_everything_automatically(self):
        self.assertEqual(settings.get("order"), "newest")
        self.assertEqual(settings.get("short_delay"), 6)
        self.assertEqual(settings.get("daily_limit"), 1)
        self.assertEqual(settings.get("sharing"), "on")
        self.assertEqual(settings.source("order"), "default")

    def test_set_and_reset(self):
        self.assertEqual(settings.set_value("order", "Oldest"), "oldest")
        self.assertEqual((settings.get("order"), settings.source("order")), ("oldest", "set"))
        self.assertEqual(settings.reset("order"), "newest")

    def test_bad_values_say_what_is_allowed(self):
        with self.assertRaisesRegex(ValueError, "newest, oldest"):
            settings.set_value("order", "random")
        with self.assertRaisesRegex(ValueError, "0 to 72"):
            settings.set_value("short_delay", "100")
        with self.assertRaisesRegex(ValueError, "No setting called"):
            settings.set_value("colour", "red")

    def test_secret_value_sits_between_default_and_a_change(self):
        os.environ["YTAUTO_DAILY_UPLOAD_LIMIT"] = "3"
        self.assertEqual((settings.get("daily_limit"), settings.source("daily_limit")), (3, "env"))
        settings.set_value("daily_limit", "2")
        self.assertEqual(settings.get("daily_limit"), 2)

    def test_reads_what_the_older_commands_wrote(self):
        # /limit, /cap etc. write {"value": n} into the same files.
        (settings._DIR).mkdir(parents=True, exist_ok=True)
        settings.SETTINGS["backlog_cap"].path.write_text(json.dumps({"value": 12}))
        self.assertEqual(settings.get("backlog_cap"), 12)

    def test_a_corrupt_stored_value_falls_back_to_the_default(self):
        settings._DIR.mkdir(parents=True, exist_ok=True)
        settings.SETTINGS["bg_loop"].path.write_text(json.dumps({"value": "sideways"}))
        self.assertEqual(settings.get("bg_loop"), "lightning")

    def test_describe_lists_every_setting(self):
        text = "\n".join(settings.describe())
        for name in settings.SETTINGS:
            self.assertIn(name, text)


def song(run_id, created, **extra):
    return {"run_id": run_id, "song_name": run_id.title(), "genre": "g", "created_at": created, **extra}


class Order(unittest.TestCase):
    A, B, C = song("a", 100), song("b", 200), song("c", 300)

    def ids(self, songs):
        return [s["run_id"] for s in songs]

    def test_newest_first_by_default(self):
        self.assertEqual(self.ids(songstore.ordered([self.A, self.B, self.C])), ["c", "b", "a"])

    def test_oldest_first_when_set(self):
        self.assertEqual(self.ids(songstore.ordered([self.C, self.A, self.B], "oldest")), ["a", "b", "c"])

    def test_pinned_go_first_latest_pin_first(self):
        a, b = song("a", 100, pinned_at=5), song("b", 200, pinned_at=9)
        self.assertEqual(self.ids(songstore.ordered([a, b, self.C])), ["b", "a", "c"])

    def test_held_songs_are_skipped_or_listed_last(self):
        held = song("h", 999, held=True)
        self.assertEqual(self.ids(songstore.ordered([held, self.A])), ["a"])
        self.assertEqual(self.ids(songstore.ordered([held, self.A], include_held=True)), ["a", "h"])


class PinAndHold(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = tmp.name
        d = Path(self.data) / "songs" / "r1"
        d.mkdir(parents=True)
        (d / songstore.META_NAME).write_text(json.dumps(song("r1", 1, held=True)))

    def test_pin_releases_a_hold(self):
        meta = songstore.pin("r1", data_dir=self.data)
        self.assertIn("pinned_at", meta)
        self.assertNotIn("held", meta)

    def test_hold_drops_a_pin_and_unhold_releases(self):
        songstore.pin("r1", data_dir=self.data)
        meta = songstore.set_held("r1", True, data_dir=self.data)
        self.assertTrue(meta["held"])
        self.assertNotIn("pinned_at", meta)
        self.assertNotIn("held", songstore.set_held("r1", False, data_dir=self.data))


try:
    import modal_app
except Exception:                       # modal/fastapi not installed
    modal_app = None


@unittest.skipIf(modal_app is None, "modal_app not importable here")
class TelegramSide(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(settings, "_DIR", Path(tmp.name)),
                  mock.patch.object(modal_app, "volume")):
            p.start()
            self.addCleanup(p.stop)
        waiting = [song("old", 100), song("new", 300), song("pinned", 50, pinned_at=1), song("held", 400, held=True)]
        ready = [song("done", 10)]
        lister = lambda status=None, data_dir="/data": {               # noqa: E731
            songstore.STATUS_AWAITING_ART: waiting, songstore.STATUS_READY: ready}.get(status, [])
        p = mock.patch.object(songstore, "list_songs", side_effect=lister)
        p.start()
        self.addCleanup(p.stop)

    def test_queue_numbers_follow_the_order_and_mark_pins_and_holds(self):
        text = modal_app._queue_summary_text()
        lines = [l.strip() for l in text.splitlines() if l.strip()[:2] in ("1.", "2.", "3.", "4.", "5.")]
        self.assertTrue(lines[0].startswith("1. 📌 Pinned"))
        self.assertTrue(lines[1].startswith("2. New"))
        self.assertTrue(lines[2].startswith("3. Old"))
        self.assertTrue(lines[3].startswith("4. ⏸ Held"))
        self.assertTrue(lines[4].startswith("5. Done"))

    def test_numbers_mean_the_same_song_everywhere(self):
        self.assertEqual(modal_app._nth_active_song(2)["run_id"], "new")
        self.assertEqual(modal_app._pending_art_songs()[3]["run_id"], "held")

    def test_set_and_reset_through_telegram(self):
        self.assertEqual(modal_app._apply_setting("order", "oldest"), "order set to oldest.")
        self.assertTrue(modal_app._queue_summary_text().count("Order: oldest first"))
        self.assertEqual(modal_app._apply_setting("order", "reset"), "order reset to newest.")
        self.assertIn("newest, oldest", modal_app._apply_setting("order", "sideways"))

    def test_status_names_what_goes_next(self):
        text = modal_app._status_text()
        self.assertIn("Next artwork: Pinned", text)
        self.assertIn("Next to publish: Done", text)
        self.assertIn("short_delay = 6", text)


if __name__ == "__main__":
    unittest.main()
