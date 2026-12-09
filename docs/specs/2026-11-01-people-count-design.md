# Design: count the people in a video

Status: awaiting approval. Prompted by Dr. Fadratul's comment, 1 Nov 2026.

## Why this is changing
The system currently focuses on movement: people crossing a line. Dr. Fadratul's comment is that this isn't the goal. **The objective is the total number of people in a single CCTV video.**

## The measure
**People count: the number of person appearances in one video.**

| Case | Counted as | Decided by |
|---|---|---|
| Someone on foot, walking or standing still | 1 | Adam |
| Someone partly visible but recognisable as a person | 1 | Adam |
| Someone who leaves the view and comes back later | 2 (two appearances) | Adam |
| Someone briefly hidden, then still in view (behind a pillar or another person) | 1 | my reading of "appearance"; this is the hard case |
| Motorcycle rider or cyclist | 0 | Adam (riders); cyclists are my reading of "on foot" |
| Someone inside a vehicle | 0 | my call: not visible as a person |
| Someone in view when the video starts | 1 | my call |

The report must say "person appearances", not "unique individuals", because a returning person is counted again.

## Goals
- One clear number per video, leading the site, the exports and the report.
- A measured error for that number, against an independent hand count.
- Every reason a track was or wasn't counted is visible and can be checked.

## Non-goals
- Recognising people by appearance or across videos. Returners count twice by design.
- Physical units, live CCTV, or anything else outside the supervisor's scope.
- Adding the second tracker now. It stays the next slice, and this measure gives it a clear target.

## Anti-goals
- **A number with no stated error.** Raw track IDs overcount, and any filter can undercount. The report gives the measured error, or says it isn't measured yet.
- **Tuning on test recordings,** or labels influenced by the system's output.

## How the number is produced
1. **Detect** people as now, and also motorcycles and bicycles, used only to spot riders.
2. **Track** with ByteTrack, as now.
3. **Decide per track** whether it counts:

   | Track | Result | Setting (starting value, tune on dev) |
   |---|---|---|
   | Too short: probably a false detection or a fragment | not counted | `min_seconds: 1.0` |
   | On a vehicle for most of its life | not counted, as a rider | person box overlaps a motorcycle or bicycle box in over 50% of its frames |
   | Otherwise | counted, 1 appearance | |

The rider rule works per track, not per frame, so someone walking past parked motorcycles isn't dropped.

### Known ways the number will be wrong
- **Overcount:** the tracker loses someone in a crowd and gives them a new ID. Expect this most on crowded indoor clips.
- **Undercount:** small, distant people missed (frames are shrunk to 640 px), or two people merged into one track.
- **Rider rule errors:** a person standing beside a parked motorcycle for a long time, or a rider rarely detected with the motorcycle. Clips with parked motorcycles will show how much this matters.

These are the things the evaluation must measure and the report must discuss.

## Outputs
Each run folder gains:
- **`people.csv`:** one row per track: `track_id`, `first_frame`, `last_frame`, `seconds`, `on_vehicle_share`, `counted`, `reason`. **The single source of truth for the people count.** Derived from `tracks.csv` (which gains an `on_vehicle` column), so the count can be checked by hand.
- **`summary.json`:** `people_count`, plus how many tracks were excluded and why. All derived from `people.csv`.
- The saved `dashboard.html` leads with the people count; its consistency checks cover `people.csv`.

## Line crossing and zones become optional
- `lines` may be empty. The pipeline, evaluation and dashboard must all work without any line.
- If a config has lines, crossings are still counted and shown in a small secondary section. Same for zones.
- My call: the USM configs drop their lines, since none has been labelled yet. Lines can be added back on the New run page.

## Site changes (same look)
- **Run overview:** a large people count; a chart of people counted over time, with the marker following the video; the appearances table in place of the events table (click a row to jump to when that person first appears); a "not counted" panel showing how many were too short or riders.
- **Runs list:** a people count column, with accuracy beside it.
- **New run:** opens ready to run with no line needed. "Add a counting line" stays as an optional button.
- **Evaluation:** count error and percentage error first.

## Hand count and evaluation
- **New labelling mode in `scripts/annotate.py`:** play the raw video and press one key each time a new person appears, at the frame they first clearly appear. It keeps the same in-order frame reading, and still never shows model output. Saves `annotations/<clip>_people_<annotator>.csv`.
- **Main score:** count error (system minus hand count) and absolute percentage error, per video.
- **Supporting diagnostic:** match first-appearance times one-to-one within a tolerance (reusing `match_events`), to point at likely missed people and duplicates. This matches by time, not identity, so it's a guide for finding errors, not a formal precision and recall of who was who.
- **Box-level metrics** (MOTA, IDF1, HOTA) stay as planned, only on clips with box labels.

## Rules to update
- `CLAUDE.md`: "`events.csv` is the single source of truth" becomes `people.csv` for the people count (`events.csv` remains the source for crossings). "Never present track-ID counts as people counts" becomes: the people count comes only from filtered tracks in `people.csv`, always with its stated error.
- `docs/week1_definitions.md`: new definitions, annotation rules and data dictionary. The earlier "crossings are the primary measure" answer is recorded as superseded, not deleted.
- `README.md` and `CLAUDE.md`: updated to match.

## Tests
Scripted tests with known answers: a short track isn't counted; a long track is; a rider track isn't; a person passing parked motorcycles is; a person returning counts twice; no lines configured works end to end; summary and dashboard agree with `people.csv`; the labelling mode's count and the evaluation's count error are correct.

## Build order
1. **Restore point:** commit the current dashboard to `feat/web-dashboard` (local only, USM details excluded), so this change can be reviewed and undone on its own.
2. Per-track decisions and `people.csv`, with tests.
3. Optional lines through the pipeline, evaluation and API.
4. Evaluation and the labelling mode.
5. Saved dashboard and site.
6. Docs. Then a check that the browser and command line still agree, with USM counts kept hidden so labelling stays blind.

## Left to the builder
Exact panel layout within the approved look, internal function names, and the column order in `people.csv`.

## To confirm with Dr. Fadratul
- **Is "person appearances" what she means?** The written supervisor plan still says "count crossings", and returners count twice under this design. A short written confirmation protects the report.
- **The proposal's wording:** Objective 1 mentions directional crossings and Objective 3 compares trackers. She may want these reworded.
