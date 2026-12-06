"""
Tests for how services/llm.py rides out a busy Gemini: rounds over the model
chain with growing pauses, Google's own retry hints, dropping models that
can't serve the key, the time budget, the Groq fallback, and re-asking once
for broken JSON. Nothing touches the network; a fake clock stands in for
time, so the waits take no real time.

    python -m unittest tests.test_llm_retry -v
"""
import json
import unittest
from unittest import mock

import requests

from services import llm


def http_error(status: int, body: dict | None = None, headers: dict | None = None):
    resp = requests.Response()
    resp.status_code = status
    resp._content = json.dumps(body or {"error": {"code": status}}).encode()
    resp.headers.update(headers or {})
    return requests.HTTPError(f"{status} error", response=resp)


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class GeminiRounds(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        for p in (mock.patch.object(llm.time, "monotonic", self.clock.monotonic),
                  mock.patch.object(llm.time, "sleep", self.clock.sleep),
                  mock.patch.object(llm.random, "uniform", return_value=0.0)):
            p.start()
            self.addCleanup(p.stop)
        self.chain = [llm.GEMINI_MODEL] + [m for m in llm._GEMINI_MODEL_FALLBACKS if m != llm.GEMINI_MODEL]

    def run_with(self, script, **kw):
        """script: list of outcomes per request, in order; an Exception is raised, a str returned."""
        calls = []

        def fake(model, prompt, temperature, schema, timeout=None):
            calls.append(model)
            out = script.pop(0)
            if isinstance(out, Exception):
                raise out
            return out

        with mock.patch.object(llm, "_gemini_request", side_effect=fake):
            return llm._call_gemini("p", 0.5, {}, **kw), calls

    def test_all_busy_then_answers_after_a_pause(self):
        script = [http_error(503)] * len(self.chain) + ["ok"]
        text, calls = self.run_with(script)
        self.assertEqual(text, "ok")
        self.assertEqual(calls, self.chain + [self.chain[0]])
        self.assertEqual(self.clock.slept, [llm._ROUND_PAUSE_FIRST])

    def test_googles_retry_hint_is_honoured(self):
        hinted = http_error(429, {"error": {"details": [{"retryDelay": "47s"}]}})
        script = [hinted] + [http_error(503)] * (len(self.chain) - 1) + ["ok"]
        self.run_with(script)
        self.assertEqual(self.clock.slept, [47.0])

    def test_pauses_grow_between_rounds(self):
        script = [http_error(503)] * (len(self.chain) * 3) + ["ok"]
        self.run_with(script)
        self.assertEqual(self.clock.slept, [20, 40, 80])

    def test_model_out_of_daily_quota_is_dropped(self):
        daily = http_error(429, {"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}]}})
        script = [daily] + [http_error(503)] * (len(self.chain) - 1) + ["ok"]
        _, calls = self.run_with(script)
        self.assertNotIn(self.chain[0], calls[len(self.chain):])

    def test_preferred_model_gets_one_chance_then_the_chain(self):
        script = [http_error(429), "ok"]
        text, calls = self.run_with(script, preferred="gemini-pro-latest")
        self.assertEqual((text, calls), ("ok", ["gemini-pro-latest", self.chain[0]]))
        self.assertEqual(self.clock.slept, [])

    def test_bad_request_is_not_retried(self):
        with self.assertRaises(requests.HTTPError):
            self.run_with([http_error(400)])

    def test_gives_up_at_the_deadline(self):
        script = [http_error(503)] * 200
        with self.assertRaises(llm.GeminiBusy):
            self.run_with(script, deadline=self.clock.now + 120)
        self.assertLessEqual(sum(self.clock.slept), 120)

    def test_timeouts_count_as_busy(self):
        script = [requests.Timeout("slow")] * len(self.chain) + ["ok"]
        text, _ = self.run_with(script)
        self.assertEqual(text, "ok")


class ChatLevel(unittest.TestCase):
    def test_falls_back_to_groq_when_gemini_gives_up(self):
        with mock.patch.object(llm, "LLM_BACKEND", "gemini"), \
             mock.patch.dict(llm._BACKENDS, {"groq": mock.Mock(return_value="from groq")}), \
             mock.patch.object(llm, "_backend_configured", return_value=True), \
             mock.patch.object(llm, "_call_gemini", side_effect=llm.GeminiBusy("busy")):
            self.assertEqual(llm.chat("p"), "from groq")

    def test_budget_reaches_gemini_as_a_deadline(self):
        with mock.patch.object(llm, "LLM_BACKEND", "gemini"), \
             mock.patch.object(llm, "_backend_configured", return_value=False), \
             mock.patch.object(llm.time, "monotonic", return_value=50.0), \
             mock.patch.object(llm, "_call_gemini", return_value="x") as call:
            llm.chat("p", budget=180, model="m")
        self.assertEqual(call.call_args.kwargs, {"preferred": "m", "deadline": 230.0})

    def test_broken_json_is_asked_for_once_more(self):
        with mock.patch.object(llm, "chat", side_effect=['{"a": 1', '{"a": 2}']) as chat:
            self.assertEqual(llm.chat_json("p"), {"a": 2})
        self.assertEqual(chat.call_count, 2)


if __name__ == "__main__":
    unittest.main()
