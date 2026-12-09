# ASPIRE Vision 2.0

ASPIRE Vision 2.0 counts the people in a recorded video, offline, for the CAT405 project at USM.

```
video → YOLOv8 (person) → ByteTrack → people count, per track
      → CSV export + run manifest → dashboard → evaluation against a hand count
```

**The people count is person appearances:** each person on foot counts once per appearance, so someone who leaves and comes back counts twice. Motorcycle riders, cyclists and very short tracks are left out, and `people.csv` gives the reason for every track. Line crossings and zone occupancy are optional extras.

The measurement definitions, annotation rules and data dictionary are in **[docs/week1_definitions.md](docs/week1_definitions.md)**.

## Setup

On Windows with Anaconda, open **Anaconda Prompt** in this folder and run:

```bat
setup_env.bat
```

This creates the conda env `aspire-vision2`, downloads the demo assets, runs the tests and does a quick smoke run.
After that, start each session with `conda activate aspire-vision2`.

To set up manually:

```bash
conda env create -f environment.yml && conda activate aspire-vision2
python scripts/get_demo_assets.py                     # demo clip + yolov8n.pt
```

If you're not using conda, `pip install -r requirements.txt` in any Python 3.10+ environment works too.

## Run the full workflow

```bash
python scripts/run.py --config configs/demo_vtest.yaml
# -> runs/<run_id>/  manifest.json tracks.csv people.csv events.csv occupancy.csv summary.json dashboard.html annotated.webm
```

Open `runs/<run_id>/dashboard.html` in a browser.

To measure accuracy, count the people by hand first (the tool shows only the raw video), then compare:

```bash
python scripts/annotate.py --config configs/demo_vtest.yaml --annotator XX   # press 1 for each new person
python scripts/evaluate.py runs/<run_id> annotations/DEMO-VTEST_vtest_people_XX.csv
python scripts/compare_annotators.py <labels_A>.csv <labels_B>.csv
python scripts/summarise_results.py
```

Useful options:
- `--max-frames 200` gives a quick test run.
- `--no-video` skips writing `annotated.webm`. Use it when measuring speed: writing the video slows a run a lot.
- `--model models/yolov8n.onnx` runs the ONNX/CPU backend (export it with `yolo export model=models/yolov8n.pt format=onnx`).

## Web dashboard

Everything above can also be done from a browser: add a recording, start a run, watch its progress, review the people counted on the annotated video, and score the run against your hand count. Counting lines and zones can be added if you want them.

Build the site once (needs [Node.js](https://nodejs.org)), then start the server:

```bash
npm --prefix dashboard install
npm --prefix dashboard run build
python scripts/serve.py        # then open http://127.0.0.1:8000
```

- It runs on this machine only and has no login, so recordings never leave the laptop.
- A browser run and `python scripts/run.py --config ...` call the same code and give the same `events.csv`. Settings are saved to `configs/<name>.yaml` before a run starts, and each run's Details section shows the matching command.
- Labelling stays in `scripts/annotate.py`; the site only accepts finished label files.
- To work on the site itself, run `python scripts/serve.py` and `npm --prefix dashboard run dev` together, then open http://localhost:5173.

## Tests

```bash
pytest -q
```

The tests cover:
- the people count: which tracks count, the rider rule, returning people, runs with no lines, and the labelling tool driven by scripted key presses
- crossing semantics: hysteresis band, cooldown, segment extent, track maturity, spawn side, and the ID-switch duplicate failure mode
- evaluation matching, including errors that cancel out in the total count
- dashboard/export consistency
- the web API: local-only access, recording and dev/test rules, run control, evaluation uploads

## Layout

```
aspire/        people.py (the people count)  counting.py (optional crossings, occupancy)  detectors.py  trackers.py
               pipeline.py (run + export)  evaluate.py  dashboard.py
               server.py (web API)  jobs.py (one run at a time)
dashboard/     the web dashboard (React + TypeScript; dist/ and node_modules/ are git-ignored)
configs/       one YAML per camera/location: lines, zones, detector, tracker
scripts/       run.py  evaluate.py  compare_annotators.py  summarise_results.py  annotate.py  get_demo_assets.py  serve.py
annotations/   hand counts and crossing labels (CSV)        data/  raw videos + recording_log.csv
docs/          week-by-week definitions and reports
runs/          one folder per run (git-ignored)
```

## Adding a new camera/location

1. Copy `configs/demo_vtest.yaml` and set `video` and `location_code`. Lines and zones are optional; give them in pixel coordinates.
   Grab a frame to read the coordinates from. Keep lines clear of poles and other fixed occluders.
2. Add a row to `data/recording_log.csv`, assigning the recording to `dev` or `test` as a whole.
   That file is private and git-ignored; `data/recording_log.example.csv` is the demo-only copy in git, and the web dashboard starts from it on a fresh clone. Name configs `usm_*.yaml` so git ignores them too, and back up these files and your labels yourself.
3. Annotate with `scripts/annotate.py` before looking at that clip's predictions.

## Notes

- The demo clip is OpenCV sample data, for smoke tests only.
- YOLOv8 weights are licensed by Ultralytics (AGPL-3.0).
- All measurements are in image space; there is no ground-plane calibration yet.
