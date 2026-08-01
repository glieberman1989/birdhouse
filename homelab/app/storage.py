import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile

from .config import MAX_UPLOAD_BYTES, STORAGE_ROOT


SAFE_EVENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def parse_metadata(raw: bytes) -> dict:
    try:
        metadata = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(400, "metadata must be valid JSON") from exc
    event_id = metadata.get("event_id")
    if not isinstance(event_id, str) or not SAFE_EVENT_ID.fullmatch(event_id):
        raise HTTPException(400, "metadata.event_id is missing or invalid")
    return metadata


def event_destination(event_id: str, captured_at: datetime | None) -> Path:
    timestamp = captured_at or datetime.now(timezone.utc)
    return STORAGE_ROOT / "clips" / f"{timestamp:%Y}" / f"{timestamp:%m}" / f"{timestamp:%d}" / f"{event_id}.mkv"


def parse_timestamp(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


async def store_upload(upload: UploadFile, destination: Path) -> tuple[int, str]:
    incoming = STORAGE_ROOT / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    temporary = incoming / f"{destination.stem}.uploading"
    digest = hashlib.sha256()
    size = 0
    try:
        with temporary.open("wb") as output:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "clip exceeds configured upload limit")
                digest.update(chunk)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if not size:
            raise HTTPException(400, "clip is empty")
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary, destination)
        return size, digest.hexdigest()
    finally:
        temporary.unlink(missing_ok=True)
