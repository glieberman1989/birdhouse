import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from birdhouse_camera import CameraManager, EventRecorder


class FakePower:
    def __init__(self):
        self.value = False

    def on(self):
        self.value = True

    def off(self):
        self.value = False


class FakeStreamer:
    def __init__(self):
        self.started = 0
        self.stopped = 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1


class FakeRecorder:
    def __init__(self, queue_dir):
        self.queue_dir = queue_dir
        self.active = False
        self.event_id = None
        self.motions = 0

    def start(self):
        self.active = True
        self.event_id = "event-1"
        self.motions = 1

    def note_motion(self):
        self.motions += 1

    def stop(self):
        self.active = False
        self.event_id = None


class CameraManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.now = 100.0
        self.power = FakePower()
        self.streamer = FakeStreamer()
        self.recorder = FakeRecorder(root / "queued")
        self.telemetry = root / "telemetry.json"
        self.sample(3.8)
        # Drive housekeeping explicitly in tests.
        thread = patch("birdhouse_camera.threading.Thread.start")
        thread.start()
        self.addCleanup(thread.stop)
        self.manager = CameraManager(
            self.power, self.streamer, self.recorder, root / "state.json",
            warmup_seconds=0, motion_tail_seconds=20, max_clip_seconds=300,
            clock=lambda: self.now, telemetry_file=self.telemetry,
        )

    def sample(self, voltage, age=0):
        timestamp = datetime.now(timezone.utc) - timedelta(seconds=age)
        self.telemetry.write_text(json.dumps({
            "timestamp": timestamp.isoformat(), "voltage_v": voltage,
        }))

    def test_low_voltage_blocks_all_activation_paths(self):
        self.sample(3.39)
        self.assertFalse(self.manager.motion())
        self.assertFalse(self.manager.acquire_manual("browser"))
        self.assertFalse(self.manager.acquire_manual("timer", 300))
        self.assertTrue(self.manager.status()["battery_locked"])
        self.assertFalse(self.manager.manual_leases)
        self.assertFalse(self.power.value)
        self.assertFalse(self.recorder.active)

    def test_low_voltage_ends_both_modes_and_requires_recovery(self):
        self.sample(3.4)
        self.assertTrue(self.manager.acquire_manual("browser"))
        self.assertTrue(self.manager.motion())
        self.sample(3.39)
        self.manager._housekeeping_once()
        self.assertFalse(self.manager.manual_leases)
        self.assertFalse(self.recorder.active)
        self.assertFalse(self.power.value)
        self.sample(3.49)
        self.assertFalse(self.manager.motion())
        self.sample(3.50)
        self.manager._housekeeping_once()
        self.assertFalse(self.manager.status()["battery_locked"])
        self.assertFalse(self.power.value)
        self.assertFalse(self.manager.motion())
        self.now += 120
        self.assertTrue(self.manager.motion())

    def test_unavailable_battery(self):
        self.telemetry.unlink()
        self.assertFalse(self.manager.motion())
        self.telemetry.write_text("{")
        self.assertFalse(self.manager.motion())
        self.sample(3.9, age=25)
        self.assertFalse(self.manager.acquire_manual("browser"))
        self.sample(3.9)
        self.assertTrue(self.manager.acquire_manual("browser"))

    def tearDown(self):
        self.manager.running = False
        self.temp.cleanup()

    def test_motion_starts_and_extends_one_recording(self):
        self.manager.motion()
        self.assertTrue(self.recorder.active)
        self.assertTrue(self.power.value)
        self.now += 10
        self.manager.motion()
        self.assertEqual(self.recorder.motions, 2)
        self.now += 19
        self.manager._housekeeping_once()
        self.assertTrue(self.recorder.active)
        self.now += 2
        self.manager._housekeeping_once()
        self.assertFalse(self.recorder.active)
        self.assertFalse(self.power.value)

    def test_manual_lease_prevents_motion_shutdown(self):
        self.manager.acquire_manual("browser")
        self.manager.motion()
        self.now += 21
        self.manager._housekeeping_once()
        self.assertFalse(self.recorder.active)
        self.assertTrue(self.power.value)
        self.manager.turn_off()
        self.assertFalse(self.power.value)

    def test_off_stops_motion_and_all_viewers(self):
        self.manager.acquire_manual("first")
        self.manager.acquire_manual("second", 300)
        self.manager.motion()
        self.manager.turn_off()
        self.assertFalse(self.manager.manual_leases)
        self.assertFalse(self.recorder.active)
        self.assertFalse(self.power.value)
        self.assertEqual(self.manager.status()["pir_state"], "cooldown")
        self.assertFalse(self.manager.motion())

    def test_passive_viewers_do_not_extend_motion(self):
        self.manager.motion()
        for _ in range(3):
            self.now += 10
            self.manager.status()
            self.manager._housekeeping_once()
        self.assertFalse(self.power.value)
        self.assertFalse(self.manager.manual_leases)

    def test_timed_manual_lease_expires_server_side(self):
        self.manager.acquire_manual("browser", duration=5)
        self.now += 6
        self.manager._housekeeping_once()
        self.assertFalse(self.power.value)

    def test_maximum_duration_stops_continuing_event(self):
        self.manager.max_clip_seconds = 60
        for _ in range(6):
            self.assertTrue(self.manager.motion())
            self.now += 10
            self.manager._housekeeping_once()
        self.assertFalse(self.recorder.active)
        self.assertFalse(self.power.value)
        self.assertEqual(self.manager.status()["pir_state"], "cooldown")
        self.now += 119
        self.assertFalse(self.manager.motion())
        self.assertEqual(self.manager.status()["cooldown_remaining_seconds"], 1)
        self.now += 1
        self.assertEqual(self.manager.status()["pir_state"], "armed")
        self.assertTrue(self.manager.motion())

    def test_manual_bypasses_cooldown_but_respects_battery(self):
        self.manager.motion()
        self.now += 20
        self.manager._housekeeping_once()
        self.assertFalse(self.manager.motion())
        self.assertTrue(self.manager.acquire_manual("timer", 300))
        self.assertFalse(self.manager.motion())
        self.assertTrue(self.power.value)
        self.sample(3.2)
        self.assertFalse(self.manager.acquire_manual("browser"))
        self.assertEqual(self.manager.status()["pir_state"], "battery_lockout")
        self.assertFalse(self.power.value)


class FakeProcess:
    def __init__(self, command, **kwargs):
        Path(command[-1]).write_bytes(b"video")
        self.returncode = None

    def send_signal(self, _signal):
        self.returncode = 0

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9


class EventRecorderTests(unittest.TestCase):
    def test_completed_clip_and_metadata_are_queued_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = EventRecorder(Path(directory), process_factory=FakeProcess)
            event_id = recorder.start()
            recorder.note_motion()
            clip = recorder.stop()
            self.assertEqual(clip.name, f"{event_id}.mkv")
            self.assertTrue(clip.exists())
            metadata = clip.with_suffix(".json").read_text()
            self.assertIn('"motion_count": 2', metadata)
            self.assertFalse(list((Path(directory) / "recording").glob("*.part")))


if __name__ == "__main__":
    unittest.main()
