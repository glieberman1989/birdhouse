# Birdhouse Homelab Receiver

This directory is a deployable receiver for the Raspberry Pi uploader. It accepts
clips reliably first, then processes them asynchronously so model work or a broken
notification provider cannot make the Pi retry a successfully stored upload.

## Included services

- `api`: FastAPI ingest API, JSON event API, authenticated dashboard, and media
  serving.
- `worker`: restart-safe background worker using `ffprobe`/`ffmpeg` for duration
  and thumbnails, with a species-classifier extension point.
- `db`: PostgreSQL metadata, idempotency, and job state.
- Host-mounted `data/`: original clips and thumbnails, kept outside containers.

## First deployment

Requirements are Docker Engine with the Compose plugin and storage sufficient for
the retained clips.

```bash
cd homelab
cp .env.example .env
```

Generate three different random secrets and place them in `.env`:

```bash
openssl rand -hex 32
```

Set `POSTGRES_PASSWORD`, `BIRDHOUSE_DEVICE_TOKEN`, and
`BIRDHOUSE_DASHBOARD_PASSWORD`. Do not commit `.env`.

Choose durable clip storage. The default is `homelab/data`; a mounted disk or NAS
path is preferable:

```text
BIRDHOUSE_DATA_PATH=/srv/birdhouse
```

Start the stack:

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f api worker
```

Open `http://<homelab-address>:8000/` and sign in with the configured dashboard
username and password. API documentation is available at `/docs`; keep the whole
service restricted to the LAN or Tailscale rather than exposing it directly to the
internet.

HTTP Basic and bearer-token credentials require transport protection. Tailscale
encrypts traffic between enrolled devices; otherwise put the service behind an
HTTPS reverse proxy before using it across an untrusted network.

## Connect the Raspberry Pi

On the Pi, set `/etc/birdhouse.env`:

```text
BIRDHOUSE_UPLOAD_URL=http://<homelab-address>:8000/api/birdhouse/events
BIRDHOUSE_UPLOAD_TOKEN=<same value as BIRDHOUSE_DEVICE_TOKEN>
```

Then enable/restart its uploader:

```bash
cd ~/birdhouse
sudo install -m 0644 pi/deploy/birdhouse-uploader.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now birdhouse-uploader.service
sudo systemctl restart birdhouse-uploader.service
journalctl -u birdhouse-uploader.service -f
```

The API validates the bearer token, requires the `Idempotency-Key` to equal the
metadata event ID, streams the clip to disk with a size limit, computes SHA-256,
atomically publishes the file, and commits its database record before returning
`201`. A retry of an already stored event returns `200` without making a duplicate.

## Stored data

```text
data/
├── incoming/                  temporary uploads
├── clips/YYYY/MM/DD/          original MKV clips
└── thumbnails/YYYY/MM/DD/     generated JPEG thumbnails
```

PostgreSQL holds event IDs, capture times, checksums, processing state, prediction
fields, and source metadata. Video is deliberately not stored in the database.

Back up both `BIRDHOUSE_DATA_PATH` and the PostgreSQL volume. A filesystem backup
without the matching database is incomplete.

## Species identification

The worker is ready for species results but defaults to:

```text
BIRDHOUSE_CLASSIFIER=none
```

In this mode it validates media, measures duration, creates a thumbnail, and marks
the event completed without inventing a bird/species result. Add a backend in
`app/classifier.py` once the model and available homelab accelerator are known. A
backend returns bird presence, species, confidence, and the model/version name.

## Notifications

If `BIRDHOUSE_NOTIFICATION_WEBHOOK` is set, the worker sends a JSON POST after
processing. Notification failures are logged but do not roll back stored footage.
This supports a later ntfy, Home Assistant, or custom notification bridge without
coupling it to ingestion.

## Operations

```bash
# Service health
curl http://127.0.0.1:8000/healthz

# Update and rebuild
docker compose up -d --build

# PostgreSQL backup
docker compose exec -T db pg_dump -U birdhouse birdhouse > birdhouse.sql

# Stop without deleting data
docker compose down
```

Do not run `docker compose down -v` unless intentionally deleting the PostgreSQL
volume. There is no automatic clip-retention policy yet; monitor disk space and add
a policy only after deciding how much footage should be retained.

The initial schema is created automatically for a fresh deployment. Before making
future schema changes to an existing installation, add versioned database
migrations rather than relying on `create_all` to alter existing tables.
