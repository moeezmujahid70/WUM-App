import threading
import time
import unittest
from unittest import mock

import requests

import ai_client
from tests.test_ai_client import FakeResponse, settings

DEFAULT_INTERVAL = getattr(ai_client, "MIN_REQUEST_INTERVAL", 0.001)
OK = FakeResponse(200, {"status": "ok", "answer": "Hi"})


class ScriptedSession:
    """Returns the given outcomes in order, then OK; records call overlap."""

    def __init__(self, *outcomes, work=0):
        self.outcomes = list(outcomes)
        self.work = work
        self.starts = []
        self.active = self.max_active = 0
        self.lock = threading.Lock()

    def post(self, url, **kwargs):
        with self.lock:
            self.starts.append(time.monotonic())
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            outcome = self.outcomes.pop(0) if self.outcomes else OK
        time.sleep(self.work)
        with self.lock:
            self.active -= 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class PacingTest(unittest.TestCase):

    def setUp(self):
        ai_client.reset()
        for name, value in (("MIN_REQUEST_INTERVAL", 0.03), ("RETRY_DELAYS", (0.01, 0.01))):
            patcher = mock.patch.object(ai_client, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(ai_client.reset)

    def ask(self, session, **overrides):
        return ai_client.generate_text("p", config=settings(**overrides), session=session)

    def test_many_threads_send_one_spaced_request_at_a_time(self):
        session = ScriptedSession(work=0.01)
        threads = [threading.Thread(target=self.ask, args=(session,)) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(session.starts), 8)
        self.assertEqual(session.max_active, 1)
        gaps = [b - a for a, b in zip(session.starts, session.starts[1:])]
        self.assertGreaterEqual(min(gaps), 0.029)

    def test_default_pace_stays_under_the_server_limit(self):
        self.assertLess(60 / DEFAULT_INTERVAL, 10)

    def test_timeout_and_rate_limit_are_retried(self):
        session = ScriptedSession(
            requests.exceptions.ReadTimeout("slow"), FakeResponse(429, ValueError("html")))
        self.assertEqual(self.ask(session), "Hi")
        self.assertEqual(len(session.starts), 3)

    def test_permanent_errors_are_not_retried(self):
        for response in (
            FakeResponse(401, {"error": "Unauthorized"}),
            FakeResponse(502, {"error": "filtered", "retryable": False}),
        ):
            session = ScriptedSession(response)
            with self.assertRaises(ai_client.AIError):
                self.ask(session)
            self.assertEqual(len(session.starts), 1)

    def test_server_down_fails_fast_for_the_rest_of_the_queue(self):
        down = ScriptedSession(*[requests.exceptions.ReadTimeout("x")] * 3)
        with self.assertRaises(ai_client.AIError):
            self.ask(down)
        self.assertEqual(len(down.starts), 3)

        with self.assertRaisesRegex(ai_client.AIError, "ReadTimeout"):
            self.ask(down)
        self.assertEqual(len(down.starts), 3)

        ai_client.reset()
        self.assertEqual(self.ask(down), "Hi")

    def test_cancel_stops_waiting_without_calling_the_server(self):
        session = ScriptedSession()
        with self.assertRaises(ai_client.AIError):
            self.ask(session, cancel=True)
        self.assertEqual(session.starts, [])


if __name__ == "__main__":
    unittest.main()
