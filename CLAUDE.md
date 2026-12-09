# ASPIRE Vision 2.0 — context for Claude Code

This is a final-year project (CAT405, USM, 2026/27) by Adam Zafry bin Zaharin; the supervisor is Dr. Fadratul Hafinaz Hassan.
It is an offline system that **counts the people in a recorded video** from a fixed campus camera.
The deliverable is a **controlled evaluation study**, not a product. It compares two tracker configurations on people-count error, tracking quality and throughput.

**Change of direction (1 Nov 2026), from Dr. Fadratul:** the objective is the total number of people in a single CCTV video, not the movement of people. Design: `docs/specs/2026-11-01-people-count-design.md`. `docs/fyp_plan.md` keeps the original plan, which still says "count crossings"; this comment overrides it, and line crossing is now an optional extra.

- **Read first:** `docs/fyp_plan.md`, which has the supervisor's weekly plan and the reasoning questions.
- **Then:** `docs/week1_definitions.md`, the measurement semantics, annotation rules and data dictionary.

## How work is organised
- **Thin vertical slices, every week.** The whole chain stays working at all times:
  `video → detect → track → count people → dashboard → export → compare with a hand count`.
  Improve the existing chain; don't build modules in isolation.
- **Monday submissions** from 26 Oct 2026, each reporting the preceding week. Each one needs:
  - a working example
  - saved outputs and config
  - a test or comparison result
  - failures
  - an evidence-based answer to that week's reasoning question
  Use `/weekly-submission` to draft it.

## Commands
```bash
conda activate aspire-vision2                             # env from environment.yml (setup_env.bat creates it)
python scripts/get_demo_assets.py                         # demo clip + yolov8n.pt
python scripts/run.py --config configs/demo_vtest.yaml    # full run -> runs/<run_id>/ (+ dashboard.html)
python scripts/run.py --config ... --max-frames 200 --no-video   # quick check
python scripts/run.py --config ... --model models/yolov8n.onnx   # ONNX/CPU backend
python scripts/run.py --config ... --device cpu          # force device (.pt only; unset = CUDA if available)
python scripts/annotate.py --config ... --annotator XX    # keyboard hand count of people (raw video only); --crossings for lines
python scripts/evaluate.py runs/<run_id> annotations/<file>.csv   # detects hand count or crossing labels
python scripts/compare_annotators.py <labels_A>.csv <labels_B>.csv   # how far two hand counts of one clip differ
python scripts/annotate_boxes.py --config ... --annotator XX --start-sec 20 --seconds 15   # hand-drawn boxes for one short segment (raw video only)
python scripts/evaluate_boxes.py runs/<run_id> annotations/<clip>_boxes_XX.csv   # detection and tracking score inside that segment
python scripts/summarise_results.py [--out ../reports/results]   # table of every scored run, per clip and per settings
python scripts/serve.py                                   # web dashboard on http://127.0.0.1:8000 (build it first, below)
npm --prefix dashboard install; npm --prefix dashboard run build   # after any change in dashboard/
pytest -q
```
The dev machine is Windows with Anaconda installed, using the conda env `aspire-vision2`.
- Use `python`, not `python3`.
- Paths in configs are relative to the repo root.
- The project lives at `E:\ASPIRE_Vision\2.0`.
- If a package is missing, add it to both `environment.yml` and `requirements.txt`.

## Architecture (`aspire/`)
- `detectors.py`: `build_detector(cfg)` returns a callable `frame -> (xyxy, conf, cls)`. Backends are `ultralytics` (.pt) and `onnx` (onnxruntime).
- `trackers.py`: `build_tracker(cfg, fps)` returns an object whose `.update(xyxy, conf, cls, frame=None)` gives `(xyxy, conf, track_id)`. It has ByteTrack (from `supervision==0.26.1`).
  **Add the second configuration here as a new class with the same interface.** Detection and tracking are deliberately separate, so both trackers can be fed identical detections.
- `people.py`: **the people count.** Decides per track whether it counts (`too_short`, `on_vehicle` or `counted`), written to `people.csv`. Riders are spotted with COCO motorcycle and bicycle detections, which are never tracked.
- `counting.py`: optional. `LineCounter`, the crossing logic, written by hand so it is explainable and tested. It uses a hysteresis band, segment extent, minimum track hits, a per-track cooldown, and start-side-no-event. `Zone` handles occupancy.
- `pipeline.py`: `run()` writes `manifest.json`, `tracks.csv`, `events.csv`, `occupancy.csv`, `summary.json` and optionally `annotated.webm` (VP8, so browsers can play it; older runs have `annotated.mp4`). `summarise()` derives totals from the CSVs.
- `evaluate.py`: per-direction count error plus one-to-one event matching within ±1 s (TP/FP/FN). Writes `evaluation.json` and `eval_matches.csv`.
- `boxes.py`: hand-drawn box labels for a short segment (keyframes, filled in between) and the score against `tracks.csv`: recall, precision, ID switches, track breaks, MOTA, IDF1. Written by hand and tested in `tests/test_boxes.py`; riders are labelled so they can be ignored.
- `results.py`: annotator comparison, and the table of scored runs grouped by split and settings. It reads each run's `people_evaluation.json` and counts nothing itself.
- `dashboard.py`: a self-contained `dashboard.html` per run. It recomputes every number from `events.csv` and shows PASS/FAIL consistency checks.
- `server.py` + `jobs.py`: the local web API (FastAPI), bound to 127.0.0.1 with Host/Origin/client-header checks. It calls the same `run()`, `build_report()` and `evaluate()` as the scripts. Never give it a separate way of counting.
- **Trimming uploads:** the Videos page can keep only a start-to-end range of an uploaded file (`trim_video()` in `server.py`, bundled ffmpeg from `imageio-ffmpeg`, frame-accurate H.264, no audio). Only the trimmed clip is saved, as `<name>_t<start>-<end>s.mp4`, and its log notes record the original file and range. Trim before labelling: labels and runs must use the same file.
- `dashboard/`: the web site (React + TypeScript + plain CSS, USM purple and orange, annotated video as the large image with glass panels). `scripts/serve.py` serves `dashboard/dist`.
- `configs/*.yaml`: one per camera/location, holding the lines, zones, detector and tracker parameters. The site edits these in place, keeping comments outside `lines` and `zones`, and leaves a file untouched if nothing changed.

## Invariants — do not break these
- **`people.csv` is the single source of truth for the people count** (`events.csv` for crossings, if a config has lines). Summary, dashboard and reports must derive from them. Never add a separate counter.
- **The people count is person appearances.** Someone who leaves and returns counts twice, so never call it "unique individuals". Never report raw track IDs as people: only filtered tracks in `people.csv` count. Always state its measured error, or that it isn't measured yet.
- **People count ≠ crossings ≠ occupancy.** Riders, cyclists and people inside vehicles don't count; people partly visible do.
- **Image-space only.** No speed, distance or density in physical units unless a ground-plane homography is added and documented.
- **Track IDs are temporary**, within one recording. No cross-camera identity matching, and no storing of personal attributes.
- **Ground truth is independent.** Never generate, infer or "fill in" labels or hand counts from model output, and never fabricate labels or results. If labels don't exist, say so.
- **The GitHub repo is public, so campus details stay out of it.** `data/recording_log.csv`, every `configs/*.yaml` except `demo_vtest.yaml`, everything in `annotations/` except `TEMPLATE_crossings.csv`, and `CLAUDE.local.md` are git-ignored, whatever they are named (the website names configs after the location code). A new public demo file needs its own `!` line in `.gitignore`. Never commit camera names, locations or approval details, and keep them out of tracked files like this one. `data/recording_log.example.csv` is the demo-only copy in git.
- **Dev/test split is by whole recording** (`data/recording_log.csv`). Tune thresholds only on `dev`.
- **Box/identity metrics only where suitable labels exist.** MOTA, IDF1 and HOTA (via TrackEval) are reported only on clips with box-level MOTChallenge-format labels.
- **Every run is reproducible.** The run ID includes the config hash, and the manifest records config, video hash, model hash and versions. Keep it that way.
- **Never jump to a frame number in these videos.** `cv2.CAP_PROP_POS_FRAMES` returns wrong or damaged frames on the HEVC CCTV clips, and their frame counts can be wrong too. Read in order, as `pipeline.py` and `annotate.py` (`Frames`) do. Otherwise labels and predictions stop lining up.
- **Don't trust a file's fps header without checking.** Compare with the clock burned into the video. Set `fps:` in the config when the header is wrong (one campus clip's header says 50; it is really 25).
- **Write a test for any change to counting semantics,** as a scripted case with a known expected count: `tests/test_people.py` for the people count, `tests/test_counting.py` for crossings.

- **The browser must not become a second system.** A browser run and `scripts/run.py` with the same config must give the same `events.csv` (checked 1 Nov 2026 on `vtest.avi`: events, tracks and occupancy all identical).
- **The site enforces these rules too:** a recording stays in one split, the permission reference is required, settings on `test` recordings are locked (server-side as well), and existing label files are never overwritten.

## Scope to protect (from the supervisor)
**In scope:**
- recorded single-camera video
- one detector, plus tracking
- the people count (directional crossings as an optional extra)
- a simple dashboard
- CSV export

**Out of scope (defer):** live CCTV, cross-camera re-identification, automated facility control, complex alerts. If a request drifts into these, flag it as future work.

## Status (updated 22 Oct 2026)
- **Week 1 slice works end to end** on the OpenCV demo clip `vtest.avi`. That clip is for smoke tests only: not campus data, no annotations.
  - YOLOv8n ONNX on CPU + ByteTrack: 27 events, ~12 fps on a 2-core CPU.
  - On the demo clip, 32 people from 36 tracks (4 under a second left out); crossings still 13 / 14. All 8 dashboard checks pass (the number varies with how many lines and zones a config has); 78/78 tests pass. **No accuracy measured yet:** the demo clip has no hand count.
- **Web dashboard built (1 Nov 2026), at Dr. Fadratul's suggestion,** on branch `feat/web-dashboard`: videos, line and zone editor, run with progress and cancel, annotated video, event list, evaluation upload, details. Not hosted online, and labelling stays in `scripts/annotate.py`. Not yet tried with real campus footage or real labels.
  - **Saving the video is slow:** the same GPU run gave 14 fps with `annotated.webm` and 37 fps with `--no-video`. Measure speed with `--no-video`.
- **The Ultralytics `.pt` backend is verified** on the dev machine (RTX 3050 Laptop 4 GB; torch 2.14.1+cu130, ultralytics 8.4.183). Full `vtest.avi`, 795 frames, `--no-video`:

  | backend / device | throughput fps | detector ms/frame | tracker ms/frame | events |
  |---|---|---|---|---|
  | `.pt` GPU (`cuda:0`) | 50.4 | 17.0 | 1.1 | 27 |
  | `.pt` CPU | 22.0 | 42.1 | 1.6 | 27 |
  | ONNX CPU | 19.2 | 48.8 | 1.5 | 27 |

  - `.pt` CPU and GPU produce identical `events.csv` (frame, direction, track ID). ONNX gives the same 13/14 totals, but the event frames and track IDs differ (its preprocessing and numerics differ), so compare trackers with **one fixed detector backend**.
  - Throughput includes the one-off CUDA/model warm-up (about 5 s on the first GPU frame; about 12.8 ms/frame after it) and is a single run, not yet averaged. Short runs (`--max-frames 200`) are badly skewed by it.
  - The manifest's `detector_device` records the device that actually ran inference. With `device` unset, Ultralytics silently uses CUDA.
  - Run `DEMO-VTEST_20261021T234226Z_735e77d6` predates that fix: its manifest wrongly says `cpu`, although it ran on the GPU.
  - The GPU needs the CUDA wheel after creating the env: `pip install --force-reinstall --no-deps torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cu130`.
- **Week 1 report:** `docs/week1_submission.md` (due 26 Oct).
- **Campus footage is in the system** on this machine. Its details are in `CLAUDE.local.md`, which is not in git.
- **Observed (to inspect in week 2):** 7 tracks cross R→L and then L→R 3–13 s later (`.pt` run `…234512Z_735e77d6`: #14, #30, #33, #37, #43, #62, #68). That is 14 of the 27 events. They may be genuine turn-backs, or jitter/ID-switch artefacts.
- **Lesson:** keep counting lines clear of fixed occluders (the first line sat on a lamp post).
- **Open items:**
  - choice of licensed public fallback (e.g. a MOTChallenge sequence; check the licence)
  - an independent second annotator
  - second tracker configuration (week 3)

- **Week 4 (17 Nov 2026): first measured result on campus footage.** One dev clip hand-counted for its first 26 s and scored with `evaluate.py --until-sec 26`: error +5 (9 extra, 4 missed). 7 of the 9 extras are ID switches in groups; the misses are occlusion. Details, run IDs and clip names are in `CLAUDE.local.md`; report and slides are outside the repo in `../reports/week4/`.

## Next up
1. Hand-count a dev clip with `scripts/annotate.py`, before looking at its results. Then run it and score it: this gives the first real people-count error.
2. Inspect the differences. Measure how often ID switches overcount, and how well the rider rule works, tuning `people:` and tracker settings on `dev` only.
3. Get Dr. Fadratul's written confirmation of "person appearances", and whether the proposal objectives need rewording.
4. Add the second tracker configuration and compare people-count error.
