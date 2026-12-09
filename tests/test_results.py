"""Annotator comparison and the multi-clip results table. All files here are made up for the tests."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from aspire.results import compare_annotators, summarise_results

ROOT = Path(__file__).resolve().parents[1]


def labels(path, times, annotator="AZ", clip="CLIP_a"):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["clip_id", "frame", "t_sec", "annotator", "notes"])
        w.writeheader()
        for t in times:
            w.writerow(dict(clip_id=clip, frame=int(t * 25), t_sec=t, annotator=annotator, notes=""))
    return path


def test_compare_counts_and_finds_where_two_people_differ(tmp_path):
    a = labels(tmp_path / "a.csv", [1.0, 10.0, 20.0, 40.0], "AZ")
    b = labels(tmp_path / "b.csv", [1.5, 11.0, 30.0], "XY")
    r = compare_annotators(a, b, tol_sec=3.0)
    assert (r["count_a"], r["count_b"], r["difference"]) == (4, 3, -1)
    assert r["pct_difference"] == pytest.approx(28.6)
    assert (r["matched"], r["only_a"], r["only_b"]) == (2, 2, 1)
    assert r["only_a_times"] == [20.0, 40.0]
    assert r["only_b_times"] == [30.0]
    assert r["annotators"] == ["AZ", "XY"]


def test_compare_refuses_different_clips(tmp_path):
    a = labels(tmp_path / "a.csv", [1.0], "AZ", clip="CLIP_a")
    b = labels(tmp_path / "b.csv", [1.0], "XY", clip="CLIP_b")
    with pytest.raises(ValueError, match="different clips"):
        compare_annotators(a, b)


def test_compare_refuses_one_person_compared_with_themselves(tmp_path):
    a = labels(tmp_path / "a.csv", [1.0], "AZ")
    b = labels(tmp_path / "b.csv", [1.0], "az")
    with pytest.raises(ValueError, match="two people"):
        compare_annotators(a, b)


def test_compare_refuses_crossing_labels(tmp_path):
    a = tmp_path / "a.csv"
    a.write_text("clip_id,line_id,direction,frame,t_sec,annotator,notes\nCLIP_a,L1,in,5,0.2,AZ,\n", encoding="utf-8")
    b = labels(tmp_path / "b.csv", [1.0], "XY")
    with pytest.raises(ValueError, match="crossing"):
        compare_annotators(a, b)


def test_compare_handles_two_empty_counts(tmp_path):
    a = labels(tmp_path / "a.csv", [], "AZ")
    b = labels(tmp_path / "b.csv", [], "XY")
    r = compare_annotators(a, b)
    assert (r["count_a"], r["count_b"], r["pct_difference"]) == (0, 0, None)


def fake_run(root, name, video, hand, system, created, tracker="bytetrack", conf=0.25, location="LOC", evaluated=True):
    folder = root / name
    folder.mkdir(parents=True)
    manifest = {
        "run_id": name, "created_utc": created, "video": {"path": video},
        "config": {"location_code": location, "tracker": {"name": tracker}, "detector": {"conf": conf}},
        "people_settings": {"min_seconds": 1.0},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if evaluated:
        report = {"run_id": name, "labels": "annotations/x_people_AZ.csv", "hand_count": hand, "system_count": system,
                  "count_error": system - hand, "abs_pct_error": round(100 * abs(system - hand) / hand, 1) if hand else None,
                  "extra": max(system - hand, 0), "missed": max(hand - system, 0)}
        (folder / "people_evaluation.json").write_text(json.dumps(report), encoding="utf-8")


@pytest.fixture
def results_home(tmp_path):
    log = tmp_path / "log.csv"
    log.write_text("location_code,video_file,split\nLOC,data/raw/a.mp4,dev\nLOC,data/raw/b.mp4,dev\nLOC,data/raw/t.mp4,test\n",
                   encoding="utf-8")
    return tmp_path / "runs", log


def test_errors_of_opposite_sign_do_not_cancel_in_the_summary(results_home):
    runs, log = results_home
    fake_run(runs, "r1", "data/raw/a.mp4", 10, 12, "2026-11-10T01:00:00")
    fake_run(runs, "r2", "data/raw/b.mp4", 20, 18, "2026-11-10T02:00:00")
    clips, groups = summarise_results(runs, log)
    assert len(clips) == 2
    assert len(groups) == 1
    g = groups[0]
    assert (g["clips"], g["hand_total"], g["system_total"]) == (2, 30, 30)
    assert g["mean_error"] == 0
    assert g["mean_abs_error"] == 2
    assert g["mean_abs_pct_error"] == pytest.approx(15.0)


def test_dev_and_test_are_never_combined(results_home):
    runs, log = results_home
    fake_run(runs, "r1", "data/raw/a.mp4", 10, 12, "2026-11-10T01:00:00")
    fake_run(runs, "r2", "data/raw/t.mp4", 20, 18, "2026-11-10T02:00:00")
    _, groups = summarise_results(runs, log)
    assert sorted(g["split"] for g in groups) == ["dev", "test"]


def test_different_settings_are_separate_groups(results_home):
    runs, log = results_home
    fake_run(runs, "r1", "data/raw/a.mp4", 10, 12, "2026-11-10T01:00:00", conf=0.25)
    fake_run(runs, "r2", "data/raw/a.mp4", 10, 11, "2026-11-10T02:00:00", conf=0.10)
    fake_run(runs, "r3", "data/raw/a.mp4", 10, 9, "2026-11-10T03:00:00", tracker="other")
    _, groups = summarise_results(runs, log)
    assert len(groups) == 3


def test_a_repeated_run_counts_once_and_the_newest_is_used(results_home):
    runs, log = results_home
    fake_run(runs, "older", "data/raw/a.mp4", 10, 15, "2026-11-10T01:00:00")
    fake_run(runs, "newer", "data/raw/a.mp4", 10, 12, "2026-11-10T02:00:00")
    clips, groups = summarise_results(runs, log)
    assert [c["run_id"] for c in clips] == ["newer"]
    assert clips[0]["scored_runs"] == 2
    assert groups[0]["clips"] == 1


def test_runs_without_a_hand_count_are_left_out(results_home):
    runs, log = results_home
    fake_run(runs, "r1", "data/raw/a.mp4", 10, 12, "2026-11-10T01:00:00", evaluated=False)
    assert summarise_results(runs, log) == ([], [])


def test_a_clip_missing_from_the_log_is_marked_not_guessed(results_home):
    runs, log = results_home
    fake_run(runs, "r1", "data/raw/unknown.mp4", 10, 12, "2026-11-10T01:00:00")
    clips, _ = summarise_results(runs, log)
    assert clips[0]["split"] == "unlogged"


def run_script(name, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / name), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def test_compare_script_prints_the_result(tmp_path):
    a = labels(tmp_path / "a.csv", [1.0, 10.0], "AZ")
    b = labels(tmp_path / "b.csv", [1.5], "XY")
    done = run_script("compare_annotators.py", a, b)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["only_a"] == 1


def test_compare_script_explains_a_refusal(tmp_path):
    a = labels(tmp_path / "a.csv", [1.0], "AZ")
    done = run_script("compare_annotators.py", a, a)
    assert done.returncode != 0
    assert "two people" in done.stderr
    assert "Traceback" not in done.stderr


def test_summary_script_writes_both_tables(results_home, tmp_path):
    runs, log = results_home
    fake_run(runs, "r1", "data/raw/a.mp4", 10, 12, "2026-11-10T01:00:00")
    done = run_script("summarise_results.py", "--runs", runs, "--log", log, "--out", tmp_path / "out")
    assert done.returncode == 0, done.stderr
    assert "mean_abs_error" in done.stdout
    assert len(list(csv.DictReader(open(tmp_path / "out_clips.csv", encoding="utf-8")))) == 1
    assert len(list(csv.DictReader(open(tmp_path / "out_settings.csv", encoding="utf-8")))) == 1
