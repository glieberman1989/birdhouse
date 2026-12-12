"""Shared camera lifecycle, motion recording, and durable event queue."""

from __future__ import annotations

import json
import logging
import math
import os
import signal
import socket
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


LOG = logging.getLogger(__name__)


def atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2))
    os.replace(temporary, path)


class SystemdStreamer:
    def __init__(self, service: str = "birdstreamer.service", ready_timeout: float = 5):
        self.service = service
        self.ready_timeout = ready_timeout

    def run(self, action: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sudo", "systemctl", action, self.service],
            capture_output=True,
            text=True,
            check=False,
        )

    def start(self) -> None:
        result = self.run("restart")
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip())
        deadline = time.monotonic() + self.ready_timeout
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", 8080), timeout=0.25):
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("streamer did not open port 8080 before timeout")

    def stop(self) -> None:
        result = self.run("stop")
        if result.returncode:
            LOG.warning("Unable to stop %s: %s", self.service, result.stderr.strip())


class EventRecorder:
    """Records the shared ustreamer feed without opening the camera device."""

    def __init__(
        self,
        spool_dir: Path,
        stream_url: str = "http://127.0.0.1:8080/stream",
        ffmpeg: str = "/usr/bin/ffmpeg",
        process_factory=subprocess.Popen,
    ):
        self.recording_dir = spool_dir / "recording"
        self.queue_dir = spool_dir / "queued"
        self.stream_url = stream_url
        self.ffmpeg = ffmpeg
        self.process_factory = process_factory
        self.process = None
        self.event_id = None
        self.started_at = None
        self.motion_count = 0
        self.temporary_path = None

    @property
    def active(self) -> bool:
        return self.process is not None

    def start(self) -> str:
        if self.active:
            return self.event_id
        self.recording_dir.mkdir(parents=True, exist_ok=True)
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self.event_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
        self.temporary_path = self.recording_dir / f"{self.event_id}.mkv.part"
        self.started_at = datetime.now(timezone.utc)
        self.motion_count = 1
        command = [
            self.ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "mpjpeg", "-i", self.stream_url,
            "-map", "0:v:0", "-c:v", "copy", "-f", "matroska",
            str(self.temporary_path),
        ]
        self.process = self.process_factory(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, text=True,
        )
        return self.event_id

    def note_motion(self) -> None:
        if self.active:
            self.motion_count += 1

    def stop(self) -> Path | None:
        if not self.active:
            return None
        process = self.process
        ended_at = datetime.now(timezone.utc)
        try:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
            process.wait(timeout=10)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

        queued_path = self.queue_dir / f"{self.event_id}.mkv"
        result = None
        if self.temporary_path.exists() and self.temporary_path.stat().st_size:
            os.replace(self.temporary_path, queued_path)
            metadata = {
                "event_id": self.event_id,
                "started_at": self.started_at.isoformat(),
                "ended_at": ended_at.isoformat(),
                "motion_count": self.motion_count,
                "filename": queued_path.name,
                "upload_status": "queued",
            }
            atomic_json(queued_path.with_suffix(".json"), metadata)
            result = queued_path
        else:
            LOG.error("Recorder produced no clip for event %s", self.event_id)

        self.process = None
        self.event_id = None
        self.started_at = None
        self.temporary_path = None
        self.motion_count = 0
        return result


class CameraManager:
    def __init__(
        self,
        power,
        streamer: SystemdStreamer,
        recorder: EventRecorder,
        state_file: Path,
        warmup_seconds: float = 4,
        motion_tail_seconds: float = 10,
        max_clip_seconds: float = 60,
        heartbeat_ttl_seconds: float = 30,
        clock=time.monotonic,
        telemetry_file: Path = Path("/var/www/html/data/telemetry.json"),
        cutoff_v: float = 3.40,
        cooldown_seconds: float = 120,
    ):
        if not math.isfinite(cutoff_v) or cutoff_v <= 0:
            raise ValueError("Camera cutoff must be a positive voltage")
        if not math.isfinite(cooldown_seconds) or cooldown_seconds < 0:
            raise ValueError("Cooldown must be finite and nonnegative")
        self.cooldown_seconds = cooldown_seconds
        self.cooldown_until = 0.0
        self.cutoff_v = cutoff_v
        self.telemetry_file = telemetry_file
        self.low_battery = False
        self.power = power
        self.streamer = streamer
        self.recorder = recorder
        self.state_file = state_file
        self.warmup_seconds = warmup_seconds
        self.motion_tail_seconds = motion_tail_seconds
        self.max_clip_seconds = max_clip_seconds
        self.heartbeat_ttl_seconds = heartbeat_ttl_seconds
        self.clock = clock
        self.lock = threading.RLock()
        self.manual_leases: dict[str, float | None] = {}
        self.state = "off"
        self.detail = "Camera disabled to save power"
        self.motion_deadline = None
        self.recording_started = None
        self.last_motion_at = None
        self.last_error = None
        self.running = True
        self.battery_block = self._battery_reason()
        self._write_state()
        self.housekeeper = threading.Thread(target=self._housekeeping, daemon=True)
        self.housekeeper.start()

    def _write_state(self) -> None:
        atomic_json(self.state_file, self.status())

    def _battery_reason(self) -> str | None:
        try:
            sample = json.loads(self.telemetry_file.read_text())
            voltage = sample["voltage_v"]
            age = time.time() - datetime.fromisoformat(sample["timestamp"]).timestamp()
            if ("error" in sample or not 0 <= age <= 20
                    or type(voltage) not in (int, float) or not math.isfinite(voltage)):
                raise ValueError("Invalid battery sample")
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            return "Camera paused until fresh battery data is available"

        # Leave a margin for voltage rebound when the camera switches off.
        resume_v = round(self.cutoff_v + 0.10, 6)
        self.low_battery = voltage < (resume_v if self.low_battery else self.cutoff_v)
        if self.low_battery:
            return f"Low battery ({voltage:.2f} V). Camera available at {resume_v:.2f} V"
        return None

    def _battery_ready(self) -> bool:
        previous = self.battery_block
        self.battery_block = self._battery_reason()
        if self.battery_block:
            self.manual_leases.clear()
            self.motion_deadline = self.recording_started = None
            try:
                if self.recorder.active:
                    self._finish_motion()
            finally:
                if self.state != "off":
                    self._power_off()
        if previous != self.battery_block:
            self._write_state()
        return self.battery_block is None

    def _ensure_on(self) -> bool:
        if not self._battery_ready():
            return False
        if self.state in {"on", "recording"}:
            return True
        self.state = "starting"
        self.detail = "Camera power enabled; waiting for USB camera"
        self.power.on()
        self._write_state()
        time.sleep(self.warmup_seconds)
        if not self._battery_ready():
            return False
        try:
            self.streamer.start()
        except Exception as exc:
            self.state = "error"
            self.last_error = str(exc)
            self.detail = f"Camera powered, but stream failed: {exc}"
            self._write_state()
            raise
        self.state = "on"
        self.detail = "Camera powered and stream service running"
        self._write_state()
        return self._battery_ready()

    def acquire_manual(self, client_id: str, duration: float | None = None) -> bool:
        with self.lock:
            if not self._ensure_on():
                return False
            self.manual_leases[client_id] = None if duration is None else self.clock() + duration
            self._write_state()
            return True

    def heartbeat(self, client_id: str) -> bool:
        with self.lock:
            if not self._ensure_on():
                return False
            # Do not turn an explicit indefinite lease into an expiring heartbeat lease.
            if self.manual_leases.get(client_id, "missing") is not None:
                self.manual_leases[client_id] = self.clock() + self.heartbeat_ttl_seconds
            self._write_state()
            return True

    def release_manual(self, client_id: str | None = None) -> None:
        with self.lock:
            if client_id:
                self.manual_leases.pop(client_id, None)
            else:
                self.manual_leases.clear()
            self._maybe_power_off()

    def _finish_motion(self) -> None:
        self.recorder.stop()
        self.cooldown_until = self.clock() + self.cooldown_seconds
        self.motion_deadline = self.recording_started = None
        self.state = "on"
        self.detail = "Motion clip queued locally"

    def motion(self) -> bool:
        with self.lock:
            if self.clock() < self.cooldown_until:
                return False
            if not self._ensure_on():
                return False
            now = self.clock()
            self.last_motion_at = datetime.now(timezone.utc).isoformat()
            self.motion_deadline = now + self.motion_tail_seconds
            if self.recorder.active:
                self.recorder.note_motion()
            else:
                self.recorder.start()
                self.recording_started = now
            self.state = "recording"
            self.detail = "Recording motion event"
            self._write_state()
            return True

    def _maybe_power_off(self) -> None:
        if self.manual_leases or self.recorder.active or self.state == "off":
            return
        self._power_off()

    def _power_off(self) -> None:
        self.state = "stopping"
        self.detail = "Stopping stream and camera power"
        try:
            self.streamer.stop()
            time.sleep(1)
        finally:
            self.power.off()
            self.state = "off"
            self.detail = "Camera disabled to save power"
            self._write_state()

    def _housekeeping_once(self) -> None:
        with self.lock:
            if not self._battery_ready():
                return
            now = self.clock()
            self.manual_leases = {
                owner: expiry for owner, expiry in self.manual_leases.items()
                if expiry is None or expiry > now
            }
            clip_expired = self.motion_deadline is not None and now >= self.motion_deadline
            clip_maxed = (
                self.recording_started is not None
                and now - self.recording_started >= self.max_clip_seconds
            )
            if self.recorder.active and (clip_expired or clip_maxed):
                self._finish_motion()
                self._write_state()
            elif self.cooldown_until and now >= self.cooldown_until:
                self.cooldown_until = 0.0
                self._write_state()
            self._maybe_power_off()

    def _housekeeping(self) -> None:
        while self.running:
            try:
                self._housekeeping_once()
            except Exception:
                LOG.exception("Camera housekeeping failed")
            time.sleep(1)

    def status(self) -> dict:
        now = self.clock()
        cooldown = max(0, math.ceil(self.cooldown_until - now))
        if self.battery_block:
            pir_state = "battery_lockout"
        elif self.recorder.active:
            pir_state = "recording"
        elif cooldown:
            pir_state = "cooldown"
        else:
            pir_state = "armed"
        queue_dir = self.recorder.queue_dir
        return {
            "ok": self.state != "error",
            "camera": "off" if self.state == "off" else "on",
            "mode": self.state,
            "pir_state": pir_state,
            "cooldown_remaining_seconds": cooldown,
            "cooldown_seconds": self.cooldown_seconds,
            "motion_tail_seconds": self.motion_tail_seconds,
            "max_clip_seconds": self.max_clip_seconds,
            "battery_locked": self.battery_block is not None,
            "detail": self.battery_block or self.detail,
            "manual_active": bool(self.manual_leases),
            "manual_owners": len(self.manual_leases),
            "recording": self.recorder.active,
            "event_id": self.recorder.event_id,
            "motion_remaining_seconds": max(0, math.ceil(
                min(self.motion_deadline, self.recording_started + self.max_clip_seconds) - now
            )) if self.recording_started is not None and self.motion_deadline is not None else 0,
            "last_motion_at": self.last_motion_at,
            "queued_clips": len(list(queue_dir.glob("*.mkv"))) if queue_dir.exists() else 0,
            "last_error": self.last_error,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
