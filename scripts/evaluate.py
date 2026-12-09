"""Score a finished run against a hand count or crossing labels, and rebuild its dashboard.

    python scripts/evaluate.py runs/<run_id> annotations/<clip>_people_AZ.csv
The kind of label file is detected from its columns.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # import aspire/ without installing it

from aspire.dashboard import build_report  # noqa: E402
from aspire.evaluate import PEOPLE_TOLERANCE_SEC, evaluate, evaluate_people, label_kind  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("run_dir")
p.add_argument("annotations")
p.add_argument("--tol-sec", type=float, help=f"matching tolerance in seconds (default {PEOPLE_TOLERANCE_SEC:g} for hand counts, 1 for crossings)")
p.add_argument("--until-sec", type=float, help="hand counts only: score just the people first seen before this time, "
               "when the hand count covers only the start of the clip")
a = p.parse_args()

if label_kind(a.annotations) == "people":
    rep = evaluate_people(a.run_dir, a.annotations, a.tol_sec or PEOPLE_TOLERANCE_SEC, a.until_sec)
    print(json.dumps({k: v for k, v in rep.items() if not k.startswith("_")}, indent=2))
else:
    rep = evaluate(a.run_dir, a.annotations, a.tol_sec or 1.0)
    print(json.dumps(rep["overall"], indent=2))
print(f"dashboard: {build_report(a.run_dir)}")  # rebuilt so it shows the new evaluation.json
