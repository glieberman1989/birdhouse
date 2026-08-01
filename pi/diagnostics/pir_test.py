#!/usr/bin/env python3
"""Interactive AM312 PIR diagnostic for Raspberry Pi GPIO."""

import argparse
import signal
import threading
import time
from datetime import datetime

from gpiozero import MotionSensor


def timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def main() -> None:
    parser = argparse.ArgumentParser(description="Print AM312 PIR state changes")
    parser.add_argument("--gpio", type=int, default=27, help="BCM GPIO number (default: 27)")
    parser.add_argument(
        "--settle-seconds", type=float, default=10,
        help="Ignore PIR output while the sensor stabilizes (default: 10)",
    )
    args = parser.parse_args()

    stopped = threading.Event()

    def stop(_signum=None, _frame=None):
        stopped.set()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    print(f"Using AM312 active-high PIR on BCM GPIO{args.gpio}")
    print(f"Settling for {args.settle_seconds:g} seconds; ignore motion during this period...")

    # This matches camera_control_server.py: active-high output, pull-down input,
    # one-sample queue, and 10 Hz sampling.
    pir = MotionSensor(args.gpio, pull_up=False, queue_len=1, sample_rate=10)
    try:
        if stopped.wait(max(0, args.settle_seconds)):
            return

        initial = "MOTION" if pir.motion_detected else "CLEAR"
        print(f"{timestamp()}  READY   initial state: {initial}")
        print("Move across the sensor's field of view. Press Ctrl-C to stop.")

        pir.when_motion = lambda: print(f"{timestamp()}  MOTION  GPIO went active-high", flush=True)
        pir.when_no_motion = lambda: print(f"{timestamp()}  CLEAR   GPIO returned low", flush=True)

        while not stopped.wait(1):
            pass
    finally:
        pir.close()
        print(f"{timestamp()}  STOPPED")


if __name__ == "__main__":
    main()
