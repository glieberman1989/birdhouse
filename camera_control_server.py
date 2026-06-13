from flask import Flask, jsonify
import subprocess

app = Flask(__name__)

CAMERA_POWER_SCRIPT = "/home/pi/camera_power.py"


@app.post("/camera/on")
def camera_on():
    result = subprocess.run(
        [CAMERA_POWER_SCRIPT, "on"],
        capture_output=True,
        text=True,
        check=False
    )
    return jsonify({
        "ok": result.returncode == 0,
        "camera": "on",
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip()
    })


@app.post("/camera/off")
def camera_off():
    result = subprocess.run(
        [CAMERA_POWER_SCRIPT, "off"],
        capture_output=True,
        text=True,
        check=False
    )
    return jsonify({
        "ok": result.returncode == 0,
        "camera": "off",
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip()
    })


@app.get("/camera/status")
def camera_status():
    result = subprocess.run(
        [CAMERA_POWER_SCRIPT, "status"],
        capture_output=True,
        text=True,
        check=False
    )
    return jsonify({
        "ok": result.returncode == 0,
        "camera": result.stdout.strip() or "unknown",
        "stderr": result.stderr.strip()
    })


app.run(host="127.0.0.1", port=5000)