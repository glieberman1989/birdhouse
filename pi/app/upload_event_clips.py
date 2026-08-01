#!/usr/bin/env python3
"""Retry finalized clips; remain idle until a homelab upload URL is configured."""

import json
import logging
import os
import subprocess
import time
from pathlib import Path


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
LOG = logging.getLogger("birdhouse-uploader")
QUEUE_DIR = Path(os.getenv("BIRDHOUSE_SPOOL_DIR", "/var/lib/birdhouse/events")) / "queued"
UPLOAD_URL = os.getenv("BIRDHOUSE_UPLOAD_URL", "").strip()
UPLOAD_TOKEN = os.getenv("BIRDHOUSE_UPLOAD_TOKEN", "").strip()
RETRY_SECONDS = int(os.getenv("BIRDHOUSE_UPLOAD_RETRY_SECONDS", "60"))
CURL = os.getenv("BIRDHOUSE_CURL", "/usr/bin/curl")


def upload_one(metadata_path: Path) -> bool:
    clip_path = metadata_path.with_suffix(".mkv")
    if not clip_path.exists():
        LOG.warning("Metadata has no matching clip: %s", metadata_path)
        return False
    metadata = json.loads(metadata_path.read_text())
    command = [
        CURL, "--fail", "--silent", "--show-error", "--max-time", "120",
        "--retry", "0", "-X", "POST",
        "-H", f"Idempotency-Key: {metadata['event_id']}",
        "-F", f"metadata=@{metadata_path};type=application/json",
        "-F", f"clip=@{clip_path};type=video/x-matroska",
    ]
    if UPLOAD_TOKEN:
        command.extend(["-H", f"Authorization: Bearer {UPLOAD_TOKEN}"])
    command.append(UPLOAD_URL)
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        LOG.warning("Upload failed for %s: %s", metadata["event_id"], result.stderr.strip())
        return False
    clip_path.unlink()
    metadata_path.unlink()
    LOG.info("Uploaded and removed queued event %s", metadata["event_id"])
    return True


def main() -> None:
    if not UPLOAD_URL:
        LOG.info("BIRDHOUSE_UPLOAD_URL is unset; clips will remain queued locally")
        return
    delay = RETRY_SECONDS
    while True:
        QUEUE_DIR.mkdir(parents=True, exist_ok=True)
        pending = sorted(QUEUE_DIR.glob("*.json"))
        if not pending:
            delay = RETRY_SECONDS
            time.sleep(delay)
        elif upload_one(pending[0]):
            delay = RETRY_SECONDS
        else:
            time.sleep(delay)
            delay = min(delay * 2, 3600)


if __name__ == "__main__":
    main()
