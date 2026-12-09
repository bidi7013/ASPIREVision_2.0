"""Local HTTP API behind the web dashboard. Start it with `python scripts/serve.py`.

It calls the same functions as the command-line scripts, so a run started in the
browser and `python scripts/run.py --config ...` produce the same events.csv.
Paths in configs are relative to the repo root, so the server must run from there.
"""
from __future__ import annotations

import csv
import json
import re
import sys
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from io import StringIO
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import cv2
import yaml
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedSeq

from .dashboard import build_report, consistency_checks
from .evaluate import PEOPLE_TOLERANCE_SEC, evaluate, evaluate_people, load_annotations
from .jobs import JobManager
from .pipeline import load_config, run
from .trackers import TRACKER_NAMES

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_DIST = ROOT / "dashboard" / "dist"
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
# ffmpeg demuxers trimming may open: mp4/mov, avi, mkv/webm, and the MPEG program stream
# that the campus NVR writes inside its .mp4 files (plus transport stream, from other NVRs)
TRIM_INPUT_FORMATS = "mov,avi,matroska,mpeg,mpegts"
MAX_UPLOAD_BYTES = 2 * 1024**3
MAX_LABEL_BYTES = 5 * 1024**2
LOG_FIELDS = ["location_code", "video_file", "split", "date", "start_time", "duration_s", "camera", "resolution", "fps",
              "lighting", "weather", "occlusion_level", "crowd_level", "permission_ref", "notes"]
RUN_FILES = {"manifest.json", "summary.json", "people.csv", "events.csv", "tracks.csv", "occupancy.csv", "evaluation.json",
             "eval_matches.csv", "people_evaluation.json", "people_matches.csv", "annotated.webm", "annotated.mp4", "dashboard.html"}
MEDIA_TYPES = {".webm": "video/webm", ".mp4": "video/mp4", ".csv": "text/csv", ".json": "application/json", ".html": "text/html"}

_VIDEO_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,150}$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,60}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
_DEFAULT_MODEL = "models/yolov8n.pt"

# The API has no authentication, so it must only be reachable from this machine.
# Host checks stop DNS-rebinding pages from reading it; Origin checks stop other
# websites open in the browser from sending it state-changing requests. Writes
# must also carry CLIENT_HEADER: a cross-origin page cannot add a custom header
# without a CORS preflight, which this API never grants.
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
CLIENT_HEADER = "X-Aspire-Client"


Label = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$")


class LineModel(BaseModel):
    id: str = Label
    p1: tuple[float, float]
    p2: tuple[float, float]
    positive_label: str = Label
    negative_label: str = Label
    band_px: float = Field(8, ge=0, le=200)
    segment_margin_px: float = Field(10, ge=0, le=500)
    min_track_hits: int = Field(3, ge=1, le=1000)
    cooldown_frames: int = Field(10, ge=0, le=100000)


class ZoneModel(BaseModel):
    id: str = Label
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=64)


class TrackerModel(BaseModel):
    name: str = "bytetrack"
    track_activation_threshold: float = Field(0.25, ge=0.01, le=0.99)
    lost_track_buffer: int = Field(30, ge=0, le=10000)
    minimum_matching_threshold: float = Field(0.8, ge=0.01, le=0.99)
    minimum_consecutive_frames: int = Field(1, ge=1, le=1000)


class PeopleModel(BaseModel):
    min_seconds: float = Field(1.0, ge=0, le=600)
    exclude_riders: bool = True
    rider_share: float = Field(0.5, ge=0, le=1)


class ConfigBody(BaseModel):
    video: str
    base: str | None = None  # dev config whose tuning a new test config copies
    conf: float = Field(0.25, ge=0.01, le=0.95)
    tracker: TrackerModel = TrackerModel()
    people: PeopleModel = PeopleModel()
    lines: list[LineModel] = Field(default_factory=list, max_length=8)
    zones: list[ZoneModel] = Field(default_factory=list, max_length=8)


class RunRequest(BaseModel):
    config: str
    device: Literal["auto", "cpu", "0"] = "auto"
    save_video: bool = True


class RecordingForm(BaseModel):
    location_code: str = Label
    split: Literal["dev", "test"]
    permission_ref: str = Field(min_length=1, max_length=300)
    date: str = Field("", max_length=40)
    start_time: str = Field("", max_length=40)
    camera: str = Field("", max_length=100)
    lighting: str = Field("", max_length=100)
    weather: str = Field("", max_length=100)
    occlusion_level: str = Field("", max_length=100)
    crowd_level: str = Field("", max_length=100)
    notes: str = Field("", max_length=500)


def _clean_upload_name(filename: str, allowed: set[str]) -> str:
    name = Path(filename or "").name
    stem, ext = Path(name).stem, Path(name).suffix.lower()
    stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", stem).strip(" ._") or "upload"
    if ext not in allowed:
        raise HTTPException(400, f"Unsupported file type '{ext}'. Use one of {', '.join(sorted(allowed))}")
    return f"{stem[:120]}{ext}"


MIN_TRIM_SEC = 1.0


def trimmed_name(name: str, start: float, end: float) -> str:
    """Name of a trimmed clip; it records the range, so it is never confused with the full recording."""
    return f"{Path(name).stem[:100]}_t{start:g}-{end:g}s.mp4"


def trim_video(src: Path, dst: Path, start: float, end: float) -> None:
    """Keeps start..end seconds of src as an H.264 mp4, frame-accurate, without audio.

    Seeking after the input decodes from the start, so the cut lands on the exact frame,
    not the nearest keyframe. CRF 18 keeps the picture close to the original for detection.
    """
    import subprocess

    import imageio_ffmpeg

    # The upload is untrusted: read local files only, and only real video containers, so a
    # playlist or concat list renamed .mp4 cannot make ffmpeg fetch URLs or read other files.
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
           "-protocol_whitelist", "file", "-format_whitelist", TRIM_INPUT_FORMATS, "-i", str(src),
           "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-map", "0:v:0", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(dst)]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        dst.unlink(missing_ok=True)
        print(f"ffmpeg trim failed ({done.returncode}): {done.stderr.strip()[-500:]}", file=sys.stderr)
        raise ValueError("Could not trim the video: the file is not a readable mp4, avi, mov, mkv or webm video")


class _SiteFiles(StaticFiles):
    """The built site. index.html is always rechecked, so a rebuilt site shows up on a normal reload;
    files in assets/ have content hashes in their names, so they can be cached."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if not path.replace("\\", "/").startswith("assets/"):  # Windows gives a backslash path
            response.headers["Cache-Control"] = "no-cache"
        return response


def probe_video(path: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError(f"Could not read '{path.name}' as a video")
        fps = cap.get(cv2.CAP_PROP_FPS) or None
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or None
        return {
            "fps": round(fps, 3) if fps else None,
            "frame_count": frames,
            "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "duration_s": round(frames / fps, 1) if fps and frames else None,
        }
    finally:
        cap.release()


def read_first_frame(path: Path):
    # only the first frame: jumping to a later one can return a damaged picture in HEVC CCTV clips
    cap = cv2.VideoCapture(str(path))
    try:
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok:
        raise ValueError(f"Could not read a frame of '{path.name}'")
    return frame


def _read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def whole(v):  # whole numbers stay whole, so a re-save doesn't change the config hash
    return int(v) if float(v).is_integer() else v


def _gpu_name() -> str | None:
    try:
        import torch

        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:
        return None


def create_app(root: Path | None = None, serve_dashboard: bool = True,
               allowed_hosts: tuple[str, ...] = LOOPBACK_HOSTS) -> FastAPI:
    root = Path(root or ROOT)
    raw_dir, configs_dir, runs_dir = root / "data" / "raw", root / "configs", root / "runs"
    log_path, annotations_dir = root / "data" / "recording_log.csv", root / "annotations"
    example = log_path.with_name("recording_log.example.csv")
    if not log_path.is_file() and example.is_file():  # a fresh clone: the real log is private and not in git
        log_path.write_bytes(example.read_bytes())
    jobs = JobManager()
    probes: dict[tuple[str, float], dict] = {}
    gpu: list[str | None] = []  # filled on first use: importing torch is slow

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        jobs.shutdown()

    app = FastAPI(title="ASPIRE-Vision API", lifespan=lifespan)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = urlsplit(f"//{request.headers.get('host', '')}").hostname
        if host not in allowed_hosts:
            return JSONResponse({"detail": "Host not allowed"}, status_code=403)
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and urlsplit(origin).hostname not in allowed_hosts:
                return JSONResponse({"detail": "Cross-origin request refused"}, status_code=403)
            if CLIENT_HEADER.lower() not in request.headers:
                return JSONResponse({"detail": f"Missing {CLIENT_HEADER} header"}, status_code=403)
        return await call_next(request)

    # ---- recordings ------------------------------------------------------
    def read_log() -> dict[str, dict]:
        rows = _read_csv(log_path) if log_path.is_file() else []
        return {Path(r["video_file"]).name: r for r in rows if r.get("video_file")}

    def append_log(name: str, form: RecordingForm, meta: dict) -> dict:
        row = {**form.model_dump(), "video_file": f"data/raw/{name}", "duration_s": meta.get("duration_s") or "",
               "resolution": f"{meta.get('width')}x{meta.get('height')}", "fps": meta.get("fps") or ""}
        log_path.parent.mkdir(parents=True, exist_ok=True)
        needs_header = not log_path.is_file() or log_path.stat().st_size == 0
        ends_clean = needs_header or log_path.read_bytes()[-1:] in (b"\n", b"\r")
        with open(log_path, "a", newline="", encoding="utf-8") as f:
            if not ends_clean:
                f.write("\n")
            w = csv.DictWriter(f, fieldnames=LOG_FIELDS, lineterminator="\n")
            if needs_header:
                w.writeheader()
            w.writerow({k: row.get(k, "") for k in LOG_FIELDS})
        return row

    def video_file(name: str) -> Path:
        if not _VIDEO_NAME.match(name) or Path(name).name != name or Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
            raise HTTPException(400, "Invalid video name")
        path = raw_dir / name
        if not path.is_file():
            raise HTTPException(404, f"Video '{name}' not found in data/raw")
        return path

    def probe(path: Path) -> dict:
        key = (str(path), path.stat().st_mtime)
        if key not in probes:
            try:
                probes[key] = probe_video(path)
            except ValueError as exc:
                probes[key] = {"error": str(exc)}
        return probes[key]

    def video_entry(path: Path, log: dict[str, dict], configs: list[dict]) -> dict:
        return {"name": path.name, "size_bytes": path.stat().st_size, "log": log.get(path.name),
                "configs": [c["name"] for c in configs if c.get("video") == path.name], **probe(path)}

    # ---- configs ---------------------------------------------------------
    def config_path(name: str) -> Path:
        if not _SAFE_ID.match(name):
            raise HTTPException(400, "Invalid config name")
        return configs_dir / f"{name}.yaml"

    def list_configs() -> list[dict]:
        log, out = read_log(), []
        for path in sorted(configs_dir.glob("*.yaml")):
            try:
                cfg = load_config(path)
                video = Path(cfg["video"]).name
                out.append({"name": path.stem, "video": video, "location_code": cfg.get("location_code"),
                            "split": (log.get(video) or {}).get("split")})
            except Exception as exc:
                out.append({"name": path.stem, "error": str(exc)})
        return out

    def config_view(name: str, cfg: dict) -> dict:
        video = Path(cfg["video"]).name
        split = (read_log().get(video) or {}).get("split")
        return {"name": name, "video": video, "split": split, "locked": split == "test",
                "conf": cfg["detector"].get("conf", 0.25), "model": cfg["detector"].get("model"),
                "tracker": cfg["tracker"], "people": PeopleModel(**cfg.get("people", {})).model_dump(),
                "lines": cfg.get("lines", []), "zones": cfg.get("zones", []), "line_defaults": line_defaults(video, cfg)}

    def line_defaults(video: str, cfg: dict) -> dict:
        """Settings for a newly added line: the config's first line, or the demo values scaled to this camera."""
        lines = cfg.get("lines") or []
        if lines:
            return {k: lines[0][k] for k in ("band_px", "segment_margin_px", "min_track_hits", "cooldown_frames") if k in lines[0]}
        path = raw_dir / video
        meta = probe(path) if path.is_file() else {}
        h, fps = meta.get("height") or 576, float(cfg.get("fps") or meta.get("fps") or 10)
        return {"band_px": round(8 * h / 576), "segment_margin_px": round(10 * h / 576),
                "min_track_hits": max(1, round(0.3 * fps)), "cooldown_frames": max(1, round(fps))}

    def dev_configs() -> list[dict]:
        return [c for c in list_configs() if c.get("split") == "dev"]

    def tuning_reference(name: str, body: ConfigBody) -> dict | None:
        """The config whose tuning this one must keep: itself if it exists, else the chosen base."""
        path = config_path(name)
        if path.is_file():
            return load_config(path)
        if body.base:
            if body.base not in {c["name"] for c in dev_configs()}:
                raise HTTPException(409, f"'{body.base}' is not a config for a dev recording")
            return load_config(config_path(body.base))
        return None

    def check_test_lock(name: str, body: ConfigBody) -> None:
        """Settings are tuned on dev recordings only, so a test recording can't change them."""
        ref = tuning_reference(name, body)
        if ref is None:
            raise HTTPException(409, "A new config for a test recording must copy its settings from a dev config")
        same = body.conf == ref["detector"].get("conf", 0.25) and \
            body.tracker.model_dump() == TrackerModel(**ref["tracker"]).model_dump() and \
            body.people == PeopleModel(**ref.get("people", {}))
        ref_lines = {ln["id"]: ln for ln in ref.get("lines") or []}
        first = next(iter(ref_lines.values()), None)
        for line in body.lines:
            base = ref_lines.get(line.id, first)
            if base is None:  # the reference counts no crossings, so it has no line settings to protect
                continue
            for key in ("band_px", "segment_margin_px", "min_track_hits", "cooldown_frames"):
                same = same and getattr(line, key) == LineModel(**base).model_dump()[key]
        if not same:
            raise HTTPException(409, "Settings are locked on test recordings. Tune them on a dev recording instead.")

    def write_config(name: str, body: ConfigBody, meta: dict) -> dict:
        ryaml = YAML()
        ryaml.preserve_quotes = True
        ryaml.indent(mapping=2, sequence=4, offset=2)
        path = config_path(name)
        if path.is_file():
            with open(path, encoding="utf-8") as f:
                doc = ryaml.load(f)
            if Path(doc["video"]).name != body.video:
                raise HTTPException(409, f"Config '{name}' belongs to {Path(doc['video']).name}; a config stays with one recording")
        else:
            base = load_config(config_path(body.base)) if body.base else {}
            doc = {"video": f"data/raw/{body.video}", "location_code": read_log()[body.video]["location_code"],
                   "detector": base.get("detector") or {"backend": "auto", "model": _DEFAULT_MODEL, "conf": 0.25, "iou": 0.5,
                                                        "imgsz": 640, "classes": [0]},
                   "tracker": {}, "anchor": base.get("anchor", "bottom_center"), "lines": [], "zones": [],
                   "output": {"dir": "runs", "save_video": True}}
        doc["detector"]["conf"] = body.conf
        doc["people"] = {**body.people.model_dump(), "min_seconds": whole(body.people.min_seconds)}
        for key, value in body.tracker.model_dump().items():
            doc["tracker"][key] = value

        def flow(values):
            seq = CommentedSeq(values)
            seq.fa.set_flow_style()
            return seq

        def clean(values):
            return [whole(v) for v in values]

        for point_line in body.lines:
            for point in (point_line.p1, point_line.p2):
                if not (0 <= point[0] <= meta["width"] and 0 <= point[1] <= meta["height"]):
                    raise HTTPException(400, f"Line {point_line.id} has a point outside the {meta['width']}x{meta['height']} frame")
            if point_line.p1 == point_line.p2:
                raise HTTPException(400, f"Line {point_line.id} has zero length")
            if point_line.positive_label == point_line.negative_label:
                raise HTTPException(400, f"Line {point_line.id} needs two different direction names")
        if len({ln.id for ln in body.lines}) != len(body.lines) or len({z.id for z in body.zones}) != len(body.zones):
            raise HTTPException(400, "Line and zone IDs must be unique")
        doc["lines"] = [{**ln.model_dump(), "p1": flow(clean(ln.p1)), "p2": flow(clean(ln.p2)), "band_px": whole(ln.band_px),
                         "segment_margin_px": whole(ln.segment_margin_px)} for ln in body.lines]
        doc["zones"] = [{"id": z.id, "polygon": flow([flow(clean(p)) for p in z.polygon])} for z in body.zones]
        configs_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".yaml.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            ryaml.dump(doc, f)
        tmp.replace(path)
        return config_view(name, load_config(path))

    # ---- runs ------------------------------------------------------------
    def run_dir(run_id: str) -> Path:
        path = runs_dir / run_id
        if not _RUN_ID.match(run_id) or not (path / "manifest.json").is_file():
            raise HTTPException(404, f"Run '{run_id}' not found")
        return path

    def run_row(path: Path) -> dict:
        m, s = _read_json(path / "manifest.json"), _read_json(path / "summary.json") or {}
        return {"run_id": m["run_id"], "created_utc": m["created_utc"], "video": Path(m["video"]["path"]).name,
                "location_code": m["config"].get("location_code"), "frames": m["video"]["frames_processed"],
                "tracker": m.get("tracker"), "device": m.get("detector_device"), "backend": m.get("detector_backend"),
                "fps": m["timing"]["throughput_fps"], "people_count": s.get("people_count"),
                "not_counted": s.get("not_counted"), "crossings": s.get("crossings", {}),
                "total_crossings": s.get("total_crossing_events"), "has_video": (path / "annotated.webm").is_file(),
                "evaluation": _read_json(path / "people_evaluation.json")}

    # ---- status ----------------------------------------------------------
    @app.get("/api/health")
    def health():
        if not gpu:
            gpu.append(_gpu_name())
        return {"status": "ok", "gpu": gpu[0], "trackers": list(TRACKER_NAMES), "model_present": (root / _DEFAULT_MODEL).is_file()}

    # ---- videos ----------------------------------------------------------
    @app.get("/api/videos")
    def list_videos():
        log, configs = read_log(), list_configs()
        files = sorted(raw_dir.iterdir()) if raw_dir.is_dir() else []
        return [video_entry(p, log, configs) for p in files if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]

    @app.post("/api/videos", status_code=201)
    def upload_video(
        file: UploadFile = File(...), location_code: str = Form(...), split: str = Form(...), permission_ref: str = Form(...),
        date: str = Form(""), start_time: str = Form(""), camera: str = Form(""), lighting: str = Form(""),
        weather: str = Form(""), occlusion_level: str = Form(""), crowd_level: str = Form(""), notes: str = Form(""),
        trim_start_s: float | None = Form(None), trim_end_s: float | None = Form(None),
    ):
        try:
            form = RecordingForm(location_code=location_code, split=split, permission_ref=permission_ref, date=date,
                                 start_time=start_time, camera=camera, lighting=lighting, weather=weather,
                                 occlusion_level=occlusion_level, crowd_level=crowd_level, notes=notes)
        except ValueError as exc:
            raise HTTPException(400, f"Check the recording details: {exc}")
        original = _clean_upload_name(file.filename or "", VIDEO_EXTENSIONS)
        trimming = trim_start_s is not None or trim_end_s is not None
        if trimming:
            start = round(trim_start_s or 0.0, 1)
            if start < 0 or (trim_end_s is not None and round(trim_end_s, 1) - start < MIN_TRIM_SEC):
                raise HTTPException(400, f"The trimmed clip must start at 0 s or later and be at least {MIN_TRIM_SEC:g} s long")
        name = original
        if trimming and trim_end_s is not None:
            name = trimmed_name(original, start, round(trim_end_s, 1))
        target = raw_dir / name
        if target.exists() or name in read_log():
            raise HTTPException(409, f"'{name}' already exists; a recording stays in one set and can't be replaced")
        raw_dir.mkdir(parents=True, exist_ok=True)
        # the full upload lands in a hidden temporary file; only the kept clip ends up in data/raw
        part = raw_dir / f".upload-{uuid.uuid4().hex}.part"
        written = 0
        try:
            with open(part if trimming else target, "wb") as out:
                while chunk := file.file.read(1024 * 1024):
                    written += len(chunk)
                    if written > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "Video is larger than 2 GB")
                    out.write(chunk)
            if trimming:
                try:
                    full = probe_video(part)
                except ValueError as exc:
                    raise HTTPException(400, str(exc))
                duration = full.get("duration_s")
                end = round(trim_end_s, 1) if trim_end_s is not None else duration
                if end is None:
                    raise HTTPException(400, "Could not read the video's length; enter an end time")
                if duration is not None and end > duration + 1.0:  # header lengths can be slightly off
                    raise HTTPException(400, f"The end time {end:g} s is past the end of the video ({duration:g} s)")
                if end - start < MIN_TRIM_SEC:
                    raise HTTPException(400, f"The trimmed clip must be at least {MIN_TRIM_SEC:g} s long")
                name = trimmed_name(original, start, end)
                target = raw_dir / name
                if target.exists() or name in read_log():
                    raise HTTPException(409, f"'{name}' already exists; a recording stays in one set and can't be replaced")
                try:
                    trim_video(part, target, start, end)
                except ValueError as exc:
                    raise HTTPException(400, str(exc))
                note = f"Trimmed from {original} at {start:g}-{end:g} s."
                form = form.model_copy(update={"notes": f"{note} {form.notes}".strip()[:500]})
            meta = probe(target)
            if "error" in meta:
                raise HTTPException(400, meta["error"])
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        finally:
            part.unlink(missing_ok=True)
        append_log(name, form, meta)
        return video_entry(target, read_log(), list_configs())

    @app.post("/api/videos/{name}/register", status_code=201)
    def register_video(name: str, form: RecordingForm):
        path = video_file(name)
        if name in read_log():
            raise HTTPException(409, f"'{name}' is already in the recording log; a recording stays in one set")
        meta = probe(path)
        if "error" in meta:
            raise HTTPException(400, meta["error"])
        append_log(name, form, meta)
        return video_entry(path, read_log(), list_configs())

    @app.get("/api/videos/{name}/frame")
    def video_frame(name: str):
        try:
            frame = read_first_frame(video_file(name))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            raise HTTPException(500, "Could not encode frame")
        return Response(buf.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # ---- configs ---------------------------------------------------------
    @app.get("/api/configs")
    def configs():
        return list_configs()

    @app.get("/api/configs/draft")
    def config_draft(video: str, base: str | None = None):
        """Starting values for a new config; nothing is saved until the run starts."""
        video_file(video)
        row = read_log().get(video)
        if row is None:
            raise HTTPException(409, f"Add '{video}' to the recording log first")
        name = re.sub(r"[^A-Za-z0-9_]+", "_", f"{row['location_code']}_{Path(video).stem}").lower().strip("_")[:60]
        if base is None:
            devs = dev_configs()
            base = devs[0]["name"] if devs else None
        ref = load_config(config_path(base)) if base else {}
        ref_line = (ref.get("lines") or [None])[0]
        defaults = line_defaults(video, {"lines": [ref_line]} if ref_line else {})
        return {"name": name, "video": video, "split": row["split"], "locked": row["split"] == "test", "base": base,
                "conf": (ref.get("detector") or {}).get("conf", 0.25), "tracker": TrackerModel(**(ref.get("tracker") or {})).model_dump(),
                "people": PeopleModel(**(ref.get("people") or {})).model_dump(), "lines": [], "zones": [], "line_defaults": defaults}

    @app.get("/api/configs/{name}")
    def get_config(name: str):
        path = config_path(name)
        if not path.is_file():
            raise HTTPException(404, f"Config '{name}' not found")
        return config_view(name, load_config(path))

    @app.put("/api/configs/{name}")
    def put_config(name: str, body: ConfigBody):
        path = video_file(body.video)
        row = read_log().get(body.video)
        if row is None:
            raise HTTPException(409, f"Add '{body.video}' to the recording log first")
        meta = probe(path)
        if "error" in meta:
            raise HTTPException(400, meta["error"])
        if row["split"] == "test":
            check_test_lock(name, body)
        target = config_path(name)
        if target.is_file():  # nothing changed: leave the file and its comments alone
            cfg = load_config(target)
            same = Path(cfg["video"]).name == body.video and cfg["detector"].get("conf", 0.25) == body.conf \
                and TrackerModel(**cfg["tracker"]) == body.tracker \
                and PeopleModel(**cfg.get("people", {})) == body.people \
                and [LineModel(**ln) for ln in cfg.get("lines", [])] == body.lines \
                and [ZoneModel(**z) for z in cfg.get("zones", [])] == body.zones
            if same:
                return config_view(name, cfg)
        return write_config(name, body, meta)

    # ---- jobs ------------------------------------------------------------
    @app.post("/api/runs", status_code=202)
    def start_run(body: RunRequest):
        path = config_path(body.config)
        if not path.is_file():
            raise HTTPException(404, f"Config '{body.config}' not found")
        cfg = load_config(path)
        video = Path(cfg["video"]).name
        video_file(video)
        if video not in read_log():
            raise HTTPException(409, f"Add '{video}' to the recording log before running it")
        if not (root / cfg["detector"]["model"]).is_file():
            raise HTTPException(409, f"Model {cfg['detector']['model']} is missing. Run: python scripts/get_demo_assets.py")
        relative = f"configs/{body.config}.yaml"  # same string the command line would record

        def work(progress, should_cancel):
            folder = run(relative, save_video=body.save_video, device_override=None if body.device == "auto" else body.device,
                         progress=progress, should_cancel=should_cancel)
            build_report(folder)
            return Path(folder).name

        return jobs.submit(f"{video} with {cfg['tracker'].get('name', 'bytetrack')}", body.model_dump(), work).to_dict()

    @app.get("/api/jobs")
    def list_jobs():
        return jobs.list()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        job = jobs.cancel(job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        return job.to_dict()

    # ---- runs ------------------------------------------------------------
    @app.get("/api/runs")
    def runs():
        folders = sorted(runs_dir.iterdir(), key=lambda p: p.name.split("_")[-2:], reverse=True) if runs_dir.is_dir() else []
        return [run_row(p) for p in folders if (p / "manifest.json").is_file() and (p / "summary.json").is_file()]

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        path = run_dir(run_id)
        manifest = _read_json(path / "manifest.json")
        video = Path(manifest["video"]["path"]).name
        checks = consistency_checks(path)
        matches = path / "eval_matches.csv"
        return {"row": run_row(path), "manifest": manifest, "summary": _read_json(path / "summary.json"),
                "checks": [{"check": c, "ok": ok, "values": v} for c, ok, v in checks],
                "evaluation": _read_json(path / "evaluation.json"),
                "matches": _read_csv(matches) if matches.is_file() else [],
                "people_evaluation": _read_json(path / "people_evaluation.json"),
                "people_matches": _read_csv(path / "people_matches.csv") if (path / "people_matches.csv").is_file() else [],
                "recording": read_log().get(video), "video_available": (raw_dir / video).is_file(),
                "files": sorted(f.name for f in path.iterdir() if f.name in RUN_FILES)}

    @app.get("/api/runs/{run_id}/events")
    def run_events(run_id: str):
        return _read_csv(run_dir(run_id) / "events.csv")

    @app.get("/api/runs/{run_id}/people")
    def run_people(run_id: str):
        path = run_dir(run_id) / "people.csv"
        return _read_csv(path) if path.is_file() else []

    @app.get("/api/runs/{run_id}/occupancy")
    def run_occupancy(run_id: str, points: int = Query(240, ge=10, le=2000)):
        """Per-zone occupancy, thinned for a small chart; figures on screen come from summary.json."""
        series: dict[str, list[int]] = {}
        for row in _read_csv(run_dir(run_id) / "occupancy.csv"):
            series.setdefault(row["zone_id"], []).append(int(row["occupancy"]))
        return {z: v[:: max(1, len(v) // points)] for z, v in series.items()}

    @app.get("/api/runs/{run_id}/files/{name}")
    def run_file(run_id: str, name: str, download: bool = False):
        if name not in RUN_FILES:
            raise HTTPException(404, "Unknown file")
        path = run_dir(run_id) / name
        if not path.is_file():
            raise HTTPException(404, f"{name} was not produced for this run")
        kind = MEDIA_TYPES.get(path.suffix, "application/octet-stream")
        headers = {"X-Content-Type-Options": "nosniff"}
        if download:
            return FileResponse(path, media_type=kind, filename=f"{run_id}_{name}", headers=headers)
        return FileResponse(path, media_type=kind, headers=headers)

    @app.post("/api/runs/{run_id}/evaluation")
    def post_evaluation(run_id: str, labels: UploadFile = File(...), tol_sec: float | None = Form(None, gt=0, le=30)):
        path = run_dir(run_id)
        manifest = _read_json(path / "manifest.json")
        content = labels.file.read(MAX_LABEL_BYTES + 1)
        if len(content) > MAX_LABEL_BYTES:
            raise HTTPException(413, "Label file is larger than 5 MB")
        name = _clean_upload_name(labels.filename or "", {".csv"})
        target = annotations_dir / name
        if target.is_file() and target.read_bytes() != content:
            raise HTTPException(409, f"annotations/{name} already exists with different labels. Rename your file; ground truth is never overwritten.")
        try:
            text = content.decode("utf-8-sig")
            rows = list(csv.DictReader(StringIO(text)))
        except UnicodeDecodeError:
            raise HTTPException(400, "Label file must be UTF-8 CSV")
        cfg = manifest["config"]
        is_people = bool(rows) and "line_id" not in rows[0]
        known = {(ln["id"], d) for ln in cfg.get("lines", []) for d in (ln["positive_label"], ln["negative_label"])}
        clip = f"{cfg.get('location_code', 'LOC')}_{Path(manifest['video']['path']).stem}"
        problems = Counter()
        for r in rows:
            if not any((v or "").strip() for v in r.values()):
                continue
            if not is_people and (r.get("line_id"), r.get("direction")) not in known:
                problems[f"{r.get('line_id')}/{r.get('direction')}"] += 1
            if r.get("clip_id") and r["clip_id"] != clip:
                raise HTTPException(400, f"These labels are for clip '{r['clip_id']}', but this run is '{clip}'")
        if problems:
            names = ", ".join(sorted(problems))
            raise HTTPException(400, f"These labels use a line or direction this run doesn't have: {names}")
        existed = target.is_file()
        annotations_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="")
        try:
            if is_people:
                report = evaluate_people(path, f"annotations/{name}", tol_sec or PEOPLE_TOLERANCE_SEC)
            else:
                load_annotations(target, manifest["video"]["fps"])
                report = evaluate(path, f"annotations/{name}", tol_sec or 1.0)
        except (ValueError, KeyError) as exc:
            if not existed:
                target.unlink(missing_ok=True)
            raise HTTPException(400, f"Could not evaluate: {exc}")
        build_report(path)  # same as scripts/evaluate.py: the saved dashboard shows the new result
        return report

    if serve_dashboard and DASHBOARD_DIST.is_dir():
        app.mount("/", _SiteFiles(directory=DASHBOARD_DIST, html=True), name="dashboard")
    elif serve_dashboard:
        @app.get("/")
        def not_built():
            return PlainTextResponse("The dashboard isn't built yet. Run: npm --prefix dashboard install && npm --prefix dashboard run build")

    return app
