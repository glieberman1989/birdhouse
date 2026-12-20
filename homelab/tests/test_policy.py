from datetime import datetime, timezone, timedelta
from pathlib import Path
import unittest
from unittest.mock import patch

from app.policy import Deferred, Policy, check


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.now = datetime(2026, 12, 20, 2, tzinfo=timezone.utc)
        self.old = [Path(f"20261001T000000Z-{i}.mkv") for i in range(11)]

    def test_night_boundaries_and_dst(self):
        for hour, expected in ((5, False), (6, True), (13, True), (14, False)):
            self.assertEqual(self.policy.overnight(self.now.replace(hour=hour)), expected)
        self.assertTrue(self.policy.overnight(self.now.replace(month=7, hour=5)))
        self.assertFalse(self.policy.overnight(self.now.replace(month=7, hour=13)))

    def test_bulk_and_fresh(self):
        self.assertEqual(self.policy.eligible(self.old, self.now), [])
        self.assertEqual(self.policy.eligible(self.old[:10], self.now), self.old[:10])
        self.assertEqual(self.policy.eligible(self.old, self.now.replace(hour=8)), self.old)
        fresh = [Path(f"20261220T015959Z-{i}.mkv") for i in range(11)]
        self.assertEqual(self.policy.eligible(self.old + fresh[:1], self.now), fresh[:1])
        self.assertEqual(self.policy.eligible(self.old + fresh, self.now), [])

    def test_cold_and_warm_vram_reserve(self):
        def reason(models, free, busy=0):
            return self.policy.reason(models, "gemma", free, busy, self.now)
        warm = [{"name": "gemma", "expires_at": (self.now + timedelta(seconds=30)).isoformat()}]
        self.assertIsNone(reason([], 16384))
        self.assertTrue(reason([], 16383))
        self.assertIsNone(reason(warm, 6144))
        self.assertTrue(reason(warm, 6143))
        self.assertTrue(reason([], 24000, 20))
        self.assertTrue(reason(warm + [{"name": "qwen"}], 24000))
        warm[0]["expires_at"] = (self.now + timedelta(minutes=5)).isoformat()
        self.assertTrue(reason(warm, 24000))

    def test_fail_closed(self):
        with patch("app.policy.urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(Deferred):
                check(self.policy, "http://localhost", "gemma")
        with patch("app.policy.telemetry", return_value=([{}], 22000, 0)):
            with self.assertRaises(Deferred):
                check(self.policy, "http://localhost", "gemma")

    def test_short_keep_alive_is_per_request(self):
        from app.vision import predict
        with patch("app.vision.urllib.request.urlopen") as send, patch(
            "app.vision.json.load", return_value={
                "message": {"content": '{"label":"empty","observation":"empty"}'}
            }
        ):
            predict(b"frame", "gemma3:12b", "http://localhost")
        import json
        self.assertEqual(json.loads(send.call_args.args[0].data)["keep_alive"], "30s")
