# Birdhouse Camera System

A solar-powered Raspberry Pi birdhouse camera with low-power PIR-triggered event
recording and a homelab receiver for storage, processing, dashboards, and future
species identification.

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
├── homelab/                    Server-side receiver
│   ├── app/                    API, storage, database models, worker, classifier hook
│   ├── tests/                  Homelab unit tests
│   ├── compose.yaml            API, worker, and PostgreSQL deployment
│   ├── Dockerfile              Shared API/worker image
│   └── README.md               Homelab deployment and operations
└── README.md                   This system-level overview
```

## Start here

- Raspberry Pi hardware, camera, PIR, webpage, recording, and uploader:
  [pi/README.md](pi/README.md)
- Homelab receiver, Docker Compose, storage, dashboard, and processing:
  [homelab/README.md](homelab/README.md)

The Pi keeps the power-intensive USB camera off until manual use or PIR motion
requires it. Motion clips are finalized into a durable local queue and delivered
to the homelab with authenticated, idempotent HTTP uploads. If the homelab is
unavailable, clips remain on the Pi and retry later.

## Development checks

Run Pi-side unit tests from the repository root:

```bash
python3 -m unittest discover -s pi/tests -v
```

Run homelab tests inside its built container, where application dependencies are
installed:

```bash
docker compose -f homelab/compose.yaml run --rm api \
  python -m unittest discover -s tests -v
```
