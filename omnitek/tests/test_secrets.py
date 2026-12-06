"""
Live containers reuse WaveCraft's "ytauto" secret for its Gemini key only (owner, 2026-12-05): everything else
of WaveCraft's is dropped at start, and OmniteK's own entries (OMNITEK_SECRET_*) take their usual names.

    python -m unittest tests.test_secrets -v
"""
import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent


def load_app():
    spec = importlib.util.spec_from_file_location("modal_app_under_test", HERE / "modal_app.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, {"OMNITEK_DRY": "1"}):
        spec.loader.exec_module(module)
    return module


class Secrets(unittest.TestCase):
    def test_only_the_gemini_key_survives_from_wavecraft_and_omniteks_own_entries_win(self):
        app = load_app()
        env = {"GEMINI_API_KEY": "g", "TELEGRAM_BOT_TOKEN": "wavecraft-bot", "YOUTUBE_REFRESH_TOKEN": "yt",
               "YOUTUBE_CLIENT_SECRET": "c", "PEXELS_API_KEY": "p", "OMNITEK_SECRET_TELEGRAM_BOT_TOKEN": "omni-bot",
               "OMNITEK_SECRET_TELEGRAM_WEBHOOK_SECRET": "w", "HOME": "/root"}
        with mock.patch.dict(os.environ, env, clear=True):
            app._own_secrets()
            self.assertEqual(dict(os.environ), {"GEMINI_API_KEY": "g", "TELEGRAM_BOT_TOKEN": "omni-bot",
                                                "TELEGRAM_WEBHOOK_SECRET": "w", "HOME": "/root"})


if __name__ == "__main__":
    unittest.main()
