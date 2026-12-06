"""
Tests for services/llm.py model tiers: each kind of job tries its own model order, and a model whose daily
free quota is gone is skipped for a while instead of being asked again.

    python -m unittest tests.test_tiers -v
"""
import unittest
from unittest import mock

import requests

from services import llm


class Resp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text

    def json(self):
        return {}


class Tiers(unittest.TestCase):
    def setUp(self):
        llm._EXHAUSTED.clear()

    def test_each_job_has_its_own_order_and_can_be_overridden(self):
        self.assertEqual(llm.tier_models("write")[0], "gemini-3.8-flash")
        self.assertEqual(llm.tier_models("light")[0], "gemini-3.1-flash-lite")
        self.assertIsNone(llm.tier_models(None))
        with mock.patch.dict("os.environ", {"GEMINI_TIER_DRAW": "m1, m2"}):
            self.assertEqual(llm.tier_models("draw"), ["m1", "m2"])

    def test_a_model_out_of_quota_today_is_skipped_next_time(self):
        asked = []

        def fake(model, *a, **k):
            asked.append(model)
            if model == "gemini-3.8-flash":
                raise requests.HTTPError(response=Resp(429, "GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
            return "ok"
        with mock.patch.object(llm, "_gemini_request", side_effect=fake):
            self.assertEqual(llm._call_gemini("p", 0.2, None, tier="write"), "ok")
            self.assertEqual(asked, ["gemini-3.8-flash", "gemini-3.6-flash"])
            asked.clear()
            llm._call_gemini("p", 0.2, None, tier="write")
            self.assertEqual(asked, ["gemini-3.6-flash"])                 # not asked again today

    def test_a_second_key_is_extra_quota_after_our_own(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k1"}, clear=False):
            import os
            os.environ.pop("GEMINI_API_KEY_2", None)
            self.assertEqual(llm._slots(["a", "b"]), ["a", "b"])
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k1", "GEMINI_API_KEY_2": "k2"}):
            self.assertEqual(llm._slots(["a", "b"]), ["a", "a#2", "b", "b#2"])
            self.assertEqual((llm._key("a"), llm._key("a#2")), ("k1", "k2"))
            asked = []

            def fake(model, *a, **k):
                asked.append(model)
                if model == "gemini-3.8-flash":
                    raise requests.HTTPError(response=Resp(429, "PerDay"))
                return "ok"
            with mock.patch.object(llm, "_gemini_request", side_effect=fake):
                llm._call_gemini("p", 0.2, None, tier="write")
            self.assertEqual(asked, ["gemini-3.8-flash", "gemini-3.8-flash#2"])   # same good model, other key

    def test_tiered_passes_the_job_along(self):
        with mock.patch.object(llm, "chat_json", return_value={"x": 1}) as cj:
            llm.tiered("draw")("hello", temperature=0.5)
        self.assertEqual(cj.call_args.kwargs["tier"], "draw")


if __name__ == "__main__":
    unittest.main()
