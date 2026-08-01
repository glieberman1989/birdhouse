#!/usr/bin/env python3
"""Birdhouse API, GPIO power owner, and PIR event coordinator."""

import logging
import os
import time
from pathlib import Path

from flask import Flask, jsonify, request
from gpiozero import MotionSensor, OutputDevice

from birdhouse_camera import CameraManager, EventRecorder, SystemdStreamer


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
app = Flask(__name__)

CAMERA_POWER_GPIO = int(os.getenv("BIRDHOUSE_CAMERA_POWER_GPIO", "17"))
PIR_GPIO = int(os.getenv("BIRDHOUSE_PIR_GPIO", "27"))
SPOOL_DIR = Path(os.getenv("BIRDHOUSE_SPOOL_DIR", "/var/lib/birdhouse/events"))
STATE_FILE = Path(os.getenv("BIRDHOUSE_STATE_FILE", "/var/www/html/data/camera_power.json"))

camera_power = OutputDevice(CAMERA_POWER_GPIO, active_high=True, initial_value=False)
recorder = EventRecorder(SPOOL_DIR)
manager = CameraManager(
    power=camera_power,
    streamer=SystemdStreamer(os.getenv("BIRDHOUSE_STREAM_SERVICE", "birdstreamer.service")),
    recorder=recorder,
    state_file=STATE_FILE,
    warmup_seconds=float(os.getenv("BIRDHOUSE_CAMERA_WARMUP_SECONDS", "4")),
    motion_tail_seconds=float(os.getenv("BIRDHOUSE_MOTION_TAIL_SECONDS", "20")),
    max_clip_seconds=float(os.getenv("BIRDHOUSE_MAX_CLIP_SECONDS", "300")),
)

# AM312 output is active-high. gpiozero supplies a pull-down by default.
pir = MotionSensor(PIR_GPIO, pull_up=False, queue_len=1, sample_rate=10)
time.sleep(float(os.getenv("BIRDHOUSE_PIR_SETTLE_SECONDS", "10")))
pir.when_motion = manager.motion


def client_id():
    return request.headers.get("X-Birdhouse-Client", "legacy-web-client")[:128]


@app.post("/camera/on")
def camera_on():
    try:
        manager.acquire_manual(client_id())
        return jsonify(manager.status())
    except Exception as exc:
        return jsonify({**manager.status(), "ok": False, "detail": str(exc)}), 500


@app.post("/camera/on-for/<int:seconds>")
def camera_on_for(seconds):
    seconds = min(max(seconds, 1), 24 * 60 * 60)
    try:
        manager.acquire_manual(client_id(), duration=seconds)
        return jsonify(manager.status())
    except Exception as exc:
        return jsonify({**manager.status(), "ok": False, "detail": str(exc)}), 500


@app.post("/camera/heartbeat")
def camera_heartbeat():
    try:
        manager.heartbeat(client_id())
        return jsonify(manager.status())
    except Exception as exc:
        return jsonify({**manager.status(), "ok": False, "detail": str(exc)}), 500


@app.post("/camera/off")
def camera_off():
    manager.release_manual(client_id())
    return jsonify(manager.status())


@app.get("/camera/status")
def camera_status():
    return jsonify(manager.status())


@app.post("/camera/test-motion")
def test_motion():
    """Local/development diagnostic; nginx should not expose this endpoint."""
    if request.remote_addr not in {"127.0.0.1", "::1"}:
        return jsonify({"ok": False, "detail": "local requests only"}), 403
    manager.motion()
    return jsonify(manager.status())


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, threaded=True)
