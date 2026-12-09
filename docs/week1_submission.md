# ASPIRE-Vision — Week 1 progress report

**Student:** Adam Zafry bin Zaharin · **Supervisor:** Dr. Fadratul Hafinaz Hassan
**Due:** Mon 26 Oct 2026 · **Reporting week:** 19–25 Oct 2026
**Code:** https://github.com/bidi7013/ASPIREVision_2.0 (commit `dc84764`)

---

## Summary

The complete minimum workflow runs end to end:

`video → YOLOv8n person detection → ByteTrack tracking → directional line counting + zone occupancy → CSV export → HTML dashboard → evaluation against annotations`

So far it has only been run on a **demo clip** (OpenCV's `vtest.avi`), which is not campus data and has no ground-truth labels. The pipeline therefore **works**, but its **accuracy has not been measured yet**. Measuring it needs approved USM footage or a licensed public dataset, which is the first task for next week.

---

## 1. What has been done

### 1.1 Definitions (week 1 task)
Written in `docs/week1_definitions.md`:
- **What is counted:** directional crossing events (primary measure), zone occupancy (secondary) and unique track IDs (a diagnostic only, never a people count).
- **The crossing rule:** six conditions, including a hysteresis band, the line-segment extent, a minimum track age and a cooldown.
- **Annotation rules** for building independent ground truth.
- **A data dictionary** for every exported field.
- **Evaluation:** how results will be judged.

### 1.2 Working system

| Feature | Status | Proposal objective |
|---|---|---|
| Person detection: YOLOv8n `.pt` (CPU/GPU) and ONNX (CPU) backends | Working, verified on the dev machine | Obj. 1 |
| Tracking: ByteTrack, with temporary IDs within one video | Working | Obj. 1 |
| Directional line counting and zone occupancy | Working, covered by 18 unit tests | Obj. 1 |
| Export: `events.csv`, `tracks.csv`, `occupancy.csv`, `summary.json`, and `manifest.json` (config, file hashes, versions, timing, device) | Working | Obj. 2 |
| Dashboard: one HTML page per run, showing counts, trajectories, time series, the event log and 7 consistency checks | Working | Obj. 2 |
| Annotation tool, which shows the raw video only so labels aren't biased by model output | Built, not used yet (no footage) | Obj. 3 |
| Evaluation: count error and one-to-one event matching (TP/FP/FN, precision, recall) | Built and unit-tested, not run on real labels yet | Obj. 3 |
| Project set up in git and pushed to GitHub | Done | — |

### 1.3 Working example
```bash
python scripts/run.py --config configs/demo_vtest.yaml --device 0
```
Run `DEMO-VTEST_20261021T234512Z_735e77d6` → `runs/DEMO-VTEST_20261021T234512Z_735e77d6/dashboard.html`

### 1.4 Results (demo clip, 795 frames)

| Run ID | Detector backend / device | Throughput (fps) | Detector (ms/frame) | Crossings L→R / R→L | Dashboard checks |
|---|---|---|---|---|---|
| `…234512Z_735e77d6` | `.pt` / GPU (RTX 3050 Laptop) | 50.4 | 17.0 | 13 / 14 | 7/7 PASS |
| `…234249Z_bfbfc034` | `.pt` / CPU | 22.0 | 42.1 | 13 / 14 | 7/7 PASS |
| `…234349Z_1b208b7f` | ONNX / CPU | 19.2 | 48.8 | 13 / 14 | 7/7 PASS |

- **Unit tests:** 18 / 18 passed.
- **Same device, same events:** the `.pt` runs on CPU and GPU produced exactly the same `events.csv`.
- **Tracking cost:** about 1–2 ms/frame, so detection dominates the run time.
- **Accuracy is not yet available.** Count error and precision/recall need annotated footage.

---

## 2. Issues encountered

| # | Issue | What happened | Status / action |
|---|---|---|---|
| 1 | **No approved video yet** | USM approval for campus recording is still pending, so all runs use a demo clip that can't be used for reported results. | **Open.** Follow up on approval. In parallel, choose a licensed public fallback (e.g. a MOTChallenge sequence, after checking its licence). |
| 2 | **No ground-truth labels** | Without annotated footage, accuracy can't be measured. | **Open.** Annotate as soon as footage is available. A second annotator is still needed. |
| 3 | **Environment setup** | The conda environment had not been created, and `conda` isn't available in normal PowerShell. Ultralytics also installs a CPU-only PyTorch by default, so the GPU wasn't used. | **Fixed.** Created the env and installed the CUDA build of PyTorch (`cu130`). The install step is documented. |
| 4 | **Device recorded wrongly** | The manifest field added to record the detector device first reported `cpu` for a GPU run, which would have mislabelled the CPU-vs-GPU results. | **Fixed** and re-run. One earlier run (`…234226Z_735e77d6`) still carries the wrong label and is excluded from the results. |
| 5 | **GPU warm-up distorts short runs** | The first GPU frame takes about 5 s (CUDA start-up). After that, detection runs at about 12.8 ms/frame. A 200-frame GPU run showed only 20.5 fps because of this. | **Noted.** Throughput must be measured on full clips, or with the warm-up frame excluded, and averaged over several runs. |
| 6 | **ONNX and `.pt` differ in detail** | Both give 13 / 14 crossings, but the event frames and track IDs differ between the two backends. | **Noted.** The week-3 tracker comparison must use one fixed detector backend. |
| 7 | **Tracks crossing back** | 7 tracks each produce a right-to-left event followed by a left-to-right event 3–13 s later (e.g. track 14 at frames 223 and 330, track 30 at frames 282 and 312, run `…234512Z_735e77d6`). These 14 events are half of the 27. | **To inspect in week 2.** These may be real turn-backs in the clip, or ID-switch / jitter artefacts. They need checking frame by frame in `annotated.mp4`. |
| 8 | **Counting-line placement** | The first counting line was drawn over a lamp post, where people are hidden. | **Fixed** by moving the line. Lesson: keep lines clear of fixed occluders. |

---

## 3. Week 1 reasoning question

> *Are you measuring occupancy, unique IDs or crossings, and can one person contribute multiple legitimate events?*

**Crossings are the primary measure; occupancy is secondary.**
- **One person can legitimately produce several events,** for example walking in and later walking out. So the count is of *crossing events*, not unique people.
- **Unique track IDs are not a people count.** The demo runs give 35–36 track IDs against 27 crossings, and ID switches inflate the ID count. They are reported only as a tracking diagnostic.
- **The dashboard says the same.** It labels the track-ID tile "not a person count".

The full reasoning is in `docs/week1_definitions.md` §2.

---

## 4. What will be done next (target Mon 2 Nov 2026)

1. **Get real footage:** the approved USM clip, or a licensed public fallback. Add its config file and a `recording_log.csv` entry, assigning it to the dev or test set.
2. **Annotate before looking at predictions,** using `scripts/annotate.py` on the raw video.
3. **Run and evaluate:** run `scripts/evaluate.py`, then inspect every false positive and missed crossing in `eval_matches.csv`.
4. **Answer the week-2 question** (how an ID switch near the line can create a duplicate count) with evidence:
   - count how often it happens on real footage
   - test whether `band_px`, `min_track_hits` or `lost_track_buffer` reduce it, tuning on dev clips only
5. **Inspect the 7 back-and-forth tracks** from the demo clip (issue 7).
6. **Measure throughput fairly:** full clips, warm-up excluded, averaged over at least 3 runs.

**Later weeks:**
- Add a second tracker configuration (BoT-SORT or DeepSORT) and compare it with ByteTrack on identical detections.
- Report tracking metrics (MOTA, IDF1, HOTA) on clips with box-level labels.
- Prepare SRD diagrams and the dev/test split.

---

## 5. Next question to resolve
Will USM approval arrive in time for week 2? If not, which licensed public sequence should be used, and does its camera view suit a directional counting line?
