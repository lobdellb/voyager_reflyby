# Turn 44 — plan

## Shape: a task, not a stage

`inv dwell-runs` writes `output/dwell-runs/`, like `inv dwell-options`. It is
not a pipeline stage: nothing downstream reads it, it has no table, and it is
cheap to redo (109 sheets and a handful of composites, about a minute). If
colour stills later go into the film, the run and set rules move into the
export, which reads the same functions.

Dependencies: `ingest` (pickles, metadata) and `repair_mask` (the reseau
discs the refill uses). `spice_geometry` is read for the aim; the task runs no
stage that needs `--yes`.

## New module `src/voyager_flyby/dwell_runs.py`

- **`split_runs(frames)`**: the dwell candidates (`triage.dwell_ids()`), in
  time order, split wherever the camera changes or the gap to the previous
  candidate exceeds `config.DWELL_RUN_MAX_GAP_S` (15 min). Measured over the
  109 candidates the gaps are either ≤ 12.8 min or ≥ 16 min, so 15 min sits in
  the empty band.
- **`colour_sets(run)`**: walks a run in order and grows a set while the
  next frame (a) is within `COLOUR_MAX_DT_S` (20 min) of the set's first
  frame, (b) is aimed within `config.DWELL_COLOUR_MAX_AIM_PX` (250 source px) of
  it, by the shift of Saturn's predicted position (`spice_geometry`
  `saturn_row/col`), and (c) does not repeat a colour filter already in the
  set. CLEAR and CH4 frames neither join nor break a set. A set becomes a
  still when it has GREEN or ORANGE and BLUE or VIOLET, the same rule as a
  film colour group.
- **`compose_still(set, load, masks)`**: places every channel on the colour
  canvas (`COLOUR_CANVAS_PX`, zoom = canvas / 1000), offset by its aim shift
  relative to the set's reference channel (GREEN, else ORANGE); refines each
  shift by the film's phase correlation (`colour.shift_onto`, ±25 px); drops a
  channel whose sky is not flat (`colour.sky_spread`, the film's rule); repairs
  reseau spots from the other channels (`colour.refill`); and tones with
  `colour.to_rgb` at `COLOUR_SATURATION`, with the film's fallbacks for a
  missing green or red. No caption: these are for review.
- `colour.placed` is split so its source-to-canvas body (`place_source`, and
  `place_mask` for the repair mask) can take an explicit centre. The film's
  call path is unchanged.

## Output

```
output/dwell-runs/
  index.csv
  run_01_1980-11-05_2302_NA_1frame/
    01_2302_BLUE_C3473306.png          five-stretch sheet
  ...
  run_NN_1980-11-13_1519-1542_WA_5frames/
    01_1519_CLEAR_C3496331.png
    ...
    colour_1_1519-1542_VGOB.png        1000 px colour still
```

Run directories are numbered in time order. Inside a run, frames are numbered
in capture order; colour stills are named `colour_<k>_<first>-<last>_<filters>`
and sort after the frames. `index.csv` has one row per file: run, file, kind,
product ids, filters, times, and for colour stills each channel's measured
correction to the aim shift (or `refused`) and any dropped channel. Each run
writes to a fresh `run_*` tree; the task removes only the `run_*` directories
and `index.csv` it wrote before.

## Tests

`tests/test_dwell_runs.py`: runs split on gap and on camera; sets break on a
repeated filter, on aim and on span, and ignore CLEAR/CH4; a set without blue
or without a reference is not a still; file names sort chronologically; and a
synthetic three-channel set placed with known aim offsets composes onto the
same pixels (rendered check, not just the record).

## Docs

`SPEC.md`: the task, its rules and output. `KNOWN_ISSUES.md`: the still's
channels are aligned by translation only (no twist or scale change, both small
within a set), and rely on SPICE pointing to within the ±25 px phase
correlation.

## Build notes (what changed from the plan)

- **Alignment is ECC, not phase correlation.** With the pointing prior and the film's
  `colour.shift_onto`, almost every channel was refused (low response, or more than 25 px)
  and the first stills had 20–40 px colour fringes along every limb. OpenCV ORB matching
  between channels found too few features on these smooth limb and terminator views and fit
  nonsense. ECC (`cv2.findTransformECC`, translation, coarse to fine) converged on the sets
  with structure, with corrections of 2–56 px at cc ≥ 0.99. Where it fails it returns low
  cc and wild shifts. Acceptance is cc ≥ `DWELL_COLOUR_MIN_ECC` (0.94) and correction ≤
  `DWELL_COLOUR_MAX_CORRECTION_PX` (60). A channel that fails is left out, and a set that
  drops below two channels or loses its blue is skipped. `KI-77`.
- **Valid masks move with their channel.** Without that, a 42 px correction left the edge
  padding as a coloured strip (run 13).
- **Verified:** the rendered test makes a grey synthetic scene with deliberate pointing
  errors and expects a grey still. It gives a p99 channel spread of 0 aligned and 255
  uncorrected, and it fails on a flipped correction sign. The film's frames are
  byte-identical after the `place_source`/`place_mask` split (13 frames compared against
  the turn-43 preview). 677 tests pass.
- **Result:** 27 runs, 109 frames, 11 colour stills, 6 sets skipped.
