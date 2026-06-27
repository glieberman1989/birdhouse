#!/usr/bin/env python3

import json
import subprocess
import time
from pathlib import Path

from flask import Flask, jsonify
from gpiozero import OutputDevice

app = Flask(__name__)

# BCM GPIO numbering: physical pin 11 on the Pi header.
CAMERA_POWER_GPIO = 17

# Change this to the ACTUAL name of your streaming service.
# Run: systemctl list-unit-files | grep -Ei "stream|camera|ustream"
# if you are not sure.
STREAM_SERVICE = "birdstreamer.service"

STATE_FILE = Path("/var/www/html/data/camera_power.json")

# This object remains alive as long as the Flask/systemd service is running.
# GPIO HIGH = Pololu ON pin high = webcam power on.
camera_power = OutputDevice(
    CAMERA_POWER_GPIO,
    active_high=True,
    initial_value=False
)


def write_state(state: str, detail: str):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    data = {
        "camera_power": state,
        "detail": detail,
        "timestamp": time.time()
    }

    STATE_FILE.write_text(json.dumps(data))


def run_stream_service(action: str):
    return subprocess.run(
        ["sudo", "systemctl", action, STREAM_SERVICE],
        capture_output=True,
        text=True,
        check=False
    )


@app.post("/camera/on")
def camera_on():
    # Turn on the Pololu first.
    camera_power.on()
    write_state("on", "Camera power enabled; waiting for USB camera")

    # Give the USB webcam time to power up and enumerate.
    time.sleep(4)

    result = run_stream_service("restart")

    if result.returncode != 0:
        detail = (
            "Camera power is on, but stream service restart failed: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
        write_state("on", detail)

        return jsonify({
            "ok": False,
            "camera": "on",
            "detail": detail
        }), 500

    write_state("on", "Camera powered and stream service running")

    return jsonify({
        "ok": True,
        "camera": "on",
        "detail": "Camera powered and stream service restarted"
    })


@app.post("/camera/off")
def camera_off():
    # Stop software access before removing USB power.
    result = run_stream_service("stop")

    time.sleep(1)

    # GPIO stays low because this Flask process remains alive.
    camera_power.off()
    write_state("off", "Camera power disabled and stream service stopped")

    return jsonify({
        "ok": True,
        "camera": "off",
        "detail": "Camera power disabled",
        "stream_service_stop_ok": result.returncode == 0
    })


@app.get("/camera/status")
def camera_status():
    state = "on" if camera_power.value else "off"

    detail = "Camera powered" if state == "on" else "Camera disabled to save power"

    if STATE_FILE.exists():
        try:
            saved = json.loads(STATE_FILE.read_text())
            detail = saved.get("detail", detail)
        except Exception:
            pass

    return jsonify({
        "ok": True,
        "camera": state,
        "detail": detail
    })


if __name__ == "__main__":
    write_state("off", "Camera disabled after control service startup")
    app.run(host="127.0.0.1", port=5000)