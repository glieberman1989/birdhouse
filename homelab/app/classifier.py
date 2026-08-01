"""Species-classifier extension point.

Implement another backend here when a model is selected. The stable return shape
keeps model/version provenance separate from later human corrections.
"""

from pathlib import Path

from .config import CLASSIFIER


def classify(_clip: Path, _thumbnail: Path) -> dict:
    if CLASSIFIER == "none":
        return {
            "bird_detected": None,
            "top_species": None,
            "top_confidence": None,
            "model_name": "none",
        }
    raise RuntimeError(f"unknown BIRDHOUSE_CLASSIFIER backend: {CLASSIFIER}")
