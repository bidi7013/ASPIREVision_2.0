"""Score a finished run's detection and tracking against hand-drawn boxes for one segment.

    python scripts/evaluate_boxes.py runs/<run_id> annotations/<clip>_boxes_AZ.csv
Writes box_evaluation.json and box_people.csv (one row per labelled person) into the run folder.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # import aspire/ without installing it

from aspire.boxes import score_boxes  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("run_dir")
p.add_argument("labels")
p.add_argument("--iou", type=float, default=0.5, help="overlap a system box needs to count as that person")
a = p.parse_args()

try:
    print(json.dumps(score_boxes(a.run_dir, a.labels, a.iou), indent=2))
except ValueError as error:
    sys.exit(str(error))
print(f"per person: {Path(a.run_dir) / 'box_people.csv'}")
