"""Shared camera lifecycle, motion recording, and durable event queue."""

from __future__ import annotations

import json
import logging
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
        motion_tail_seconds: float = 20,
        max_clip_seconds: float = 300,
        heartbeat_ttl_seconds: float = 30,
        clock=time.monotonic,
    ):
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
        self._write_state()
        self.housekeeper = threading.Thread(target=self._housekeeping, daemon=True)
        self.housekeeper.start()

    def _write_state(self) -> None:
        atomic_json(self.state_file, self.status())

    def _ensure_on(self) -> None:
        if self.state in {"on", "recording"}:
            return
        self.state = "starting"
        self.detail = "Camera power enabled; waiting for USB camera"
        self.power.on()
        self._write_state()
        time.sleep(self.warmup_seconds)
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

    def acquire_manual(self, client_id: str, duration: float | None = None) -> None:
        with self.lock:
            self.manual_leases[client_id] = None if duration is None else self.clock() + duration
            self._ensure_on()

    def heartbeat(self, client_id: str) -> None:
        with self.lock:
            # Do not turn an explicit indefinite lease into an expiring heartbeat lease.
            if self.manual_leases.get(client_id, "missing") is not None:
                self.manual_leases[client_id] = self.clock() + self.heartbeat_ttl_seconds
            self._ensure_on()

    def release_manual(self, client_id: str | None = None) -> None:
        with self.lock:
            if client_id:
                self.manual_leases.pop(client_id, None)
            else:
                self.manual_leases.clear()
            self._maybe_power_off()

    def motion(self) -> None:
        with self.lock:
            now = self.clock()
            self.last_motion_at = datetime.now(timezone.utc).isoformat()
            self.motion_deadline = now + self.motion_tail_seconds
            self._ensure_on()
            if self.recorder.active:
                self.recorder.note_motion()
            else:
                self.recorder.start()
                self.recording_started = now
            self.state = "recording"
            self.detail = "Recording motion event"
            self._write_state()

    def _maybe_power_off(self) -> None:
        if self.manual_leases or self.recorder.active or self.state == "off":
            return
        self.state = "stopping"
        self.detail = "Stopping stream and camera power"
        self._write_state()
        self.streamer.stop()
        time.sleep(1)
        self.power.off()
        self.state = "off"
        self.detail = "Camera disabled to save power"
        self._write_state()

    def _housekeeping_once(self) -> None:
        with self.lock:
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
                self.recorder.stop()
                if clip_maxed and not clip_expired:
                    self.recorder.start()
                    self.recording_started = now
                    self.state = "recording"
                    self.detail = "Maximum clip queued; continuing motion recording"
                else:
                    self.motion_deadline = None
                    self.recording_started = None
                    self.state = "on"
                    self.detail = "Motion clip queued locally"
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
        queue_dir = self.recorder.queue_dir
        return {
            "ok": self.state != "error",
            "camera": "off" if self.state == "off" else "on",
            "mode": self.state,
            "detail": self.detail,
            "manual_active": bool(self.manual_leases),
            "manual_owners": len(self.manual_leases),
            "recording": self.recorder.active,
            "event_id": self.recorder.event_id,
            "motion_remaining_seconds": max(0, round(self.motion_deadline - now)) if self.motion_deadline else 0,
            "last_motion_at": self.last_motion_at,
            "queued_clips": len(list(queue_dir.glob("*.mkv"))) if queue_dir.exists() else 0,
            "last_error": self.last_error,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
