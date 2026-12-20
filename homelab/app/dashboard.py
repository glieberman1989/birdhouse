"""Join private analysis reports to events without changing ingestion state."""
from calendar import monthrange
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader

REPORTS = Path(os.getenv("BIRDHOUSE_REPORTS", "/reports"))
LOCAL = ZoneInfo("America/Los_Angeles")
TEMPLATE = Environment(loader=FileSystemLoader(Path(__file__).parent),
                       autoescape=True).get_template("events.html")
TABS = {"bird_candidate": "Likely sightings", "review": "Needs review",
        "no_detection": "No bird detected", "pending": "Awaiting analysis"}
PAGE_SIZE = 24


def month_ago(now):
    year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
    return now.replace(year=year, month=month, day=min(now.day, monthrange(year, month)[1]))


def report(event):
    try:
        data = json.loads((REPORTS / (event.event_id + ".json")).read_bytes())
        if (isinstance(data, dict) and data.get("event_id") == event.event_id
                and data.get("size") == event.file_size
                and isinstance(data.get("verdict"), str) and data["verdict"] in TABS):
            return data
    except (OSError, ValueError):
        pass
    return None


def verdict(event):
    return (report(event) or {}).get("verdict", "pending")


def catalog(events, now, labels=None):
    labels = labels or {}
    cutoff = month_ago(now)
    groups = {k: [] for k in TABS}
    hidden = 0
    for event in events:
        label = labels.get(event.event_id)
        category = ({"bird": "bird_candidate", "empty": "no_detection",
                     "other": "no_detection", "unsure": "review"}[label]
                    if label else verdict(event))
        stamp = event.captured_at or event.received_at
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        local = stamp.astimezone(LOCAL)
        if category == "no_detection" and local < cutoff:
            hidden += 1
            continue
        groups[category].append((event, local, category))
    return groups, hidden


def render(events, view, page, labels=None):
    groups, hidden = catalog(events, datetime.now(LOCAL), labels)
    if view not in TABS:
        view = "highlights"
    items = (groups[view] if view in TABS else
             groups["bird_candidate"] + groups["review"] + groups["no_detection"])
    pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(1, page), pages)
    return TEMPLATE.render(labels=labels or {}, tabs=TABS, groups=groups, view=view, page=page, pages=pages,
                           hidden=hidden, items=items[(page-1)*PAGE_SIZE:page*PAGE_SIZE])
