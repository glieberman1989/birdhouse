import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec("cv2"), "requires analysis image dependencies")
class AnalysisTests(unittest.TestCase):
    def test_verdict_requires_agreement(self):
        from app.analyze import decision
        low = {"bird_peak": 0.02, "animal_peak": 0.02}
        high = {"bird_peak": 0.81, "animal_peak": 0.81}
        self.assertEqual(decision(low, ["empty"] * 3), "no_detection")
        self.assertEqual(decision(high, ["empty"] * 3), "review")
        self.assertEqual(decision(high, ["bird", "empty"]), "bird_candidate")
        for labels in ([], ["bird"], ["uncertain"], ["empty", "other"]):
            self.assertEqual(decision(low, labels), "review")

    def test_outputs_and_failure_isolation(self):
        from app import analyze
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "event.mkv"
            clip.write_bytes(b"original")
            output = Path(tmp) / "results"
            output.mkdir()
            scores = {"bird_peak": 0, "animal_peak": 0}
            with patch.object(analyze, "OUTPUT", output), patch.object(
                analyze, "screen", return_value=(scores, [b"input"], b"preview")
            ), patch.object(analyze, "predict") as predict:
                predict.side_effect = TimeoutError
                with self.assertRaises(TimeoutError):
                    analyze.analyze(clip, None, lambda: None)
                self.assertEqual(list(output.iterdir()), [])
                predict.side_effect = None
                predict.return_value = {"label": "empty"}
                result = analyze.analyze(clip, None, lambda: None)
                self.assertEqual(json.loads((output / "event.json").read_text()), result)
                self.assertEqual((output / "event.jpg").read_bytes(), b"preview")
                self.assertEqual(clip.read_bytes(), b"original")

    def test_yield_between_images_does_not_publish_a_partial_report(self):
        from app import analyze
        from unittest.mock import Mock
        gate = Mock(side_effect=[None, analyze.Deferred("other model")])
        with patch.object(analyze, "screen", return_value=({}, [b"a", b"b"], b"pic")), \
                patch.object(analyze, "predict") as predict, patch.object(analyze, "publish") as publish, \
                patch.object(analyze.time, "sleep"):
            with self.assertRaises(analyze.Deferred):
                analyze.analyze(Path("clip.mkv"), None, gate)
            self.assertEqual(predict.call_count, 1)
            publish.assert_not_called()
