"""Compare raw detection decisions to user reviews without changing live settings."""
import argparse
from collections import Counter
import json
from pathlib import Path


def evaluate(reviews):
    counts = Counter()
    for row in reviews:
        report = row.get("prediction")
        label = row["label"]
        if label == "unsure" or not report:
            counts["excluded"] += 1
            continue
        actual = "bird" if label == "bird" else "no bird"
        counts[report["verdict"], actual] += 1
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="private JSON export from /api/feedback")
    counts = evaluate(json.loads(parser.parse_args().export.read_text()))
    print("Model verdict         Bird    No bird")
    for verdict in ("bird_candidate", "review", "no_detection"):
        print(f"{verdict:18} {counts[verdict, 'bird']:6} {counts[verdict, 'no bird']:10}")
    print("Unsure or no report:", counts["excluded"])
    print("Reviewed examples are a selected sample. Do not extrapolate to all recordings.")
