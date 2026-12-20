# Birdhouse Camera System

A solar-powered Raspberry Pi birdhouse camera with low-power PIR-triggered event
recording and a private TrueNAS receiver for storage, browser playback, human
review, and background bird screening.

## Repository layout

```text
birdhouse/
├── pi/                         Raspberry Pi edge device
│   ├── app/                    Camera manager, API, recorder, uploader
│   ├── telemetry/              INA260 telemetry writer
│   ├── diagnostics/            Interactive INA260 and PIR hardware tests
│   ├── web/                    Existing birdhouse status/live-view page
│   ├── deploy/                 Pi systemd, nginx, and environment templates
│   ├── tests/                  Hardware-independent Pi unit tests
│   └── README.md               Pi wiring, setup, and operations
├── homelab/                    TrueNAS receiver and AI screening
│   ├── app/                    API, storage, playback, feedback, and analysis
│   ├── tests/                  Homelab unit tests
│   ├── compose.yaml            API, worker, and PostgreSQL services
│   ├── Dockerfile              Shared API/worker image
│   └── README.md               TrueNAS deployment, AI, dashboard, and operations
└── README.md                   This system-level overview
```

## Start here

- Raspberry Pi hardware, camera, PIR, webpage, recording, and uploader:
  [pi/README.md](pi/README.md)
- Homelab receiver, Docker Compose, storage, dashboard, and processing:
  [homelab/README.md](homelab/README.md)

The Pi keeps the USB camera off unless manual use or PIR motion requires it.
Finished clips upload over the private Tailscale network. The Pi removes each
clip and its metadata only after the NAS confirms the event ID and matching
SHA-256. Failed uploads remain queued. Birdhouse on TrueNAS provides browser
playback, editable reviews, and a separate background analysis service using
YOLOX and Ollama Gemma 3 12B. Analysis labels are screening results, not species
identification.

## Development checks

Run Pi-side unit tests from the repository root:

```bash
python3 -m unittest discover -s pi/tests -v
```

Run homelab tests with dependencies installed (or inside the API container):

```bash
docker compose -f homelab/compose.yaml run --rm api \
  python -m unittest discover -s tests -v
```
