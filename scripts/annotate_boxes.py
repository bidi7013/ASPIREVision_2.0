"""Draw boxes around people by hand in one short segment — INDEPENDENT of the model.

It shows only the raw video, never detections or tracks. The footage stays on this machine.

    python scripts/annotate_boxes.py --config configs/demo_vtest.yaml --annotator AZ --start-sec 20 --seconds 15

Draw each person every few frames; the frames between are filled in on a straight line.
Output: annotations/<location_code>_<video stem>_boxes_<annotator>.csv

Mouse
  drag        draw the selected person's box here (with nobody selected: a new person)
  click       select the person under the pointer
Keys
  n           deselect, so the next drag starts a new person
  ]  [        forward / back 5 frames        .  ,   forward / back 1 frame
  h           selected person is hidden from this frame, until drawn again
  x           remove the selected person's box or hidden mark on this frame
  r           mark / unmark the selected person as a rider (motorcycle or bicycle)
  s           save                           q      save and quit
A person exists from their first box to their last, so draw a box on the last frame they are visible.
"""
import argparse
import sys
from pathlib import Path

import cv2
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # import aspire/ without installing it
sys.path.insert(0, str(Path(__file__).resolve().parent))

from annotate import Frames  # noqa: E402  reads frames strictly in order, like the pipeline
from aspire.boxes import BoxLabels  # noqa: E402

STEP = 5
SELECTED, PERSON, RIDER = (0, 255, 255), (80, 220, 80), (0, 140, 255)


def draw(frame, labels, frame_no, selected, scale, fps, dragging=None):
    view = frame.copy()
    for pid, box, drawn_here in labels.at(frame_no):
        colour = SELECTED if pid == selected else RIDER if pid in labels.riders else PERSON
        x1, y1, x2, y2 = (int(v * scale) for v in box)
        cv2.rectangle(view, (x1, y1), (x2, y2), colour, 2 if drawn_here else 1)  # thin = filled in between drawn boxes
        cv2.putText(view, f"{pid}{' rider' if pid in labels.riders else ''}", (x1, max(12, y1 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 2)
    if dragging:
        cv2.rectangle(view, dragging[0], dragging[1], SELECTED, 1)
    hud = [f"frame {frame_no}  t={frame_no / fps:.2f}s  segment {labels.start}-{labels.end}  people={len(labels.keys)}  "
           f"selected={selected if selected else 'none (drag = new person)'}",
           "drag=box  click=select  [n]ew  [h]idden  [x] remove  [r]ider  , . [ ] move  [s]ave [q]uit"]
    for i, text in enumerate(hud):
        cv2.putText(view, text, (8, 20 + 20 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
        cv2.putText(view, text, (8, 20 + 20 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return view


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--annotator", required=True, help="initials")
    ap.add_argument("--start-sec", type=float, help="where the segment starts (needed the first time)")
    ap.add_argument("--seconds", type=float, default=15.0, help="length of the segment")
    ap.add_argument("--scale", type=float, help="display zoom (default: fit large frames to the screen)")
    a = ap.parse_args()

    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    clip_id = f"{cfg.get('location_code', 'LOC')}_{Path(cfg['video']).stem}"
    out = Path("annotations") / f"{clip_id}_boxes_{a.annotator}.csv"
    frames = Frames(cfg["video"], a.scale)
    fps, scale = float(cfg.get("fps") or frames.fps), frames.scale  # same frame rate as the pipeline
    if out.exists():
        labels = BoxLabels.load(out)
        print(f"resuming {out}: segment frames {labels.start}-{labels.end}, {len(labels.keys)} people")
    elif a.start_sec is None:
        ap.error("--start-sec is needed to start a new segment")
    else:
        start = round(a.start_sec * fps)
        labels = BoxLabels(clip_id, a.annotator, start, start + round(a.seconds * fps) - 1)

    print(f"reading the video up to frame {labels.end} ...")
    frames.get(labels.end)
    if len(frames) <= labels.end:
        sys.exit(f"The video ends at frame {len(frames) - 1}, before this segment ends. Choose an earlier --start-sec.")

    state = dict(frame=labels.start, selected=None, down=None, now=None)

    def mouse(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN:
            state["down"] = state["now"] = (x, y)
        elif event == cv2.EVENT_MOUSEMOVE and state["down"]:
            state["now"] = (x, y)
        elif event == cv2.EVENT_LBUTTONUP and state["down"]:
            (x0, y0), state["down"] = state["down"], None
            if abs(x - x0) < 5 or abs(y - y0) < 5:  # a click, not a box
                state["selected"] = labels.pick(state["frame"], x / scale, y / scale)
                return
            pid = state["selected"] or labels.new_id()
            labels.set_box(state["frame"], pid, (x0 / scale, y0 / scale, x / scale, y / scale))
            state["selected"] = pid

    window = "ASPIRE box labels"
    cv2.namedWindow(window)
    cv2.setMouseCallback(window, mouse)
    while True:
        frame, _ = frames.get(state["frame"])
        dragging = (state["down"], state["now"]) if state["down"] else None
        cv2.imshow(window, draw(frame, labels, state["frame"], state["selected"], scale, fps, dragging))
        key = cv2.waitKey(30) & 0xFF
        move = {ord("."): 1, ord(","): -1, ord("]"): STEP, ord("["): -STEP}.get(key, 0)
        state["frame"] = max(labels.start, min(labels.end, state["frame"] + move))
        pid = state["selected"]
        if key == ord("n"):
            state["selected"] = None
        elif key == ord("h") and pid:
            labels.hide(state["frame"], pid)
        elif key == ord("x") and pid:
            labels.delete(state["frame"], pid)
            if pid not in labels.keys:
                state["selected"] = None
        elif key == ord("r") and pid:
            labels.toggle_rider(pid)
        elif key in (ord("s"), ord("q")):
            if labels.keys:
                labels.save(out)
                print(f"saved {len(labels.keys)} people -> {out}")
            if key == ord("q"):
                break
    cv2.destroyAllWindows()


if __name__ == "__main__":
    sys.exit(main())
