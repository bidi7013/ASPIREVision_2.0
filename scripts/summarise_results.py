"""One table of every run scored against a hand count, per clip and per set of settings.

    python scripts/summarise_results.py
    python scripts/summarise_results.py --out ../reports/results

--out writes <prefix>_clips.csv and <prefix>_settings.csv. Keep them outside the repo if they
name campus clips, because the repo is public.
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # import aspire/ without installing it

from aspire.results import summarise_results  # noqa: E402

CLIP_COLUMNS = ["split", "clip", "tracker", "conf", "settings", "hand_count", "system_count", "count_error", "abs_pct_error", "scored_runs"]
GROUP_COLUMNS = ["split", "tracker", "conf", "settings", "clips", "hand_total", "system_total", "mean_error", "mean_abs_error", "mean_abs_pct_error"]


def show(title, rows, columns):
    print(f"\n{title}")
    table = [columns] + [[str(r[c]) for c in columns] for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(columns))]
    for row in table:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


p = argparse.ArgumentParser()
p.add_argument("--runs", default="runs")
p.add_argument("--log", default="data/recording_log.csv")
p.add_argument("--out", help="prefix for the two CSV files")
a = p.parse_args()

clips, groups = summarise_results(a.runs, a.log)
if not clips:
    print("No run has been scored against a hand count yet. Use scripts/annotate.py, then scripts/evaluate.py.")
    sys.exit(0)
show("Per clip", clips, CLIP_COLUMNS)
show("Per split and settings", groups, GROUP_COLUMNS)
if a.out:
    write(f"{a.out}_clips.csv", clips)
    write(f"{a.out}_settings.csv", groups)
    print(f"\nSaved {a.out}_clips.csv and {a.out}_settings.csv")
