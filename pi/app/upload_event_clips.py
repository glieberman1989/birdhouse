#!/usr/bin/env python3
"""Upload finalized clips and remove local pairs after checksum confirmation."""
import argparse
from datetime import datetime
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
LOG = logging.getLogger("birdhouse-uploader")
QUEUE_DIR = Path(os.getenv("BIRDHOUSE_SPOOL_DIR", "/var/lib/birdhouse/events")) / "queued"
UPLOAD_URL = os.getenv("BIRDHOUSE_UPLOAD_URL", "").strip()
UPLOAD_TOKEN = os.getenv("BIRDHOUSE_UPLOAD_TOKEN", "").strip()
RETRY_SECONDS = int(os.getenv("BIRDHOUSE_UPLOAD_RETRY_SECONDS", "60"))
CURL = os.getenv("BIRDHOUSE_CURL", "/usr/bin/curl")
CONFIG = Path.home() / ".config/birdhouse/uploader.json"


def send(clip, metadata, key):
    command = [
        CURL, "--disable", "--fail", "--silent", "--show-error", "--max-time", "900",
        "--connect-timeout", "15", "--write-out", "\n%{http_code}",
        "-H", f"Idempotency-Key: {key}", "-H", "@-",
        "-F", f"metadata=@{metadata};type=application/json",
        "-F", f"clip=@{clip};type=video/x-matroska", UPLOAD_URL,
    ]
    header = f"Authorization: Bearer {UPLOAD_TOKEN}\n" if UPLOAD_TOKEN else ""
    result = subprocess.run(command, input=header.encode(), capture_output=True, check=False)
    if result.returncode:
        LOG.warning("Upload failed for %s: curl %s", key, result.returncode)
        return False
    body, _, status = result.stdout.rpartition(b"\n")
    try:
        ack = json.loads(body)
    except ValueError:
        return False
    if not (status in (b"200", b"201") and isinstance(ack, dict)
            and ack.get("ok") is True and ack.get("event_id") == key
            and ack.get("duplicate") is (status == b"200")):
        return False
    digest = hashlib.sha256()
    with clip.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if ack.get("sha256") != digest.hexdigest():
        LOG.warning("NAS checksum mismatch for %s", key)
        return False
    return True


def upload_one(metadata_path: Path) -> bool:
    clip = metadata_path.with_suffix(".mkv")
    key = clip.stem
    if not clip.is_file() or not clip.stat().st_size or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", key):
        return False
    original = (clip.stat(), metadata_path.stat())
    raw = metadata_path.read_bytes()
    if raw:
        try:
            meta = json.loads(raw)
        except ValueError:
            return False
        if not isinstance(meta, dict) or meta.get("event_id") != key:
            return False
        ok = send(clip, metadata_path, key)
    else:
        if not re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{8}", key):
            return False
        started = datetime.strptime(key.split("-")[0], "%Y%m%dT%H%M%SZ")
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as recovered:
            json.dump(dict(event_id=key, started_at=started.isoformat()+"Z",
                           filename=clip.name, metadata_recovered_from="filename"), recovered)
            recovered.flush()
            ok = send(clip, recovered.name, key)
    if not ok:
        return False
    # If another process replaced a source during the upload, keep it.
    if any((old.st_dev, old.st_ino, old.st_size, old.st_mtime_ns) !=
           (new.st_dev, new.st_ino, new.st_size, new.st_mtime_ns)
           for old, new in zip(original, (clip.stat(), metadata_path.stat()))):
        LOG.warning("Source changed during upload: %s", key)
        return False
    clip.unlink()
    metadata_path.unlink()
    LOG.info("Verified NAS checksum and removed local pair %s", key)
    return True


def main():
    global UPLOAD_URL, UPLOAD_TOKEN
    parser = argparse.ArgumentParser()
    parser.add_argument("--one", help="Upload one queued event ID then exit")
    args = parser.parse_args()
    if not UPLOAD_URL and CONFIG.is_file():
        settings = json.loads(CONFIG.read_text())
        UPLOAD_URL, UPLOAD_TOKEN = settings["url"], settings["token"]
    if not UPLOAD_URL:
        return 0
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    with (QUEUE_DIR.parent / ".uploader.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        if args.one:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", args.one):
                parser.error("invalid event ID")
            return 0 if upload_one(QUEUE_DIR / (args.one + ".json")) else 1
        delay = RETRY_SECONDS
        while True:
            failures = 0
            for path in sorted(QUEUE_DIR.glob("*.json")):
                try:
                    if upload_one(path):
                        failures = 0
                        delay = RETRY_SECONDS
                        continue
                except (OSError, ValueError):
                    LOG.exception("Cannot upload %s", path.name)
                failures += 1
                if failures >= 3:
                    break
            time.sleep(delay)
            delay = min(3600, delay * 2) if failures else RETRY_SECONDS


if __name__ == "__main__":
    raise SystemExit(main())
