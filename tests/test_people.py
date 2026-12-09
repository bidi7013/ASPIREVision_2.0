"""Tests for the people count: each case is scripted, so the right answer is known exactly."""
import csv
import importlib.util
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aspire.pipeline as pipeline  # noqa: E402
from aspire.dashboard import build_report, consistency_checks  # noqa: E402
from aspire.evaluate import evaluate_people, label_kind  # noqa: E402
from aspire.people import DEFAULTS, decide, feet_on_vehicle  # noqa: E402

FPS = 10


def rows(track_id, start, count, on_vehicle=0):
    return [{"track_id": track_id, "frame": start + i, "on_vehicle": on_vehicle} for i in range(count)]


def result(track_rows, **settings):
    return {r["track_id"]: r["reason"] for r in decide(track_rows, FPS, {**DEFAULTS, **settings})}


# ---- which tracks count
def test_long_track_counts_as_one_person():
    assert result(rows(1, 0, 50)) == {1: "counted"}


def test_short_track_is_left_out_as_a_likely_false_detection():
    assert result(rows(1, 0, 9)) == {1: "too_short"}  # 0.9 s, under the 1.0 s minimum


def test_exactly_the_minimum_counts():
    assert result(rows(1, 0, 10)) == {1: "counted"}


def test_a_track_with_long_gaps_cannot_pass_on_its_span_alone():
    spread = [{"track_id": 1, "frame": f, "on_vehicle": 0} for f in (0, 100, 200, 300)]  # 30 s apart, seen 0.4 s
    assert result(spread) == {1: "too_short"}


def test_rider_is_left_out():
    assert result(rows(1, 0, 50, on_vehicle=1)) == {1: "on_vehicle"}


def test_walking_past_parked_motorcycles_still_counts():
    walking = rows(1, 0, 40) + rows(1, 40, 10, on_vehicle=1)  # feet in a bike box for 20% of the track
    assert result(walking) == {1: "counted"}


def test_riders_count_when_the_setting_is_off():
    assert result(rows(1, 0, 50, on_vehicle=1), exclude_riders=False) == {1: "counted"}


def test_person_who_leaves_and_returns_counts_as_two_appearances():
    # the tracker gives a returning person a new ID, and each appearance counts
    assert list(result(rows(1, 0, 50) + rows(2, 300, 50)).values()) == ["counted", "counted"]


def test_rows_are_ordered_by_first_appearance_with_a_reason():
    out = decide(rows(2, 100, 50) + rows(1, 0, 3), FPS, DEFAULTS, "R")
    assert [(r["track_id"], r["first_frame"], r["counted"], r["reason"]) for r in out] == [(1, 0, 0, "too_short"), (2, 100, 1, "counted")]
    assert out[1]["seconds"] == 5.0 and out[1]["run_id"] == "R"


def test_feet_inside_a_vehicle_box():
    got = feet_on_vehicle([[5, 5], [50, 50], [10, 10]], [[0, 0, 10, 10]])
    assert got.tolist() == [True, False, True]
    assert feet_on_vehicle([[5, 5]], np.zeros((0, 4))).tolist() == [False]
    assert feet_on_vehicle(np.zeros((0, 2)), [[0, 0, 1, 1]]).tolist() == []


# ---- whole runs, scripted through the real pipeline
PERSON, MOTORCYCLE = 0, 3


class Scene:
    """Walker (track 1) on foot for the whole clip, rider (track 2) on a motorcycle throughout,
    and a flicker (track 3) lasting 3 frames."""

    name = "scripted"
    device = "cpu"

    def __init__(self):
        self.i = 0

    def __call__(self, frame):
        i = self.i
        self.i += 1
        boxes = [[5 + i, 10, 15 + i, 30], [60, 10, 70, 30], [60, 25, 72, 40]]
        conf = [0.9, 0.9, 0.9]
        cls = [PERSON, PERSON, MOTORCYCLE]
        if i < 3:
            boxes.append([80, 40, 90, 55])
            conf.append(0.9)
            cls.append(PERSON)
        return np.array(boxes, dtype=float), np.array(conf), np.array(cls)


class ByOrder:
    """Track ID = position in the frame's detections, which Scene keeps stable."""

    name = "scripted"

    def update(self, xyxy, conf, cls, frame=None):
        return xyxy, conf, np.arange(1, len(xyxy) + 1)


def base_config(**extra):
    return {"video": "clip.avi", "location_code": "LOC", "detector": {"model": "m.pt", "classes": [0]},
            "tracker": {"name": "bytetrack"}, "anchor": "bottom_center", "output": {"dir": "runs"}, **extra}


@pytest.fixture
def scene(tmp_path, monkeypatch):
    w = cv2.VideoWriter(str(tmp_path / "clip.avi"), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (100, 60))
    for _ in range(30):
        w.write(np.zeros((60, 100, 3), dtype=np.uint8))
    w.release()
    (tmp_path / "m.pt").write_bytes(b"model")
    seen = {}

    def build(cfg):
        seen["classes"] = cfg["classes"]
        return Scene()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pipeline, "build_detector", build)
    monkeypatch.setattr(pipeline, "build_tracker", lambda cfg, fps: ByOrder())
    return tmp_path, seen


def run_with(tmp_path, **extra):
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(base_config(**extra)), encoding="utf-8")
    return pipeline.run("cfg.yaml", save_video=False)


def test_run_with_no_lines_counts_people_and_works_end_to_end(scene):
    tmp_path, seen = scene
    folder = run_with(tmp_path)  # no lines, no zones: the normal case now
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["people_count"] == 1                                       # only the walker
    assert summary["not_counted"] == {"too_short": 1, "on_vehicle": 1}        # the flicker and the rider
    assert summary["crossings"] == {} and summary["total_crossing_events"] == 0
    assert seen["classes"] == [0, 1, 3]                                       # vehicles requested to spot riders
    assert all(ok for _, ok, _ in consistency_checks(folder))
    assert (build_report(folder)).is_file()
    # motorcycles are never tracked, so they can't become people
    tracks = list(csv.DictReader(open(folder / "tracks.csv", newline="")))
    assert {r["track_id"] for r in tracks} == {"1", "2", "3"}


def test_riders_setting_off_counts_them_and_does_not_request_vehicles(scene):
    tmp_path, seen = scene
    folder = run_with(tmp_path, people={"exclude_riders": False})
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert seen["classes"] == [0]
    assert summary["not_counted"]["on_vehicle"] == 0


def test_tampered_people_count_is_caught(scene):
    tmp_path, _ = scene
    folder = run_with(tmp_path)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    summary["people_count"] = 99
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    failed = [c for c, ok, _ in consistency_checks(folder) if not ok]
    assert failed == ["people count: summary.json vs people.csv"]


def test_a_track_missing_from_people_csv_is_caught(scene):
    tmp_path, _ = scene
    folder = run_with(tmp_path)
    kept = (folder / "people.csv").read_text(encoding="utf-8").splitlines()
    (folder / "people.csv").write_text("\n".join(kept[:-1]) + "\n", encoding="utf-8")
    assert not all(ok for _, ok, _ in consistency_checks(folder))


# ---- hand count and evaluation
def hand_count(path, frames):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["clip_id", "frame", "t_sec", "annotator", "notes"])
        for frame in frames:
            w.writerow(["LOC_clip", frame, frame / FPS, "A", ""])


def test_evaluation_scores_the_count_error(scene):
    tmp_path, _ = scene
    folder = run_with(tmp_path)
    labels = tmp_path / "labels.csv"
    hand_count(labels, [2, 25])  # one matches the walker at frame 0; one has no system partner
    assert label_kind(labels) == "people"
    rep = evaluate_people(folder, labels)
    assert (rep["hand_count"], rep["system_count"], rep["count_error"], rep["abs_pct_error"]) == (2, 1, -1, 50.0)
    assert (rep["matched_by_time"], rep["extra"], rep["missed"]) == (1, 0, 1)
    matches = list(csv.DictReader(open(folder / "people_matches.csv", newline="")))
    assert sorted(m["status"] for m in matches) == ["matched", "missed"]
    build_report(folder)  # the saved dashboard can show it


def test_labels_past_the_processed_frames_are_ignored(scene):
    tmp_path, _ = scene
    folder = run_with(tmp_path)
    labels = tmp_path / "labels.csv"
    hand_count(labels, [0, 9999])
    assert evaluate_people(folder, labels)["hand_count"] == 1


def test_until_sec_scores_only_the_start_of_the_clip(scene):
    tmp_path, _ = scene
    folder = run_with(tmp_path)
    labels = tmp_path / "labels.csv"
    hand_count(labels, [0, 9999])
    whole = evaluate_people(folder, labels)
    early = evaluate_people(folder, labels, until_sec=1 / FPS)  # just frame 0
    assert whole["scored_until_sec"] is None and early["scored_until_sec"] == round(1 / FPS, 2)
    assert (early["hand_count"], early["frames_evaluated"]) == (1, 1)
    assert early["system_count"] == whole["system_count"]  # the walker is first seen at frame 0


def test_older_run_without_people_csv_gets_a_clear_message(scene):
    tmp_path, _ = scene
    folder = run_with(tmp_path)
    (folder / "people.csv").unlink()
    labels = tmp_path / "labels.csv"
    hand_count(labels, [0])
    with pytest.raises(ValueError, match="Run it again"):
        evaluate_people(folder, labels)


# ---- the labelling tool, driven with scripted key presses
def load_annotate():
    spec = importlib.util.spec_from_file_location("annotate_script", Path(__file__).resolve().parents[1] / "scripts/annotate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def press(monkeypatch, tool, keys, args):
    remaining = iter(keys)
    monkeypatch.setattr(tool.cv2, "imshow", lambda *a: None)
    monkeypatch.setattr(tool.cv2, "destroyAllWindows", lambda: None)
    monkeypatch.setattr(tool.cv2, "waitKey", lambda ms: ord(next(remaining)))
    monkeypatch.setattr(sys, "argv", ["annotate.py", "--config", "cfg.yaml", "--annotator", "AZ", *args])
    tool.main()


def test_hand_count_mode_records_each_key_press_at_its_frame(scene, monkeypatch):
    tmp_path, _ = scene
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(base_config()), encoding="utf-8")
    press(monkeypatch, load_annotate(), "1...1]1,1uq", [])
    # frame 0, frame 3, frame 13, then back to 12 and undo that last one
    rows_out = list(csv.DictReader(open(tmp_path / "annotations/LOC_clip_people_AZ.csv", newline="")))
    assert [int(r["frame"]) for r in rows_out] == [0, 3, 13]
    assert label_kind(tmp_path / "annotations/LOC_clip_people_AZ.csv") == "people"


def test_key_2_marks_a_returning_person_and_scoring_counts_both_ways(scene, monkeypatch):
    tmp_path, _ = scene
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(base_config()), encoding="utf-8")
    press(monkeypatch, load_annotate(), "1..1]2q", [])  # two people, then one of them comes back at frame 12
    path = tmp_path / "annotations/LOC_clip_people_AZ.csv"
    rows_out = list(csv.DictReader(open(path, newline="")))
    assert [(int(r["frame"]), r["notes"]) for r in rows_out] == [(0, ""), (2, ""), (12, "returned")]
    rep = evaluate_people(run_with(tmp_path), path)
    assert (rep["hand_count"], rep["hand_individuals"], rep["hand_returns"]) == (3, 2, 1)  # scored on appearances


def test_crossing_mode_still_works_for_a_config_with_a_line(scene, monkeypatch):
    tmp_path, _ = scene
    line = {"id": "L1", "p1": [50, 55], "p2": [50, 5], "positive_label": "in", "negative_label": "out"}
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(base_config(lines=[line])), encoding="utf-8")
    press(monkeypatch, load_annotate(), "1.2q", ["--crossings"])
    rows_out = list(csv.DictReader(open(tmp_path / "annotations/LOC_clip_crossings_AZ.csv", newline="")))
    assert [(r["direction"], int(r["frame"])) for r in rows_out] == [("in", 0), ("out", 1)]
    assert label_kind(tmp_path / "annotations/LOC_clip_crossings_AZ.csv") == "crossings"


def test_crossing_mode_refuses_a_config_with_no_line(scene, monkeypatch):
    tmp_path, _ = scene
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(base_config()), encoding="utf-8")
    with pytest.raises(SystemExit):
        press(monkeypatch, load_annotate(), "q", ["--crossings"])
