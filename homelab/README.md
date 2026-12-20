# Birdhouse Homelab Receiver

This directory is a deployable receiver for the Raspberry Pi uploader. It accepts
clips reliably first, then processes them asynchronously so model work or a broken
notification provider cannot make the Pi retry a successfully stored upload.

## Included services

- `api`: FastAPI ingest API, JSON event API, authenticated dashboard, and media
  serving.
- `worker`: restart-safe background worker using `ffprobe`/`ffmpeg` for duration
  and thumbnails. A separate analysis app screens video for likely birds.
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

Open the private LAN or Tailscale address on port 8000. Sign in as the configured dashboard user. Set `BIRDHOUSE_BIND_IP` to a private address. Do not bind the NAS receiver to public interfaces. API documentation is available at `/docs`; keep the whole
service restricted to a private LAN or Tailscale address.

HTTP Basic and bearer-token credentials require transport protection. Tailscale
encrypts traffic between enrolled devices; otherwise put the service behind an
HTTPS reverse proxy before using it across an untrusted network.

## Connect the Raspberry Pi

For a fresh Pi installation, set `/etc/birdhouse.env`:

```text
BIRDHOUSE_UPLOAD_URL=http://<NAS_TAILSCALE_IP>:8000/api/birdhouse/events
BIRDHOUSE_UPLOAD_TOKEN=<same value as BIRDHOUSE_DEVICE_TOKEN>
```

For a fresh Pi install, enable the uploader service. Configure its upload URL and token in the protected service environment file, or use the service account's private uploader settings file:

```bash
cd ~/birdhouse
sudo install -m 0644 pi/deploy/birdhouse-uploader.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now birdhouse-uploader.service
journalctl -u birdhouse-uploader.service -f
```

The API validates the bearer token and matching `Idempotency-Key`, streams the clip with a size limit, computes SHA-256, and commits the database record before returning `201`. A retry returns `200` with the stored checksum. The Pi deletes the pair only after matching the event ID, response and SHA-256, and confirming the source did not change during upload. Authenticated `GET /api/receipts` lists receipt IDs, sizes, digests and media-processing states. The dashboard groups recordings by
analysis verdict. Highlights show likely sightings first, then clips needing
review and recent clips with no detections. Pending clips have a separate tab.
The page hides no-detection recordings older than one calendar month in Pacific
time, using capture time or upload time if missing. This is a display
filter. The authenticated archive and original files remain accessible.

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

The receiver worker does not classify species. It measures duration, creates a playback thumbnail, and marks media processing complete. The separate `birdhouse-analysis` app screens clips with OpenCV YOLOX and Gemma 3 12B via Ollama. It writes a likely-bird, no-detection or review report. These are screening results and do not identify species.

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

Do not run `docker compose down -v` unless intentionally deleting database storage. The live NAS deployment uses managed TrueNAS custom apps. Use `render_truenas.py` and the TrueNAS app interface for receiver updates. The separate analyzer and Pi uploads continue independently of API and worker processing.

The initial schema is created automatically for a fresh deployment. Before making
future schema changes to an existing installation, add versioned database
migrations rather than relying on `create_all` to alter existing tables.

## Birdhouse NAS storage profile

For a fresh installation, merge `compose.nas.yaml` with the base file. Check
the configuration with a disposable or local untracked .env and Compose 2.24.4+
before packaging for TrueNAS. This command does not start services.

```sh
docker compose -f compose.yaml -f compose.nas.yaml config --quiet
```

The profile defaults to loopback. Set BIRDHOUSE_BIND_IP to a private LAN or Tailscale address before connecting the Pi. This compose file supports the storage layout, but the running TrueNAS deployment uses a custom app rendered through `render_truenas.py`. The base file alone publishes on all interfaces and uses different storage.
The NAS profile replaces BIRDHOUSE_DATA_PATH and the named database volume.
It does not migrate existing data.

| Under /mnt/apps/birdhouse | Container path | Access |
|---|---|---|
| postgres | /var/lib/postgresql/data | PostgreSQL initializes pgdata below this root |
| media-staging | /data | API writes incoming and clips, worker reads |
| thumbnails | /data/thumbnails | Worker writes, API reads |
| cache | /cache | Worker temporary directory and API playback copies |
| cache/birdhouse-analysis/v1 | /reports | API reads verdicts and JPEGs |
| models | /models | Worker reads |

Verify all five datasets are mounted before startup. The NAS profile expects the analysis report directory and cache dataset to exist. Check UID 10001 access for API and worker, PostgreSQL initialization, and nested mounts before connecting a Pi. Back up the database
and both media and thumbnail datasets. The thumbnail mount hides the directory
of the same name inside the media dataset.

For HDD migration, pause uploads and processing, back up PostgreSQL and copy
the media dataset with checksums. Preserve incoming and clips together for
atomic rename. Set BIRDHOUSE_MEDIA_PATH to the verified new dataset mountpoint
and recreate the API and worker via the supported deployment interface. Check
playback and thumbnails before resuming uploads. Retain staging for rollback.

To prepare a TrueNAS custom app document from a private env file, use
`python3 render_truenas.py /path/to/private.env /private/compose.json`.
Use distinct 64-character hexadecimal secrets and set BIRDHOUSE_BIND_IP to
the NAS Tailscale IPv4 address for Pi access. The output contains credentials.
Keep it out of source control. The renderer packages the app source inside
the build instructions. Re-render when the receiver changes. Submit the
document through the TrueNAS custom app API only after reviewing the changes.

## Separate NAS analysis app

`birdhouse-analysis` scans existing and newly published MKVs. It runs independently
from receiver media processing. The worker creates the thumbnail and marks the media job complete. The independent analyzer writes bird screening reports. The dashboard checks event ID and file size before showing a verdict. Legacy prediction columns remain unset.

- `python3 render_analysis.py --ollama-url http://<nas-tailnet-ip>:11434 --gpu-uuid <verified-uuid>` renders the custom app definition for this NAS.
  The app uses the pinned [OpenCV Zoo YOLOX](https://huggingface.co/opencv/object_detection_yolox)
  ONNX file in its image and the local Ollama `gemma3:12b` over the private host
  address. It has no published ports. The worker uses two CPUs and a 2 GiB
  limit. Ollama handles GPU inference outside that limit.
- Decode at 3 fps. Compare the highest animal scores in three temporal bins.
  For a bin below 0.10, use the sharpest sampled frame. Ask Gemma about each
  selected frame separately. Store the best preview and a JSON report at
  `/mnt/apps/birdhouse/cache/birdhouse-analysis/v1/<event_id>.{jpg,json}`.
- `no_detection` requires peak animal score below 0.10 and all selected frames
  labeled empty. `bird_candidate` requires a bird score of at least 0.35 and
  a Gemma bird label somewhere in the same clip. All other outcomes go to
  `review`. Scores are screening thresholds, not calibrated probabilities.
  Neither model establishes absence between samples or species identity.
- Completed report pairs survive restarts. A missing pair triggers reanalysis.
  Clips above 900 sampled frames or decoding failures are retried after ten
  minutes. Network failures are retried after 30 seconds. Review app logs for
  `screen`, `summary`, `retry later` and `vision request failed` entries.
  Stop the separate app to pause inference without stopping uploads.
- Before moving media to HDD, also update the analysis app's read-only
  `/clips` source. Keep the separate cache mount on NVMe.

## Playback and human feedback

Choose **Play & review** on a card. The first request creates a silent H.264
MP4 with FFmpeg. Range requests allow seeking. The API caches up to about
4 GiB of derived files at `/cache/playback` in the NAS profile. The original
MKV remains downloadable. An undecodable recording may have no preview.

Save a label and optional notes. **Bird** moves the event into sightings.
**Empty box** and **Other animal** count as no bird and use the one-month
visibility rule. **Unsure** keeps the clip in review. Use **Reopen recording**
after saving to edit the decision. A later decision replaces the current label. The Events page is linked from the Pi dashboard.
The first available report at initial review is kept separately in PostgreSQL
table `birdhouse_reviews_v1`. Back up PostgreSQL to preserve feedback.

The authenticated `/api/feedback` endpoint returns JSON containing labels, notes and the original model reports. Keep exports private. To compare
original predictions with human labels, run:

```sh
python3 evaluate_feedback.py /private/feedback.json
```

Labels correct the dashboard immediately. No model retraining or automatic
threshold change takes place. Include examples from sightings, review and
no-detection groups when assessing errors. Hold out independent recordings
from a different time period to check any proposed changes.


## Background processing policy

The separate analysis app reads clips and writes its own reports in the cache dataset. YOLOX runs on CPU. Gemma 3 12B uses the existing Ollama service and GPU. It requests NVIDIA utility access to monitor GPU memory and utilization. It exposes no ports.

- During the day, queues over 10 wait until 22:00–06:00 Pacific. Up to 10
  fresh recordings from the past hour, based on recorder filenames in UTC,
  can bypass a historical backlog. In the overnight window all pending clips
  are eligible. A small queue can run at any hour.
- Before screening and each Gemma request, defer when another Ollama model
  is loaded, a shared Gemma session has over 35 seconds left, GPU utilization
  is at least 20%, or telemetry fails. Check again after 30 seconds.
- Require 16 GiB free before loading Gemma and 6 GiB while resident. Gemma
  requests set keep_alive to 30 seconds. No model is forcibly unloaded.
  Work already submitted can finish. This is cooperative scheduling. It cannot
  preempt a request or distinguish every concurrent user of the same model.
- Changing BIRDHOUSE_START, BIRDHOUSE_END (local hours), BIRDHOUSE_ZONE,
  BIRDHOUSE_BATCH (clips), BIRDHOUSE_BUSY (percent), BIRDHOUSE_LOAD or
  BIRDHOUSE_RESERVE (MiB) in the analysis deployment adjusts these defaults.
  Review analysis logs for the active policy and deferral reasons.
- Pending clips remain in storage. A partially analyzed clip can be screened
  again after deferral. Upload, playback, feedback and the recording service
  have no dependency on this scheduler.

## Live deployment notes

The deployed TrueNAS services are `birdhouse` (database, API and media worker) and
`birdhouse-analysis` (independent screening). The Events page uses Tailscale
MagicDNS at `http://truenas-scale:8000/`. Tailscale must be connected from the
client. The API is bound to the NAS Tailscale IP.

On the Pi, the uploader runs as user `pi` and reads
`~/.config/birdhouse/uploader.json` when environment credentials are blank.
Keep that file mode 0600. Each pair is removed from the Pi after matching NAS
acknowledgement and checksum. The NAS is then the only known copy. Arrange an
independent backup for footage and PostgreSQL.

The live Events page uses H.264 MP4 derivatives in `/cache/playback` and stores
human feedback in PostgreSQL table `birdhouse_reviews_v1`. Review labels alter
dashboard grouping. They do not retrain models automatically.

Large AI backlogs wait for 22:00–06:00 Pacific. The analyzer yields if another
Ollama model is loaded, GPU load or VRAM limits are exceeded, or telemetry is
unavailable. Upload and media processing continue. See Background processing
policy above for thresholds.
