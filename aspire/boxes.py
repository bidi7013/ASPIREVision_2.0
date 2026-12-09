"""Hand-drawn box labels for a short segment, and the detection and tracking score against them.

Labels are keyframes: a person's box is drawn every few frames and the frames between are filled
in on a straight line. A "hidden" keyframe stops the box until the person is drawn again.

The score compares the run's tracks.csv with the labels, frame by frame, inside the labelled
segment only. tracks.csv holds the tracker's output, so recall here is for detector and tracker
together. Riders are labelled so they can be ignored: a system box on a rider is neither right
nor wrong, because riders are outside the people count.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

FIELDS = ["clip_id", "segment_start", "segment_end", "frame", "person_id", "x1", "y1", "x2", "y2", "visible", "rider", "annotator"]
PERSON_FIELDS = ["person_id", "first_frame", "last_frame", "frames_visible", "frames_tracked", "coverage",
                 "track_ids", "id_switches", "breaks"]


class BoxLabels:
    def __init__(self, clip_id: str = "", annotator: str = "", start: int = 0, end: int = 0):
        self.clip_id, self.annotator, self.start, self.end = clip_id, annotator, int(start), int(end)
        self.keys: dict[int, dict[int, tuple | None]] = {}  # person -> frame -> box, or None for hidden
        self.riders: set[int] = set()

    @classmethod
    def load(cls, path) -> "BoxLabels":
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            raise ValueError(f"{Path(path).name} has no box labels")
        first = rows[0]
        labels = cls(first["clip_id"], first["annotator"], first["segment_start"], first["segment_end"])
        for r in rows:
            pid, frame = int(r["person_id"]), int(r["frame"])
            box = tuple(float(r[k]) for k in ("x1", "y1", "x2", "y2")) if int(r["visible"]) else None
            labels.keys.setdefault(pid, {})[frame] = box
            if int(r["rider"]):
                labels.riders.add(pid)
        return labels

    def save(self, path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            for pid in sorted(self.keys):
                for frame, box in sorted(self.keys[pid].items()):
                    x1, y1, x2, y2 = (round(v, 1) for v in box) if box else ("", "", "", "")
                    w.writerow(dict(clip_id=self.clip_id, segment_start=self.start, segment_end=self.end, frame=frame,
                                    person_id=pid, x1=x1, y1=y1, x2=x2, y2=y2, visible=int(box is not None),
                                    rider=int(pid in self.riders), annotator=self.annotator))

    def new_id(self) -> int:
        return max(self.keys, default=0) + 1

    def set_box(self, frame: int, pid: int, box) -> None:
        x1, y1, x2, y2 = box
        self.keys.setdefault(pid, {})[frame] = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    def hide(self, frame: int, pid: int) -> None:
        self.keys.setdefault(pid, {})[frame] = None

    def delete(self, frame: int, pid: int) -> None:
        self.keys.get(pid, {}).pop(frame, None)
        if pid in self.keys and not self.keys[pid]:
            del self.keys[pid]
            self.riders.discard(pid)

    def toggle_rider(self, pid: int) -> None:
        self.riders.symmetric_difference_update({pid})

    def box_at(self, pid: int, frame: int):
        keys = self.keys.get(pid, {})
        if frame in keys:
            return keys[frame]
        before = [f for f in keys if f < frame]
        after = [f for f in keys if f > frame]
        if not before or not after:
            return None  # a person exists only between their first and last keyframe
        f0, f1 = max(before), min(after)
        b0, b1 = keys[f0], keys[f1]
        if b0 is None:
            return None
        if b1 is None:
            return b0  # holds the last drawn box until the hidden mark
        share = (frame - f0) / (f1 - f0)
        return tuple(a + (b - a) * share for a, b in zip(b0, b1))

    def at(self, frame: int) -> list[tuple[int, tuple, bool]]:
        """(person, box, drawn on this frame) for everyone visible at this frame."""
        out = []
        for pid in sorted(self.keys):
            box = self.box_at(pid, frame)
            if box is not None:
                out.append((pid, box, frame in self.keys[pid]))
        return out

    def pick(self, frame: int, x: float, y: float):
        under = [(( b[2] - b[0]) * (b[3] - b[1]), pid) for pid, b, _ in self.at(frame) if b[0] <= x <= b[2] and b[1] <= y <= b[3]]
        return min(under)[1] if under else None


def _overlap(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """IoU of every box in a (N,4) with every box in b (M,4)."""
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    x1, y1 = np.maximum(a[:, None, 0], b[None, :, 0]), np.maximum(a[:, None, 1], b[None, :, 1])
    x2, y2 = np.minimum(a[:, None, 2], b[None, :, 2]), np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area = lambda v: (v[:, 2] - v[:, 0]) * (v[:, 3] - v[:, 1])
    return inter / (area(a)[:, None] + area(b)[None, :] - inter)


def _ratio(top, bottom):
    return round(top / bottom, 3) if bottom else None


def score_boxes(run_dir, labels_path, iou: float = 0.5) -> dict:
    run_dir = Path(run_dir)
    labels = BoxLabels.load(labels_path)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    video = Path(manifest["video"]["path"].replace("\\", "/"))
    clip = f"{manifest['config'].get('location_code', 'LOC')}_{video.stem}"
    if labels.clip_id != clip:
        raise ValueError(f"These labels are for clip '{labels.clip_id}', but this run is '{clip}'")
    if manifest["video"]["frames_processed"] <= labels.end:
        raise ValueError(f"The labels go to frame {labels.end}, but this run stopped at frame "
                         f"{manifest['video']['frames_processed'] - 1}. Run the whole clip first.")

    tracked = defaultdict(list)
    with open(run_dir / "tracks.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if labels.start <= int(r["frame"]) <= labels.end:
                tracked[int(r["frame"])].append((int(r["track_id"]), [float(r[k]) for k in ("x1", "y1", "x2", "y2")]))

    matched = missed = false_boxes = ignored = 0
    seen: dict[int, list[tuple[int, int | None]]] = defaultdict(list)  # person -> [(frame, track or None)]
    together: dict[tuple[int, int], int] = defaultdict(int)  # (person, track) -> frames they overlap
    false_per_track: dict[int, int] = defaultdict(int)
    boxes_per_track: dict[int, int] = defaultdict(int)
    for frame in range(labels.start, labels.end + 1):
        people = [(pid, box) for pid, box, _ in labels.at(frame)]
        tracks = tracked.get(frame, [])
        scores = _overlap(np.array([b for _, b in people], dtype=float).reshape(-1, 4),
                          np.array([b for _, b in tracks], dtype=float).reshape(-1, 4))
        rows, cols = linear_sum_assignment(-scores) if scores.size else ([], [])
        pair = {i: j for i, j in zip(rows, cols) if scores[i, j] >= iou}  # one label to one system box
        taken = set(pair.values())
        for i, (pid, _) in enumerate(people):
            if pid in labels.riders:
                ignored += i in pair
                continue
            seen[pid].append((frame, tracks[pair[i]][0] if i in pair else None))
            matched += i in pair
            missed += i not in pair
            for j, (tid, _) in enumerate(tracks):
                if scores[i, j] >= iou:
                    together[(pid, tid)] += 1
        for j, (tid, _) in enumerate(tracks):
            boxes_per_track[tid] += 1
            if j not in taken:
                false_boxes += 1
                false_per_track[tid] += 1

    switches = breaks = 0
    person_rows = []
    for pid in sorted(seen):
        history = seen[pid]
        ids, own_switches, own_breaks, last, was_lost = [], 0, 0, None, False
        for _, tid in history:
            if tid is None:
                was_lost = last is not None
                continue
            if last is not None and tid != last:
                own_switches += 1
            elif last is not None and was_lost:
                own_breaks += 1  # same ID again after a gap
            if tid not in ids:
                ids.append(tid)
            last, was_lost = tid, False
        tracked_frames = sum(tid is not None for _, tid in history)
        switches += own_switches
        breaks += own_breaks
        person_rows.append(dict(person_id=pid, first_frame=history[0][0], last_frame=history[-1][0],
                                frames_visible=len(history), frames_tracked=tracked_frames,
                                coverage=_ratio(tracked_frames, len(history)), track_ids=" ".join(map(str, ids)),
                                id_switches=own_switches, breaks=own_breaks))

    # IDF1: pair each labelled person with one track so that the frames they share are as many as possible
    pids, tids = sorted({p for p, _ in together}), sorted({t for _, t in together})
    shared = np.array([[together.get((p, t), 0) for t in tids] for p in pids]).reshape(len(pids), len(tids))
    rows, cols = linear_sum_assignment(-shared) if shared.size else ([], [])
    id_matched = int(sum(shared[i, j] for i, j in zip(rows, cols)))

    label_boxes = matched + missed
    report = {
        "run_id": manifest["run_id"],
        "labels": str(labels_path).replace("\\", "/"),
        "segment": [labels.start, labels.end],
        "frames": labels.end - labels.start + 1,
        "iou_threshold": iou,
        "people_labelled": len(seen),
        "riders_ignored": len(labels.riders),
        "label_boxes": label_boxes,
        "system_boxes": matched + false_boxes,
        "matched": matched,
        "missed": missed,
        "false_boxes": false_boxes,
        "boxes_on_riders_ignored": ignored,
        "recall": _ratio(matched, label_boxes),
        "precision": _ratio(matched, matched + false_boxes),
        "id_switches": switches,
        "track_breaks": breaks,
        "people_never_tracked": sum(r["frames_tracked"] == 0 for r in person_rows),
        "tracks_on_nobody": sum(false_per_track[t] == n for t, n in boxes_per_track.items()),
        "mota": _ratio(label_boxes - missed - false_boxes - switches, label_boxes),
        "idf1": _ratio(2 * id_matched, label_boxes + matched + false_boxes),
        "_note": "Scored inside the labelled segment only. tracks.csv is the tracker's output, so recall covers "
                 "detector and tracker together. One short segment by one annotator; not a result for the whole clip.",
    }
    (run_dir / "box_evaluation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    with open(run_dir / "box_people.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=PERSON_FIELDS)
        w.writeheader()
        w.writerows(person_rows)
    return report
