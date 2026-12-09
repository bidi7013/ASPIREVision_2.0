"""Results that span more than one label file or run.

Annotator comparison: how far two people's hand counts of the same clip differ. A difference
between trackers smaller than this should not be claimed.

Multi-clip summary: one table of every scored run, grouped by split and settings. Nothing is
counted here; every number is read from each run's own people_evaluation.json.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from .evaluate import PEOPLE_TOLERANCE_SEC, match_events


def _hand_count_rows(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]
    if rows and "line_id" in rows[0]:
        raise ValueError(f"{Path(path).name} holds crossing labels; this tool compares hand counts of people")
    if rows and "t_sec" not in rows[0]:
        raise ValueError(f"{Path(path).name} needs a t_sec column; got {sorted(rows[0])}")
    return rows


def _only_value(rows, column, path) -> str:
    values = {(r.get(column) or "").strip() for r in rows} - {""}
    if len(values) > 1:
        raise ValueError(f"{Path(path).name} mixes several values of {column}: {sorted(values)}")
    return values.pop() if values else ""


def compare_annotators(path_a, path_b, tol_sec: float = PEOPLE_TOLERANCE_SEC) -> dict:
    """Compare two independent hand counts of one clip, by time of each person's first appearance."""
    a, b = _hand_count_rows(path_a), _hand_count_rows(path_b)
    clip_a, clip_b = _only_value(a, "clip_id", path_a), _only_value(b, "clip_id", path_b)
    if clip_a and clip_b and clip_a != clip_b:
        raise ValueError(f"These files are for different clips: {clip_a} and {clip_b}")
    who_a, who_b = _only_value(a, "annotator", path_a), _only_value(b, "annotator", path_b)
    if who_a and who_a.casefold() == who_b.casefold():
        raise ValueError(f"Both files are by {who_a}; agreement needs two people")

    # whole milliseconds, because the two people's labels are compared by time, not frame number
    times_a, times_b = (sorted(round(float(r["t_sec"]) * 1000) for r in rows) for rows in (a, b))
    pairs, only_a, only_b = match_events(times_a, times_b, round(tol_sec * 1000))
    mean_count = (len(a) + len(b)) / 2
    return {
        "clip_id": clip_a or clip_b,
        "annotators": [who_a, who_b],
        "tolerance_sec": tol_sec,
        "count_a": len(a),
        "count_b": len(b),
        "difference": len(b) - len(a),
        "pct_difference": round(100 * abs(len(a) - len(b)) / mean_count, 1) if mean_count else None,
        "matched": len(pairs),
        "only_a": len(only_a),
        "only_b": len(only_b),
        "only_a_times": [times_a[i] / 1000 for i in only_a],
        "only_b_times": [times_b[j] / 1000 for j in only_b],
    }


def _split_of_each_video(log_path) -> dict[str, str]:
    if not Path(log_path).is_file():
        return {}
    with open(log_path, newline="", encoding="utf-8-sig") as f:
        return {Path(r["video_file"].replace("\\", "/")).name: r["split"] for r in csv.DictReader(f)}


def _settings_id(manifest: dict) -> str:
    """Identifies the tuned settings, leaving out what differs per camera (video, lines, zones)."""
    cfg = manifest["config"]
    settings = {"detector": cfg.get("detector"), "tracker": cfg.get("tracker"), "people": manifest.get("people_settings")}
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()[:8]


def _mean(values) -> float | None:
    values = list(values)
    return round(sum(values) / len(values), 2) if values else None


def summarise_results(runs_root, log_path) -> tuple[list[dict], list[dict]]:
    """Return (one row per clip and settings, one row per split and settings)."""
    splits = _split_of_each_video(log_path)
    newest: dict[tuple, dict] = {}
    scored_runs: dict[tuple, int] = defaultdict(int)
    for folder in sorted(p for p in Path(runs_root).iterdir() if p.is_dir()):
        if not ((folder / "manifest.json").is_file() and (folder / "people_evaluation.json").is_file()):
            continue
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        scored = json.loads((folder / "people_evaluation.json").read_text(encoding="utf-8"))
        cfg = manifest["config"]
        video = Path(manifest["video"]["path"].replace("\\", "/"))
        row = {
            "clip": f"{cfg.get('location_code', 'LOC')}_{video.stem}",
            "split": splits.get(video.name, "unlogged"),
            "tracker": cfg["tracker"].get("name", "bytetrack"),
            "conf": cfg["detector"].get("conf"),
            "settings": _settings_id(manifest),
            "hand_count": scored["hand_count"],
            "system_count": scored["system_count"],
            "count_error": scored["count_error"],
            "abs_pct_error": scored["abs_pct_error"],
            "extra": scored["extra"],
            "missed": scored["missed"],
            "labels": Path(scored["labels"]).name,
            "run_id": manifest["run_id"],
            "created_utc": manifest["created_utc"],
        }
        key = (row["clip"], row["settings"])
        scored_runs[key] += 1
        if key not in newest or row["created_utc"] > newest[key]["created_utc"]:
            newest[key] = row  # a repeated run must not count as another clip

    clips = sorted(newest.values(), key=lambda r: (r["split"], r["settings"], r["clip"]))
    for row in clips:
        row["scored_runs"] = scored_runs[(row["clip"], row["settings"])]

    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for row in clips:
        grouped[(row["split"], row["settings"])].append(row)  # dev and test are never combined
    groups = []
    for (split, settings), members in sorted(grouped.items()):
        groups.append({
            "split": split,
            "settings": settings,
            "tracker": members[0]["tracker"],
            "conf": members[0]["conf"],
            "clips": len(members),
            "hand_total": sum(r["hand_count"] for r in members),
            "system_total": sum(r["system_count"] for r in members),
            "mean_error": _mean(r["count_error"] for r in members),  # signed, so overcounts and undercounts cancel
            "mean_abs_error": _mean(abs(r["count_error"]) for r in members),
            "mean_abs_pct_error": _mean(r["abs_pct_error"] for r in members if r["abs_pct_error"] is not None),
            "extra": sum(r["extra"] for r in members),
            "missed": sum(r["missed"] for r in members),
            "clip_names": "; ".join(r["clip"] for r in members),
        })
    return clips, groups
