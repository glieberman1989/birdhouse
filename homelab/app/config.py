import os
from pathlib import Path


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:////tmp/birdhouse.db")
STORAGE_ROOT = Path(os.getenv("STORAGE_ROOT", "/data"))
DEVICE_TOKEN = os.getenv("BIRDHOUSE_DEVICE_TOKEN", "")
DEVICE_ID = os.getenv("BIRDHOUSE_DEVICE_ID", "birdhouse-1")
DASHBOARD_USER = os.getenv("BIRDHOUSE_DASHBOARD_USER", "")
DASHBOARD_PASSWORD = os.getenv("BIRDHOUSE_DASHBOARD_PASSWORD", "")
MAX_UPLOAD_BYTES = int(os.getenv("BIRDHOUSE_MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))
NOTIFICATION_WEBHOOK = os.getenv("BIRDHOUSE_NOTIFICATION_WEBHOOK", "").strip()
CLASSIFIER = os.getenv("BIRDHOUSE_CLASSIFIER", "none").strip()
