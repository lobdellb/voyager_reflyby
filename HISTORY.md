# History: what was tried

What this project tried, what came of each attempt, and where the details are.
The manuals in `docs/` describe the system as it is, and `KNOWN_ISSUES.md` lists
what is wrong with it. This file holds everything that was built or tested and then dropped,
replaced or declined. It exists so that an idea is not re-proposed by accident,
and so that one can be picked up again on purpose.

**Read this before proposing an approach** to any problem below: finding Saturn,
alignment, rotation, brightness, flicker, colour, bad frames, dwell stills or
pacing. If an idea is already here, say so, and say what is different this time.

**Keeping it current.** When a turn drops, replaces or declines an approach, the
build adds or updates its entry here, as it does for the docs and
`KNOWN_ISSUES.md` (`AGENTS.md`, step 7 of the workflow). Entries are short: what was tried, what happened, why it
stopped, and where the record is. A verdict quoted in an entry is Bryce's, from
watching a render. A number is a measurement.

Written on 2026-12-25 from the turn records, `KNOWN_ISSUES.md`, `SPEC.md`, the
four build1 write-ups and Claude's working notes. Where a reason was never written
down, the entry says so.

## Where the older material is

- **`turns/N/`:** the brief, plan and results of each turn. Frozen. Turn numbers
  below point there.
- **Tag `retired-code-20261225`:** the last commit (`67b7d3b`) that holds all of:
  - `retired/`, with the four build1 write-ups (each with its code pasted in) and
    the code turn 42 retired, under `retired/turn42/` at its original paths;
  - the functions of the retired `register` stage and the turn-35 override
    migration, removed from `src/` on 2026-12-25.

  Read a file with `git show retired-code-20261225:<path>`, and list the folder
  with `git ls-tree -r --name-only retired-code-20261225 retired/`. A `retired/`
  path cited by a frozen turn or by `KNOWN_ISSUES.md` resolves in this tag.
- **Other branches and tags:** `BRANCHES_AND_TAGS.md` says what each one is.
  The ones that matter here:
  - `origin/build1`: the first build, to July 2026. Its tip is the trimmed restart
    state; build1 with its experiments working is tag `before_restart_20260706`.
  - `build2_claude_dumb_limb_idea`: the turn 22 limb fit (`df03aaf`). **Local
    only; it has not been pushed.**
  - `build2_codex*`, `build2_gemini`, `build2_grok`: other agents' builds from
    the same extracted spec.
- **`KNOWN_ISSUES.md`:** entries marked *Retired* record the defects of
  approaches listed here.

## Timeline

| When | What | What became of it |
|---|---|---|
| 2026-03 to 07 | **build1**: Gemini's first buildout, then Hough centring, template-matching registration, spring stabilization and analysis by synthesis | Restarted: "the number of files exploded and the number of pipeline steps became interconnected and difficult to reason about" (`turns/2/build.md`) |
| `starting_state` | build1's state, written up | Record |
| 1 | build1 pared down; four approaches written up in `retired/` | Moved into this file and the tag |
| 2 | The fresh spec: ingest, QC, OPUS, Horizons, normalize, CoG, export | Kept |
| 3 | SPICE geometry stage (OPUS covers only 56%, `KI-4`) | Kept |
| 4 | First render centred on SPICE | Kept as the base |
| 5 | Scale continuity across the camera switches (`KI-9`) | Kept |
| 6 | Degraded-pointing window: wide-angle, placed as the camera aimed | Kept |
| 7 | De-rotation, pole upright | Replaced by turn 8 |
| 8 | A constant tilt per leg of the flyby | Kept |
| `9_missing` | Passthrough frames, camera cut moved to Dec 1, per-filter export (shipped without a turn) | Passthrough replaced in 11, per-filter dropped in 10 |
| 10 | Dropped the per-filter videos and the three rare filters | Kept |
| 11 | Hand-curated dwell section; hand review with reasons | Kept |
| 12 | Artifact catalogue, part 1; spec audit; uncovered canvas fixed (`KI-22`) | Kept |
| 13 | Missing-data floor for the black point, instead of classifying regions | Kept |
| 14 | Guard against pointing the pixels contradict | Kept |
| 15 | Artifact catalogue, part 2 (`KI-29`, `KI-30`) | Record |
| 16 | White point from Saturn's predicted size | Kept |
| 17 | Registration, first attempt: residuals against SPICE | Failed; replaced by 18 |
| 18 | Registration by chaining, with a centre-of-gravity drag | Replaced in turn 40, retired in 42 |
| 19 | Registration: no holding, 1:1 scale, global search (`KI-31` fixed) | Same |
| 20 | Notebooks for registration failures; brainstorm of anchors | Retired in 42 |
| 21 | Offset clamp and a prior toward the centre of gravity (`KI-35`) | Retired in 42 |
| 22 | Limb fit | Rejected; branch only |
| 23 | Rotation carried forward through untrusted pointing (`KI-36`) | Kept |
| 24 | Six-filter comparison video | Kept as a diagnostic |
| 25–28 | Synthetic Saturn renderer | Retired in 42 |
| 29 | The correlator tested on synthetic ground truth | Retired in 42 |
| 30 | `register_jump`: ranking jumps for hand review | Retired in 42 |
| 31–32 | Annotation tool for hand corrections | Kept, much changed |
| 33 | `attribution-eval` | "Didn't work out great"; retired in 42 |
| 34 | Inventory of the centring code; backup of the hand corrections | Record; backup kept |
| 35 | One geometry model; hand corrections become absolute pins | Kept |
| 36 | `register` re-run against the current schedule (`KI-45`) | "Looks the same as before" |
| 37 | ORB keypoints plus one solve over all frames, as a trial | "By far, by FAR the best thing we've done so far"; adopted in 40 |
| 38 | The same trial with SIFT | "The sift video is worse" |
| 39 | Minimum inliers 8 vs 5, rotation correction, miss indicators | Rotation fix adopted; indicators retired in 42 |
| 40 | ORB alignment and the rotation fix in the pipeline | Kept |
| 41 | Flicker study; colour composites | Colour chosen; 10 fps |
| 42 | Colour film in the pipeline; `register` and the trials retired | Kept |
| 43 | Colour cleanup: natural saturation, CLEAR tone, late departure thinned | Kept |
| 44–45 | Dwell candidates grouped by run; colour stills in the dwell section | Kept |
| 46–48 | Tuning tool for the grey dwell stills; the section at 4 s each, in time order | Kept |
| 49 | Jumps and faults logged while watching (`render_observations.csv`) | Record |
| 50 | How pins and the solve work; 22 pins dropped (2026-12-19) | Kept |

## Finding Saturn and holding it still

The film needs Saturn in nearly the same place from frame to frame. SPICE says
where Saturn should be, but its frame-to-frame disagreement runs to a p90 of 40 px
and a maximum of 81 px on a 205 px Saturn (`KI-5`), so it cannot hold Saturn
still on its own. What works now is the base from SPICE, ORB links between
neighbouring frames, one least-squares solve over the whole film, and hand pins
inside that solve (`docs/code-structure.md`, *Geometry model*, and
`docs/reference/stages.md`, *ORB alignment*).

### Hough circles (build1)
- **Tried:** OpenCV's Hough circle transform on blurred, contrast-clipped 8-bit
  frames, to find the disc's centre and radius.
- **Outcome:** stripped on 2026-05-31; the commit calls it "non-great centering
  work". No write-up of why survives. Listed under *Deliberately not implemented*
  in every build2 spec.
- **Record:** tag `version_1_hough_centering`;
  `retired/coarse_centering.md` in tag `retired-code-20261225`.

### Brightness centre of gravity as the centre (build1; the `cog` stage since build2)
- **Tried:** the intensity-weighted centroid of the frame, with the 1st
  percentile as zero, as Saturn's centre.
- **Outcome:** biased by the rings and by the lit limb at high phase, and not
  comparable across the dataset (`KI-6`). Never used as the centre in build2. It
  survives as a very weak pull (weight 10⁻³) in `orb_solve`, which only sets
  where the film sits overall.
- **Record:** `retired/coarse_centering.md` in the tag; `turns/20/anchor_options.md`.

### Template-matching registration with "stacked fusion" (build1, to 2026-06)
- **Tried:** normalised cross-correlation of a template around Saturn against the
  next frame. It ran on several feature maps (z-scored intensity, gradient
  magnitude, signed gradients, a soft threshold mask, softmax objectness) and on
  averages of them ("stacked fusion").
- **Outcome:** unsettled at the restart. Picking the best fused combination was
  still an open item (`where_to_go_next.md`). Fusing three methods "didn't really
  work better than two" (commit `38ecd4b`).
- **Record:** `retired/temporal_registration.md` in the tag; `origin/build1`.

### Spring stabilization (build1)
- **Tried:** add up the frame-to-frame shifts, with a spring pulling the path
  toward the centre of gravity. The accumulator reset at slews, and each step was
  clamped.
- **Outcome:** retired at the restart. The same shape (chain plus a slow pull
  toward the centre of gravity) was rebuilt as `register` in turn 18 (below).
- **Record:** `retired/spring_stabilization.md` in the tag.

### Analysis by synthesis (build1, then turns 25–29)
- **Tried, build1:** fit an 11-parameter 3-D model of Saturn and its rings to each
  frame (Powell's method; correlation on intensity and on edges), with translation
  from phase correlation.
- **Tried, build2:** a synthetic renderer with shading, ring shadow and ring
  brightness (turns 25–28), meant to be aligned to real frames. Turn 29 used its
  renders as ground truth to test `register`'s correlator.
- **Turn 29's findings:**
  - Failures were driven by apparent size, pointing offset and ring inclination.
  - Checked against real frames, only large apparent size is a real risk. Of the
    157 frames with it, 153 fall in the dwell window.
  - Edge-on rings are not a risk: real frames always have texture, and the
    renderer has none (`KI-39`).
  - The correlator's confidence gate is unreliable on flat synthetic frames
    (`KI-41`).
- **Outcome:** never used to place the film. Parked after turn 29, and retired
  in turn 42.
- **Record:** `retired/analysis_by_synthesis.md` and
  `retired/turn42/src/voyager_flyby/experiments/` in the tag; `turns/25`–`29`;
  `KI-39`–`41`.

### Registration, first attempt: residuals against SPICE (turn 17)
- **Tried:** measure each frame's residual against its SPICE position, add the
  residuals up within a run of comparable frames, and remove each run's mean.
- **Outcome:** the measurement was good: on 60 pairs the median misalignment went
  from 10.08 to 2.56 px. The architecture was not:
  - 4,546 breaks made 1,956 runs, with a median length of 3 frames, so the jitter
    moved to the run boundaries.
  - Movement fell 37% on the approach and got worse in the wide-angle segment.
  - It refused shifts over 55 px as detector failures; most of the 416 were real.
- **Lesson:** don't reset the chain at breaks, work in canvas px rather than
  source px, and don't trust SPICE as a prior.
- **Record:** `turns/17`; `turns/18/brief.md` §5.

### Frame-to-frame phase correlation, `register` (turns 18–36; retired in turn 42)
- **Tried:** each frame phase-correlated against the one before at film scale, in
  a chain that never resets. A slow drag toward the centre of gravity bled off
  drift.
  - Turn 19 removed frame holding, went to one canvas px per working px, and
    searched the whole surface, choosing between candidate peaks by how well the
    frames agree. It also fixed `KI-31`: agreement had been scored at the negated
    shift.
  - Turn 21 clamped the offset at about 1,000 canvas px and favoured peaks near
    the centre-of-gravity target. On the bad closing wide-angle segment,
    unmatched frames fell from 43% to 2.5%, but that was not a cure (`KI-35`).
    A faster drag was deferred.
- **Outcome:**
  - About 2.8% of chained frames still jumped by more than 200 px near closest
    approach (`KI-32`).
  - Turn 30 chose hand correction over more correlator work, and turn 36's re-run
    "looks the same as before".
  - Replaced by ORB in turn 40, which Bryce judged far better. In a side-by-side
    then, he thought `register` looked better on some stretches.
- **Survives:** the correlator, in `register.py`, behind the annotation tool's
  auto-register button. No saved pin has its auto-refined flag set.
- **Record:** `turns/17`–`21`, `30`, `36`; `KI-31`–`35`, `KI-42`, `KI-45`. Code
  in the tag: `retired/turn42/src/voyager_flyby/stages/register.py`, and
  `src/voyager_flyby/register.py` for the removed chain functions
  (`measure_chain_step`, `select_shift`, `candidate_peaks`, `drag_target`,
  `drag_alpha`), with their notes in `src/voyager_flyby/REGISTER_METHODS.md` and
  their settings in `src/voyager_flyby/config.py`.

### Edge emphasis: phase-correlation whitening (turn 21, `KI-34`)
- **Tried:** varying how far the correlator whitens the cross-power spectrum,
  from full phase correlation (every spatial frequency counted equally) to plain
  cross-correlation. 0.25 was adopted.
- **Outcome:** better on one pair, worse overall:
  - unmatched frames went from 0.6% to 1.6%, and the p99 offset from 1,133 to
    2,125 px;
  - on the closing wide-angle tail, the accumulated offset ballooned from about
    90 px to 800–2,900 px from one frame on, and never recovered (43% unmatched
    up to the dwell cut).

  Emphasising high frequencies amplifies sensor noise and fixed-pattern texture
  along with the real edges.
- **Don't re-propose** gradient or Sobel preprocessing for a correlator. It is the
  same idea with the same failure.
- **Record:** `KI-34`; `turns/21/brief.md`.

### Limb fitting (turn 22, and once before)
- **Tried:** predict the outline of the disc and rings from SPICE, detect edge
  points in a ring around it, and fit the centre robustly.
- **Outcome:** rejected, both times it was tried. On real frames the edge points
  are dominated by the rings, the terminator and noise rather than the limb. On
  the truncated frames near closest approach, where it was meant to help most,
  the median residual was about 22 px, against a limb sharp to about 1 px.
- **Note:** the database still holds its `image_limb` table.
- **Record:** branch `build2_claude_dumb_limb_idea` (local only); `turns/22`;
  `turns/20/anchor_options.md`.

### Jump ranking and attribution (turns 30, 33)
- **Tried:**
  - `register_jump` gave each frame a jump size. Red/green overlays of each frame
    on the one before were rendered, sorted by percentile for hand review.
  - An `attribution` split each jump between the correlator and the anchor, by a
    heuristic (`KI-42`).
  - Turn 33's `inv attribution-eval` checked that split by eye.
- **Outcome:** the by-eye check "didn't work out great". All of it was retired
  with `register` in turn 42. The red/green overlay survives as the export's
  `overlay/` images.
- **Record:** `turns/30`, `turns/33`; `retired/turn42/src/voyager_flyby/stages/register_jump.py`
  and `jump_triage.py` in the tag.

### ORB keypoints plus one solve (turns 37, 39, 40): adopted
- **Tried:** ORB keypoints in every frame, matched against frames up to 16 later,
  one shift per pair by vote, and one robust least-squares solve over the whole
  film with the hand pins inside it.
- **What changed on the way:**
  - The trial's plain preparation let sky noise take every keypoint on
    colour-filter frames, and mistook exact-zero sky for padding, so frames
    5250–5725 had no links. A 1 px blur and padding detection from the border
    fixed it (`KI-63`): "vastly better".
  - A minimum of 5 inliers instead of 8 moved isolated frames a long way on one
    weak link (frame 498 by 459 px). 8 was kept.
  - The miss indicators of turn 39's frame checks had untuned thresholds and
    could not see a linked group sitting off-centre (`KI-62`). They were retired.
- **Record:** `turns/37`, `39`, `40` (`results.md` in each); the trial code
  (`orb_trial/`, `frame_checks/`) under `retired/turn42/src/` in the tag.

### SIFT instead of ORB (turn 38)
- **Tried:** the same trial with SIFT keypoints.
- **Outcome:**
  - 62% of links usable, against ORB's 86%.
  - Features took 9× as long, and the feature files were 11× the size.
  - Slightly better in frames 4710–5060.
  - "The sift video is worse."
- **Not tried:** using SIFT and ORB together in 4710–5060. That could cut the hand
  pins needed there from at least 82 to at least 27. Declined for now on
  2026-11-04. Revisit if pins in that stretch become a problem again.
- **Record:** `turns/38/results.md`; `KI-61`.

### Rotating frames before ORB matching (2026-11-08): declined
A cheap check that came up during the turn 40 planning. Bryce declined it as more
code to read without a decision riding on it.

### Hand corrections as deltas, then as absolute pins (turns 31–35)
- **Tried:** the annotation tool first stored each correction as a canvas offset
  on top of the base plus `register`, so a `register` re-run moved frames you had
  placed.
- **Outcome:** turn 35 made a pin absolute: the source pixel at the canvas centre.
  A one-off, verified migration converted every row, and the backup file went from
  format 1 to format 2.
- **Removed (2026-12-25):** the migration (`inv migrate-overrides`), the format-1
  import, and the readers of the old table form. They are in the tag:
  `src/voyager_flyby/annotate.py` (`migrate_overrides_to_pins`) and
  `src/voyager_flyby/placement.py` (`load_legacy_register`,
  `load_legacy_delta_pins`).
- **Record:** `turns/34`, `turns/35`; `KI-44`.

### Dropping pins to turn jumps into drift (turn 50, 2026-12-19)
- **Bryce's rule:** "slow drift doesn't bother me. Jumps do."
- **Found:** dropping a pin does not produce drift. The robust solve moves the
  break to the next weak boundary: 884→885, then 855→856.
- **Done:** a search dropped a block's pins only if the film's total jump size
  went down, which dropped 22 pins. Bryce: "about as good as it's going to get".
- **Not built:** relative pins, where a pin is a strong link to the photo it was
  aligned against rather than an absolute position. Proposed as the way to get
  drift; never tested.
- **Record:** `turns/50/pinning_explainer.md` §12; undo with
  `inv import-overrides --path turns/50/dropped_pins_20261219.json`.

### Passthrough frames near closest approach (`9_missing`, replaced in turn 11)
- **Tried:** frames where Saturn overflowed the canvas, placed as the camera aimed
  and interleaved with the placed frames.
- **Outcome:** the scaled peak of the approach never rendered (`KI-13`). Replaced
  by the hand-curated dwell section.
- **Record:** `turns/9_missing/retrospective.md` §1; `turns/11`.

## Rotation

### Pole upright (turn 7), then a constant tilt (turn 8)
Turn 7 rotated every frame so Saturn's pole stood vertical. That removed the
wobble (p99 roll change 7.0° between adjacent frames) and also a tilt worth
keeping. Turn 8 holds one tilt per leg instead: 47.5° inbound and 248.5°
outbound.

### Zero rotation during untrusted pointing (turn 7), then carry-forward (turn 23)
Zeroing the rotation where the pointing is untrusted showed as a visible tilt
snap and wobble. Turn 23 carries the last trusted value forward instead
(`KI-36`). Bryce on the first three ranges: "just fine, no other remediation
needed". The degraded window improved, but the issue is not closed.

### Rotation fix from ORB fits (turns 39–40): adopted, with a gate
Of eight episodes detected, the trial applied seven in frames 7817–8752 by
mistake. The ring-axis gate added in turn 40 rejects them: the axis got worse in
six and improved by only 8% in one. Only 4163–4252 is applied (scatter 1.25° →
0.25°).

## Brightness and flicker

### Classifying image regions per frame (turns 12–13)
- **Tried:** detecting dropout bands and other bad regions in each frame, in
  order to fix their brightness. In the words of turn 13's source, it was "tried
  to do without great success".
- **Outcome:** replaced by the missing-data floor of turn 13, which needs no
  detector. The band detector survives as `inv band-review`, which still
  misclassifies in both directions (`KI-26`).
- **Record:** `turns/12/artifact_catalog.md` §5; `turns/13/plan.md`.

### One video per filter (`9_missing`; dropped in turn 10)
Nine videos of the same flyby, each too sparse in time to read as motion, and
none of them a step toward colour.

### The rare filters (turn 10): excluded
SODIUM, CH4_U and CH4_JS are narrow passbands with long exposures, and the
normalizer cannot match their brightness to their neighbours'. The cost is a
thinner wide-angle cadence (`KI-15`).

### The flicker study (turn 41)
- **Found:**
  - The flicker comes from changing filters, in the midtones.
  - A per-filter gain cannot fix it: the shapes of the brightness distributions
    differ, not just their scale.
  - CLEAR is genuinely saturated by the sensor: up to 73% of Saturn at DN 255 in
    the late approach. The colour filters are not.
- **Tried:** every subset of filters. GREEN+ORANGE was the only combination that
  didn't flicker, "and even it flickered a little". Dropping CLEAR alone still
  flickered.
- **Outcome:** colour composites instead. The planned histogram-normalisation
  work (future work item 5) was dropped: "with colour, the flicker it was meant
  to fix is gone". 10 fps from then on.
- **Record:** `turns/41/build.md`; `studies/flicker/`.

### A six-filter comparison video (turn 24): kept as a diagnostic
`inv filter-compare`. It uses each frame's own normalization, which can hide the
absolute brightness differences it exists to show (`KI-37`). It folded in
`register`'s offsets until 2026-12-25, and now uses the base placement alone
(`KI-57`).

## Colour

### Colour composites (turns 41–42): adopted
ORANGE, GREEN, BLUE and VIOLET frames taken close together, stacked with no hand
white balance. Bryce's reaction to the prototype video settled colour as the
film's direction. The prototype code is `retired/turn42/scratch/flicker/color/` in
the tag.

### Enhanced saturation (turn 42), then natural (turn 43)
`COLOUR_SATURATION` went from 2.5 to 1.0.

### Moons showing every filter's colour (`KI-71`): fixes declined
Moons move between filter frames, so they fringe. Two fixes were sketched and
judged not worth the effort (turn 43): moons from the reference channel only, and
detecting and recombining each moon.

## Dwell stills

### A seeded-random sample of stills (`KI-20`), then a curated list (turn 45)
The dwell section first played a seeded-random sample of the flagged frames. It
now plays a hand-picked list in file order.

### Local contrast on grey stills (trial 2026-11-24; decided 2026-12-09)
- **Tried:** eight treatments of Bryce's 38 picks:
  - the pipeline's stretch;
  - linear and gamma stretches between the target's own percentiles;
  - a high-pass;
  - background flattening;
  - a local tone map;
  - CLAHE;
  - gamma plus CLAHE.

  The trial treated the archive's saturation value (32767) as no data and found
  the sky from the pixels.
- **Outcome:**
  - **No local edits** for grey stills: one global curve between a black and a
    white point is more faithful and more convincing.
  - The trial's black and white points taken from the target's percentiles were
    judged not worth their complexity.
  - The log curve was dropped as the same shape as a power curve, with no knob.
  - The tuning tool (turn 46) offers linear, power, S-curve, bump and histogram
    blend.
- **A trap found:** CLAHE on 16-bit images ignores its clip limit in OpenCV,
  because on small tiles the limit floors at 1 count per bin.
- **Record:** `turns/46/contrast_trial_20261124.md`; `turns/46/brief.md`.

### Refilling the reseau marks in grey stills (2026-12-09): declined
- **Tried:** the trial grew each mark's disc and inpainted it.
- **Outcome:** that made blobs of about 23 px with no grain, plus bright bumps on
  limbs and ring edges. They are far more visible than the archive's own faint
  ~7 px smudge.
  - Grey stills use the archive's repair as it is.
  - The colour film's cross-channel refill (`colour.refill`) is a different
    method and was not ruled on.
- **Also ruled out (2026-12-18):** reprocessing from RAW to avoid the repair. Only
  RAW keeps the marks, which block light, and RAW is unusable for the film for
  other reasons.

## Pacing

### Thinning the late departure (turn 43)
The last leg (1980-11-26 to 12-15) is shortened by dropping every other frame.
The more structural alternatives sketched in turn 43's review were declined. A
general pacing mechanism (future work item 7) does not exist (`KI-76`).

## Process

### The build1 restart (July 2026)
build1 grew until its stages were interconnected and hard to reason about. build2
began from an extracted spec with these rules: one table per stage, resumable
stages, no cross-stage parallelism and, from turn 3, the brief → plan → build
turns. At the
same point, other agents rebuilt from the same spec on their own branches.

### A reason-less bad-frame list (`saturn_bad_images.json`), then labels (turn 11)
A bare list of ids recorded verdicts with no reason and no alternative to
exclusion (`KI-17`). It was replaced by `image_quality_labels.json`, which gives
each verdict a reason and a note.

### Registration notebooks (turn 20)
A three-frame inspector and a detector for exponential-decay patterns, in
`notebook-centering`. Retired with `register` in turn 42 (`KI-33`).

### A stage that wrote only at the end, and unchecked scripted edits (turn 17)
Moved here on 2026-12-27 from a per-turn section of `KNOWN_ISSUES.md`.

The stage originally held every result in memory and wrote at the end, so it was
not resumable — against the architecture's own rule that every stage is. Three
runs were killed part-way and the first two lost everything, about ten minutes
each. It is now two phases: the per-pair correlation commits as it goes, and the
integrate-and-high-pass step re-derives from stored values.

Two edits also went in by scripted string replacement **without** the
`assert old in s` that `AGENTS.md` then required after `KI-10`. One of them silently
did nothing — a schema block that had been reformatted since — and surfaced only
when a test failed on a missing column. The rule exists because of turn 6 and it
was still worth following.

### A full reset, including the network downloads (2026-11-22): declined
A plan (`full_reset.md`) to prove the film rebuilds from nothing had two tiers:
wipe the derived cache and rebuild from the archives (tier A), or also delete
`data/external/` and re-fetch OPUS, Horizons and SPICE from the network (tier B).
Tier B was declined, not just deferred: the responses are static, so
re-fetching them proves only that the OPUS API is reachable today, at the cost of
about 17,400 sequential requests of unpredictable duration. Tier A was never run
as written; its procedure, corrected, is now in `docs/building-the-film.md`, and
the plan file was deleted on 2026-12-27 (it is in commit `073bcda`). Two things
in it were wrong by then: it imported the hand pins after `run-all`, which leaves
`orb_solve` stale, and its plain `inv export` renders the `basic` recipe rather
than the stabilized film.

### The documentation (2026-12-27): one spec split into manuals
Until 2026-12-27 the system was described by one living `SPEC.md` (about 3,100
lines), grown turn by turn from `turns/2/build.md`. It had come to hold goals,
architecture, every stage, the tools, a catalogue of the test files, a task
reference, a summary of the known issues and the future-work list, with turn
numbers and `KI` ids throughout, and several of its facts had drifted from other
files that repeated them. It was split into `docs/design.md`,
`docs/how-it-works.md`, `docs/setup.md`, `docs/building-the-film.md`,
`docs/operating.md`, `docs/code-structure.md` and `docs/reference/`, which
together are now the spec. `AGENTS.md` keeps the turn workflow and says what the
spec is; the rules for code and for keeping the docs apart moved to
`CONTRIBUTING.md`, and the future work to `FUTURE_WORK.md`. The test-file catalogue and the
per-flag task reference were dropped in favour of the tests themselves and
`inv --help`. `full_reset.md` and `where_to_go_next.md` were deleted (merged
into `docs/building-the-film.md` and `FUTURE_WORK.md`). Frozen turns that cite
`SPEC.md` sections resolve in commit `073bcda`, the last that has it.
