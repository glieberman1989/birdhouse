#!/usr/bin/env python3
"""Birdhouse API, GPIO power owner, and PIR event coordinator."""

import logging
import os
import time
from pathlib import Path

from flask import Flask, jsonify, request
from gpiozero import Button, OutputDevice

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
    cutoff_v=float(os.getenv("BIRDHOUSE_CAMERA_CUTOFF_V", "3.40")),
    warmup_seconds=float(os.getenv("BIRDHOUSE_CAMERA_WARMUP_SECONDS", "4")),
    cooldown_seconds=float(os.getenv("BIRDHOUSE_PIR_COOLDOWN_SECONDS", "120")),
    motion_tail_seconds=float(os.getenv("BIRDHOUSE_MOTION_TAIL_SECONDS", "10")),
    max_clip_seconds=float(os.getenv("BIRDHOUSE_MAX_CLIP_SECONDS", "60")),
)

# Button provides a one-shot held-high callback for the AM312 digital output.
confirm_seconds = float(os.getenv("BIRDHOUSE_PIR_CONFIRM_SECONDS", "0.5"))
pir = Button(PIR_GPIO, pull_up=False, hold_time=confirm_seconds, hold_repeat=False)
time.sleep(float(os.getenv("BIRDHOUSE_PIR_SETTLE_SECONDS", "10")))


def confirmed_motion():
    try:
        manager.motion()
    except Exception:
        logging.exception("PIR activation failed")


pir.when_held = confirmed_motion


def client_id():
    return request.headers.get("X-Birdhouse-Client", "legacy-web-client")[:128]


def activation_response(accepted):
    status = manager.status()
    if not accepted:
        return jsonify({**status, "ok": False}), 423
    return jsonify(status)


@app.post("/camera/on")
def camera_on():
    try:
        return activation_response(manager.acquire_manual(client_id()))
    except Exception as exc:
        return jsonify({**manager.status(), "ok": False, "detail": str(exc)}), 500


@app.post("/camera/on-for/<int:seconds>")
def camera_on_for(seconds):
    seconds = min(max(seconds, 1), 24 * 60 * 60)
    try:
        return activation_response(manager.acquire_manual(client_id(), duration=seconds))
    except Exception as exc:
        return jsonify({**manager.status(), "ok": False, "detail": str(exc)}), 500


@app.post("/camera/heartbeat")
def camera_heartbeat():
    try:
        return activation_response(manager.heartbeat(client_id()))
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
    if manager.motion():
        return jsonify(manager.status())
    status = manager.status()
    if status["battery_locked"]:
        return jsonify({**status, "ok": False}), 423
    return jsonify({**status, "ok": False, "detail": "Motion cooldown active"}), 429


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, threaded=True)
