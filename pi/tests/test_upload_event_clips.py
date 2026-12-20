import hashlib
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import upload_event_clips as uploader


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.key = self.headers.get("Idempotency-Key")
        self.server.body = self.rfile.read(int(self.headers["Content-Length"]))
        status, body = self.server.reply
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(shutil.which("curl"), "curl required")
class UploadTest(unittest.TestCase):
    def test_acknowledgement_before_cleanup(self):
        server = HTTPServer(("127.0.0.1", 0), Receiver)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/birdhouse/events"
        ack = dict(ok=True, event_id="test1", duplicate=False, sha256=hashlib.sha256(b"disposable footage").hexdigest())
        created = json.dumps(ack).encode()
        duplicate = json.dumps(dict(ack, duplicate=True)).encode()
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(
            uploader, CURL=shutil.which("curl"), UPLOAD_URL=url, UPLOAD_TOKEN=""
        ), patch.dict("os.environ", {"no_proxy": "127.0.0.1"}):
            queue = Path(tmp) / "queued"
            queue.mkdir()
            metadata = queue / "test1.json"
            clip = metadata.with_suffix(".mkv")
            for status, body, accepted in [
                (302, created, False), (503, created, False),
                (200, b"<html>", False), (201, b"[]", False),
                (201, json.dumps(dict(ack, event_id="other")).encode(), False),
                (201, json.dumps(dict(ack, ok=False)).encode(), False),
                (201, json.dumps(dict(ack, sha256="wrong")).encode(), False),
                (200, created, False), (201, duplicate, False),
                (201, created, True), (200, duplicate, True),
            ]:
                with self.subTest(status=status, body=body):
                    metadata.write_text('{"event_id":"test1"}')
                    clip.write_bytes(b"disposable footage")
                    server.reply = status, body
                    self.assertEqual(uploader.upload_one(metadata), accepted)
                    self.assertEqual(server.key, "test1")
                    self.assertIn(b"disposable footage", server.body)
                    self.assertEqual(clip.exists(), not accepted)
                    self.assertEqual(metadata.exists(), not accepted)
                    self.assertFalse((Path(tmp) / "uploaded").exists())

    def test_replaced_clip_is_not_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "event.json"
            meta.write_text('{"event_id":"event"}')
            clip = meta.with_suffix(".mkv")
            clip.write_bytes(b"original")

            def replace(*args):
                clip.write_bytes(b"replacement")
                return True

            with patch.object(uploader, "send", side_effect=replace):
                self.assertFalse(uploader.upload_one(meta))
                self.assertTrue(meta.exists())
                self.assertEqual(clip.read_bytes(), b"replacement")

    def test_empty_sidecar_recovered_for_upload_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp) / "queued"
            queue.mkdir()
            meta = queue / "20260809T211853Z-1234abcd.json"
            meta.touch()
            clip = meta.with_suffix(".mkv")
            clip.touch()
            with patch.object(uploader, "send") as send:
                self.assertFalse(uploader.upload_one(meta))
                send.assert_not_called()
                clip.write_bytes(b"clip")

                def inspect_upload(video, recovered, key):
                    self.assertEqual(video, clip)
                    data = json.loads(Path(recovered).read_text())
                    self.assertEqual(data["event_id"], key)
                    self.assertEqual(data["started_at"], "2026-08-09T21:18:53Z")
                    self.assertEqual(data["metadata_recovered_from"], "filename")
                    return True

                send.side_effect = inspect_upload
                self.assertTrue(uploader.upload_one(meta))
                self.assertFalse(meta.exists())
                self.assertFalse(clip.exists())
