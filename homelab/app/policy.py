"""Cooperative admission control for background inference, local to this app."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import subprocess
import urllib.request
from zoneinfo import ZoneInfo


class Deferred(Exception):
    """Leave this clip pending and check the queue again later."""


@dataclass(frozen=True)
class Policy:
    zone: str = "America/Los_Angeles"
    start: int = 22
    end: int = 6
    batch: int = 10
    reserve: int = 6144
    load: int = 10240
    busy: int = 20

    @classmethod
    def configured(cls):
        defaults = cls()
        values = {key: int(os.getenv("BIRDHOUSE_" + key.upper(), getattr(defaults, key)))
                  for key in ("start", "end", "batch", "reserve", "load", "busy")}
        return cls(zone=os.getenv("BIRDHOUSE_ZONE", defaults.zone), **values)

    def __post_init__(self):
        ZoneInfo(self.zone)
        if not (0 <= self.start < 24 and 0 <= self.end < 24 and self.start != self.end
                and self.batch > 0 and self.reserve > 0 and self.load > 0 and 0 < self.busy <= 100):
            raise ValueError("Invalid background policy")

    def overnight(self, now):
        hour = now.astimezone(ZoneInfo(self.zone)).hour
        if self.start < self.end:
            return self.start <= hour < self.end
        return hour >= self.start or hour < self.end

    def eligible(self, pending, now):
        if self.overnight(now) or len(pending) <= self.batch:
            return pending
        # A historical import shouldn't delay a small number of fresh recordings.
        recent = []
        for path in pending:
            try:
                stamp = datetime.strptime(path.stem.split("-")[0], "%Y%m%dT%H%M%SZ")
            except ValueError:
                continue
            age = (now - stamp.replace(tzinfo=timezone.utc)).total_seconds()
            if 0 <= age < 3600:
                recent.append(path)
        return recent if len(recent) <= self.batch else []

    def reason(self, models, target, free, utilization, now):
        if any(m["name"] != target for m in models):
            return "another Ollama model is loaded"
        if models:
            expiry = datetime.fromisoformat(models[0]["expires_at"])
            if (expiry - now).total_seconds() > 35:
                return "shared model has a longer session"
        required = self.reserve + (0 if models else self.load)
        if free < required:
            return f"low VRAM ({free} MiB free, need {required})"
        if utilization >= self.busy:
            return f"GPU busy ({utilization}%)"
        return None


def telemetry(endpoint):
    try:
        with urllib.request.urlopen(endpoint.rstrip("/") + "/api/ps", timeout=5) as response:
            models = json.load(response)["models"]
        if not isinstance(models, list):
            raise ValueError("invalid model list")
        stats = subprocess.check_output([
            "nvidia-smi", "--query-gpu=memory.free,utilization.gpu",
            "--format=csv,noheader,nounits", "-i", os.environ["BIRDHOUSE_GPU_UUID"],
        ], text=True, timeout=5, stderr=subprocess.PIPE)
        free, utilization = map(int, stats.strip().split(","))
        if free < 0 or not 0 <= utilization <= 100:
            raise ValueError("invalid GPU metrics")
        return models, free, utilization
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise Deferred(f"telemetry unavailable ({type(exc).__name__})") from exc


def check(policy, endpoint, model):
    models, free, utilization = telemetry(endpoint)
    try:
        reason = policy.reason(models, model, free, utilization, datetime.now(timezone.utc))
    except (KeyError, TypeError, ValueError) as exc:
        raise Deferred("unrecognized model telemetry") from exc
    if reason:
        raise Deferred(reason)
    return free, utilization
