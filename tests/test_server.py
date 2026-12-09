"""Tests for the web dashboard's API: local-only access, the project rules, and run control.

Each test builds a tiny project on disk with a generated video and a scripted detector
and tracker, so the expected crossings are known exactly.
"""
import csv
import importlib.util
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aspire.pipeline as pipeline  # noqa: E402
from aspire.server import CLIENT_HEADER, LOG_FIELDS, create_app  # noqa: E402

WRITE = {CLIENT_HEADER: "test"}
RUN_ID_FRAMES = 30


class ScriptedDetector:
    """One person walking left to right, crossing x=50 once."""

    name = "scripted"
    device = "cpu"

    def __init__(self):
        self.i = 0

    def __call__(self, frame):
        x = 5 + self.i * 3
        self.i += 1
        return np.array([[x - 3, 20, x + 3, 40]], dtype=float), np.array([0.9]), np.array([0])


class ScriptedTracker:
    name = "scripted"

    def update(self, xyxy, conf, cls, frame=None):
        return xyxy, conf, np.array([1])


def write_video(path, frames=RUN_ID_FRAMES):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (100, 60))
    for _ in range(frames):
        w.write(np.zeros((60, 100, 3), dtype=np.uint8))
    w.release()


def log_row(name, split, location="LOC1"):
    return {**dict.fromkeys(LOG_FIELDS, ""), "location_code": location, "video_file": f"data/raw/{name}", "split": split,
            "permission_ref": "test fixture"}


def config_for(video, conf=0.25):
    return {"video": f"data/raw/{video}", "location_code": "LOC1",
            "detector": {"backend": "auto", "model": "models/m.pt", "conf": conf, "iou": 0.5, "imgsz": 64, "classes": [0]},
            "tracker": {"name": "bytetrack", "track_activation_threshold": 0.25, "lost_track_buffer": 30,
                        "minimum_matching_threshold": 0.8, "minimum_consecutive_frames": 1},
            "anchor": "bottom_center",
            "lines": [{"id": "L1", "p1": [50, 55], "p2": [50, 5], "positive_label": "in", "negative_label": "out",
                       "band_px": 2, "segment_margin_px": 0, "min_track_hits": 2, "cooldown_frames": 5}],
            "zones": [{"id": "Z1", "polygon": [[0, 0], [100, 0], [100, 60]]}],
            "output": {"dir": "runs", "save_video": False}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    for d in ("data/raw", "configs", "models", "annotations", "runs"):
        (tmp_path / d).mkdir(parents=True)
    write_video(tmp_path / "data/raw/dev.avi")
    write_video(tmp_path / "data/raw/test.avi")
    write_video(tmp_path / "data/raw/unlogged.avi")
    (tmp_path / "models/m.pt").write_bytes(b"model")
    with open(tmp_path / "data/recording_log.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        w.writeheader()
        w.writerow(log_row("dev.avi", "dev"))
        w.writerow(log_row("test.avi", "test"))
    (tmp_path / "configs/dev_cfg.yaml").write_text("# keep this comment\n" + yaml.safe_dump(config_for("dev.avi")), encoding="utf-8")
    (tmp_path / "configs/test_cfg.yaml").write_text(yaml.safe_dump(config_for("test.avi")), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pipeline, "build_detector", lambda cfg: ScriptedDetector())
    monkeypatch.setattr(pipeline, "build_tracker", lambda cfg, fps: ScriptedTracker())
    app = create_app(root=tmp_path, serve_dashboard=False, allowed_hosts=("testserver",))
    with TestClient(app) as c:
        c.root = tmp_path
        yield c


def body_of(client, name):
    v = client.get(f"/api/configs/{name}").json()
    return {"video": v["video"], "conf": v["conf"], "tracker": v["tracker"], "lines": v["lines"], "zones": v["zones"]}


def finish(client, job_id, wanted=("succeeded", "failed", "cancelled")):
    for _ in range(3000):  # up to a minute: slow when the machine is busy
        job = next(j for j in client.get("/api/jobs").json() if j["id"] == job_id)
        if job["status"] in wanted:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job stuck: {job}")


# ---- local-only access ----------------------------------------------------
def test_wrong_host_is_refused(client):
    assert client.get("/api/runs", headers={"host": "evil.example"}).status_code == 403


def test_write_from_another_site_is_refused(client):
    r = client.post("/api/runs", json={"config": "dev_cfg"}, headers={**WRITE, "origin": "https://evil.example"})
    assert r.status_code == 403


def test_write_without_client_header_is_refused(client):
    assert client.post("/api/runs", json={"config": "dev_cfg"}).status_code == 403


# ---- bad names ------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "/api/videos/..%5C..%5Csecret.avi/frame",
    "/api/videos/secret.txt/frame",
    "/api/runs/..%5C..%5Cconfigs",
    "/api/runs/does-not-exist/files/events.csv",
    "/api/configs/..%5Csecret",
])
def test_path_tricks_are_refused(client, url):
    assert client.get(url).status_code in (400, 404)


def test_only_known_run_files_are_served(client):
    job = client.post("/api/runs", json={"config": "dev_cfg", "save_video": False}, headers=WRITE).json()
    run_id = finish(client, job["id"])["run_id"]
    assert client.get(f"/api/runs/{run_id}/files/secret.txt").status_code == 404
    assert client.get(f"/api/runs/{run_id}/files/events.csv").status_code == 200


# ---- recordings -----------------------------------------------------------
def recording(split="dev"):
    return {"location_code": "LOC2", "split": split, "permission_ref": "USM approval 123"}


def test_unlogged_video_shows_up_and_can_be_registered_once(client):
    videos = {v["name"]: v for v in client.get("/api/videos").json()}
    assert videos["unlogged.avi"]["log"] is None
    assert client.post("/api/videos/unlogged.avi/register", json=recording(), headers=WRITE).status_code == 201
    r = client.post("/api/videos/unlogged.avi/register", json=recording("test"), headers=WRITE)
    assert r.status_code == 409  # a recording can't move between dev and test


def test_permission_reference_is_required(client):
    bad = {**recording(), "permission_ref": ""}
    assert client.post("/api/videos/unlogged.avi/register", json=bad, headers=WRITE).status_code == 422


def test_upload_writes_a_log_row_and_refuses_duplicates(client):
    write_video(client.root / "up.avi", frames=5)
    send = lambda: client.post("/api/videos", headers=WRITE, data=recording(),
                               files={"file": ("new clip.avi", open(client.root / "up.avi", "rb"), "video/avi")})
    assert send().status_code == 201
    rows = list(csv.DictReader(open(client.root / "data/recording_log.csv", newline="", encoding="utf-8")))
    row = next(r for r in rows if r["video_file"] == "data/raw/new clip.avi")
    assert row["split"] == "dev" and row["resolution"] == "100x60" and row["permission_ref"] == "USM approval 123"
    assert send().status_code == 409


def test_upload_of_a_non_video_leaves_nothing_behind(client):
    r = client.post("/api/videos", headers=WRITE, data=recording(), files={"file": ("fake.avi", b"not a video", "video/avi")})
    assert r.status_code == 400 and not (client.root / "data/raw/fake.avi").exists()


def test_fresh_clone_starts_from_the_example_log(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/recording_log.example.csv").write_text("location_code,video_file,split\nDEMO,data/raw/demo.avi,dev\n", encoding="utf-8")
    create_app(root=tmp_path, serve_dashboard=False)
    assert "DEMO" in (tmp_path / "data/recording_log.csv").read_text(encoding="utf-8")


def test_cannot_run_an_unlogged_video(client):
    (client.root / "configs/u.yaml").write_text(yaml.safe_dump(config_for("unlogged.avi")), encoding="utf-8")
    assert client.post("/api/runs", json={"config": "u"}, headers=WRITE).status_code == 409


# ---- configs and the dev/test rule ----------------------------------------
def test_saving_keeps_comments_and_values_a_plain_load_can_read(client):
    body = body_of(client, "dev_cfg")
    body["lines"][0]["p1"] = [40, 50]
    assert client.put("/api/configs/dev_cfg", json=body, headers=WRITE).status_code == 200
    text = (client.root / "configs/dev_cfg.yaml").read_text(encoding="utf-8")
    assert "# keep this comment" in text
    assert pipeline.load_config(client.root / "configs/dev_cfg.yaml")["lines"][0]["p1"] == [40, 50]


def test_resaving_unchanged_settings_keeps_the_config_hash(client):
    path = client.root / "configs/dev_cfg.yaml"
    before = pipeline.config_hash(pipeline.load_config(path))
    client.put("/api/configs/dev_cfg", json=body_of(client, "dev_cfg"), headers=WRITE)
    assert pipeline.config_hash(pipeline.load_config(path)) == before


def test_saving_unchanged_settings_leaves_the_file_untouched(client):
    path = client.root / "configs/dev_cfg.yaml"
    before = path.read_bytes()
    assert client.put("/api/configs/dev_cfg", json=body_of(client, "dev_cfg"), headers=WRITE).status_code == 200
    assert path.read_bytes() == before


def test_line_outside_the_frame_is_refused(client):
    body = body_of(client, "dev_cfg")
    body["lines"][0]["p1"] = [5000, 10]
    assert client.put("/api/configs/dev_cfg", json=body, headers=WRITE).status_code == 400


def test_config_stays_with_its_recording(client):
    body = {**body_of(client, "dev_cfg"), "video": "test.avi"}
    assert client.put("/api/configs/dev_cfg", json=body, headers=WRITE).status_code == 409


def test_test_recording_refuses_tuning_but_allows_moving_the_line(client):
    moved = body_of(client, "test_cfg")
    moved["lines"][0]["p1"] = [45, 50]
    assert client.put("/api/configs/test_cfg", json=moved, headers=WRITE).status_code == 200
    for change in (lambda b: b.update(conf=0.5), lambda b: b["lines"][0].update(band_px=20),
                   lambda b: b["tracker"].update(lost_track_buffer=99)):
        tuned = body_of(client, "test_cfg")
        change(tuned)
        assert client.put("/api/configs/test_cfg", json=tuned, headers=WRITE).status_code == 409


def test_new_test_config_must_copy_a_dev_config(client):
    body = {**body_of(client, "test_cfg")}
    assert client.put("/api/configs/fresh", json=body, headers=WRITE).status_code == 409
    assert client.put("/api/configs/fresh", json={**body, "base": "test_cfg"}, headers=WRITE).status_code == 409
    assert client.put("/api/configs/fresh", json={**body, "base": "dev_cfg"}, headers=WRITE).status_code == 200


# ---- runs -----------------------------------------------------------------
def test_browser_run_counts_exactly_what_the_script_counts(client):
    job = client.post("/api/runs", json={"config": "dev_cfg", "save_video": False}, headers=WRITE).json()
    done = finish(client, job["id"])
    assert done["status"] == "succeeded" and done["progress"] == 1.0
    detail = client.get(f"/api/runs/{done['run_id']}").json()
    assert detail["summary"]["crossings"]["L1"] == {"in": 1, "out": 0}
    assert all(c["ok"] for c in detail["checks"]) and len(detail["checks"]) == 8
    assert detail["summary"]["people_count"] == 1
    assert "dashboard.html" in detail["files"]

    script_dir = pipeline.run("configs/dev_cfg.yaml", save_video=False, out_root="script_runs")
    pick = lambda p: [(r["frame"], r["direction"], r["track_id"]) for r in csv.DictReader(open(p, newline=""))]
    assert pick(script_dir / "events.csv") == pick(client.root / "runs" / done["run_id"] / "events.csv")


def test_config_fps_corrects_a_wrong_file_header(client):
    # the test video's header says 10 fps; the config says the truth is 5
    cfg = config_for("dev.avi")
    cfg["fps"] = 5
    (client.root / "configs/slow.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    folder = pipeline.run("configs/slow.yaml", save_video=False, out_root="fps_runs")
    event = next(csv.DictReader(open(folder / "events.csv", newline="")))
    assert float(event["t_sec"]) == int(event["frame"]) / 5
    assert client.get("/api/health").status_code == 200  # the server is unaffected


def test_cancel_removes_the_unfinished_folder(client, monkeypatch):
    started = []

    def slow_tracker_update(self, xyxy, conf, cls, frame=None):
        started.append(1)
        time.sleep(0.05)
        return xyxy, conf, np.array([1])

    monkeypatch.setattr(ScriptedTracker, "update", slow_tracker_update)
    job = client.post("/api/runs", json={"config": "dev_cfg", "save_video": False}, headers=WRITE).json()
    deadline = time.time() + 20  # a tracker error must fail this test, not hang it
    while not started and time.time() < deadline:
        time.sleep(0.01)
    assert started, "the tracker was never called"
    assert client.post(f"/api/jobs/{job['id']}/cancel", headers=WRITE).status_code == 200
    assert finish(client, job["id"])["status"] == "cancelled"
    assert list((client.root / "runs").iterdir()) == []


def test_folder_without_a_manifest_is_hidden(client):
    (client.root / "runs/unfinished_20260101T000000Z_abc").mkdir()
    assert client.get("/api/runs").json() == []
    assert client.get("/api/runs/unfinished_20260101T000000Z_abc").status_code == 404


@pytest.mark.parametrize("size, expected", [((768, 576), (768, 576)), ((1280, 720), (1280, 720)),
                                             ((2688, 1520), (1280, 724)), ((2560, 1440), (1280, 720))])
def test_only_large_frames_are_shrunk_for_the_saved_video(size, expected):
    assert pipeline.video_size(*size) == expected


# ---- labelling tool --------------------------------------------------------
def load_annotate():
    spec = importlib.util.spec_from_file_location("annotate_script", Path(__file__).resolve().parents[1] / "scripts/annotate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_labelling_tool_frame_numbers_match_reading_in_order(tmp_path):
    path = tmp_path / "numbered.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for i in range(40):
        w.write(np.full((48, 64, 3), i * 6, dtype=np.uint8))  # each frame's brightness encodes its number
    w.release()
    frames = load_annotate().Frames(path)
    for wanted in (0, 25, 3, 39, 10):  # forwards, backwards, to the end, and back again
        frame, number = frames.get(wanted)
        assert number == wanted and abs(int(frame.mean()) - wanted * 6) <= 3
    frame, number = frames.get(500)  # past the end stops at the last real frame
    assert number == 39 and frames.finished


# ---- the people count through the API ---------------------------------------
def no_line_config(client, name="noline"):
    cfg = config_for("dev.avi")
    cfg["lines"], cfg["zones"] = [], []
    (client.root / f"configs/{name}.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return name


def test_a_config_needs_no_line_and_the_run_reports_people(client):
    name = no_line_config(client)
    job = client.post("/api/runs", json={"config": name, "save_video": False}, headers=WRITE).json()
    run_id = finish(client, job["id"])["run_id"]
    row = next(r for r in client.get("/api/runs").json() if r["run_id"] == run_id)
    assert row["people_count"] == 1 and row["not_counted"] == {"too_short": 0, "on_vehicle": 0} and row["evaluation"] is None
    assert client.get(f"/api/runs/{run_id}").json()["checks"]
    people = client.get(f"/api/runs/{run_id}/people").json()
    assert [(p["track_id"], p["reason"]) for p in people] == [("1", "counted")]
    assert client.get(f"/api/runs/{run_id}/events").json() == []
    assert client.get(f"/api/runs/{run_id}/files/people.csv").status_code == 200


def test_saving_a_config_with_no_lines_and_people_settings(client):
    body = {**body_of(client, no_line_config(client)), "people": {"min_seconds": 2.5, "exclude_riders": False, "rider_share": 0.5}}
    assert client.put("/api/configs/noline", json=body, headers=WRITE).status_code == 200
    saved = pipeline.load_config(client.root / "configs/noline.yaml")
    assert saved["lines"] == [] and saved["people"] == {"min_seconds": 2.5, "exclude_riders": False, "rider_share": 0.5}


def test_draft_for_a_new_recording_opens_with_no_line(client):
    draft = client.get("/api/configs/draft?video=dev.avi").json()
    assert draft["lines"] == [] and draft["people"]["min_seconds"] == 1.0 and draft["line_defaults"]["band_px"] >= 0


def test_test_recording_refuses_people_tuning(client):
    tuned = {**body_of(client, "test_cfg"), "people": {"min_seconds": 5, "exclude_riders": True, "rider_share": 0.5}}
    assert client.put("/api/configs/test_cfg", json=tuned, headers=WRITE).status_code == 409


def test_hand_count_upload_scores_the_people_count(client):
    run_id = finished_run(client)
    hand = b"clip_id,frame,t_sec,annotator,notes\nLOC1_dev,0,0,AZ,\nLOC1_dev,20,2,AZ,\n"
    r = post_labels(client, run_id, hand, name="dev_people.csv")
    assert r.status_code == 200 and (r.json()["hand_count"], r.json()["system_count"], r.json()["count_error"]) == (2, 1, -1)
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["people_evaluation"]["abs_pct_error"] == 50.0 and len(detail["people_matches"]) == 2
    assert next(x for x in client.get("/api/runs").json() if x["run_id"] == run_id)["evaluation"]["count_error"] == -1


def test_hand_count_for_another_clip_is_refused(client):
    run_id = finished_run(client)
    hand = b"clip_id,frame,t_sec,annotator,notes\nOTHER_clip,0,0,AZ,\n"
    assert post_labels(client, run_id, hand, name="other_people.csv").status_code == 400


# ---- evaluation -----------------------------------------------------------
def finished_run(client):
    job = client.post("/api/runs", json={"config": "dev_cfg", "save_video": False}, headers=WRITE).json()
    return finish(client, job["id"])["run_id"]


def labels(rows, clip="LOC1_dev"):
    head = "clip_id,line_id,direction,frame,t_sec,annotator,notes\n"
    return (head + "".join(f"{clip},{ln},{d},{fr},,AZ,\n" for ln, d, fr in rows)).encode()


def post_labels(client, run_id, content, name="dev_labels.csv"):
    return client.post(f"/api/runs/{run_id}/evaluation", headers=WRITE, files={"labels": (name, content, "text/csv")})


def test_evaluation_saves_labels_and_scores_the_run(client):
    run_id = finished_run(client)
    event_frame = next(csv.DictReader(open(client.root / "runs" / run_id / "events.csv", newline="")))["frame"]
    r = post_labels(client, run_id, labels([("L1", "in", event_frame)]))
    assert r.status_code == 200 and r.json()["overall"]["tp"] == 1 and r.json()["overall"]["fp"] == 0
    assert (client.root / "annotations/dev_labels.csv").is_file()
    assert client.get(f"/api/runs/{run_id}").json()["evaluation"]["overall"]["tp"] == 1


def test_labels_for_another_clip_or_direction_are_refused(client):
    run_id = finished_run(client)
    assert post_labels(client, run_id, labels([("L1", "in", 10)], clip="OTHER_clip")).status_code == 400
    assert post_labels(client, run_id, labels([("L1", "sideways", 10)])).status_code == 400
    assert not (client.root / "annotations/dev_labels.csv").exists()


def test_existing_ground_truth_is_never_overwritten(client):
    run_id = finished_run(client)
    assert post_labels(client, run_id, labels([("L1", "in", 10)])).status_code == 200
    assert post_labels(client, run_id, labels([("L1", "in", 11)])).status_code == 409
    assert post_labels(client, run_id, labels([("L1", "in", 10)])).status_code == 200


def write_numbered_video(path, frames=50, fps=10):
    """Each frame is a flat grey whose level is 4 x its frame number, so a cut can be checked exactly."""
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (64, 48))
    for i in range(frames):
        w.write(np.full((48, 64, 3), 4 * i, dtype=np.uint8))
    w.release()


def read_levels(path):
    cap, levels = cv2.VideoCapture(str(path)), []
    while True:
        ok, frame = cap.read()
        if not ok:
            return levels
        levels.append(round(float(frame.mean()) / 4))


def test_trimmed_upload_keeps_only_the_chosen_range(client):
    write_numbered_video(client.root / "long.avi")  # 5 s at 10 fps
    r = client.post("/api/videos", headers=WRITE, data={**recording(), "trim_start_s": "1", "trim_end_s": "3"},
                    files={"file": ("cam clip.avi", open(client.root / "long.avi", "rb"), "video/avi")})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "cam clip_t1-3s.mp4"
    raw = client.root / "data/raw"
    assert read_levels(raw / "cam clip_t1-3s.mp4") == list(range(10, 30))  # frames 10..29, exactly 2 s
    assert not (raw / "cam clip.avi").exists() and not list(raw.glob(".upload-*"))  # only the kept clip remains
    rows = list(csv.DictReader(open(client.root / "data/recording_log.csv", newline="", encoding="utf-8")))
    row = next(r for r in rows if r["video_file"] == "data/raw/cam clip_t1-3s.mp4")
    assert row["notes"].startswith("Trimmed from cam clip.avi at 1-3 s.") and row["split"] == "dev"


def test_trim_with_only_a_start_keeps_the_rest(client):
    write_numbered_video(client.root / "long.avi")
    r = client.post("/api/videos", headers=WRITE, data={**recording(), "trim_start_s": "4"},
                    files={"file": ("tail.avi", open(client.root / "long.avi", "rb"), "video/avi")})
    assert r.status_code == 201, r.text
    assert read_levels(client.root / "data/raw" / r.json()["name"]) == list(range(40, 50))


@pytest.mark.parametrize("start, end", [("3", "3.5"), ("-1", "2"), ("1", "9")])
def test_bad_trim_ranges_are_refused_and_leave_nothing(client, start, end):
    write_numbered_video(client.root / "long.avi")
    before = sorted(p.name for p in (client.root / "data/raw").iterdir())
    r = client.post("/api/videos", headers=WRITE, data={**recording(), "trim_start_s": start, "trim_end_s": end},
                    files={"file": ("bad.avi", open(client.root / "long.avi", "rb"), "video/avi")})
    assert r.status_code == 400
    assert sorted(p.name for p in (client.root / "data/raw").iterdir()) == before


def test_trim_will_not_follow_a_list_of_other_files(tmp_path):
    # an ffmpeg concat list renamed .mp4 would otherwise make the trim copy another file's frames
    from aspire.server import trim_video
    write_numbered_video(tmp_path / "secret.avi")
    (tmp_path / "upload.mp4").write_text("ffconcat version 1.0\nfile 'secret.avi'\n")
    with pytest.raises(ValueError) as err:
        trim_video(tmp_path / "upload.mp4", tmp_path / "out.mp4", 0.0, 1.0)
    assert not (tmp_path / "out.mp4").exists()
    assert "ffmpeg" not in str(err.value) and "secret" not in str(err.value)


def test_site_page_is_rechecked_after_a_rebuild(tmp_path, monkeypatch):
    import aspire.server as server
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html></html>")
    (tmp_path / "assets" / "app-1a2b.js").write_text("")
    monkeypatch.setattr(server, "DASHBOARD_DIST", tmp_path)
    site = TestClient(create_app(root=tmp_path, allowed_hosts=("testserver",)))
    assert site.get("/").headers.get("cache-control") == "no-cache"
    assert "cache-control" not in site.get("/assets/app-1a2b.js").headers
