"""Produce seekable browser copies without modifying source recordings."""
import os
from pathlib import Path
import re
import subprocess
import threading

from fastapi import HTTPException

CACHE = Path(os.getenv("BIRDHOUSE_PLAYBACK_CACHE", "/tmp/birdhouse-playback"))
LIMIT = 4 * 1024**3
ENCODER = threading.Lock()


def browser_copy(source, digest):
    if not source.is_file() or not re.fullmatch("[a-f0-9]{64}", digest):
        raise HTTPException(404, "Recording unavailable")
    dest = CACHE / (digest + ".mp4")
    if dest.is_file():
        return dest
    with ENCODER:
        if dest.is_file():
            return dest
        CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
        temp = dest.with_suffix(".part")
        try:
            subprocess.run([
                "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-threads", "2",
                "-i", str(source), "-map", "0:v:0", "-an", "-vf",
                "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
                "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
                "-crf", "23", "-movflags", "+faststart", "-f", "mp4", str(temp),
            ], timeout=240, check=True, capture_output=True)
            if not temp.stat().st_size:
                raise HTTPException(422, "No decodable video")
            # Evict only generated copies, never the original MKVs or reports.
            files = sorted((p.stat().st_mtime, p.stat().st_size, p) for p in CACHE.glob("*.mp4")
                           if re.fullmatch("[a-f0-9]{64}", p.stem))
            total = sum(size for _, size, _ in files) + temp.stat().st_size
            for _, size, path in files:
                if total <= LIMIT:
                    break
                path.unlink(missing_ok=True)
                total -= size
            temp.replace(dest)
        except (subprocess.SubprocessError, OSError) as exc:
            raise HTTPException(503, "Unable to prepare playback. Download the original MKV.") from exc
        finally:
            temp.unlink(missing_ok=True)
    return dest
