# Turn 42 (draft 2): colour film into the pipeline; retire the old registration and the trials; check in the studies

Status: approved and built on 2026-11-21 (plan: `turns/42/plan.md`; what was built and measured:
`turns/42/results.md`). Bryce's answers are under *Decisions*.

## Why

Colour is the direction for the film (turn 41). The colour film is currently made by scripts in
`scratch/flicker/color/`, which is gitignored, so the code isn't under version control and can't be
rebuilt from scratch. The registration code that turn 40 replaced still runs, is still tested, and
is still read.

Bryce's order of work:
1. Bring in what the film uses.
2. Finish the video.
3. Then reshape everything to be generic, and check that it reproduces from an empty cache.

So this turn installs things with **no more restructuring than installing needs**:
- no mission-profile config;
- no renaming ("saturn" stays);
- no general frame-sequence redesign.

## Decisions (Bryce, 2026-11-21)

- **The colour film is an export, not a stage.** This may be revisited in the generic reshape.
- **The annotation tool's auto-register button stays,** so `register.py` stays as a library for it.
- **Retire the register-era code:**
  - the `register` and `register_jump` stages;
  - jump triage;
  - `orb_trial` and `frame_checks`;
  - the synthetic-Saturn experiments;
  - `notebook_centering.py`.

  All of it goes to `retired/`.
- **The greyscale export keeps working.**
- **The colour film gets the dwell stills.** Bryce will soon revise which stills are used.
- **Moons stay as they are:** they show every filter's colour.
- **No position-jump work.** That includes `KI-70`. Bryce may re-pin instead.
- **No density knob.**
- **The flicker study, the spot diagnostics and the coverage chart** are kept and committed, in a
  versioned `studies/` folder.
- **No change to the camera switch dates or to the stale-pin check** (§4).
- **The colour film is rendered from the enhanced frames only,** at saturation 2.5. The `natural`
  frames are not rendered.
- **The colour canvas size is a choice:** 1000 px for now, 2000 px eventually.
- **`studies/` is added to `CLAUDE.md`'s file layout.** Done on 2026-11-21.

## 1. Retire what turn 40 replaced

Each item below moves to `retired/`, along with its tests, `inv` tasks, `pyproject.toml` package
entries and `SPEC.md` sections:

| What | Where it is now |
|---|---|
| `register` stage | `stages/register.py` |
| `register_jump` stage | `stages/register_jump.py` |
| Jump triage | `jump_triage.py`, `inv register-jump-triage`, the attribution-sample task |
| ORB/SIFT trial (turns 37–38) | `src/orb_trial/`, `notebook_orb_trial.py`, `inv orb-trial-*` |
| Frame checks (turn 39) | `src/frame_checks/` and its tasks |
| Synthetic-Saturn experiments (turns 25–29) | `src/voyager_flyby/experiments/`, `inv synth-*` |
| Centring notebook | `src/analysis/notebook_centering.py` and its task |
| The old placement path | `FrameSequence.load(source="register")` and the `export.select_frames` wrapper |

**`register.py` stays, whole.** The auto-register button uses it.
- Trimming it to what the button needs waits for the reshape.
- So do its notes (`REGISTER_METHODS.md`), its library tests, and the config keys it reads.
- Only the stage's tests are retired.

**Other knock-on changes:**
- **The annotation tool:**
  - `canvas_u8` moves from `jump_triage.py` into the tool. It's the same function, so the tool
    still draws frames exactly as the export does (`KI-33`).
  - It stops reading and showing `register_jump`'s numbers and the `register` table.
- **Config keys** read only by retired code are removed.
- **The database tables** `register` and `register_jump` are left in place, unread.
  - Pins keep their `authored_register_*` stamp columns.
  - The pins table keeps its name, `register_override`.
- **`KNOWN_ISSUES.md`:** entries that only concern retired code get status "retired, turn 42".
- **Cost:** `inv run-all` gets about 46 minutes shorter.

## 2. The colour film as a pipeline element

**What the film must be.** The same film as
`output/filter_study_20261118/color_reseau/video/color_clear_reseau_natural_10fps.mp4`, with two
differences: the colour frames are the `enhanced` ones (`color_reseau/enhanced/`), and the dwell
stills are added (§2c). So:
- 1,736 colour frames and 338 CLEAR gap frames, in time order, at 10 fps;
- every method and number as in `turns/41/build.md` §5–6 and the 2026-11-19 update to `KI-18`.

What changes is where the code lives and what it reads, not what it does.

### 2a. A new stage: `repair_mask`

This is what `reseau_mask.py` does today, made a stage so the masks rebuild from the archives:
- For each camera, find where the archive painted over the reseau marks and the camera's fixed
  blemishes.
- **Input:** two products per camera, named in config. They are the ones used today: WA
  `C3465900`, `C3478653`; NA `C3432745`, `C3561825`.
- **What it reads:** only the exactly-named RAW, CLEANED, RESLOC and GEOMA members, in memory.
- **Output:** a 1000×1000 mask per camera in `data/cache/repair_masks/`, plus a table of the discs
  (camera, kind, row, col, radius).
- **Depends on:** `ingest`, for the archive names.
- **Cost:** cheap, apart from streaming four archives.

### 2b. The colour export: `inv export-colour`

This is what `compose.py`, `clear_fill.py`, `common.py` and `merge_video.py` do today, as one
untracked export. It reads the current database, not a past render's `frames.csv`.

- **Grouping.** As today:
  - GREEN anchors a group, or ORANGE where there's no GREEN within 20 min;
  - the nearest ORANGE, GREEN, BLUE and VIOLET from the same camera within 20 min;
  - the channel fallbacks.
- **Bad frames.** As today: the sky-spread test, with the next-nearest frame of that filter as
  replacement.
- **Placement.** Each channel is placed by the film's own placement (`FrameSequence`, override
  level). It is then shifted onto the reference channel by phase correlation.
- **Spot repair.** Each channel's repair-mask discs are rebuilt from the other channels
  (`refill`), with the mask placed and shifted exactly like its channel.
- **Tone.** As today:
  - black from each channel's own sky;
  - a shared white at the 99.7th percentile;
  - gamma 0.6;
  - then each pixel's colour is pushed `COLOUR_SATURATION` times further from its own grey level.
    This is 2.5, the `enhanced` frames; 1.0 would give the `natural` ones.
- **Canvas size.** `COLOUR_CANVAS_PX` in config, 1000 for now. Everything in the render follows
  it, including the masks' placement and the dwell stills.
- **CLEAR fill.** As today:
  - gaps longer than 2.5× the local spacing and over 60 min;
  - CLEAR frames thinned to the colour pace, with exposures of 10 s and over left out;
  - CLEAR DN converted into colour DN;
  - the clipped crescent lifted to 0.9.
- **Sequence and encode.**
  - Colour frames, CLEAR frames and the dwell stills go in time order, at `EXPORT_FRAMERATE`, which
    becomes 10 for every recipe (decided in turn 41).
  - `sequence.csv` lists every frame.
  - `groups.csv` and `clear_frames.csv` record the groups, rejections, shifts and CLEAR choices, as
    the scratch run does.
- **Refusal.** Like `inv export`, it refuses when a stage it reads is stale.
- **Output:** `output/export_colour_<timestamp>/{images,video}/`.

### 2c. Dwell stills

The dwell stills are inserted as the greyscale export inserts them:
- **What:** the enabled entries of `data/inputs/dwell_sequence.json`. Today that's 5 stills at 3 s
  each, so 15 s, or 150 frames at 10 fps.
- **Where:** at the dwell point in time. The frame list already leaves out the frames inside the
  dwell window, so nothing in the colour sequence clashes with them.
- **How they're drawn:** as `export.render_dwell_canvas` draws them, in greyscale, with each
  still's own named stretch, scaled to `COLOUR_CANVAS_PX`.

Editing which stills are used stays an edit to `dwell_sequence.json`.

### 2d. Code and tests

**Code.** Roughly the scratch code's size (about 600 lines), in:
- `src/voyager_flyby/colour.py`: grouping, channels, refill, tone, CLEAR fill;
- `src/voyager_flyby/export_colour.py`: the run, the sequence, the dwell stills and the encode;
- `src/voyager_flyby/saturn_mask.py`;
- `stages/repair_mask.py`.

Partial-readout columns (`KI-27`) and the colour knobs go into `config.py` where they fit, with no
regrouping.

**Tests.**
- Refill recovers a patched channel from a clean one.
- The grouping and CLEAR-gap rules, on synthetic times.
- The tone curve's clip lift.
- The mask builder, on synthetic tie points.
- The dwell stills land at the right place in the sequence.

### 2e. How we'll know it worked

- **Frames.** A full `inv export-colour` produces the same colour and CLEAR frame list as the
  scratch run (1,736 + 338), with the same 25 skips, plus the 150 dwell frames at the dwell point.
  Unless placement has changed since 2026-11-19, the colour and CLEAR PNGs match
  `color_reseau/enhanced/` and `color_clear/frames/` pixel for pixel. Any difference is explained
  frame by frame.
- **Spot counts.** The spot diagnostics (§3) find the same off-colour spots in the new frames as in
  `color_reseau/enhanced/`.
- **The canvas setting works.** A few frames are rendered at 2000 px, to check that the setting is
  honoured everywhere. A full 2000 px run is not part of this turn.
- **Bryce watches the video.**

Once the pipeline version reproduces the scratch frames, the colour prototype (`compose.py`,
`clear_fill.py`, `common.py`, `reseau_mask.py`, `merge_video.py`) moves to
`retired/colour_prototype/`. It's committed as the record of where the pipeline code came from, but
it isn't read.

## 3. Studies, checked in

A new versioned folder, `studies/`, holds one-off investigations kept as a record. The pipeline
never imports it, and it has no tests.

**What goes in:**
- **`studies/flicker/`:** the flicker study:
  - `measure.py`, `analyze.py`;
  - `waterfall.py`;
  - `filter_videos.py`, `combo_scores.py`;
  - the RAW saturation probe (`pick_raw.py`, `extract_raw.py`, `clear_saturation.py`,
    `dep_saturation.py`);
  - `mask_demo.py`.
- **`studies/flicker/color/coverage.py`:** the coverage chart.
- **`studies/flicker/color/spots/`:** the spot diagnostics:
  - `find_spots.py`, `disc_spots.py`;
  - `channels.py`, `to_detector.py`;
  - `before_after.py`, `refill_debug.py`, `mask_overlay.py`.
- **`studies/README.md`:** one line per study, saying what question it asked and where the answer is
  written up (`turns/41/build.md`, `KI-18`).

**How they're moved:**
- **Code and notes only.** Their data and outputs stay in gitignored `scratch/`, and the scripts
  keep reading and writing there:
  - 132 MB of RAW extracts from the archives;
  - pickles, CSVs, PNGs.
- **Imports point at the pipeline's copies.** `saturn_mask` and the colour helpers come from
  `voyager_flyby`, so there are no duplicate copies to read. Paths that name a past render stay as
  they are, since they're part of the record.
- **They're formatted and lint-clean,** so the commit hooks pass and they're easier to read. Ruff
  finds 139 issues today, mostly long lines and several statements per line.
- **They may stop running** as the pipeline changes. That's accepted, as for `retired/`.

`SPEC.md`'s layout gains `studies/`. `CLAUDE.md`'s file layout already has it.

## 4. Recorded, not fixed: camera-switch moves and the stale-pin check

Moving `CAMERA_SWITCH_START` or `CAMERA_SWITCH_END` changes most frames' zoom slightly, because the
scale schedule is anchored at the switch dates. The stale-pin check counts a zoom change of the
previous frame as a move, so it would likely flag most pins, though the pins themselves would still
be right.

- **Not verified, not fixed.** Bryce may simply not move the switch.
- **The build adds a `KNOWN_ISSUES.md` entry** describing it, so it isn't lost.

## Out of scope

- mission-profile config;
- renaming;
- making the code generic;
- a reproduce-from-scratch run;
- moons;
- position jumps, including `KI-70`;
- a density knob;
- the stale-pin fix;
- colour for the NA crescent frames (Nov 19 – Dec 1);
- colour for approach frames between groups.

## Remaining questions

None. All of draft 2's questions are answered under *Decisions*.
