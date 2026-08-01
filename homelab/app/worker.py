import json
import logging
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select, update

from .classifier import classify
from .config import NOTIFICATION_WEBHOOK, STORAGE_ROOT
from .database import SessionLocal, create_tables
from .models import Event


logging.basicConfig(level="INFO")
LOG = logging.getLogger("birdhouse-worker")


def claim_event() -> int | None:
    with SessionLocal.begin() as db:
        event = db.scalar(
            select(Event).where(Event.status == "queued")
            .order_by(Event.received_at).with_for_update(skip_locked=True).limit(1)
        )
        if not event:
            return None
        event.status = "processing"
        event.processing_started_at = datetime.now(timezone.utc)
        event.processing_attempts += 1
        event.error = None
        return event.id


def probe_duration(clip: Path) -> float | None:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(clip)],
        capture_output=True, text=True, check=False,
    )
    try:
        return round(float(result.stdout.strip()), 3) if result.returncode == 0 else None
    except ValueError:
        return None


def make_thumbnail(clip: Path, event_id: str) -> Path:
    relative = Path("thumbnails") / clip.parent.relative_to(STORAGE_ROOT / "clips") / f"{event_id}.jpg"
    destination = STORAGE_ROOT / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".jpg.tmp")
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "1",
         "-i", str(clip), "-frames:v", "1", "-q:v", "3", "-f", "image2", str(temporary)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode or not temporary.exists():
        raise RuntimeError(result.stderr.strip() or "ffmpeg did not produce a thumbnail")
    temporary.replace(destination)
    return relative


def notify(event: Event) -> None:
    if not NOTIFICATION_WEBHOOK:
        return
    payload = json.dumps({
        "event_id": event.event_id,
        "captured_at": event.captured_at.isoformat() if event.captured_at else None,
        "bird_detected": event.bird_detected,
        "species": event.top_species,
        "confidence": event.top_confidence,
    }).encode()
    request = urllib.request.Request(
        NOTIFICATION_WEBHOOK, data=payload,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=15):
        pass


def process_event(event_id: int) -> None:
    with SessionLocal() as db:
        event = db.get(Event, event_id)
        clip = STORAGE_ROOT / event.clip_path
        try:
            if not clip.is_file():
                raise RuntimeError("stored clip is missing")
            duration = probe_duration(clip)
            thumbnail = make_thumbnail(clip, event.event_id)
            prediction = classify(clip, STORAGE_ROOT / thumbnail)
            event.duration_seconds = duration
            event.thumbnail_path = str(thumbnail)
            event.bird_detected = prediction["bird_detected"]
            event.top_species = prediction["top_species"]
            event.top_confidence = prediction["top_confidence"]
            event.model_name = prediction["model_name"]
            event.status = "completed"
            event.processed_at = datetime.now(timezone.utc)
            db.commit()
            try:
                notify(event)
            except Exception as exc:
                LOG.warning("Notification failed for %s: %s", event.event_id, exc)
        except Exception as exc:
            LOG.exception("Processing failed for %s", event.event_id)
            event.status = "failed"
            event.error = str(exc)[:4000]
            event.processed_at = datetime.now(timezone.utc)
            db.commit()


def recover_abandoned() -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=15)
    with SessionLocal.begin() as db:
        db.execute(
            update(Event).where(Event.status == "processing", Event.processing_started_at < cutoff)
            .values(status="queued", error="Recovered abandoned worker job")
        )


def main() -> None:
    create_tables()
    recover_abandoned()
    while True:
        event_id = claim_event()
        if event_id is None:
            time.sleep(2)
            continue
        process_event(event_id)


if __name__ == "__main__":
    main()
