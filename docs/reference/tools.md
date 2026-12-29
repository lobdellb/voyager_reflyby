# Reference: the interactive tools and review renders

The tools for looking at the data and recording hand decisions: the diagnostic
notebooks, the review renders, the pin annotation tool and the dwell-still
tuning page. None of them is a pipeline stage. The tools that record decisions
write only to `data/inputs/` files and to the `register_override` table. When to
use each one is in `docs/operating.md`.

## Diagnostic notebooks (`inv notebook-*`)

Seven stages have a Marimo notebook under `src/analysis/notebook_<stage>.py`,
launched via `inv notebook-<stage>`; `notebook_helpers.py` holds what they share.
`saturn_centered_scaled`, the six ORB stages and `repair_mask` have none.

- **`notebook-ingest`** — image count by `target_name`, by `filter_name`, by
  `instrument_name`; images per day; thumbnail grid of 16 random images;
  thumbnail grid of 16 images near closest approach.
- **`notebook-qc`** — counts by exclusion reason; stacked bar of `is_used` per
  day; thumbnail grid of N excluded images with reasons.
- **`notebook-opus`** — one example `opus_geometry` row as a table; distributions
  of `phase_angle_deg`, `sub_spacecraft_latitude_deg`, `ring_intercept_distance_km`;
  coverage check of rows with vs without a matching `opus_geometry` row.
- **`notebook-horizons`** — 3-D trajectory in Saturn-centered coordinates;
  distance to Saturn (log y); relative speed magnitude; image timestamps
  rug-plotted over the Horizons range, red for out-of-range.
- **`notebook-normalize`** — `p99` vs `image_time`; `p99 − p01` vs `image_time`;
  raw vs rescaled thumbnails with `(p01, p99)` captioned.
- **`notebook-cog`** — `cog_row` vs `cog_col` coloured by `image_time`; timelines
  of `cog_row`/`cog_col`; timelines of `cog_spread_px`/`cog_edge_dist_px`;
  thumbnail grid with CoG dot overlay.
- **`notebook-spice`** — pointing-freshness histogram; **predicted limb ellipse
  and ring circles overlaid on real frames across the encounter** (the real
  acceptance test — numbers can agree while a sign convention is flipped, a ring
  ellipse landing on the actual rings cannot); Saturn centre and radius vs time;
  ring opening angle vs time (crosses zero at the Nov 12/13 ring-plane
  crossing); phase angle vs time; agreement with `opus_geometry` on the overlap;
  frame-to-frame jitter with and without centring.


## Bad-image triage (`inv bad-image-triage`)

**`inv bad-image-triage [--out DIR]`** renders every frame worth a second look
as one review sheet each, into
`output/bad_image_triage/{class}/{product_id}.png`. The candidate set is the
union of four things: every product already in `image_quality_labels.json` (so a
verdict can be re-examined when the thing that caused it changes),
`triage.KNOWN_BAD_POINTING` (the 20 frames first found with fresh but wrong
pointing), `triage.EXTRA_CANDIDATES`, and every
`is_used` frame inside the dwell window — 264 products in all. The window is
included explicitly rather than left to the fact that its frames are already
labelled, so that moving the endpoints moves the sheets with them. Untracked, not
a stage, and it writes nothing back to the database or the labels file: the
hand-labelling stays hand-labelling.

Each sheet carries the same frame under five stretches chosen to fail
differently from one another, plus its row- and column-mean profiles and the
measured statistics:

| panel | what it is for |
|---|---|
| `pipeline p1/p99` | what the export does — the baseline to judge against. Calls `stretch.percentile_thresholds`, the same function the `normalize` stage stores from, rather than reimplementing it: a baseline panel is worthless the moment it drifts from the thing it claims to show |
| `wide p0.5/p99.9` | a subject smaller than 1% of the frame, where p99 lands on empty sky |
| `asinh` | faint structure beside a bright Saturn, which no linear pair of thresholds shows at once |
| `flat-fielded` | background subtracted: gradients, DC pedestals and broad bands removed |
| `equalized` | maximally unfaithful and maximally revealing — is there anything here at all |

The point of the set is comparison, not fidelity. A frame that is unreadable
under `pipeline` but readable under `flat` has good data and a broken brightness
model; a frame that is empty under all five is empty.

Sheets are grouped into one directory per diagnosed class — `banded`,
`looks_ok`, `blank`, `pointing`, `saturated`, `low_signal`, `dc_offset` — and an
`index.csv` lists every product with its statistics and a blank `verdict` column
to fill in. The classes are a **grouping to make review efficient, not a
verdict**; thresholds are calibrated against a 180-frame control sample of
`is_used` frames, and `banded` in particular still fires on about 15% of healthy
frames.


## Pin annotation tool (`inv annotate-jumps`)

**`inv annotate-jumps [--port N] [--allow-stale]`** serves a local browser page, at
`http://127.0.0.1:5057/` by default (`REGISTER_ANNOTATE_PORT`), for
hand-pinning the frames the ORB solve's pinning review lists. Ensures `orb_solve` is current first,
through the pipeline — so while an expensive ORB stage is pending it exits at the
gate. `--allow-stale` skips that step (no stage runs, nothing is dirtied) and
serves the tool over whatever `orb_solve` holds, with a warning. The tool does
not re-solve by itself (how to use it is in `docs/operating.md`, *Pinning a
frame*). It writes nothing to the database until a frame is explicitly saved.
It has no `--db`, so it always serves the real cache database. The page's text is 26 px, and
the two panels are the largest squares that fit side by side between the top bar and the
controls; they follow the window's size.

**Selection.** The page's top bar picks a review kind — all, stale pins, no links, few
links, loose groups, pins that fight their links; choosing one loads it, and "reload"
re-reads it (after `inv orb-solve`) — and `annotate.review_group`
lists those film frames in film order, each with its good links and note
(`GET /api/group?kind=`; an unknown kind is a 400). Stale pins are computed on each request
(below); the other kinds are the ones `orb_solve` gave, as current as its last run. Under
"all" a frame on both lists is listed once, as a stale pin. "hide
annotated" drops frames marked bad, and frames pinned since `orb_solve` last ran (a pin's
`updated_at` after the stage's `completed_at`). A pin the solve already took into account does
not count: the frame is still listed despite it, and every `pin_conflict` frame has one. A
stale pin never counts as annotated: saving it again takes it off the list. Navigation
(prev/next) moves within that group only. After a save or a mark the page re-reads the list and
moves to the first listed frame after this one in film order, so a pass over stale pins runs
front to back. The frame readout shows the frame number, good links and the review note.

**Stale pins.** A pin is absolute, and it was lined up by eye against the frame before it as
the tool showed it then (that frame's film placement, pin included: `prior_final`). Each save
records that placement (`authored_prior_*`). `annotate.stale_pins` lists a pin as stale when
the frame before it is now a different frame (one was added or removed), or has moved more than
`ANNOTATE_STALE_PIN_PX` (2) canvas px since: `annotate.placement_shift_px` takes the largest of
the centre's move, a rotation's sweep, and a zoom change's stretch, at half a canvas from the
centre. Re-pinning a frame therefore puts the next frame on the list at once if it was pinned
against the old placement, and a re-solve that moves an unpinned frame does the same for a
pinned frame after it. Pins saved before the record existed are stale when the frame before
them was re-pinned after them, or when they predate the ORB solve (no `authored_position_*`
stamp: lined up against `register`); an older pin whose unpinned frame-before moved in a
re-solve is not caught.

**Two panels**, both built from the current frame and its predecessor:

- **left — overlay**: the predecessor (`prior.png`, red channel) at its own
  **saved-effective** position (its stored pin applied through
  `effective_geometry`'s pin path if it has one, else the film's own
  placement: always the most current
  known position, so fixing a run in order does not compound the very
  discontinuity being removed, and this panel does **not** change while the
  current frame's edit state is adjusted) and the current frame
  (`current.png`, green channel) at its **candidate** position, composited
  by the browser (canvas `globalCompositeOperation: "lighter"`, reproducing
  the same red+green sum the export's overlay images use).
- **right — predicted limb**: the same candidate `current.png`, with a blue
  outline of the predicted oblate limb (`geometry.limb_ellipse_points`, the
  same function `notebook-spice`'s overlay uses, kept in `geometry.py` rather
  than `analysis.notebook_helpers` so there is one implementation, not two)
  drawn on top, placed exactly as `export.place_on_canvas` would
  place real pixels (`export.rotate_relative`, extracted from
  `place_on_canvas`'s own rotation math for this reason, proven to agree
  with it by `test_rotate_relative_agrees_with_a_real_placement`).

**Both the green image and the blue ellipse move together, live, as the
edit state changes** — arrow keys translate, Shift+←/→ rotates,
Shift+↑/↓ scales. Every settled edit re-fetches both from the backend:
`GET /api/frame/<id>/ellipse?canvas_drow=...` (pure arithmetic —
`annotate.effective_geometry` + `annotate.ellipse_canvas_points` evaluated
at the in-progress, not-yet-saved edit state, no image I/O) and
`GET /api/frame/<id>/current.png?canvas_drow=...`, which re-renders the
real image through `annotate.effective_geometry` and the same
`annotate_server.canvas_u8` renderer (the export's placement and rescale) — not a client-side
approximation of the effect of a correction, so there is no risk of a
hand-derived canvas rotation ending up backwards with no way to catch it.
The frontend coalesces rapid edits (a held-down arrow key
repeats far faster than a round trip) into at most one in-flight request
pair at a time — a key press while a request is outstanding marks the
latest edit state dirty rather than firing another request, so the backend
never accumulates a backlog of stale, already-superseded renders. Source
images are cached in-process by product_id (`annotate_server._load_image_cached`)
since a session re-requests the same handful of frames' pixels repeatedly.

**Auto-register** sends the in-progress translation to
`POST /api/frame/<id>/auto-register`, which refines it against the
predecessor's content within `REGISTER_ANNOTATE_SEARCH_RADIUS_PX` (8 canvas
px) of that seed — `register.constrained_shift`, a single-peak,
radius-bounded search over the phase-correlation surface
(`correlation_surface`, `_subpixel`, with `agreement` as the confidence): a
window this small has one basin, and the human has already placed it roughly
right. Rotation/scale are not auto-refined.

**Mark bad.** "mark bad & next" (key `b`) records the frame in
`data/inputs/marked_bad.json` (`MARKED_BAD_JSON`; `POST /api/frame/<id>/bad` with
`{"bad": true|false}`) and moves on; on a frame already marked it clears the mark instead. A
mark holds the frame number, image time, camera, filter, review kind and when it was made. The
file is checked in, rewritten whole and swapped in by rename, and is not a table, so a database
reset cannot lose it. `qc` reads the file and flags every marked frame bad, so after
`inv mark-dirty qc` the frame leaves the film and `orb_matches` re-matches the frames whose pairs
now span the gap, and every frame whose kept keypoints change when `orb_blemishes` rebuilds its
map over the new frame list (in practice most of the film, so an expensive re-run). A mark takes effect only
then: until QC re-runs, a marked frame stays in the film and in the review, hidden by "hide
annotated". Once a frame has left the film the tool cannot open it, so it cannot clear the mark;
edit `marked_bad.json` by hand instead. A mark's frame number is the one it had when marked. A frame can be both pinned and
marked.

**`register_override` stores a pin** (`docs/code-structure.md`, *Geometry model*):

| column | meaning |
|---|---|
| `pin_center_row`/`pin_center_col` | REAL NOT NULL. **Absolute** centre, source px: the source pixel placed at the canvas centre, whatever the base and position layers say beneath it |
| `rotation_delta_deg` | REAL NOT NULL. **Added to** the base `rotation_deg` |
| `scale_factor` | REAL NOT NULL. **Multiplies** the base `zoom` |
| `auto_refined` | whether auto-register ran before this save |
| `e_at_flag`/`delta_e_at_flag`/`attribution_at_flag` | the retired `register_jump`'s numbers at save time; NULL on newer pins |
| `authored_base_zoom`, `authored_base_rotation_deg`, `authored_base_center_row`, `authored_base_center_col` | stamps: the `saturn_centered_scaled` row it was authored against |
| `authored_register_drow`, `authored_register_dcol` | stamps: the retired `register` stage's `drow/dcol` (source px) it was authored against; NULL on newer pins |
| `updated_at` | ISO timestamp |
| `authored_rotation_fix_deg`, `authored_position_drow`, `authored_position_dcol` | stamps: the rotation correction and `orb_solve` `drow/dcol` (source px) it was authored against. Appended in place (`db.ensure_columns`), so NULL on pins saved before |
| `authored_prior_product_id` (TEXT), `authored_prior_zoom`, `authored_prior_rotation_deg`, `authored_prior_center_row`, `authored_prior_center_col` | the frame before it as the tool showed it at save time: its product id and film placement (pin included), for the stale-pin check. Appended in place; NULL on pins saved before, and on the first frame. A backup file without them imports as NULL |

The stamps are read **raw** from `saturn_centered_scaled`, `rotation_fix` and
`orb_solve` (`annotate.authored_stamps`, NULLs included). They are an audit trail, and they
drive the review list.

**The tool still edits in deltas** — a canvas translation at the displayed zoom
plus rotation and scale deltas — on top of the frame composed `upto="position"`
(`annotate.frame_context`: base, rotation fix and ORB position, so the rotation
shown carries the correction), and converts at the edges:

- **Save** (`POST /api/frame/<id>/save`) receives the delta, as it always has;
  `annotate.save_from_delta` turns it into a pin against the geometry the tool is
  displaying (`placement.pin_from_delta` of `export.preview_transform(current)`:
  `pin = centre + canvas_d / zoom`, NULL zoom read as 1) and upserts the full row
  with the stamps. The stored rotation delta is relative to the base: the
  frame's rotation correction plus the edit, so a save with no rotation edit keeps
  exactly the rotation shown (a total within `PIN_ROTATION_TOL_DEG` of 0 on a
  corrected frame reads as "not set" and keeps the correction). A save always replaces the row rather than composing with it
  (the frontend tracks the total correction). The response is the stored row
  plus the `edit_state` it converts back to (the frontend does not read it). A
  frame not in the film's frame list gets a 404.
- **Edit state** (`annotate_server._edit_state(override, ctx)`) turns a
  stored pin back into the delta the frontend edits, against the same displayed
  geometry (`placement.delta_from_pin`: `canvas_d = (pin − centre) * zoom`; a
  set rotation less the correction, else 0) — the exact inverse of the save. If
  the ORB position has moved under a pinned frame since the save, the delta shown
  is whatever now places the frame at its pin.
- **Readers of a stored row's placement** — `prior.png` and auto-register's prior
  frame — take the film's own composed geometry, `frame_context(...)["prior_final"]`
  (`FrameSequence.row(upto="override")`).

`export.effective_geometry(base_row, override_row)` is a thin wrapper over
`placement.compose`: given a pin-form row it reads the pin with
`placement.pin_from_row` (the same read `FrameSequence` does); given the tool's
candidate delta it builds a `Pin` with `placement.pin_from_delta`; either way the
pin is applied by `compose`, so the tool's preview and the film share one formula.
It treats `base_row` as the base, which is the film's rule only for a
frame with no rotation correction, so the tool uses it for the candidate delta
(whose rotation is relative to what is shown) and not for stored pins. It lives in
`export.py` so the export never imports `annotate`, and `annotate.py` re-exports
it.

**`run_export` and the colour film apply the pins** through `FrameSequence`
(`upto="override"`). `orb_solve` sees them too: they are anchors of its fit. **`FrameSequence.override_review()`** lists, in film order,
`(product_id, reason)` for an override whose rotation delta is non-zero and
whose `authored_base_rotation_deg` differs from the current base rotation by
more than 1e-9, or whose scale factor is not 1 and whose `authored_base_zoom`
differs from the current base zoom by more than 1e-9 (a NULL stamp against a
recorded base counts as changed); and an override on a film frame with **no
base**, which the composer cannot apply. A pure translation pin never needs
review: it is absolute. The pin still applies either way — this is a list for a
human, not a refusal. It is written to every export's `override_review.txt` and
counted by `inv status`.

`annotate.ensure_schema`, which every write and the
tool's reads go through, checks the exact pin-form schema.

`register_override` is **not** derived/recomputable and is deliberately
absent from `reset-derived`'s table list — dropping it would destroy hand
correction effort. Its checked-in backup is `data/inputs/register_overrides.json`:
`inv export-overrides` writes **format 2** — each row's pin,
rotation/scale deltas and authored-against stamps, plus the `units`, the pipeline
config, the git head and, per frame, a read-only `context` snapshot (base
geometry, SPICE, CoG, frame number and predecessor) that is not read back. `inv import-overrides` upserts all or nothing,
format 2 only; any other format (format 1 was the old delta form) is refused.

The frontend is a single static page (`annotate_static/index.html` +
`app.js`, vanilla JS, no build step, no framework) talking to a local Flask
app (`annotate_server.py`; it and `tune_dwell_server.py` are the only modules
in this project that import Flask, so `annotate.py` stays Flask-free and
`pytest` can exercise the logic without a web layer).


## Grey dwell still tuning (`inv tune-dwell`)

A grey dwell still is looked at for seconds, so it is worth setting its look by
hand. `inv tune-dwell [--port N]` serves a local page at `http://127.0.0.1:5058/`
(`TUNE_DWELL_PORT`) for doing that, one still at a time, from a fixed menu. It
runs `ingest` first (it reads only the pickles and `image_metadata`) and opens
the database read-only.

**The look** (`tone.py`) is a black point, a white point and one **global**
curve. Every pixel goes through the same curve, so what was brighter in the
frame stays brighter everywhere on screen. There are no local edits and no
reseau refill (the archive's own reseau repair is kept as it is):

```
x = clip((DN − black) / (white − black), 0, 1)      y = curve(x)      out = rint(255·y)
```

Every curve rises from (0, 0) to (1, 1), so its slope averages 1: a curve's slope
is where its contrast goes, and spending contrast on one part of the range takes
it from the rest. Each curve is exactly linear at its neutral values:

| curve | parameters (neutral, range) | shape |
|---|---|---|
| `linear` | — | `y = x` |
| `power` | `g` (1, 0.2–5) | `y = x^g`; `g < 1` lifts the shadows |
| `s_curve` | `centre` (0.5, 0–1), `strength` (0, 0–20) | a logistic of `strength·(x − centre)`, rescaled to run 0→1; steepest at `centre` |
| `bump` | `centre` (0.5, 0–1), `width` (0.12, 0.02–0.5), `amount` (0, −0.9–10) | slope `1 + amount·exp(−(x−centre)²/2width²)`, integrated (erf) and rescaled: extra contrast at `centre` (or less, for a negative amount), never a flat or falling stretch |
| `hist_blend` | `amount` (0, 0–1) | `(1 − amount)·x + amount·F(x)`, `F` the counted pixels' cumulative fraction strictly between the points (mid-rank, anchored at 0 and 1): global histogram equalisation, blended back toward linear |

**Counted pixels.** The histograms and `F` use the frame minus the 20 px border
the 1%/99% points also ignore, without missing data (at or below the −40 DN
pedestal floor) or saturation (`TONE_SATURATED_DN`, 32767), neither of which is
scene brightness. Rendering clips missing data to black and saturation to
white. Equal DN always map to one output level.

**Points** are whole DN; untuned, a still uses the film's own 1%/99%
(`stretch.percentile_thresholds`, which may be fractional) with the `linear`
curve — the same picture the page shows as the original.

**The tuning file**, `data/inputs/dwell_grey_tuning.json`
(`DWELL_GREY_TUNING_JSON`), is checked in and
holds the look and nothing else. Its `stills` list is the **menu** — the 38 grey
stills picked by hand from the dwell candidates, in capture order — one line
each: `product_id`, an optional `note`, and, once tuned, `curve`, `black`,
`white` and `params`. An untuned still has only its id (and note). It holds no
selection: whether a still plays is the play list's business alone. Loading
refuses an unknown curve or key, a missing or out-of-range parameter, a
fractional or unordered point, or a still listed twice. `tone.slug` names a
look in file names and `frames.csv`: `default` when untuned, else
`<curve>-<first 8 hex of the settings' SHA-1>`, independent of key order.

**The page** shows the still twice, side by side: on the left the original
(linear 1%/99%, fixed), on the right the tuned version, which starts equal to
it. Under them are the controls (curve, its parameters as sliders with their values,
black and white), a hover readout of row, column and DN, and two histograms:
*before*, in DN, with the black and white points and the curve drawn over it,
and *after*, the 256 output levels. Keys: A/Z and S/X move the black and white
point by one output grey level, `(white − black) / 255` DN rounded to a whole DN
and at least 1 (Shift ×10); Space blinks the right pane between tuned and
original; 1 toggles 1:1 pixels with the panes scrolled together; L toggles log
counts; ←/→ go to the previous/next still (asking first if there are unsaved
changes); Ctrl+S saves. "1%/99%" puts the points back; "untuned" returns to the
untuned look. The menu marks each still ✓ tuned and ● selected.

The bar at the top shows `image <n> / <count>`. Ticking **show only
selected** narrows the menu, ←/→ and the count to the stills selected as saved
(not the unsaved state of the "selected" box); the still on screen stays in the
menu even if it is not one of them, and its count reads `–`, so deselecting it
does not pull it out from under you. The box refuses to tick while nothing is
selected.

**Save** (`tune_dwell.save`) stores the still's look in the tuning file and its
**selection** in `dwell_sequence.json`, re-reading both files first so a hand
edit made while the tool is open survives. Selecting inserts a plain
`{"product_id": ...}` entry before the first entry captured later (a colour
still dated by its reference channel), or re-enables the still's benched entry
if it has one; deselecting removes the still's grey entries. Colour stills and
every other entry are left as they are. The new play list is checked as the
exports check it (`dwell.validate`, every frame a candidate) before either file
is written; a problem is a 400 and nothing changes on disk. Both files are
written whole and swapped in by rename. The play list is written back in its
one-entry-per-line layout, which reproduces the checked-in file byte for byte; a
play list with a top-level key other than `description` and `sequence` is
refused rather than written back without it.

**The server does all the pixel work** through `tone.py`, so the page cannot
drift from the films: `/api/still/<id>/render.png` (the tuned still, PNG, at
source size), `/stats` (`tone.histograms`), `/dn.bin` (the raw frame as
little-endian float32, for the hover readout), all taking the look as query
parameters (`curve`, `black`, `white`, `p_<param>`; none means untuned), and
`POST /api/still/<id>/save` with `{"tone": {...} | null, "selected": bool}`. A
still not on the menu is a 404. Each still's frame and sorted counted pixels
are cached in memory, so a change re-renders in well under 0.1 s. The page
(`tune_dwell_static/`) only draws; `tune_dwell.py` holds the save logic
Flask-free.


## Dropout-band review (`inv band-review`)

**`inv band-review [--out DIR]`** measures every `is_used` frame for telemetry
dropout bands and renders both classes into
`output/horizontal_band/{has_band,no_band}/`, one panel per frame under the
export's own `p1/p99` stretch, with the detected rows outlined and the band
geometry captioned in both GEOMED rows and raw image lines. Filenames lead with
height and depth, so the directory sorts worst-first. Untracked, not a stage,
and it writes nothing back to the database or the labels file.

`no_band/` is capped (default 600) and holds the **near-misses** first — frames
carrying a band under the thresholds — then a seeded random sample of clean
frames. Reviewing the full negative class would be 14,000 frames and would find
nothing; the near-misses are where a false negative would be. `--all-frames`
renders everything.

Detection lives in `voyager_flyby.bands`. It works on the row-median profile
over the middle half of the columns, inside the frame footprint, against an
**absolute** threshold — a calibrated sky sits within a few DN of zero, and a
dropout is the only thing that can sit far below it. Taking the threshold
relative to the frame's own median instead is wrong, and wrong in a way that is
easy to reintroduce: on a frame where Saturn covers more than half the width the
median *is the planet*, so the healthy sky gets flagged.

**This is a candidate generator, not a classifier.** It misclassifies in both
directions, so the sort is done by hand, and its 3.0% prevalence figure is
provisional.


## Filter comparison (`inv filter-compare`)

`inv filter-compare` (`voyager_flyby.filter_compare`, not part of `export` and
not a pipeline stage) renders a six-pane grid video — BLUE/VIOLET/GREEN/CLEAR/
ORANGE/UV fixed to the same position every frame — at a coarse, whole-mission
spread of instants, each pane the nearest `is_used` frame of that filter, no
staleness cutoff, placed by its `saturn_centered_scaled` base alone, so without the ORB position,
the rotation fix or hand pins: each pane carries SPICE's own pointing error. It
exists to look at cross-filter brightness behaviour, not to watch motion. Each
pane is stretched by its own frame's `histogram_norm` percentiles, the same as
every other render, which can mask some of the absolute brightness difference
it exists to reveal.
