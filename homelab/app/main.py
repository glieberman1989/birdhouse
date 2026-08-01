import hmac
import html
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import DASHBOARD_PASSWORD, DASHBOARD_USER, DEVICE_ID, DEVICE_TOKEN, STORAGE_ROOT
from .database import SessionLocal, create_tables
from .models import Event
from .storage import event_destination, parse_metadata, parse_timestamp, store_upload


@asynccontextmanager
async def lifespan(_app: FastAPI):
    create_tables()
    yield


app = FastAPI(title="Birdhouse Homelab", version="1.0", lifespan=lifespan)
basic = HTTPBasic()


def session():
    with SessionLocal() as db:
        yield db


def authenticate(authorization: str | None = Header(default=None)) -> None:
    if not DEVICE_TOKEN:
        raise HTTPException(503, "BIRDHOUSE_DEVICE_TOKEN is not configured")
    expected = f"Bearer {DEVICE_TOKEN}"
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise HTTPException(401, "invalid device token", headers={"WWW-Authenticate": "Bearer"})


def authenticate_dashboard(credentials: HTTPBasicCredentials = Depends(basic)) -> None:
    configured = bool(DASHBOARD_USER and DASHBOARD_PASSWORD)
    valid = configured and hmac.compare_digest(credentials.username, DASHBOARD_USER) \
        and hmac.compare_digest(credentials.password, DASHBOARD_PASSWORD)
    if not valid:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid dashboard credentials",
            headers={"WWW-Authenticate": "Basic"},
        )


@app.get("/healthz")
def health(db: Session = Depends(session)):
    db.execute(text("SELECT 1"))
    return {"ok": True}


@app.post("/api/birdhouse/events", dependencies=[Depends(authenticate)])
async def ingest_event(
    clip: UploadFile,
    metadata: UploadFile,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(session),
):
    raw_metadata = await metadata.read(65_537)
    if len(raw_metadata) > 65_536:
        raise HTTPException(413, "metadata exceeds 64 KiB")
    source = parse_metadata(raw_metadata)
    event_id = source["event_id"]
    if idempotency_key != event_id:
        raise HTTPException(400, "Idempotency-Key must match metadata.event_id")
    # Serialize the same event ID so concurrent Pi retries cannot overwrite or
    # remove one another's clip. The transaction holds this lock through commit.
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:event_id))"), {"event_id": event_id})
    existing = db.scalar(select(Event).where(Event.event_id == event_id))
    if existing:
        if not (STORAGE_ROOT / existing.clip_path).is_file():
            raise HTTPException(503, "event exists but its clip is unavailable")
        return JSONResponse({"ok": True, "event_id": event_id, "duplicate": True}, status_code=200)

    captured_at = parse_timestamp(source.get("started_at"))
    destination = event_destination(event_id, captured_at)
    size, checksum = await store_upload(clip, destination)
    event = Event(
        event_id=event_id,
        device_id=DEVICE_ID,
        captured_at=captured_at,
        clip_path=str(destination.relative_to(STORAGE_ROOT)),
        file_size=size,
        sha256=checksum,
        motion_count=source.get("motion_count"),
        status="queued",
        source_metadata=source,
    )
    try:
        db.add(event)
        db.commit()
    except Exception:
        db.rollback()
        destination.unlink(missing_ok=True)
        raise
    return JSONResponse({"ok": True, "event_id": event_id, "duplicate": False}, status_code=201)


@app.get("/api/events", dependencies=[Depends(authenticate_dashboard)])
def list_events(limit: int = 50, db: Session = Depends(session)):
    limit = min(max(limit, 1), 200)
    events = db.scalars(select(Event).order_by(Event.received_at.desc()).limit(limit)).all()
    return [{
        "event_id": event.event_id,
        "captured_at": event.captured_at,
        "status": event.status,
        "bird_detected": event.bird_detected,
        "top_species": event.top_species,
        "top_confidence": event.top_confidence,
        "motion_count": event.motion_count,
        "clip_url": f"/events/{event.event_id}/clip",
        "thumbnail_url": f"/events/{event.event_id}/thumbnail" if event.thumbnail_path else None,
    } for event in events]


def event_or_404(event_id: str, db: Session) -> Event:
    event = db.scalar(select(Event).where(Event.event_id == event_id))
    if not event:
        raise HTTPException(404, "event not found")
    return event


@app.get("/events/{event_id}/clip", dependencies=[Depends(authenticate_dashboard)])
def event_clip(event_id: str, db: Session = Depends(session)):
    event = event_or_404(event_id, db)
    path = STORAGE_ROOT / event.clip_path
    if not path.is_file():
        raise HTTPException(404, "clip file is missing")
    return FileResponse(path, media_type="video/x-matroska")


@app.get("/events/{event_id}/thumbnail", dependencies=[Depends(authenticate_dashboard)])
def event_thumbnail(event_id: str, db: Session = Depends(session)):
    event = event_or_404(event_id, db)
    if not event.thumbnail_path:
        raise HTTPException(404, "thumbnail not available")
    return FileResponse(STORAGE_ROOT / event.thumbnail_path, media_type="image/jpeg")


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(authenticate_dashboard)])
def dashboard(request: Request, db: Session = Depends(session)):
    events = db.scalars(select(Event).order_by(Event.received_at.desc()).limit(100)).all()
    queued = db.scalar(select(func.count()).select_from(Event).where(Event.status == "queued"))
    cards = "".join(
        f'''<article><a href="/events/{e.event_id}/clip">
        {f'<img src="/events/{e.event_id}/thumbnail" alt="Event thumbnail">' if e.thumbnail_path else '<div class="placeholder">Processing…</div>'}
        </a><h2>{html.escape(e.top_species or 'Unidentified event')}</h2>
        <p>{e.captured_at or e.received_at} · {e.status} · {e.motion_count or 0} triggers</p></article>'''
        for e in events
    ) or "<p>No birdhouse events have arrived yet.</p>"
    return HTMLResponse(f'''<!doctype html><html><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width"><title>Birdhouse Events</title>
    <style>body{{font:16px system-ui;margin:auto;max-width:1100px;padding:24px;background:#111;color:#eee}}
    header{{display:flex;justify-content:space-between;align-items:center}}main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:18px}}
    article{{background:#222;border-radius:10px;overflow:hidden;padding-bottom:12px}}img,.placeholder{{width:100%;aspect-ratio:16/9;object-fit:cover;background:#333;display:grid;place-items:center}}
    h2,p{{margin:10px 14px}}a{{color:#9ed0ff}}</style></head><body>
    <header><h1>Birdhouse Events</h1><p>{queued} queued for processing</p></header><main>{cards}</main></body></html>''')
