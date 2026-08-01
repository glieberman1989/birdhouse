import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/birdhouse-test.db")

from fastapi import HTTPException  # noqa: E402
from app.storage import parse_metadata, parse_timestamp  # noqa: E402


class StorageTests(unittest.TestCase):
    def test_metadata_requires_safe_matching_event_identifier(self):
        parsed = parse_metadata(b'{"event_id":"20260801T120000Z-abcd1234"}')
        self.assertEqual(parsed["event_id"], "20260801T120000Z-abcd1234")
        with self.assertRaises(HTTPException):
            parse_metadata(b'{"event_id":"../../etc/passwd"}')

    def test_timestamp_accepts_pi_utc_format(self):
        parsed = parse_timestamp("2026-08-01T12:00:00+00:00")
        self.assertEqual(parsed.year, 2026)


if __name__ == "__main__":
    unittest.main()
