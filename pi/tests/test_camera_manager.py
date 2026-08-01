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
        self.manager = CameraManager(
            self.power, self.streamer, self.recorder, root / "state.json",
            warmup_seconds=0, motion_tail_seconds=20, max_clip_seconds=300,
            clock=lambda: self.now,
        )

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
        self.manager.release_manual("browser")
        self.assertFalse(self.power.value)

    def test_timed_manual_lease_expires_server_side(self):
        self.manager.acquire_manual("browser", duration=5)
        self.now += 6
        self.manager._housekeeping_once()
        self.assertFalse(self.power.value)

    def test_maximum_duration_rotates_continuing_event(self):
        self.manager.max_clip_seconds = 5
        self.manager.motion()
        self.now += 6
        self.manager._housekeeping_once()
        self.assertTrue(self.recorder.active)
        self.assertTrue(self.power.value)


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
