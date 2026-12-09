"""Keyboard tool for making labels by hand — INDEPENDENT of the model.

It shows only the raw video; it never shows detections or tracks, so labels are not
biased by predictions.

Hand count of people (the default):
    python scripts/annotate.py --config configs/demo_vtest.yaml --annotator ADAM
Press 1 once for each new person, at the frame they first clearly appear. Press 2 when
someone already counted comes back after leaving the view: that is a new appearance of the
same person, marked "returned". Follow the counting rules in docs/week1_definitions.md §3.
Output: annotations/<location_code>_<video stem>_people_<annotator>.csv

Line crossings (optional, for a config with lines):
    python scripts/annotate.py --config ... --annotator ADAM --crossings
Press 1 or 2 at the frame the person's FEET pass the line.
Output: annotations/<location_code>_<video stem>_crossings_<annotator>.csv

Keys
  1          new person (people mode)      2      a counted person came back (people mode)
  space      play / pause                  ,  .   step back / forward 1 frame
  [  ]       back / forward 10 frames      l      cycle active line (crossings only)
  u          undo last label               s      save          q   save and quit
"""
import argparse
import csv
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

CROSSING_FIELDS = ["clip_id", "line_id", "direction", "frame", "t_sec", "annotator", "notes"]
PEOPLE_FIELDS = ["clip_id", "frame", "t_sec", "annotator", "notes"]
RETURNED = "returned"  # notes value for someone counted before who came back into view
FIT_WIDTH = 1280  # large CCTV frames are shrunk to fit the screen unless --scale is given


class Frames:
    """Frames by number, decoded strictly in order and kept in memory as JPEGs.

    It never seeks. Jumping in HEVC CCTV clips can return the wrong or a damaged frame,
    and these frame numbers must match the pipeline, which reads in order.
    """

    def __init__(self, video, scale=None):
        self.cap = cv2.VideoCapture(str(video))
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 25.0
        self.reported = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))  # only an estimate in these files
        width = self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        self.scale = scale or min(1.0, FIT_WIDTH / width)
        self.jpegs = []
        self.finished = False

    def __len__(self):
        return len(self.jpegs)

    def _decode_next(self):
        ok, frame = self.cap.read()
        if not ok:
            self.finished = True
            self.cap.release()
            return
        if self.scale != 1.0:
            frame = cv2.resize(frame, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_AREA)
        self.jpegs.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1])

    def get(self, index):
        """Returns (frame, its number); past the end of the video gives the last frame."""
        while index >= len(self.jpegs) and not self.finished:
            self._decode_next()
        index = max(0, min(index, len(self.jpegs) - 1))
        return cv2.imdecode(np.asarray(self.jpegs[index]), cv2.IMREAD_COLOR), index


def save(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (int(r["frame"]), r.get("line_id", ""))))
    print(f"saved {len(rows)} labels -> {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--video")
    ap.add_argument("--annotator", required=True, help="initials; use a different person from the developer if possible")
    ap.add_argument("--scale", type=float, help="display zoom (default: fit large frames to the screen)")
    ap.add_argument("--crossings", action="store_true", help="label line crossings instead of counting people")
    a = ap.parse_args()

    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    video = a.video or cfg["video"]
    clip_id = f"{cfg.get('location_code', 'LOC')}_{Path(video).stem}"
    kind, fields = ("crossings", CROSSING_FIELDS) if a.crossings else ("people", PEOPLE_FIELDS)
    if a.crossings and not cfg.get("lines"):
        ap.error("this config has no counting lines")
    out = Path("annotations") / f"{clip_id}_{kind}_{a.annotator}.csv"
    rows = list(csv.DictReader(open(out, newline="", encoding="utf-8"))) if out.exists() else []
    if rows:
        print(f"resuming {len(rows)} existing labels from {out}")

    frames = Frames(video, a.scale)
    fps, scale = float(cfg.get("fps") or frames.fps), frames.scale  # same frame rate as the pipeline
    lines = cfg["lines"] if a.crossings else []
    active, frame_no, playing = 0, 0, False
    point = lambda p: (int(p[0] * scale), int(p[1] * scale))

    frame, frame_no = frames.get(0)
    while True:
        view = frame.copy()
        for k, ln in enumerate(lines):
            col = (0, 0, 255) if k == active else (120, 120, 120)
            cv2.line(view, point(ln["p1"]), point(ln["p2"]), col, 2)
            cv2.putText(view, ln["id"], point(ln["p2"]), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
        ln = lines[active] if lines else None
        here = [r for r in rows if abs(int(r["frame"]) - frame_no) <= 2]  # show labels near this frame
        total = len(frames) if frames.finished else f"~{frames.reported}"
        if ln:
            hud = [f"frame {frame_no}/{total}  t={frame_no/fps:.2f}s  {'PLAY' if playing else 'PAUSE'}  labels={len(rows)}",
                   f"line {ln['id']}:  [1] {ln['positive_label']}   [2] {ln['negative_label']}   [u]ndo [s]ave [q]uit"]
            hud += [f"  logged @{r['frame']}: {r['line_id']} {r['direction']}" for r in here]
        else:
            back = sum(r.get("notes") == RETURNED for r in rows)
            hud = [f"frame {frame_no}/{total}  t={frame_no/fps:.2f}s  {'PLAY' if playing else 'PAUSE'}  "
                   f"people={len(rows) - back}  returns={back}  appearances={len(rows)}",
                   "[space] play/pause  [.] [,] 1 frame  [ ] 10 frames  [1] new person  [2] person came back  [u]ndo [s]ave [q]uit"]
            hud += [f"  logged @{r['frame']}{' (returned)' if r.get('notes') == RETURNED else ''}" for r in here]
        for i, t in enumerate(hud):
            cv2.putText(view, t, (8, 20 + 20 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
            cv2.putText(view, t, (8, 20 + 20 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.imshow("ASPIRE annotate", view)
        # playing: wait one frame interval; paused: wait until a key is pressed
        key = cv2.waitKey(int(1000 / fps) if playing else 0) & 0xFF

        step = 0
        if key == ord(" "):
            playing = not playing
        elif key == ord("."):
            step = 1
        elif key == ord(","):
            step = -1
        elif key == ord("]"):
            step = 10
        elif key == ord("["):
            step = -10
        elif key == ord("l") and lines:
            active = (active + 1) % len(lines)
        elif key in (ord("1"), ord("2")) and ln:
            d = ln["positive_label"] if key == ord("1") else ln["negative_label"]
            rows.append(dict(clip_id=clip_id, line_id=ln["id"], direction=d, frame=frame_no,
                             t_sec=round(frame_no / fps, 3), annotator=a.annotator, notes=""))
        elif key in (ord("1"), ord("2")):
            rows.append(dict(clip_id=clip_id, frame=frame_no, t_sec=round(frame_no / fps, 3), annotator=a.annotator,
                             notes=RETURNED if key == ord("2") else ""))
        elif key == ord("u") and rows:
            print("undo", rows.pop())
        elif key == ord("s"):
            save(out, rows, fields)
        elif key == ord("q"):
            save(out, rows, fields)
            break
        elif playing:
            step = 1  # no key pressed while playing: advance one frame

        if step:
            frame, reached = frames.get(max(0, frame_no + step))
            if playing and reached == frame_no:
                playing = False  # reached the end of the video
            frame_no = reached
    cv2.destroyAllWindows()


if __name__ == "__main__":
    sys.exit(main())
