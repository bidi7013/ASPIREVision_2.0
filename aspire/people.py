"""People count: how many person appearances a video contains.

Each track is one candidate appearance. A track counts unless it is too short to trust
(probably a false detection or a fragment) or mostly on a motorcycle or bicycle (a rider).
A person who leaves the view and comes back gets a new track, so they count twice:
the number is person appearances, not unique individuals.

people.csv records the decision and its reason for every track, and is the single
source of truth for the count. See docs/week1_definitions.md.
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

PEOPLE_FIELDS = ["run_id", "track_id", "first_frame", "last_frame", "first_t_sec", "frames_seen", "seconds",
                 "on_vehicle_share", "counted", "reason"]
DEFAULTS = {"min_seconds": 1.0, "exclude_riders": True, "rider_share": 0.5}
VEHICLE_CLASSES = (1, 3)  # COCO bicycle and motorcycle; only used to spot riders


def settings_of(cfg: dict) -> dict:
    return {**DEFAULTS, **(cfg.get("people") or {})}


def feet_on_vehicle(anchors, vehicle_boxes) -> np.ndarray:
    """True for each person whose feet point is inside a motorcycle or bicycle box in this frame."""
    anchors = np.asarray(anchors, dtype=float).reshape(-1, 2)
    boxes = np.asarray(vehicle_boxes, dtype=float).reshape(-1, 4)
    if not len(anchors) or not len(boxes):
        return np.zeros(len(anchors), dtype=bool)
    x, y = anchors[:, 0, None], anchors[:, 1, None]
    inside = (boxes[:, 0] <= x) & (x <= boxes[:, 2]) & (boxes[:, 1] <= y) & (y <= boxes[:, 3])
    return inside.any(axis=1)


def decide(track_rows, fps: float, settings: dict, run_id: str = "") -> list[dict]:
    """One row per track from tracks.csv rows, ordered by first appearance.

    The rider rule looks at a track's whole life, not one frame, so someone walking
    past parked motorcycles is still counted.
    """
    tracks: dict[int, list] = {}
    for r in track_rows:
        tracks.setdefault(int(r["track_id"]), []).append((int(r["frame"]), int(r.get("on_vehicle") or 0)))
    out = []
    for track_id, seen in tracks.items():
        frames = [f for f, _ in seen]
        seconds = len(seen) / fps  # frames actually seen, so a track with long gaps can't pass on span alone
        share = sum(v for _, v in seen) / len(seen)
        if seconds < settings["min_seconds"]:
            reason = "too_short"
        elif settings["exclude_riders"] and share > settings["rider_share"]:
            reason = "on_vehicle"
        else:
            reason = "counted"
        out.append(dict(run_id=run_id, track_id=track_id, first_frame=min(frames), last_frame=max(frames),
                        first_t_sec=round(min(frames) / fps, 3), frames_seen=len(seen), seconds=round(seconds, 2),
                        on_vehicle_share=round(share, 3), counted=int(reason == "counted"), reason=reason))
    return sorted(out, key=lambda r: (r["first_frame"], r["track_id"]))


def write_people(run_dir, run_id: str, fps: float, settings: dict) -> list[dict]:
    run_dir = Path(run_dir)
    with open(run_dir / "tracks.csv", newline="", encoding="utf-8") as f:
        rows = decide(csv.DictReader(f), fps, settings, run_id)
    with open(run_dir / "people.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=PEOPLE_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return rows
