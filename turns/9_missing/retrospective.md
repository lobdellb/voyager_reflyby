# Retrospective — the three undocumented changes

Reconstructed from commits `4335d30` and `476310c`, the code as it stands, and
measurements taken today against `data/cache/voyager_cache.sqlite` and the
render in `output/export_saturn_stabilized_20260822_125302/`.

Intent is inferred where it is not stated. Each section says which parts are
measured fact and which are reconstruction.

Common baseline, measured now: the export set is **9,523 frames** — 6,371
narrow-angle, 3,152 wide-angle — of which 9,450 are placed by the schedule and
73 are passed through.


## 1. Passthrough frames near closest approach

**Intent (reconstructed).** The commit message says *"making the near-saturn pics
passthrough so I can see what's going on"*. Turn 8's `discussion.md` had already
deferred a closest-approach passthrough window plus a 5-frame dwell to a later
turn. This is the diagnostic half of that: render the frames exactly as captured
so their raw content can be judged before deciding whether to keep, discard or
special-case them. The 5-frame dwell was **not** built.

**What was built.**

- `data/inputs/passthrough_images.json` — 73 hand-curated `product_id`s,
  alongside the bad list. `.IMG` suffixes are stripped on load, so either form
  works in the file.
- `scale_schedule.passthrough_products()` / `is_passthrough()` — cached
  frozenset lookup, consulted per frame.
- `saturn_centered_scaled.passthrough_placement()` — an identity placement built
  from `fallback_row()`: zoom 1.0, frame centre at canvas centre, rotation 0,
  tagged `centering = 'passthrough'`. `regime` and `theta_deg` are still filled
  in so the row stays queryable.
- The renderer needed no change: zoom 1 and rotation 0 already take the
  fast paste path, so a passthrough frame lands on the canvas untouched.

**Measured effect.**

| | |
|---|---|
| rows with `centering = 'passthrough'` | 73 (of 14,453) |
| camera | wide-angle, all 73 |
| time span | 1980-11-12 10:04:34 → 1980-11-14 03:47:47 |
| regimes | B: 30, C: 43 (closest approach falls inside) |
| position in the export | frame indices 5,651 – 5,743 |
| Saturn's centre from the frame centre | median 1,042 px, max 5,470 px |

**Three consequences, none of them recorded until now** (`KI-13`):

1. The 93 export slots from 5,651 to 5,743 contain **20 normally-placed frames
   interleaved** with the 73 passthrough ones — the hand-curated list does not
   cover the whole span. Treatment alternates frame to frame: e.g. index 5,662
   renders at zoom 1.75 with Saturn pinned and tilted, 5,663 renders raw. This
   looks like an oversight rather than a decision.
2. Both edges jump, as turn 8's `discussion.md` predicted: 3,903 px displayed
   entering the window against 2,189 px raw, and 1,145 px raw against 1,548 px
   displayed leaving it.
3. **The peak is never rendered scaled.** Saturn's scheduled displayed diameter
   at closest approach is ~11,345 px; every frame in that neighbourhood is
   passthrough, so the largest diameter that actually reaches the video is
   5,168 px, at the last placed frame before the window.

Displayed-size monotonicity still holds on the placed frames — 5,667/5,667
approach steps and 3,781/3,781 departure steps — but over a span of 143 → 5,168
px rather than 143 → 11,345 px, and with a gap at the top rather than a peak.


## 2. The WA→NA cut moved from Nov 25 to Dec 1 21:00

**Intent (reconstructed, and the least certain of the three.)** The commit says
*"moving back the switch from WA to NA"*, and the config comment reads
`# WA->NA; lands at video 04:15`, which is a statement about where the
transition falls in the finished video rather than about geometry. A second,
geometric reading also fits the numbers: at the new cut Saturn is 0.273° across
against the narrow-angle field of 0.4496° (61%), where at Nov 25 it was 0.400°
(89%) — nearly edge to edge. Moving the cut later buys the first narrow-angle
frames real margin. **Confirm which of these was the reason.**

**What was built.** One constant: `CAMERA_SWITCH_END`, 1980-11-25 →
1980-12-01 21:00. It is load-bearing twice over, since `SCALE_REGIME_C_END` is
defined as `CAMERA_SWITCH_END`, so this moved the camera selection *and* the
scale schedule's cut-2 anchor together. The stage was re-run; no schema change.

**Measured effect.**

| | |
|---|---|
| cut lands at | export frame 7,661 = video 04:15 at 30 fps |
| θ at cut 2 | 0.27278° (was 0.4245° at Nov 25) |
| frames moved from NA to WA | 785 wide-angle frames now used over Nov 25 → cut |
| their magnification | mean 4.62×, rising to 4.95× at the cut |
| where the softest wide-angle frames now sit | Dec 1, not Nov 25 |

Stretching regime C over a longer θ range lowers σ everywhere inside it, so
wide-angle frames *before* Nov 25 are slightly **less** enlarged than they were
— the softness did not increase, it moved later and covers more frames.

σ continuity survives the move, re-verified against the new anchors: Δσ =
0.00e+00 at both cuts and 4.34e-19 at closest approach. That is structural, not
luck — displayed diameter is θ/σ and σ carries no camera term — but it was worth
re-measuring after moving an anchor.

The cost is `KI-14`: 785 frames are rendered from the wide-angle camera at
~20–22% of native resolution while narrow-angle frames of the same span exist
in the archive.


## 3. Per-filter export

**Intent (reconstructed).** *"having one video per filter rendered"* — the
master render mixes all filters, which flickers (SPEC has always said to expect
this). One video per filter makes each one photometrically consistent, and is
also the prerequisite for any future colour work.

**What was built.** A `filter_name` parameter through `select_frames()` and
`run_export()`, surfaced as `inv export --filter NAME`. The filter is applied as
a post-query row filter next to the existing `--since` / `--until` tests, and
`filter_name` was added to the selected columns. The output directory gains the
filter as a suffix: `export_saturn_stabilized_blue_20260822_134943`.

This is consistent with the *named recipes only* rule — like `--limit` and
`--since`, it narrows the frame list without creating a new export shape.

**Measured.** Nine renders exist, and the filters partition the export set
exactly (they sum to 9,523):

| filter | frames | | filter | frames |
|---|---|---|---|---|
| BLUE | 1,749 | | UV | 1,233 |
| GREEN | 1,688 | | CH4_JS | 221 |
| VIOLET | 1,682 | | SODIUM | 21 |
| CLEAR | 1,605 | | CH4_U | 21 |
| ORANGE | 1,303 | | | |

The two 21-frame filters are the subject of `turns/8/rare_filters.md`: CH4_U and
SODIUM are a single designed campaign of 21 alternating pairs over one Saturn
rotation, the day before closest approach.

**Note:** a single-filter render is not time-uniform. BLUE's 1,749 frames are
drawn from the same 4-month span as the full 9,523, so the flyby plays ~5.4×
coarser in time, and the gaps are uneven wherever a colour sequence skipped a
channel. That is inherent, not a defect, but it changes what the video is.


## What a turn would have caught

Not to re-litigate — these are the specific things the missing step would have
surfaced, and they are why the workflow exists:

- **The interleaving in the passthrough span** (`KI-13`). A brief that stated
  the window as a *time range* — which turn 8's `discussion.md` had already
  worked out, to the second — instead of a hand-listed set of products would not
  have left 20 placed frames inside it.
- **The stale `saturn_stabilized` description in `SPEC.md`**, which still said
  "pole stands upright" three commits after turn 8 replaced that with a constant
  per-leg tilt. Turn 8's own SPEC update missed it too.
- **`KI-14`'s resolution cost**, which is a real trade and was never written
  down as one.
- **The 5-frame dwell** from `turns/8/discussion.md`, still unbuilt, now with
  half its groundwork shipped and nothing recording that the other half is
  outstanding.


## Still open after this work

- The 5-frame dwell on closest-approach frames (`turns/8/discussion.md`).
- Whether the passthrough frames are kept, discarded, or handled some third way
  — the whole point of rendering them raw was to decide, and the decision has
  not been made.
- `KI-12`: `C3494104`, the faint ring frame the normalizer destroys, is still
  the sharpest available test case for the normalization work.
- Everything in `where_to_go_next.md`, whose top item is still registration and
  whose second is brightness.
