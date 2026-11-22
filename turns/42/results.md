# Turn 42 results

Built by Claude on 2026-11-21 to `turns/42/plan.md`, which Bryce approved as written. That
settled the plan's three questions as recommended:
- the retired code goes under `retired/turn42/`;
- `chained` is removed;
- `inv export-colour` refuses stale inputs rather than running stages.

Nothing is committed.

**The colour film:** `output/export_colour_20261121_191723/video.mp4` (1000 px), with
`video_small.mp4` (540 px) beside it. It runs 2,224 frames, 3:42 at 10 fps.

## Phase 0: baselines

- **Geometry:** `inv geometry-snapshot --tag pre_turn42`, 8,775 film frames.
- **Tests:** 785 passed (34 deselected).
- **Pipeline:** `inv status` reported no config or stamp mismatches.
- **Has placement moved since the scratch colour run (2026-11-19)?** No. The last pin was saved
  2026-11-18 03:04 UTC and `orb_solve` last completed at 03:17 UTC. So pixel identity was
  expected.

## Phase 1: retirement

**Moved to `retired/turn42/`, at their original paths:**
- the `register` and `register_jump` stages;
- `jump_triage.py`;
- `src/orb_trial/` and `src/frame_checks/`;
- `src/voyager_flyby/experiments/` and `tests/experiments/`;
- `notebook_orb_trial.py` and `notebook_centering.py`;
- the trials' and stages' tests, including the five stage tests split out of
  `tests/test_register.py` (now `retired/turn42/tests/test_register_stage.py`).

That is 7,840 lines of code and 2,432 of tests.

**Removed from the rest of the code:**
- **Tasks:** 34 `inv` tasks.
- **Config:** 22 keys (`REGISTER_JUMP_*`, `ATTRIBUTION_EVAL_SAMPLE_N`, the `SYNTH_*` keys, and the
  two Saturn radii only the synthetic renderer read).
- **Placement:** `FrameSequence.load(source=...)` and `load_register`.
- **Export:** `export.select_frames`.
- **Pipeline:** `chained` and its test.
- **Packaging:** the two packages in `pyproject.toml`.

**Kept:**
- `register.py`, its notes and its correlator tests, for auto-register.
- The legacy delta-to-pin override migration. It still reads the `register` table, which stays
  in the database, frozen, as do the `register_jump` and `register_override` tables.

**Checks:**
- `inv geometry-diff pre_turn42 post_retire --expect-none`: **no differences** on any frame or
  layer.
- `inv status`: no config or stamp mismatches, so no stage was dirtied.
- **The annotation tool, live.** Started with `inv annotate-jumps`, it served the review group (48
  frames). On `C3444303_GEOMED` it served the frame info, `current.png` and `prior.png`, and
  auto-register returned ok with agreement 0.963.
- **Tests:** 785 → 640 kept, of which about 65 were rewritten from `register` onto the ORB layers
  (`test_placement`, `test_freshness`, `test_export`, `test_annotate*`, `test_configscan`), plus
  15 new = **655 passed**.
- **`inv run-all`** no longer runs the 46-minute `register` stage.

**Small behaviour changes:**
- A pin saved now records NULL for the `register` stamps and for `register_jump`'s three numbers.
  The migration still records `register` stamps, since the table it converts sits on `register`.
- The overrides backup's per-frame `context` no longer carries `register` or jump numbers.
- `filter_compare` still folds the now-frozen `register` table (`KI-57` updated).

## Phase 2: the colour film in the pipeline

**New code:**

| File | Lines |
|---|---|
| `saturn_mask.py` | 46 |
| `colour.py` | 482 |
| `export_colour.py` | 312 |
| `stages/repair_mask.py` | 205 |

That is 1,045 lines against the prototype's 617. The order of operations is the same; the extra
length is the 100-column formatting, docstrings, and the two small functions pulled out to be
testable (`colour.clear_candidates`, `export_colour.dwell_index`).

The one change to existing export code is the shared `export.encode` helper.

**Config:**
- 28 new keys: `REPAIR_*`, `COLOUR_*`, `CLEAR_FILL_*`.
- `EXPORT_FRAMERATE` changed from 30 to 10, for both films.

**`repair_mask` stage:**
- **Run time:** 1m38s, not gated.
- **Masks:** 201 reseau marks per camera; 11 blemishes on the wide angle and 12 on the narrow.
  31,168 and 31,305 px masked, **identical** to the prototype's `WIDE.npy` and `NARROW.npy`.

**Tests:** 15 new (`tests/test_colour.py`, `tests/test_repair_mask.py`; see `SPEC.md` *Testing*).
One finding from writing them: `refill` has an error of about 2% of the scene's range where the
texture is strong, from its regularisation. In the real data the archive's repaint sits inside
the mask disc, which the tests now mirror.

## Phase 3: against the prototype

**The full run:** `inv export-colour`, then `--resume` after the fix below.
- The colour pass took about 33 min, at 1.1 s per group.
- 1,764 groups: 1,737 ok, 25 skipped because their frames barely overlap (the same 25 as the
  prototype), and 2 with no reference channel.

| Check | Result |
|---|---|
| Colour frames vs `color_reseau/enhanced/` | 1,736 each; **1,735 identical**, 1 differs (below) |
| CLEAR frames vs `color_clear/frames/` | 338 each; **338 identical**. 341 chosen and 3 skipped for sky spread, as in the prototype |
| Masks | identical |
| Spot diagnostics (`studies/.../disc_spots.py`) | 1,297 spots shared. The only differences are on the one differing frame |
| Frame list | 1,736 colour + 338 CLEAR + 150 dwell = 2,224 |
| Dwell splice | 5 stills × 30 frames, between the colour frames of Nov 11 20:12 and Nov 15 16:16 UT. All else in time order |
| Video | 1000×1000, 2,224 frames, 10 fps, 222.4 s. Frames from the video differ from their PNGs by a mean of 0.07–0.55 grey levels (encoding) |

The spot counts are not comparable with the 86 measured on the natural frames: saturation 2.5
magnifies every colour difference, so the detector finds about 1,300 blobs on enhanced frames.

**The one differing frame, and a fix made during the build.** Group 1281's GREEN failed the sky
test. Its replacement was the next GREEN, which is group 1282's own anchor, so both groups make
frame `19801118_204211_C3512011`.
- **The prototype kept 1281's version.** Its resume check found the file 1281 had just written,
  so it skipped 1282.
- **The pipeline keeps 1282's version.** That is the frame's own group, built from its own
  nearest frames.
- **What the build first got wrong:** it counted the shared frame twice when planning the CLEAR
  fill, and built the sequence by listing the folder.
- **Fixed:** the frame now counts once, and the sequence comes from this run's groups and plan.
  The CLEAR frames were then re-rendered by resuming, and the numbers above are from the fixed
  code. `SPEC.md` *Colour film* records the rule.

**2000 px:**
- **Windows rendered** in-process with `COLOUR_CANVAS_PX = 2000`: Nov 11–15 (29 groups and the
  5 stills) and Oct 24–25 (21 groups, 2 CLEAR frames). Frames are 2000×2000, with captions and
  mask discs scaled.
- **Downscaled to 1000 px, against the full run** (mean absolute difference, captions excluded):
  - colour: median 0.41 grey levels, max 3.0 (resampling);
  - CLEAR: 0.07 and 0.11;
  - dwell stills: 0.
- **Not done:** a full 2000 px run (estimated at 2–2½ hours).

**The greyscale film still renders:**
- `inv export --name saturn_stabilized --limit 300 --no-overlay`: ok.
- `--since 1980-11-11 --until 1980-11-16`: ok. 170 sources and 150 dwell frames, which is 5
  stills × 3 s at 10 fps.

## Phase 4: studies and the prototype

- **`studies/`:** the flicker study, the coverage chart and the spot diagnostics, plus
  `studies/README.md`. Code only; their data stays in `scratch/`.
  - Their imports now point at `voyager_flyby.saturn_mask` and `voyager_flyby.colour`.
  - Every import resolves.
  - They are formatted and lint-clean.
  - `disc_spots.py` reads both the `color_` and `colour_` file names.
- **The prototype:** `compose.py`, `clear_fill.py`, `common.py`, `reseau_mask.py`,
  `merge_video.py` and `saturn_mask.py` moved to `retired/turn42/scratch/flicker/`.

## Found along the way

- **`.gitignore`'s `scratch/` matched at any depth**, so it would have hidden
  `retired/turn42/scratch/`. It is now `/scratch/`, which ignores exactly what it did before.
- **ruff linted `retired/`.** Moving packages out of `src/` changes their import sorting, and the
  retired tests lack helpers, so 73 findings would have blocked a commit. `pyproject.toml` now
  has `extend-exclude = ["retired"]` with `force-exclude = true`, so the hook skips it too.
- **The hook's ruff (0.8.4) and the venv's ruff (0.15) disagree** on long `assert` messages. That
  is new `KI-75`.
  - The hook reformatted `tests/test_freshness.py` and `tests/test_register.py`, so `inv lint`
    now reports "2 files would be reformatted".
  - They are left in the hook's style so a commit passes.
  - `pre-commit run --files <every changed file>` passes: large files, end of file, whitespace,
    ruff, ruff-format, and the full suite.
- **The system disk is tight.** `/` is 98 GB with about 4 GB free, and it filled once during the
  build, which failed a hook run and one export log.
  - pytest keeps its last three runs in `/tmp/pytest-of-lobdellb`, about 2 GB each because the
    suite writes real exports. I removed the two older ones.
  - Other large `/tmp` folders (`palmer-work`, `saturn-render`, `encke-*`) are not this project's
    and were left alone.
  - `output/` and `data/` are on the host share (38 GB free).

## Records

- **`SPEC.md`:**
  - **removed:** the *Frame-to-frame registration*, *Registration-jump ranking* and
    *Registration-jump triage* sections, the trials' paragraphs, the synthetic tools and the
    centring notebook;
  - **added:** *Repair mask* and *Colour film*;
  - **updated:** the stage, stamp and task tables, the layout (`studies/`, `retired/`), config
    counts, testing, the frame counts at 10 fps, and *Future work* 4 and 6.
- **`KNOWN_ISSUES.md`:**
  - **retired:** `KI-32` to `KI-35`, `KI-39` to `KI-42`, `KI-60` to `KI-62`;
  - **fixed:** `KI-52`;
  - **updated:** `KI-18`, `KI-46`, `KI-53`, `KI-57`, `KI-65`;
  - **new:** `KI-71` (moons), `KI-72` (per-group white), `KI-73` (`EDIT_MODE_ID` in the colour
    path), `KI-74` (camera-switch moves and stale pins), `KI-75` (ruff versions).
- **`AGENTS.md` / `CLAUDE.md`:** `studies/` added to the file layout.
