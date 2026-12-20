from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import dashboard


class DashboardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reports = Path(folder.name)
        context = patch.object(dashboard, "REPORTS", self.reports)
        context.start()
        self.addCleanup(context.stop)
        self.now = datetime(2026, 12, 19, 9, tzinfo=dashboard.LOCAL)

    def event(self, key, verdict, age):
        e = SimpleNamespace(event_id=key, file_size=32, received_at=self.now,
                            captured_at=self.now - timedelta(days=age),
                            duration_seconds=5, thumbnail_path="preview.jpg")
        if verdict:
            (self.reports / (key + ".json")).write_text(json.dumps(
                dict(event_id=key, size=32, verdict=verdict)))
        return e

    def test_calendar_cutoff_and_late_upload(self):
        self.assertEqual(dashboard.month_ago(datetime(2024, 3, 31)), datetime(2024, 2, 29))
        self.assertEqual(dashboard.month_ago(datetime(2026, 1, 1)), datetime(2025, 12, 1))
        events = [self.event("old", "no_detection", 31),
                  self.event("edge", "no_detection", 30),
                  self.event("bird", "bird_candidate", 100),
                  self.event("maybe", "review", 100),
                  self.event("waiting", None, 100)]
        groups, hidden = dashboard.catalog(events, self.now)
        self.assertEqual(hidden, 1)
        self.assertEqual([x[0].event_id for x in groups["no_detection"]], ["edge"])
        self.assertTrue(all(len(group) == 1 for group in groups.values()))

    def test_sightings_precede_review_and_pending_is_separate(self):
        events = [self.event("maybe", "review", 50), self.event("bird", "bird_candidate", 90),
                  self.event("pending", None, 80)]
        html = dashboard.render(events, "highlights", 1)
        self.assertLess(html.index("/bird/play.mp4"), html.index("/maybe/play.mp4"))
        self.assertNotIn("/pending/play.mp4", html)
        self.assertIn("/pending/play.mp4", dashboard.render(events, "pending", 1))

    def test_invalid_report_does_not_hide_or_mislabel_clip(self):
        event = self.event("sample", "no_detection", 80)
        event.file_size += 1
        self.assertEqual(dashboard.verdict(event), "pending")
        (self.reports / "sample.json").write_text("truncated")
        self.assertEqual(dashboard.verdict(event), "pending")
