"""Exercise the receiver in an isolated process so imports cannot use a live DB."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class ReceiverTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
    def test_split_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media"
            media.mkdir()
            thumbs = Path(tmp) / "thumbs"
            thumbs.mkdir()
            (media / "thumbnails").symlink_to(thumbs, target_is_directory=True)
            env = dict(os.environ, STORAGE_ROOT=str(media),
                       DATABASE_URL=f"sqlite:///{tmp}/events.db",
                       BIRDHOUSE_DEVICE_TOKEN="fixture",
                       BIRDHOUSE_DASHBOARD_USER="tester",
                       BIRDHOUSE_DASHBOARD_PASSWORD="fixture",
                       BIRDHOUSE_NOTIFICATION_WEBHOOK="")
            subprocess.run([sys.executable, "-m", "unittest", "receiver_case.Case"],
                           cwd=Path(__file__).resolve().parents[1],
                           env=dict(env, PYTHONPATH=os.pathsep.join(
                               ["tests", env.get("PYTHONPATH", "")])), check=True)
