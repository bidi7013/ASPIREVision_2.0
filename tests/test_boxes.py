"""Box labels and the detection/tracking score. Every label and track here is made up for the tests."""
import csv
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from aspire.boxes import BoxLabels, score_boxes

ROOT = Path(__file__).resolve().parents[1]


def new_labels(start=0, end=9):
    return BoxLabels(clip_id="LOC_a", annotator="AZ", start=start, end=end)


def test_boxes_between_two_keyframes_are_interpolated():
    labels = new_labels()
    labels.set_box(0, 1, (0, 0, 10, 20))
    labels.set_box(4, 1, (40, 0, 50, 20))
    assert labels.box_at(1, 2) == pytest.approx((20, 0, 30, 20))
    assert labels.box_at(1, 5) is None  # nothing after the last keyframe


def test_hidden_person_has_no_box_until_seen_again():
    labels = new_labels()
    labels.set_box(0, 1, (0, 0, 10, 20))
    labels.hide(2, 1)
    labels.set_box(5, 1, (50, 0, 60, 20))
    assert labels.box_at(1, 1) == pytest.approx((0, 0, 10, 20))  # holds the last box until hidden
    assert labels.box_at(1, 2) is None and labels.box_at(1, 4) is None
    assert labels.box_at(1, 5) == pytest.approx((50, 0, 60, 20))


def test_a_box_drawn_backwards_is_stored_the_right_way_round():
    labels = new_labels()
    labels.set_box(0, 1, (10, 20, 0, 0))
    assert labels.box_at(1, 0) == (0, 0, 10, 20)


def test_clicking_picks_the_smallest_box_under_the_pointer():
    labels = new_labels()
    labels.set_box(0, 1, (0, 0, 100, 100))
    labels.set_box(0, 2, (40, 40, 60, 60))
    assert labels.pick(0, 50, 50) == 2
    assert labels.pick(0, 5, 5) == 1
    assert labels.pick(0, 500, 500) is None


def test_deleting_the_only_keyframe_removes_the_person():
    labels = new_labels()
    labels.set_box(0, 1, (0, 0, 10, 20))
    labels.delete(0, 1)
    assert labels.at(0) == [] and labels.new_id() == 1


def test_labels_survive_saving_and_loading(tmp_path):
    labels = new_labels(start=100, end=140)
    labels.set_box(100, 1, (0, 0, 10, 20))
    labels.set_box(110, 1, (10, 0, 20, 20))
    labels.hide(120, 1)
    labels.set_box(100, 2, (50, 50, 70, 90))
    labels.toggle_rider(2)
    path = tmp_path / "LOC_a_boxes_AZ.csv"
    labels.save(path)
    again = BoxLabels.load(path)
    assert (again.clip_id, again.annotator, again.start, again.end) == ("LOC_a", "AZ", 100, 140)
    assert again.riders == {2}
    assert again.box_at(1, 105) == pytest.approx((5, 0, 15, 20))
    assert again.box_at(1, 120) is None


def scene(tmp_path, labels, tracks, frames_processed=10, video="data/raw/a.mp4"):
    """tracks: list of (frame, track_id, box)."""
    run = tmp_path / "run"
    run.mkdir()
    manifest = {"run_id": "run", "config": {"location_code": "LOC"}, "video": {"path": video, "frames_processed": frames_processed}}
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with open(run / "tracks.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["frame", "track_id", "x1", "y1", "x2", "y2"])
        w.writeheader()
        for frame, tid, (x1, y1, x2, y2) in tracks:
            w.writerow(dict(frame=frame, track_id=tid, x1=x1, y1=y1, x2=x2, y2=y2))
    path = tmp_path / "LOC_a_boxes_AZ.csv"
    labels.save(path)
    return run, path


def still_person(labels, pid, box, first=0, last=9):
    labels.set_box(first, pid, box)
    labels.set_box(last, pid, box)


A, B = (0, 0, 10, 20), (100, 0, 110, 20)


def test_perfect_tracking_scores_perfectly(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    still_person(labels, 2, B)
    tracks = [(f, 7, A) for f in range(10)] + [(f, 8, B) for f in range(10)]
    r = score_boxes(*scene(tmp_path, labels, tracks))
    assert (r["label_boxes"], r["matched"], r["missed"], r["false_boxes"]) == (20, 20, 0, 0)
    assert (r["recall"], r["precision"], r["id_switches"], r["track_breaks"]) == (1.0, 1.0, 0, 0)
    assert (r["mota"], r["idf1"]) == (1.0, 1.0)


def test_a_missed_person_lowers_recall_only(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    still_person(labels, 2, B)
    r = score_boxes(*scene(tmp_path, labels, [(f, 7, A) for f in range(10)]))
    assert (r["matched"], r["missed"], r["false_boxes"]) == (10, 10, 0)
    assert (r["recall"], r["precision"]) == (0.5, 1.0)
    assert r["people_never_tracked"] == 1


def test_a_box_on_nobody_is_a_false_box(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    tracks = [(f, 7, A) for f in range(10)] + [(f, 9, (300, 300, 320, 340)) for f in range(5)]
    r = score_boxes(*scene(tmp_path, labels, tracks))
    assert (r["false_boxes"], r["precision"]) == (5, pytest.approx(0.667, abs=0.001))
    assert r["tracks_on_nobody"] == 1


def test_a_changed_id_is_one_switch_and_halves_idf1(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    tracks = [(f, 7, A) for f in range(5)] + [(f, 8, A) for f in range(5, 10)]
    run, path = scene(tmp_path, labels, tracks)
    r = score_boxes(run, path)
    assert (r["recall"], r["id_switches"], r["track_breaks"]) == (1.0, 1, 0)
    assert r["idf1"] == 0.5
    person = list(csv.DictReader(open(run / "box_people.csv", encoding="utf-8")))[0]
    assert (person["track_ids"], person["id_switches"]) == ("7 8", "1")


def test_a_gap_in_the_middle_is_one_break(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    tracks = [(f, 7, A) for f in range(10) if f not in (4, 5)]
    r = score_boxes(*scene(tmp_path, labels, tracks))
    assert (r["missed"], r["track_breaks"], r["id_switches"]) == (2, 1, 0)


def test_riders_are_ignored_whether_or_not_the_system_boxes_them(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    still_person(labels, 2, B)
    labels.toggle_rider(2)
    with_rider = [(f, 7, A) for f in range(10)] + [(f, 8, B) for f in range(10)]
    r = score_boxes(*scene(tmp_path, labels, with_rider))
    assert (r["label_boxes"], r["matched"], r["missed"], r["false_boxes"]) == (10, 10, 0, 0)


def test_a_loose_box_fails_the_overlap_threshold(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    r = score_boxes(*scene(tmp_path, labels, [(f, 7, (6, 0, 16, 20)) for f in range(10)]))
    assert (r["matched"], r["missed"], r["false_boxes"]) == (0, 10, 10)


def test_only_the_labelled_segment_is_scored(tmp_path):
    labels = new_labels(start=3, end=6)
    still_person(labels, 1, A, first=3, last=6)
    r = score_boxes(*scene(tmp_path, labels, [(f, 7, A) for f in range(10)]))
    assert (r["frames"], r["label_boxes"], r["false_boxes"]) == (4, 4, 0)


def test_labels_for_another_clip_are_refused(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    run, path = scene(tmp_path, labels, [(0, 7, A)], video="data/raw/other.mp4")
    with pytest.raises(ValueError, match="LOC_other"):
        score_boxes(run, path)


def test_a_run_that_stopped_before_the_segment_ended_is_refused(tmp_path):
    labels = new_labels()
    still_person(labels, 1, A)
    run, path = scene(tmp_path, labels, [(0, 7, A)], frames_processed=5)
    with pytest.raises(ValueError, match="frame"):
        score_boxes(run, path)


def test_the_labelling_screen_draws_without_a_window():
    spec = importlib.util.spec_from_file_location("annotate_boxes", ROOT / "scripts" / "annotate_boxes.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    labels = new_labels()
    still_person(labels, 1, (10, 10, 60, 110))
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    view = tool.draw(frame, labels, frame_no=3, selected=1, scale=1.0, fps=25.0)
    assert view.shape == frame.shape and view.any() and not frame.any()
