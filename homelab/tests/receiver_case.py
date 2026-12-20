import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch


class Case(unittest.TestCase):
    def test_ingestion(self):
        os.environ["BIRDHOUSE_PLAYBACK_CACHE"] = str(Path(os.environ["STORAGE_ROOT"]).parent / "playback")
        from app import worker
        from app.database import engine
        self.addCleanup(engine.dispose)
        from app.main import app
        from fastapi.testclient import TestClient

        media = Path(os.environ["STORAGE_ROOT"])
        self.assertTrue((media / "thumbnails").is_symlink())
        clip = subprocess.check_output([
            "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
            "color=blue:s=160x120:d=2", "-c:v", "mpeg4", "-f", "matroska", "-"
        ])
        with TestClient(app) as client:
            for code in (201, 200):
                result = client.post("/api/birdhouse/events", headers={
                    "Authorization": "Bearer fixture", "Idempotency-Key": "pilot"
                }, files={"metadata": ("pilot.json", b'{"event_id":"pilot"}'),
                          "clip": ("pilot.mkv", clip)})
                self.assertEqual(result.status_code, code)
                self.assertEqual(result.json(), dict(ok=True, event_id="pilot", duplicate=code == 200, sha256=hashlib.sha256(clip).hexdigest()))
            self.assertFalse(list((media / "incoming").iterdir()))
            job = worker.claim_event()
            self.assertIsNotNone(job)
            if shutil.which("ffprobe"):
                worker.process_event(job)
            else:
                with patch.object(worker, "probe_duration", return_value=None):
                    worker.process_event(job)
            self.assertIsNone(worker.claim_event())
            auth = ("tester", "fixture")
            self.assertEqual(client.get("/events/pilot/clip", auth=auth).content, clip)
            jpeg = client.get("/events/pilot/thumbnail", auth=auth)
            self.assertEqual(jpeg.status_code, 200)
            self.assertTrue(jpeg.content.startswith(b"\xff\xd8"))
            self.assertEqual(next((media.parent / "thumbs").rglob("*.jpg")).read_bytes(), jpeg.content)

            player = "/events/pilot/play.mp4"
            self.assertEqual(client.get(player).status_code, 401)
            mp4 = client.get(player, auth=auth)
            self.assertEqual(mp4.status_code, 200)
            self.assertIn(b"avc1", mp4.content)
            partial = client.get(player, auth=auth, headers={"Range": "bytes=0-63"})
            self.assertEqual(partial.status_code, 206)
            self.assertEqual(partial.content, mp4.content[:64])
            self.assertEqual(client.get("/events/pilot/clip", auth=auth).content, clip)
            url = "/events/pilot/feedback"
            headers = {"X-Birdhouse-Review": "1"}
            bird = {"label": "bird", "species": "Test", "notes": "Motion"}
            self.assertEqual(client.put(url, json=bird, headers=headers).status_code, 401)
            self.assertEqual(client.put(url, auth=auth, json=bird).status_code, 403)
            self.assertEqual(client.put(url, auth=auth, json=bird, headers=headers).status_code, 200)
            self.assertIn("Bird confirmed", client.get("/", auth=auth).text)
            self.assertEqual(client.get(url, auth=auth).json()["species"], "Test")
            self.assertEqual(client.put(url, auth=auth, json={"label":"empty"}, headers=headers).status_code, 200)
            self.assertNotIn("Bird confirmed", client.get("/", auth=auth).text)
            self.assertEqual(client.get(url, auth=auth).json()["species"], "")
            self.assertEqual(len(client.get("/api/feedback", auth=auth).json()), 1)
