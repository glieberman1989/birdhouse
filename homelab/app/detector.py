"""Private, read-only wildlife screening for stored Birdhouse MKVs."""
from pathlib import Path
import subprocess

import cv2 as cv
import numpy as np


# COCO zero-based class indices 14 through 23.
ANIMALS = ("bird", "cat", "dog", "horse", "sheep", "cow", "elephant",
           "bear", "zebra", "giraffe")


class Detector:
    def __init__(self, weights):
        cv.setNumThreads(2)
        self.net = cv.dnn.readNetFromONNX(str(weights))

    def scores(self, frame):
        # OpenCV Zoo YOLOX expects top-left aligned RGB, float32 in [0,255].
        image = np.full((640, 640, 3), 114, np.float32)
        image[:360] = frame[:, :, ::-1]
        self.net.setInput(np.ascontiguousarray(image.transpose(2, 0, 1)[None]))
        rows = self.net.forward()[0]
        if rows.shape != (8400, 85):
            raise ValueError("Unexpected YOLOX output shape")
        # Peak objectness * class score only. No need to count overlapping boxes.
        return (rows[:, 4:5] * rows[:, 19:29]).max(axis=0)


def frames(clip: Path):
    # Bound retained samples even if timestamps or codec metadata are damaged.
    proc = subprocess.Popen([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-threads", "1", "-i", str(clip),
        "-vf", "fps=3:round=up,scale=640:360:force_original_aspect_ratio=decrease,"
        "pad=640:360:(ow-iw)/2:(oh-ih)/2", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"
    ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        size = 640 * 360 * 3
        while data := proc.stdout.read(size):
            yield np.frombuffer(data, dtype=np.uint8).reshape(360, 640, 3)
        if proc.wait(timeout=10):
            raise ValueError("Video decode failed")
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def jpeg(image):
    ok, encoded = cv.imencode(".jpg", image, [cv.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return encoded.tobytes()


def screen(clip, detector):
    samples = []
    for frame in frames(clip):
        scores = detector.scores(frame)
        sharpness = float(cv.Laplacian(frame[:, :, 1], cv.CV_32F).var())
        samples.append((scores, sharpness, jpeg(frame)))
        if len(samples) > 900:
            raise ValueError("Clip exceeds five minute screening limit")
    if not samples:
        raise ValueError("No frames decoded")
    scores = np.stack([s[0] for s in samples])
    bird = scores[:, 0]
    animal = scores.max(axis=1)
    # Preserve the strongest candidate in each temporal bin. With no meaningful
    # detection prefer the sharpest image in the bin.
    def best(indices):
        peak = max(float(animal[i]) for i in indices)
        if peak >= 0.1:
            return max(indices, key=lambda i: float(animal[i]))
        return max(indices, key=lambda i: samples[i][1])

    bins = np.array_split(np.arange(len(samples)), 3)
    picks = [int(best(group)) for group in bins if len(group)]
    summary = dict(frames=len(samples), sample_indices=picks,
                   bird_peak=round(float(bird.max()), 5),
                   animal_peak=round(float(animal.max()), 5),
                   peak_class=ANIMALS[int(scores.max(axis=0).argmax())])
    return summary, [samples[i][2] for i in picks], samples[int(best(picks))][2]
