"""Backfill existing clips, then watch for new ones. Never write to media or DB."""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from urllib.error import URLError

from .detector import Detector, screen
from .vision import predict
from .policy import Policy, Deferred, check

MODEL = "gemma3:12b"
ENDPOINT = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OUTPUT = Path("/cache/birdhouse-analysis/v1")
CLIPS = Path("/clips")


def decision(detector, labels):
    if detector["bird_peak"] >= 0.35 and "bird" in labels:
        return "bird_candidate"
    if detector["animal_peak"] < 0.10 and labels and set(labels) == {"empty"}:
        return "no_detection"
    return "review"


def publish(path, content):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(content)
    temp.replace(path)


def analyze(clip, detector, before_request):
    summary, images, preview = screen(clip, detector)
    opinions = []
    for image in images:
        before_request()
        opinions.append(predict(image, MODEL, ENDPOINT))
        # Let utilization from our own request leave the sampling window.
        time.sleep(2)
    verdict = decision(summary, [x["label"] for x in opinions])
    report = dict(event_id=clip.stem, size=clip.stat().st_size, sample_fps=3,
                  detector="opencv-yolox-2022nov", scores=summary,
                  model=MODEL, opinions=opinions, verdict=verdict)
    publish(OUTPUT / (clip.stem + ".jpg"), preview)
    publish(OUTPUT / (clip.stem + ".json"), json.dumps(report).encode())
    return report


def main():
    os.umask(0o077)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    detector = Detector("/opt/yolox.onnx")
    reports = {}
    for p in OUTPUT.glob("*.json"):
        report = json.loads(p.read_bytes())
        if (OUTPUT / (p.stem + ".jpg")).is_file():
            reports[p.stem] = report
    policy = Policy.configured()
    print("background policy", policy, flush=True)
    cooldown = {}
    previous = None
    while True:
        clips = sorted(CLIPS.glob("*/*/*/*.mkv"))
        pending = [p for p in clips if p.stem not in reports]
        now = datetime.now(timezone.utc)
        eligible = policy.eligible(pending, now)
        clip = next((p for p in eligible if cooldown.get(p.stem, 0) <= time.monotonic()), None)

        def before_request():
            if clip not in policy.eligible(pending, datetime.now(timezone.utc)):
                raise Deferred("overnight window closed")
            check(policy, ENDPOINT, MODEL)

        try:
            if clip is None:
                state = "idle" if not pending else ("retry cooldown" if eligible else "overnight backlog")
                # Verify monitoring at startup even when the schedule is closed.
                if previous is None:
                    try:
                        free, utilization = check(policy, ENDPOINT, MODEL)
                        print("monitor ready", free, "MiB free", utilization, "% busy", flush=True)
                    except Deferred as exc:
                        print("monitor", str(exc), flush=True)
                raise Deferred(state)
            before_request()
            report = analyze(clip, detector, before_request)
        except Deferred as exc:
            status = (str(exc), len(pending))
            if status != previous:
                print("background", *status, "pending", len(reports), "analyzed",
                      dict(Counter(v["verdict"] for v in reports.values())), flush=True)
                previous = status
            time.sleep(30)
            continue
        except (URLError, TimeoutError) as exc:
            print("vision request failed", clip.stem, type(exc).__name__, flush=True)
            time.sleep(30)
            continue
        except Exception as exc:
            if clip is None:
                raise
            print("retry later", clip.stem, type(exc).__name__, flush=True)
            cooldown[clip.stem] = time.monotonic() + 600
            continue
        previous = None
        reports[clip.stem] = report
        print("screen", clip.stem, report["verdict"], report["scores"]["frames"],
              report["scores"]["animal_peak"], [x["label"] for x in report["opinions"]], flush=True)


if __name__ == "__main__":
    main()
