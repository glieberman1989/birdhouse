#!/usr/bin/env python3

import sys
import time
import json
import subprocess
from pathlib import Path
from gpiozero import OutputDevice

CAMERA_POWER_GPIO = 17
STATE_FILE = Path("/var/www/html/data/camera_power.json")

# For Pololu #2814 ON pin:
# GPIO high = camera power ON
# GPIO low  = camera power OFF
camera_power = OutputDevice(
    CAMERA_POWER_GPIO,
    active_high=True,
    initial_value=False
)


def write_state(state, detail):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps({
        "camera_power": state,
        "detail": detail,
        "timestamp": time.time()
    }))


def camera_on():
    camera_power.on()
    write_state("on", "Camera power enabled; waiting for USB camera")
    time.sleep(4)

    subprocess.run(
        ["sudo", "systemctl", "restart", "ustreamer.service"],
        check=False
    )

    write_state("on", "Camera power enabled and stream service restarted")
    print("camera_on")


def camera_off():
    subprocess.run(
        ["sudo", "systemctl", "stop", "ustreamer.service"],
        check=False
    )

    time.sleep(1)
    camera_power.off()

    write_state("off", "Camera power disabled and stream service stopped")
    print("camera_off")


def camera_status():
    # This reports intended GPIO state, not confirmed USB enumeration.
    state = "on" if camera_power.value else "off"
    print(state)


if len(sys.argv) != 2:
    print("Usage: camera_power.py on|off|status")
    sys.exit(1)

cmd = sys.argv[1].lower()

if cmd == "on":
    camera_on()
elif cmd == "off":
    camera_off()
elif cmd == "status":
    camera_status()
else:
    print("Usage: camera_power.py on|off|status")
    sys.exit(1)