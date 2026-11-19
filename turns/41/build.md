# Turn 41: the flicker study and colour composites

Status: exploration, not a build. Written by Claude on 2026-11-18 as a record of the work done
after turn 40. **No pipeline code, schema, config or task changed**, so `SPEC.md` and
`KNOWN_ISSUES.md` are untouched. All new code is in `scratch/flicker/` and all output is in
`output/filter_study_20261118/`. Both are gitignored.

## Where turn 40 left off

Turn 40 put ORB alignment and the rotation fix into the pipeline. After it, Bryce re-pinned the
stale and mis-pinned frames with the annotation tool, ran `orb-solve`, and rendered
`output/export_saturn_stabilized_20261118_031919` (the "Nov 18 render"). He judged the alignment good
enough. That left two complaints about the film: **it flickers**, and **its brightness is badly
handled**. This turn looked into both, and ended by making colour composites instead.

## 1. What causes the flicker

Per-frame statistics of the Nov 18 render's PNGs (`measure.py`, `analyze.py`, `waterfall.py`):

- **The flicker comes from changing filters, and it is in the midtones.** The stretch pins the top
  end (p95 ≈ 250/255 for every filter), but the median of Saturn's pixels changes by filter.
  - The approach has a CLEAR pop about once a second.
  - Before the dwell, the filters fan out: VIOLET > BLUE > GREEN > ORANGE, 30–40 grey levels apart.
  - On the departure, GREEN drifts up to about 70 levels darker than the rest.
- **A per-filter gain cannot fix it**, because the differences are in the shape of each frame's
  brightness distribution, not in its overall scale.

Histogram waterfalls (all pixels, lit pixels, and one per filter) and the median/p95 dot charts are in
`output/filter_study_20261118/`.

## 2. Filter subsets: does any set avoid flickering?

`filter_videos.py` re-encodes the existing PNGs as subsets: `no_clear.mp4`, `only_<F>.mp4`, and 25
combinations (`combos/`: pairs, then four-filter sets, then triples). `combo_scores.py` scores each
combination by the median step in lit-pixel brightness between consecutive frames, per phase.

- The scores say **no set is clean across the whole film**. Compatibility changes by phase.
  - Approach: GREEN, ORANGE and UV agree with each other.
  - Before the dwell: only GREEN and ORANGE agree.
  - Departure: BLUE, UV and VIOLET agree.
- **Bryce's verdict from watching:** GREEN+ORANGE was the only combination that didn't flicker, and
  even it flickered a little. `no_clear.mp4` still flickered.
- The frame-rate trials (`combos_small_fps/`) led to a decision: **10 fps from now on.**

## 3. Is CLEAR saturated?

The question was whether CLEAR's washed-out look comes from the sensor or from our stretch.
`clear_saturation.py` read 161 `_RAW` products (`raw/`: CLEAR frames and their nearest non-CLEAR
neighbours, sampled from archives 6101, 6104, 6107, 6112 and 6116). In RAW, DN 255 is the top of the
ADC.

| Phase | Filter | Exposure | Share of Saturn at DN 255 |
|---|---|---|---|
| Approach Aug–Sep | CLEAR | 5.76 s | up to 15% |
| Approach Oct | CLEAR | 5.76 s | up to 26% |
| Late approach Nov | CLEAR | 2.88 s | up to 73% |
| Encounter (wide-angle) | CLEAR | 0.24 s | up to 5% |
| Departure (wide-angle) | CLEAR | 2.88 s | up to 3% |
| Every phase sampled | ORANGE, GREEN, BLUE, VIOLET, UV | | ≤ 0.1% (isolated pixels) |

- **CLEAR really is saturated by the sensor.** The highlights cannot be recovered.
- **The colour filters are not saturated.** The film still clips about 8% of Saturn to white,
  because of the stretch, not because of the data.
- **Gap:** no departure colour frames were sampled. Departure colour saturation has not been checked.

`clear_panels.png` shows, for each sampled frame: RAW with DN 255 in red | the film today | the
white point set at Saturn's maximum | the same plus CLAHE.

## 4. Finding Saturn and its rings from the pixels

`saturn_mask.py` (shared module, demo in `mask_demo.py` → `mask_demo/`) works on the source frame and
needs no registration:

1. **Ignore missing data:**
   - pixels at or below the pedestal floor;
   - exact-zero padding;
   - the 20 px border;
   - all of it eroded by a further 5 px.
2. **Blur** with σ = 2 px.
3. **Threshold** at sky + 8% of (bright − sky), and at least 5σ of the noise. Sky is the 5th
   percentile; bright is the 99.5th.
4. **Drop small blobs** (stars, hot pixels, small moons): keep components of at least 2% of the
   largest one's area.
5. **Close** (15 px) and fill holes, so the Cassini division, the ring shadow and dark belts count as
   inside.

**Known flaw:** exact-zero sky pixels are counted as padding. In the colour compositor this is fixed
by a padding test that only counts zero runs reaching in from the frame edge.

## 5. Colour composites (`scratch/flicker/color/compose.py`)

**Grouping:**
- Every GREEN frame anchors a group. Where there is no GREEN within 20 min, an ORANGE frame anchors it
  instead (the late-Oct/early-Nov wide-angle B-V-O cycle).
- Each group takes the nearest ORANGE, GREEN, BLUE and VIOLET frames from the same camera within
  20 min.

**Channels:**

| Channel | Normally | Fallback | Fallback used in |
|---|---|---|---|
| R | ORANGE | GREEN + 0.29 (GREEN − BLUE) | 548 frames, mostly the departure |
| G | GREEN | 0.775 ORANGE + 0.225 BLUE | 215 frames, mostly late Oct–mid Nov |
| B | BLUE | 1.45 × VIOLET | 303 frames |

The R and G fallbacks are linear in wavelength (ORANGE 591, GREEN 566, BLUE 480 nm). The 1.45 is
Saturn's BLUE/VIOLET ratio, measured at 1.35–1.6 across the film.

**Brightness:**
- **No per-filter gain.** GEOMED DN are calibrated reflectance with the same scale factor
  (`REFLECTANCE_SCALING_FACTOR` 0.0003345) for every colour filter.
- **Black:** each channel's own median sky level. Some frames sit 100–200 DN below zero.
- **White:** shared by the three channels, at the 99.7th percentile of the brightest channel; a 1%
  floor is taken off too.
- **Tone curve:** gamma 0.6, the same for all three channels, so hue is kept.
- **The white point is set per group.** This is the one per-frame normalisation left.

**Missing data:**
- Exact-zero padding is detected as zero runs reaching in from the frame edge.
- Unread columns in partial-readout frames are cut by `EDIT_MODE_ID`: 3:5 keeps columns 220–776 and
  1:2 keeps 266–728 (`KI-27`). This misses the three mislabelled frames of `KI-28`.
- Missing pixels are filled before resampling. A separately resampled mask tracks validity, so the
  resampling filters never see a step and overshoot.

**Bad frames** (`KI-25` dropout bands and relevelling):
- **The test:** the spread (p95 − p5) of 20 px sky-block medians, as a fraction of Saturn's median.
  A frame fails at 3× its group's median and at least 0.05, or when Saturn is not brighter than
  black. Good approach frames score under 0.02; bad ones score 0.2–4.
- **The remedy:** a failing frame is replaced by the next-nearest frame of that filter, or dropped.
- **Result:** 225 of 1,736 groups replaced at least one frame. Some bad frames still get through.

**Alignment:**
- Each channel is placed exactly as the film places it: the override-level transform from
  `FrameSequence`, through `export.place_on_canvas`, at half the canvas size (1000 px).
- Each channel is then shifted onto GREEN (or ORANGE) by phase correlation, measured only where all
  channels have data, with soft edges.
- Measured on the 1,017 groups whose shifts were logged:

  | Channel | Median shift | p90 | p99 | Frames over 2 px |
  |---|---|---|---|---|
  | ORANGE | 0.24 px | 0.99 px | 5.9 px | 16 of 319 |
  | BLUE | 0.26 px | 0.96 px | 4.6 px | 23 of 910 |
  | VIOLET | 0.71 px | 1.12 px | 3.5 px | 33 of 1,001 |

  So the film's own alignment is already close to enough; the shift fixes a small tail.

**Output:**
- **Frames:** 1,736 colour frames (`color_all/natural`, `color_all/enhanced` with saturation ×2.5).
  28 groups were skipped because their frames barely overlap.
- **Videos:** at 15 and 30 fps (`color_video/`).
- **Coverage chart:** `color_video/coverage.png`, drawn by `coverage.py`.

**Coverage:**
- **Approach (Aug 23 – Oct 25):** about one colour frame every 2 hours, about 11 a day.
- **Late Oct – Nov 11:** about one every 30 min to 2 h.
- **Nov 16–18:** dense, about 60 a day.
- **No colour from Nov 19 to Dec 1.** The film has about 1,100 CLEAR-only frames there.
- **Dec 1–15:** about one every 40 min.
- The film has almost no frames from Nov 12 to 15. The cameras were mostly on Titan, the rings and
  the other moons (all `is_used = 0`), and the Saturn frames from those days are close-ups that the
  dwell stills section shows instead. So colour misses little there.

**Bryce's verdict:** "incredible". The remaining flaws are real and work as an artistic presentation
of the data. The exception is the **moons**, which show every filter's colour because they move
between a group's frames.

## 6. Filling the gap after the encounter with CLEAR frames

Bryce's plan is to fill the stretch after closest approach with CLEAR (white) frames until colour is
available again. He does not want to fill the sparse days around closest approach itself.
`coverage.py` now also draws the CLEAR frames: `color_video/coverage_with_clear.png`, with dated
gridlines on the 1st, 8th, 15th and 22nd of each month. The film frame numbers below are from the
Nov 18 render.

| Stretch | Dates (1980, UT) | Real time | Film frames |
|---|---|---|---|
| Frequent colour | until Nov 11 ~20:00 | | |
| Sparse (Titan, rings, moons; close-ups in the dwell) | Nov 12 ~06:00 → Nov 15 ~06:00 | about 3 days | 2 |
| Frequent again, mostly colour | Nov 15 → Nov 19 01:10 (last colour frame) | about 4 days | |
| **CLEAR only: the fill** | **Nov 19 09:10 → Dec 1 20:55** | **12.5 days** | **1,205 CLEAR (film frames 6143–7363)** |
| Colour again | Dec 1 21:06 (first colour frame) onward | | |

- **Length:** the fill is 1,205 frames, which is **2:00 at 10 fps**.
  - Nov 16 also has 103 CLEAR frames (06:00–18:00) but only one colour frame. Filling that too adds
    about 10 s.
  - Colour plus the fill comes to about 5 min, plus the dwell section.
- **Pacing in the fill is uneven.** There is one session a day of about 120–130 frames, roughly 12 h
  at one frame every 5–6 min. Each session is followed by an overnight gap of about 11.7 h. There is
  also a 3-day pause from Nov 21 06:19 to Nov 24 18:24.
- **These are wide-angle 2.88 s exposures.** Saturation is mild (up to 3% of Saturn at DN 255 in the
  sample), far less than the late-approach CLEAR frames (up to 73%).

## Decisions

- **Colour is the direction.** The film will be built from colour composites.
- **10 fps** from now on. 1,736 colour frames make about 2 min 54 s.
- **The histogram-normalisation work is dropped.** With colour, the flicker it was meant to fix is
  gone.
- **The look is about right as it is.** Bryce likes the current aesthetics; the flaws are welcome.
- **The planned gap fill:** CLEAR frames from Nov 19 to Dec 1 (§6), and not the sparse days around
  closest approach. It is not built yet.

## Open questions for the next turn

1. **The CLEAR fill** (§6):
   - Its brightness has to sit next to colour frames without a jump. A CLEAR frame and its colour
     neighbour have different stretches today.
   - It could be shown as plain grey, or tinted with Saturn's average colour from Nov 18 and Dec 1.
   - Should Nov 16's 12-hour colour hole be filled as well?
2. **Moons:** outside the Saturn+rings mask, render from the reference channel only (moons come out
   white, with no fringes), or mask moons individually.
3. **Cadence:** on the approach there is one colour frame every 2 h, against one film frame every
   24 min. Options are to keep it as is, or to colour every film frame by taking brightness from that
   frame and colour from its neighbours.
4. **The white point is still set per group,** so brightness can breathe. A slowly varying target
   would steady it.
5. **Pipeline form:** a colour stage that writes group membership, chosen frames, rejections and
   shifts to its own table; export renders from that table.
6. **Unchecked:** departure colour saturation, and `KI-28`'s mislabelled frames in the colour path.

## Files

- **Code (`scratch/flicker/`):**
  - `measure.py`, `analyze.py`, `waterfall.py`, `filter_videos.py`, `combo_scores.py`,
    `saturn_mask.py`, `mask_demo.py`, `pick_raw.py`, `extract_raw.py`, `clear_saturation.py`
  - `color/compose.py`, `color/coverage.py`
- **Output (`output/filter_study_20261118/`):**
  - `no_clear.mp4`, `only_*.mp4`, `combos/`, `combos_small/`, `combos_small_fps/`
  - `waterfall_*.png`, `*_by_filter*.png`
  - `clear/`, `mask_demo/`
  - `color_sample/`, `color_all/` (+ `color_all.log`, `groups.csv` for the resumed 1,017 groups),
    `color_video/` (videos, `coverage.png`, `coverage_with_clear.png`)

## Handoff: where this conversation stopped

The last thing done was the coverage chart with CLEAR frames and clearer dates. Nothing is running
and nothing is waiting on Bryce.

**The likely next step** is a brief for the colour turn. Bryce writes `turns/42/brief.md`, and the
agent raises questions on it (CLAUDE.md workflow). It would bring `compose.py`'s method into the
pipeline as a stage, and add the CLEAR fill and 10 fps. Bryce may first want small prototype changes
off to the side, such as a CLEAR-fill video next to the colour video.

**Things a new agent needs to know:**

- **`compose.py` is hard-wired to the Nov 18 render.**
  - It reads `RUN = output/export_saturn_stabilized_20261118_031919` for film frame numbers only.
  - It reads placements live from the database (`FrameSequence.load`, override level). Re-pinning or
    re-solving changes its output.
  - Run it from the repo root:
    `uv run python scratch/flicker/color/compose.py OUT_DIR [sample N | all]`.
- **A full run is slow.**
  - It takes about 50 min on this VM (2 cores, 3 GB), so run it in the background.
  - It resumes: a group whose `enhanced/` PNG exists is skipped.
  - It appends to `groups.csv` per group, so a fresh run needs a fresh directory.
- **Composites are rendered at half the film canvas** (1000 px): placement zoom is scaled by
  `CANVAS / EXPORT_CANVAS_SIZE`. A pipeline version should render at the film's 2000 px.
- **Videos are encoded straight from the PNG folders:**
  `ffmpeg -framerate R -pattern_type glob -i 'color_all/natural/*.png' ...`. Filenames start with
  the UTC time, so they sort chronologically.
- **Rejected frames and their causes are in `KNOWN_ISSUES.md`.** They are `KI-25` (dropout bands and
  relevelling) and `KI-27`/`KI-28` (partial readout). Do not re-report them as new findings.
- **`saturn_mask.py` treats exact-zero pixels as padding**, which is wrong for sky (dark sky is often
  DN 0). `compose.py`'s `edge_zeros` is the right test. Callers pass `value + 1e-3` to dodge it.
- **No matplotlib in the venv.** Charts are drawn with PIL, using `export._load_font` for fonts.
- **Bryce reads all the code** (keep it small), commits himself (never commit), and runs everything
  through `uv`. Files go to him with `SendUserFile`. Full-size 1000 px colour videos are only 5–12 MB,
  so they can be sent as they are.
