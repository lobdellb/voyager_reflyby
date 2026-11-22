# Turn 42 plan

Status: approved as written on 2026-11-21 (the three questions at the end took the
recommendations) and built; see `turns/42/results.md`.

The work is done in five phases. Each phase ends with `inv lint` and `inv test` passing. Nothing is
committed; Bryce commits.

## Phase 0: baselines

Taken before anything changes, so later phases can show they moved nothing they shouldn't:

1. **A geometry snapshot:** `inv geometry-snapshot --tag pre_turn42`. This is every film frame's
   composed placement.
2. **The test count,** and which test files it comes from.
3. **Has placement changed since the scratch colour run (2026-11-19, 16:49–17:23 local)?** Check
   the latest pin save in `register_override` and when `orb_solve` last completed. If either is
   later than the scratch run, the pixel comparison in Phase 3 expects differences, and they're
   listed frame by frame.

## Phase 1: retire the register-era code

### Moves

These move to `retired/turn42/`, keeping their original paths below it. For example,
`retired/turn42/src/voyager_flyby/stages/register.py`. See Q1. The moves are made with plain `mv`,
so nothing is staged.

| From | Notes |
|---|---|
| `src/voyager_flyby/stages/register.py`, `stages/register_jump.py` | the two stages |
| `src/voyager_flyby/jump_triage.py` | after `canvas_u8` is moved out (below) |
| `src/orb_trial/`, `src/frame_checks/` | whole packages |
| `src/voyager_flyby/experiments/` | the synthetic-Saturn experiments |
| `src/analysis/notebook_orb_trial.py`, `notebook_centering.py` | `notebook_orb_trial.py` also serves `notebook-sift-trial` |
| `tests/test_orb_trial.py`, `test_frame_checks.py`, `test_register_jump.py`, `test_jump_triage.py` | |
| `tests/test_register.py`: the stage tests only | `test_the_stage_runs_end_to_end`, `_clamps_a_large_offset`, `_is_resumable`, `_resumes_from_pipeline_state…`. The correlator tests stay, because the auto-register button uses the correlator. |

**`register.py` (the library) and `REGISTER_METHODS.md` stay**, for the auto-register button.

### Edits

- **`pipeline.py`:**
  - Drop `RegisterStage` and `RegisterJumpStage` from `registry()`.
  - `chained` loses its only users. See Q2.
- **`placement.py`:**
  - Remove `FrameSequence.load(source=...)` and the `register` position layer. The film's ORB
    path becomes the only one.
- **`export.py`:**
  - Remove the `select_frames` wrapper. Its only callers are being retired.
  - Remove the docstring references to `register`.
- **`annotate.py`:**
  - Drop the `register` and `register_jump` joins from the frame-info query: `register_agreement`,
    `jump_e`, `jump_delta_e`.
  - Keep `import register` for `auto_register`.
- **`annotate_server.py`:**
  - Move `canvas_u8` in from `jump_triage.py`, unchanged.
  - Drop the `register_jump` query, and anything in `app.js` that shows its numbers.
- **`tasks.py`:**
  - Remove these tasks:
    - `register`, `register-jump`, `backfill-register-state`;
    - `register-jump-triage`, `attribution-eval`;
    - the four `synth-*` tasks;
    - every `orb-trial-*` task, plus `orb-trial`, `sift-trial`, `orb-denoise-trial`,
      `sift-trial-inspect`, `compare-detectors`;
    - the frame-check family: `inlier-video`, `frame-checks-matches`, `rotation-check`,
      `miss-indicators`, `miss-gallery`, `miss-gallery-denoise`, `prep-video`,
      `register-vs-orb-video`, `frame-checks`, `orb-trial-inspect`;
    - `notebook-orb-trial`, `notebook-sift-trial`, `notebook-centering`.
  - Update `run-all`, `status` and `reset-derived` where they name `register` or `register_jump`.
- **`config.py`:** remove a key only if no kept module reads it, checked by grep.
  - This likely covers `REGISTER_JUMP_*`, `ATTRIBUTION_EVAL_SAMPLE_N`, and `REGISTER_*` keys read
    only by the stage.
  - Keys `register.py` reads stay.
- **`pyproject.toml`:** remove `src/orb_trial` and `src/frame_checks` from `packages`.
- **Tests that use `register` as their example are rewritten, not retired.**
  - Files: `test_freshness.py` (15 of 27 tests), `test_placement.py` (30 of 37),
    `test_export.py` (8), `test_annotate.py` (5), `test_annotate_server.py` (4),
    `test_pipeline.py` (2), `test_orb_align.py` (2).
  - Most use `register` as the stage with stamps, or `source="register"` as the position layer.
    They are moved onto `orb_features` (which has stamps) and the ORB layers, or onto a minimal
    fake stage.
  - A test whose only subject is retired behaviour retires with it.
  - This is the largest single piece of Phase 1.

### Checks

- **No placement moved:** `inv geometry-diff pre_turn42 <after> --expect-none`. Every film frame's
  placement is unchanged.
- **No stage was dirtied:** `inv status` shows no fingerprint changes. Only unread keys were
  removed, so no stage's derived config set changes.
- **The annotation tool still works:** `inv annotate-jumps` starts, serves a frame, and
  auto-register runs on it.
- **The test count:** report how it changes, and where the removed tests went.

## Phase 2: the colour film in the pipeline

### New modules

The code is ported from scratch, not rewritten: same functions, same order of operations, and the
constants move to config.

| File | Contents | From |
|---|---|---|
| `src/voyager_flyby/saturn_mask.py` | `saturn_mask` | `scratch/flicker/saturn_mask.py` |
| `src/voyager_flyby/colour.py` | see below | `common.py`, `compose.py`, `clear_fill.py` |
| `src/voyager_flyby/export_colour.py` | `run_colour_export`: plan, render, sequence, dwell, manifest, encode | `compose.py`/`clear_fill.py` main loops, `merge_video.py` |
| `src/voyager_flyby/stages/repair_mask.py` | `RepairMaskStage` and a pure `build_mask(...)` | `reseau_mask.py` |

`colour.py` holds:
- `edge_zeros`, `placed`, `placed_repair_mask`, `refill`;
- `subject_and_sky`, `sky_spread`;
- grouping and channel recipes, `to_rgb` (with saturation);
- CLEAR gap selection and tone.

### The `repair_mask` stage

- **Shape:**
  - A `WholeFilmStage` that depends on `ingest`.
  - `inputs_digest` covers the configured product ids and their archive names.
- **Reading the archives:** the archive reader streams each archive and reads only the
  exactly-named `_RAW.IMG`, `_CLEANED.IMG`, `_RESLOC.TAB` and `_GEOMA.TAB` members, in memory.
  Archive contents are untrusted.
- **`build_mask` is pure.** It takes the mark positions, the tie points and both products' blemish
  lists, and returns the discs. That's what the tests exercise.
- **Output:**
  - a `repair_mask` table: `camera, kind ('reseau'|'blemish'), row, col, radius`;
  - `data/cache/repair_masks/{NAC,WAC}.npy`: bool, 1000×1000.
- **Gated by `--yes` only if** streaming the four archives takes longer than about 5 minutes,
  measured during the build.

### The colour export: `inv export-colour`

Options: `--limit`, `--since`, `--until`, `--resume DIR`, `--allow-stale`, `--db`.

It follows `inv export`'s conventions:
- **Stale inputs:** it runs no stage and refuses stale inputs. It checks a new
  `RECIPE_STAGES["colour"]`, which is `saturn_stabilized`'s stages plus `repair_mask`.
- **Resuming:** `--resume` skips PNGs that already exist.
- **Output:**
  - `output/export_colour_<stamp>/images/image_NNNNN.png`;
  - `frames.csv` (the existing `FrameManifest`, with kinds `colour`, `clear` and `dwell`);
  - `groups.csv`, `clear_frames.csv`;
  - `video/video.mp4`.

The run has five steps:
1. **Plan the groups** from `FrameSequence` rows. Same rules as `compose.py`, but the film frame list
   comes from the database instead of a past render's `frames.csv`.
2. **Plan the CLEAR fill** from the groups' times, as `clear_fill.py` does, with CLEAR candidates
   from the same `FrameSequence`.
3. **Merge** both, by time, into one sequence.
4. **Render in sequence order.**
   - At the dwell point (`dwell_insertion_point`'s rule, applied to times), the enabled stills are
     drawn with `export.render_dwell_canvas`, resized to `COLOUR_CANVAS_PX`, and held for their
     `hold_seconds`.
   - The PNGs are copied for the hold, as the greyscale export does.
5. **Encode** at `EXPORT_FRAMERATE`, with `EXPORT_FFMPEG_ARGS`.
   - The encode block in `run_export` is pulled out into a small `encode(frames_dir, video)`
     helper that both exports call.
   - This is the only refactor of existing export code.

Captions, the CLEAR label and every pixel rule stay as in the scratch code.

### Config

**New keys:**

| Group | Keys |
|---|---|
| Canvas and look | `COLOUR_CANVAS_PX = 1000`, `COLOUR_SATURATION = 2.5`, `COLOUR_GAMMA = 0.6`, `COLOUR_WHITE_PERCENTILE = 99.7` |
| Grouping | `COLOUR_MAX_DT_S = 1200`, `COLOUR_B_PER_V = 1.45`, the two fallback weights (0.29; 0.775/0.225) |
| Bad frames | `COLOUR_SKY_SPREAD_FACTOR = 3`, `COLOUR_SKY_SPREAD_MIN = 0.05` |
| Overlap | `COLOUR_MIN_OVERLAP = 0.02` |
| Partial readout (`KI-27`) | `TRANSMITTED_COLS` per edit mode |
| Repair mask | `REPAIR_MASK_PRODUCTS` (WA `C3465900`, `C3478653`; NA `C3432745`, `C3561825`), `REPAIR_RESEAU_RADIUS_PX = 7`, `REPAIR_BLEMISH_RADIUS_PX = 6` |
| CLEAR fill | `CLEAR_FILL_GAP_FACTOR = 2.5`, `_MIN_GAP_MIN = 60`, `_NEIGHBOURS = 21`, `_TOP = 0.9`, `_KNEE = 0.5`, `_MAX_EXPOSURE_S = 10`, `_MAX_SKY_SPREAD = 0.1` |

**Changed:** `EXPORT_FRAMERATE` goes from 30 to 10. This also changes the greyscale film, as decided
in turn 41. Tests that assume 30 fps (dwell frame counts) are updated.

### New tests (`tests/test_colour.py`, `tests/test_repair_mask.py`)

| Area | What the test checks |
|---|---|
| Refill | A channel that is a linear function of another, with a hole cut in it, is recovered inside the hole, and pixels outside the patch are untouched exactly. |
| Refill, no clean source | Where every channel is patched at the same place, the result keeps the archive's data. |
| Grouping | GREEN anchors a group; ORANGE anchors only where there's no GREEN within `MAX_DT`; channels come from the nearest frame of the same camera; fallbacks are used when a filter is missing. |
| CLEAR gaps | Only gaps over the factor and minimum are filled; the fill is thinned to the local spacing; long exposures are left out. |
| Tone | The clipped plateau lands at `TOP`; values below the knee don't move; saturation 1.0 is the identity; grey stays grey at 2.5. |
| Edge zeros | Zeros inside dark sky are not counted as padding. |
| `build_mask` | Synthetic marks and tie points give discs at the expected GEOMED pixels; a blemish seen in only one product is dropped. |
| Sequence | Colour and CLEAR frames merge by time; the dwell stills land at the dwell point with 10 fps hold counts; the manifest kinds are right. |

## Phase 3: verify against the scratch run

- **Full render:** `inv repair-mask`, then a full `inv export-colour`.
- **Pixel comparison.** A scratch script maps each new PNG to the scratch PNG for the same product
  id, through `frames.csv` (scratch names carry the time and product id). It compares:
  - colour frames against `color_reseau/enhanced/`;
  - CLEAR frames against `color_clear/frames/`.

  It reports:
  - identical, differing and missing counts;
  - for each differing frame, the largest difference and whether its placement changed (from
    Phase 0).
- **Masks:** the new masks are compared with `scratch/flicker/color/reseau/{WIDE,NARROW}.npy`.
  They should be identical.
- **Frame counts:** 1,736 colour, 338 CLEAR, 150 dwell, and the same 25 skips.
- **Spots:** `disc_spots.py` is run on both frame sets and should find the same spots.
- **2000 px:** a handful of frames, including a dwell still, rendered in-process with
  `COLOUR_CANVAS_PX = 2000`. The check is that everything scales, including the masks, captions
  and the dwell still.
- **The greyscale film still renders:** `inv export --name saturn_stabilized --limit 300`, plus one
  window that straddles the dwell period.
- **For Bryce:** the full video, plus a 540 px copy for the phone, sent as before.

## Phase 4: studies and the prototype

**Into `studies/`, code only:**
- `studies/flicker/`: `measure.py`, `analyze.py`, `waterfall.py`, `filter_videos.py`,
  `combo_scores.py`, `pick_raw.py`, `extract_raw.py`, `clear_saturation.py`, `dep_saturation.py`,
  `mask_demo.py`;
- `studies/flicker/color/coverage.py`;
- `studies/flicker/color/spots/*.py`;
- `studies/README.md`.

**How they're moved:**
- **Imports:**
  - `saturn_mask` comes from `voyager_flyby.saturn_mask`;
  - the spot scripts' `common.placed/refill/reseau` come from `voyager_flyby.colour`.
- **Data paths still point into `scratch/`,** because the data stays there.
- **Lint:** `ruff format` and `ruff check --fix`, then the remaining issues are fixed by hand. These
  are mostly long lines, several statements per line, and missing `strict=` on `zip`.
- **One test run:** each script is run once if it's cheap, or at least imported, to catch broken
  imports.

**The prototype goes to `retired/turn42/scratch/flicker/color/`:** `compose.py`, `clear_fill.py`,
`common.py`, `reseau_mask.py`, `merge_video.py`. This happens only after Phase 3 passes.

## Phase 5: records

- **`SPEC.md`:**
  - **Remove:**
    - the *Frame-to-frame registration*, *Registration-jump ranking* and *Registration-jump triage*
      sections;
    - the trial paragraphs.
  - **Update:**
    - the stage, task and stamp tables;
    - the sub-package layout, adding `studies/` and the new modules;
    - `chained`, depending on Q2;
    - *Future work* item 4.
  - **Add:**
    - a *Repair mask* stage section;
    - a *Colour export* section under *Export & compilation*;
    - the 10 fps change.
- **`KNOWN_ISSUES.md`:**
  - **`KI-18`:** the repair now runs in the colour export; the CLEAR frames keep the archive's
    repairs.
  - **Retired issues:** entries only about the retired code get status "retired, turn 42".
  - **New entries:**
    - **Moons:** they show every filter's colour, which is accepted.
    - **Per-group white point:** colour brightness can breathe from group to group.
    - **`KI-28`'s mislabelled partial-readout frames** are not handled in the colour path.
    - **Moving the camera switch** would likely flag most pins as stale (unverified, not fixed).
- **`turns/42/results.md`:** what was measured in Phases 1 and 3.
- **Memory:** updated to say colour is in the pipeline.

## Questions for Bryce

1. **The layout of `retired/`.** I haven't looked inside it (per `CLAUDE.md`). I'd put this turn's
   moves under `retired/turn42/`, keeping their original paths. If `retired/` already has a
   convention, which is it?
2. **`chained`.** Only `register` and `register_jump` are `chained` stages, so once they go, that
   part of `pipeline.py` and its tests has no users.
   - *Recommendation: remove it.* It's a few lines plus tests, and there's less to read.
   - Or keep it for a future chained stage.
3. **Should `inv export-colour` run its stages first?** I've followed `inv export`, which runs no
   stage and refuses stale inputs, telling you what to run. But `CLAUDE.md` asks tasks to run their
   dependencies.
   - *Recommendation: same as `inv export`.* A render shouldn't silently start an 80-minute stage.
