"""Compare two people's independent hand counts of the same clip.

    python scripts/compare_annotators.py annotations/<clip>_people_AZ.csv annotations/<clip>_people_XY.csv
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # import aspire/ without installing it

from aspire.evaluate import PEOPLE_TOLERANCE_SEC  # noqa: E402
from aspire.results import compare_annotators  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("labels_a")
p.add_argument("labels_b")
p.add_argument("--tol-sec", type=float, default=PEOPLE_TOLERANCE_SEC, help="matching tolerance in seconds")
a = p.parse_args()

try:
    print(json.dumps(compare_annotators(a.labels_a, a.labels_b, a.tol_sec), indent=2))
except ValueError as error:
    sys.exit(str(error))
