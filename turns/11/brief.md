# Turn 11 — brief

Covers future-work items **1** (hand-curated dwell section at closest approach)
and **2** (identify the frames that look like nothing), and records the findings
that came out of triaging a list of frames flagged while watching
`output/export_saturn_stabilized_20260822_125302`.

Started as a conversation record rather than a written-ahead brief, so it holds
findings and decisions together and grew as the turn ran.

**How to read it.** Sections are in the order they were written, so earlier ones
describe states that later ones supersede — a section headed *(superseded)* is
kept for the reasoning, not the facts. Factual numbers have been corrected to the
turn's final state. **`SPEC.md` is authoritative for how the system works now**;
this file is authoritative only for *why* the turn went the way it did.


## Provenance of the frame numbers

Every frame index below refers to
`output/export_saturn_stabilized_20260822_125302/images/image_NNNNN.png`.

That run predates `EXPORT_EXCLUDED_FILTERS` (added 2026-08-23 in `ca1b3e8`), so
its frame list is `export.select_frames()` with the exclusion tuple emptied. The
DB has not been written since (`voyager_cache.sqlite` mtime precedes the run), so
the list reproduces exactly: **9,523 frames, matching the 9,523 PNGs on disk.**
The index → `product_id` mapping is therefore exact, not inferred.

This only holds while the DB is untouched. Once `qc` re-runs against the updated
bad list, `is_used` changes and the mapping is void — which is an argument for
`--annotate` on any render meant to be reviewed frame by frame, and possibly for
writing a `frames.csv` manifest beside every export.


## Item 1 — the dwell section endpoints

| role | frame | `product_id` | `image_time` (UTC) | camera | filter |
|---|---|---|---|---|---|
| last frame of inbound video | 5650 | `C3492646_GEOMED` | 1980-11-12 09:55:46 | WA | ORANGE |
| first frame of outbound video | 5744 | `C3501443_GEOMED` | 1980-11-15 08:19:47 | WA | CLEAR |

Both confirmed by eye against the source pickles. The inbound endpoint was first
placed at frame 5660 (`C3492756_GEOMED`, 10:51:46) and moved **ten frames
earlier** on review; 5744 is the crescent with the rings from behind. These are
the values now in `config.DWELL_WINDOW_START` / `DWELL_WINDOW_END`.

**The segment the dwell sequence replaces** is the **93 frames** strictly between
them, 1980-11-12 10:04:34 → 1980-11-14 03:47:47, all wide angle. Closest approach
(1980-11-12 23:46:10) falls inside it.

**All 70 remaining `passthrough_images.json` entries fall inside this segment**,
which is what makes that file redundant — see *Sunsetting* below. Three
passthrough entries that sat outside the original endpoints were moved to the bad
list earlier in the turn; moving the endpoint back then pulled them inside the
window anyway, and the hand review has since called all three good.

### Open questions — all since answered

1. **What picks the dwell stills?** → `data/inputs/dwell_sequence.json`, a
   hand-written ordered list with a per-entry hold, stretch and zoom. The
   plainest thing that works, matching the existing curated-list convention.
2. **Do the two endpoints belong to the video or the stills?** → to the video.
   The dwell sequence is strictly interior; only what lies between the endpoints
   is replaced.
3. **Cut or transition?** → hard cut, both sides.
4. **Are the interior frames dropped entirely?** → yes. All 93 are cut, and the
   stills are drawn from the dwell-flagged set rather than from them — which is
   itself an open problem, since none of the flagged frames came from inside the
   window. See *issue 2* under the implementation plan.


## Item 2 — triage of the 22 flagged frames *(superseded — kept as the trail)*

**This section is history.** It records the first pass: 23 export frame paths
were pasted in from watching `export_saturn_stabilized_20260822_125302`, of which
`image_02438` appeared twice, so 22 distinct frames. Triaging those 22 is what
uncovered `KI-16` and made the case that the bad list had no vocabulary — so it
earned its place — but every verdict in it has since been replaced by the full
156-frame hand review in `image_quality_labels.json`.

Read it for *why* things are the way they are, not for what is true now. The
labels file is authoritative.

**The headline finding: 20 of the 22 have pristine source images.** They are not
bad photos and they are not mis-normalized. They render as flat blank frames
because the SPICE-predicted Saturn position is wrong by thousands of pixels, so
the renderer's crop window lands entirely outside the source.

### Group A — wrong-but-fresh C-kernel pointing (20 frames)

Three contiguous observation sequences, each internally consistent, each with
`has_pointing = 1` and `pointing_dt_s ≈ −1.3 s` — the C-kernel record is *fresh*,
so `KI-7` (borrowed pointing) does not describe this. The pointing is simply
wrong.

| frames | date | `product_id`s | predicted Saturn centre | truth |
|---|---|---|---|---|
| 2401–2410 | 1980-09-27 | `C3355241`, `C3355459`, `C3355505`, `C3355511`, `C3355517`, `C3355523`, `C3355733`, `C3355739`, `C3355745`, `C3355751` | row ≈ 3230–3340 | dead centre |
| 2437–2441 | 1980-09-28 | `C3357305`, `C3357307`, `C3357309`, `C3357311`, `C3357313` | col ≈ 8810–9010 | dead centre |
| 2561–2565 | 1980-09-30 | `C3363949`, `C3363951`, `C3363953`, `C3363955`, `C3363957` | row ≈ 6140–6210 | dead centre |

(all `_GEOMED`)

At 58–62 Mkm Saturn is ~250 px across and sits near the frame centre in every
one of these. The rendered PNGs are literally uniform — `max == mean`, a single
constant value across all 4,000,000 canvas pixels.

The error is systematic per sequence, not noisy, which points at a mis-attributed
scan-platform record for a whole observation rather than a degraded solution.

**These must not go in `saturn_bad_images.json`.** That list sets `is_used = 0`,
which would discard 20 good images across the whole pipeline to work around a
geometry defect — and would hide the defect rather than record it.

### Group B — genuine failure (1 frame)

| frame | `product_id` | diagnosis |
|---|---|---|
| 6830 | `C3532608_GEOMED` | source is damaged *and* normalization collapsed |

The top ~25% of the frame is a saturated white band, the rest is a noise field
with a gradient, and Saturn (119 px at 17 Mkm) is not discernible. `p01 = −283,
p99 = 5` — 99% of the ROI is at or below 5 DN, so the stretch maps essentially
everything to white.

**Added to `data/inputs/saturn_bad_images.json`** (135 entries after the three
retired passthrough products below). This is the
only one of the 22 that belongs there. Note it is a judgement call that item 3
may revisit: the bright band is exactly the "bar with weird image brightness"
artifact class, and if that class turns out to be recoverable this frame comes
back.

### Group C — already handled (1 frame)

| frame | `product_id` | note |
|---|---|---|
| 5664 | `C3492821_GEOMED` | CH4_JS, so already dropped by `EXPORT_EXCLUDED_FILTERS` |

A legitimate dim near-Saturn ring shot. No action.


## The lists do not have enough vocabulary

This triage is the argument for changing them. Present state:

| list | consumed by | effect | form |
|---|---|---|---|
| `data/inputs/saturn_bad_images.json` | `qc` | `is_hand_flagged_bad = 1` → `is_used = 0` → gone from every stage | flat list of 135 strings, `.IMG` suffix stripped on load |
| `data/inputs/passthrough_images.json` | `saturn_centered_scaled` | identity placement: zoom 1, frame centre at canvas centre, rotation 0 | flat list of 70 `product_id`s |
| `EXPORT_EXCLUDED_FILTERS` in `config.py` | `export` | drops a whole filter from the frame list | tuple of 3 filter names |

Neither list carries a **reason**, and there are only two verdicts available:
*delete it* or *render it untouched*. The 22 frames needed at least four:

- the source is bad → exclude (what `saturn_bad_images.json` means)
- the source is fine, the **pointing** is wrong → don't centre on it, keep the frame
- the source is fine, the **normalization** is wrong → renormalize differently
- the source is fine and interesting but doesn't belong in the video → dwell on it

Only the first and last have a home today. Group A has no correct place to be
recorded, which is why 20 good frames were about to be thrown away.

### Proposals, none built yet

1. **Give the entries reasons.** Turn each list into `{product_id: reason}` or a
   list of `{product_id, reason, note}`. Backward-compatible to load, and it
   makes 135 entries auditable — right now nobody can tell why any of them is
   there, or re-examine a verdict when the normalizer changes.
2. **A pointing-override mechanism for Group A.** Reusing
   `DEGRADED_POINTING_WINDOWS` looks right — it already means "put the frame
   centre at the canvas centre, don't rotate" — but it **cannot be used as-is**,
   because being inside a window also forces `DEGRADED_POINTING_CAMERA` (wide
   angle) in `export.select_camera`, and these are late-September narrow-angle
   frames with no wide-angle counterpart. Selecting WA there would drop them
   instead of fixing them. So the centring rule and the camera rule need
   separating.
3. **Detect the condition instead of listing it.** Group A is mechanically
   detectable: `has_pointing = 1`, small `|pointing_dt_s|`, yet predicted Saturn
   centre far outside the frame while the frame is far from closest approach and
   the CoG says there is a bright compact object near the middle. A derived check
   would catch every instance rather than the ones that happened to be noticed
   while watching. This is item 4's "pointing solution that contradicts the
   pixels" and is probably the better answer than any list.
4. **Write a manifest per export run** (`frames.csv`: index, `product_id`,
   `image_time`, camera, filter, centring) so a frame number stays resolvable
   after the DB moves on.


## Notes toward item 3 (artifact catalogue)

Not this turn's work, but observed in passing and worth not re-deriving:

- The **smeary spots** are probably **reseau marks** — the grid of fiducials
  etched on the vidicon faceplate, which GEOMED resamples to nominal positions
  but does not remove. A hard-stretched sky patch of `C3355733_GEOMED` shows a
  quasi-regular array of dark blobs, which is the right signature. **Not
  confirmed**: a 120-frame median stack meant to prove they sit at fixed pixel
  coordinates came out noise-dominated and inconclusive, because normalizing
  mostly-empty sky frames normalizes by their noise. A proper test needs
  sky-only regions and stacking in raw DN.
- `C3532608_GEOMED` and `C3492756_GEOMED` are good specimens of two artifact
  classes: a saturated band across part of the frame, and a single dark dropout
  line across the middle.
- `image_metadata` already carries `edit_mode_id`, `scan_mode_id`,
  `gain_mode_id`, `exposure_duration` and the whole label in `pvl_json`, so
  correlating an artifact class against instrument state needs no re-ingest.


## Bad-image triage (built)

`inv bad-image-triage` renders every flagged frame five ways into
`output/bad_image_triage/{class}/{product_id}.png`, plus an `index.csv` with a
blank `verdict` column. 156 candidates: the 135-entry bad list, the 20 `KI-16`
pointing products, and `C3492821`. It writes nothing back — the labelling is
yours.

| class | n | what it means |
|---|---|---|
| `banded` | 57 | a step crossing the full width: dropped or mis-levelled scan lines |
| `looks_ok` | 32 | nothing anomalous measured — likely mis-flagged |
| `blank` | 21 | no structure above the noise floor |
| `pointing` | 20 | source fine, geometry wrong (`KI-16`) |
| `saturated` | 11 | a large fraction of pixels at the frame maximum |
| `low_signal` | 8 | structure barely above the noise floor |
| `dc_offset` | 7 | large negative pedestal, which breaks a percentile stretch |

**The classes are a grouping to make review efficient, not a verdict.**
Thresholds are calibrated against a 180-frame control sample of `is_used` frames,
and `banded` still fires on ~15% of healthy frames. Spot checks already found a
`saturated` frame that is a good close-up of Saturn and rings, and a `blank`
frame with a small but perfectly real crescent — both recoverable.

Three metrics were tried and discarded or corrected along the way, which is worth
not re-deriving:

- A step in the row-mean profile does not detect banding at all. Saturn's limb is
  also a large step, so the triage and control distributions coincide.
- Normalizing that step by the profile's standard deviation is actively wrong —
  the band inflates the deviation as much as the jump, so a *worse* defect scores
  *lower*. Caught by a test, not by inspection.
- Requiring every column to jump together does separate a band from a limb, but
  only once the measurement excludes GEOMED's own curved black border, which also
  crosses the full width.

### The three retired passthrough entries

`C3492654`, `C3492658`, `C3492707` moved from `passthrough_images.json` to
`saturn_bad_images.json`, and `passthrough_images.json` is down to 70. All three
land in **`looks_ok`** (snr 111–388, band 1.0–2.0) — they measure as healthy
frames, so they are worth an actual look before the exclusion sticks.

`passthrough_images.json` itself is **not** removed. Every remaining entry falls
inside the span the dwell section will cover, so the mechanism is retired when
item 1 ships; deleting it now would leave those 70 frames to be placed by the
schedule, whose zoom near closest approach is exactly what the passthrough list
exists to avoid.


## Hand labelling and its verification

The 156 triage sheets were labelled by hand in
`turns/11/image_quality_classifications.md`, parsed into
`data/inputs/image_quality_labels.json`, and cross-checked against an independent
model reading of every sheet. **`turns/11/label_verification.md` records that
process and how far it can be trusted** — briefly: the reviewing model's
agree/disagree verdict is worthless (140 AGREE, 0 DISAGREE), but its per-image
descriptions independently match the human notes on 75% of frames, and on 100% of
the frames called empty by a specific per-line note.

Results: 86 bad, 70 good, none unlabelled, **19 flagged as
dwell-section candidates**. Nothing consumes the file yet.

The labels and `saturn_bad_images.json` now disagree about `C3492654`,
`C3492658` and `C3492707` — moved to the bad list earlier this turn as retired
passthrough entries, then called good and dwell-worthy by the hand review. The
hand review wins; reconcile when `KI-17` is addressed.


## State the DB is in

`saturn_bad_images.json` gained four entries (131 → 135) and **`qc` has still not
been re-run**, so `is_used` in the database does not reflect even that list, let
alone `image_quality_labels.json`, which nothing reads.

This is deliberate. Re-running `qc` invalidates the export frame numbering this
document is written in, and the migration to the labels file will change the
input again — so it wants to happen once, as its own step:

    inv mark-dirty qc --cascade && inv run-all

Consequences while it is outstanding: a render excludes 49 frames the review
called good, and includes the 20 `KI-16` frames that come out blank. The dwell
section is unaffected, because it reads the labels directly and needs only the
pickles.


## Implementing future-work items 1 and 2

Everything above is investigation. This section is the plan, and it is written to
be argued with — the *Issues* list at the end is the point of it.

### Item 2 has already collapsed into a config change

Item 2 asked: find the frames that look like nothing, and decide whether they are
bad photos or brightness-scaling failures. That investigation is done. All 156
candidates were rendered, labelled and cross-checked. Nothing further needs
building — what remains is that **the answer is sitting in a file nothing reads**.

So item 2 reduces to: make `qc` consume `data/inputs/image_quality_labels.json`.
That is the whole of it.

### Wiring the labels in

**One source of truth, not two.** `qc` should read `image_quality_labels.json`
and `saturn_bad_images.json` should stop being read. The label file is a strict
superset — every one of the 135 entries in the old list was triaged — so nothing
is lost, and keeping both invites them to drift, which they already have (they
disagree about `C3492654`, `C3492658`, `C3492707`).

```
is_hand_flagged_bad = 1 if labels[product_id].verdict == "bad" else 0
```

A `product_id` absent from the file is not flagged. Absence must keep meaning
"nothing known against it", or the 14,000 frames nobody has ever looked at
would all vanish.

**`verdict` describes the source, not renderability.** The 20 `KI-16` frames are
labelled `good` and render blank, because their pointing is wrong. Resisting the
temptation to mark them bad is the whole lesson of `KI-17`: one field, one
meaning. Broken geometry gets its own mechanism, not a re-used one.

**This is a `--cascade` change, and a big one.** Flipping 49 frames from
`is_used = 0` to `1` means `normalize`, `cog`, `spice` and
`saturn_centered_scaled` have never run on them. **16 of the 19 dwell candidates
have no `spice_geometry` row at all.** So the order is forced:

```
1. qc reads the labels
2. inv mark-dirty qc --cascade && inv run-all
3. only now does the dwell machinery have geometry and thresholds to work with
```

Item 1 cannot be built first. That is worth stating plainly because the two items
look independent and are not.

### Item 1 — the timeline

The export's frame list stops being *a query ordered by `image_time`* and becomes
an ordered list of **segments**:

| segment kind | source | output |
|---|---|---|
| `video` | a time range, selected as today | one output frame per source frame |
| `dwell` | an explicit ordered list of `product_id`s | each held for N frames |

Rendered by flattening the timeline into a list of *output frame instructions* —
`(product_id, placement, repeat)` — and walking it. `repeat` is how a still is
held: render the PNG once, then copy the file `N-1` times rather than re-render
it. That keeps the numbering gapless for ffmpeg, needs no ffmpeg concat
demuxer, and costs disk rather than time.

`repeat` is also exactly the primitive item 7 (time warping) needs, which is why
the timeline is worth building generously now rather than special-casing a dwell
block.

**The dwell list is a checked-in input**, `data/inputs/dwell_sequence.json`,
ordered, one entry per still:

```json
{"product_id": "C3487903_GEOMED", "hold_seconds": 3.0,
 "stretch": "equalized", "note": "close-in banded disc"}
```

`stretch` is where the hand-tuning permission from *Scope reversals* gets spent,
and it is needed: **the close-in stills are invisible under the pipeline
stretch.** `C3481417` and friends render black at p1/p99 and only appear under
`equalized`. A dwell still that renders black is not a dwell still. The
`triage.STRETCHES` functions already exist and are unit-tested, so the renderer
can name one per frame rather than growing a new brightness model.

**Placement** for dwell stills should be identity — source centred, zoom 1,
rotation 0 — i.e. what `passthrough` does today. These are frames where Saturn
overfills the field and the schedule's zoom is meaningless. That also lets
`passthrough_images.json` be retired into the dwell mechanism, closing `KI-13`.

**Endpoints and cuts.** `C3492646_GEOMED` (1980-11-12 09:55:46) is the last
inbound video frame, `C3501443_GEOMED` (1980-11-15 08:19:47) the first outbound
one. Hard cut at each boundary, per *the plainest version first*.

### Issues — all seven now decided

**1. ACCEPTED FOR NOW — not one of the 19 dwell candidates lies between the
endpoints.** The dwell section sits at closest approach, between those two
frames, but:

| where | n | span |
|---|---|---|
| before the inbound endpoint | 12 | 1980-11-05 23:02 → 11-12 10:12 |
| **between the endpoints** | **0** | — |
| after the outbound endpoint | 4 | 1980-11-16 02:27 → 04:51 |

Closest approach is 1980-11-12 23:46. So the block is filled with stills from
outside the window it plays in, and the film jumps backwards in time when the
section starts — option **(a)**, accepted for now and to be revisited. Option
(b), moving the boundaries out to span 11-05 → 11-16, and option (c), several
dwell blocks each at its own true time, are both still open; the timeline
supports either.

**2. RESOLVED — all 93 frames at closest approach were reviewed and all 93 are
kept.** The triage set was *the bad list*, so every dwell candidate so far
comes from previously-rejected images and none from the window the section
occupies. The 93 frames between the endpoints are `is_used = 1`, were never
candidates for labelling, and are the closest frames in the dataset
(0.18–1.79 Mkm, Saturn 1,145–11,345 px across) — they include everything
`passthrough_images.json` was protecting.

**`inv dwell-window-review`** renders all 93 to `output/dwell-window-review/` on
the same five-stretch sheet, grouped by measured class:

| class | n |
|---|---|
| `looks_ok` | 74 |
| `banded` | 8 |
| `saturated` | 6 |
| `low_signal` | 4 |
| `blank` | 1 |

74 of 93 measure as unremarkable, which is what you would expect of frames that
were never flagged — and the hand review kept **every one of the 93**. They are
now in `image_quality_labels.json` with `verdict: good` and
`dwell_candidate: true`, and all 93 are listed in `dwell_sequence.json`.

Marking them dwell candidates is not optional bookkeeping: the window already
cuts them from the video, so a frame that is kept but not in the dwell sequence
appears **nowhere in the film**. Available-and-benched is the only other state,
and it is the same as deleted for viewing purposes.

That takes the candidate pool from 19 to **109** (19 + 93, less 3 that were in
both). At 3 s each, enabling all of them would be **5.5 minutes** of held stills.
Five are enabled for now — see below.

**3. RESOLVED — there is no total budget.** Each selected still is held
`config.DWELL_HOLD_SECONDS` (3.0 s), overridable per entry. The section lasts
that times however many stills are enabled, so adding one lengthens the film
rather than shortening its neighbours. Currently 5 x 3 s = 15 s.

**4. RESOLVED — chronological.** The sequence is sorted by `image_time` before
rendering, whatever order the file lists.

**5. WITHDRAWN — I was wrong to raise this.** I claimed deleting
`saturn_bad_images.json` brushed against *"all data sources stay available and
documented rather than being deleted when superseded"*. It does not, and the
distinction is worth writing down.

That principle is about **independent sources of information** — its own example
is `horizons`, kept despite `spice` superseding it *because it is a genuinely
independent trajectory solution*. `saturn_bad_images.json` is not a source of
anything; it is a list of verdicts, every one of which was re-derived by hand and
absorbed into `image_quality_labels.json` along with the reason, the note and the
measurements. Deleting it loses no information.

Nor does it touch the imagery. Every frame stays ingested, stays in
`image_metadata`, keeps its pickle on disk, and is merely marked `is_used = 0`,
respected at the video build stage — which is exactly the arrangement the
principle exists to protect. Nothing becomes unavailable; one redundant file
stops existing. Delete it.

**6. ACCEPTED — un-excluding 49 frames changes the video everywhere.** Most are
ordinary frames scattered across the encounter that were flagged, then judged
good. They will reappear in the main video, and some are `banded` or `dc_offset`
— measurably odd even if the subject is fine. Accepted as the right trade; worth
watching the render that follows the migration.

**7. DECIDED — render them, do not suppress them.** The 20 `KI-16` frames stay
`is_used = 1` and stay in the export. My suggestion to suppress them is dropped:
the condition is already recorded in `image_quality_labels.json`
(`triage_class: "pointing"`) and in `KI-16`, so leaving them in forgets nothing.

**Consequence, stated plainly:** until the pointing is fixed those 20 render as
uniform blank frames, since the crop window lands entirely off the source —
about 0.7 s at 30 fps, in three clumps on 1980-09-27, 09-28 and 09-30. The cheap
mitigation, if that turns out to be intolerable before item 4 lands, is to place
them source-centred, which the codebase already does inside
`DEGRADED_POINTING_WINDOWS`; it needs only the centring rule separated from the
camera rule.

## Both review passes came back clean

**`output/excluded/` — the 86 rejections were re-examined and all 86 stand.** No
good photo was found among them, including the nine that measured `looks_ok`.
Each is now marked `rejection_confirmed` in `image_quality_labels.json`. This
matters more than it sounds: it is the first evidence that the hand verdicts hold
up when the same frames are looked at a second time, through a different lens
(grouped by measured class rather than by the order they were flagged).

**`output/dwell-window-review/` — all 93 frames inside the window were kept.**
None was rejected, so the dwell window cuts nothing bad out of the film; it cuts
out 93 usable frames that now have to be re-admitted as stills.

Label counts after both passes: **245 products, 159 good, 86 bad, 109 dwell
candidates.**


## Sunsetting `saturn_bad_images.json` and `passthrough_images.json`

Both questions are yes. Neither file should survive.

### `image_quality_labels.json` supersedes `saturn_bad_images.json`

Every one of the 135 entries in the bad list was rendered, reviewed and given a
verdict, so the labels file is a strict superset carrying strictly more
information: a reason, a note, the measured statistics, and an independent
review. The bad list carries a bare product id and nothing else.

They have already drifted — the list excludes `C3492654`, `C3492658` and
`C3492707`, which the review calls good *and* dwell-worthy. Two files that
disagree about the film's content is precisely the failure `KI-17` names.

**Plan.** `qc` reads `image_quality_labels.json`; `verdict == "bad"` sets
`is_hand_flagged_bad`. A product absent from the file is not flagged — absence
has to keep meaning "nothing known against it", or the 14,000 frames nobody has
reviewed would all disappear. Then delete `saturn_bad_images.json` and drop
`SATURN_BAD_IMAGES_JSON` from config. Git keeps the history; nothing is lost.

**Not yet done**, because it is a `mark-dirty qc --cascade` and a full `run-all`:
49 frames flip to `is_used = 1` and have never been through `normalize`, `cog`,
`spice` or `saturn_centered_scaled`. That is a long run and it changes the whole
video, so it wants to be a deliberate step rather than a side effect of this
turn.

### The dwell window supersedes `passthrough_images.json`

Confirmed by the dates. The passthrough list holds 70 frames spanning
1980-11-12 11:08:34 → 11-14 03:47:47. The dwell window now runs 11-12 09:55:46 →
11-15 08:19:47. **All 70 fall strictly inside it**, and everything strictly
inside the window is cut from the video — so not one passthrough entry is
reachable any more. The mechanism it implements (identity placement, no zoom, no
rotation) is exactly what `render_dwell_canvas` does, which is why the
replacement is clean rather than coincidental.

**Plan.** Delete `passthrough_images.json`, drop `PASSTHROUGH_IMAGES_JSON` from
config, and remove the `centering = 'passthrough'` branch from
`saturn_centered_scaled`. That closes `KI-13` outright rather than mitigating it.

**Not yet done** for the same reason: it is a schema-affecting change to a stage
table, so it means dropping and re-running `saturn_centered_scaled`. Best folded
into the same cascade as the labels migration.


## What was built this round

**The dwell section renders.** `inv export` now cuts the timelapse between
`DWELL_WINDOW_START` and `DWELL_WINDOW_END`, plays the held stills, and cuts
back. Verified on a real render over 1980-11-11 → 11-17: 736 output frames, of
which 286 are video and 450 are five stills held 90 frames each, inserted after
video frame 127. Hard cuts at both boundaries, as asked.

- **`data/inputs/dwell_sequence.json`** is the configurable list. All 19
  candidates are listed; 5 have `enabled: true`. Each entry carries
  `hold_seconds`, `stretch` and `zoom`. Setting `enabled: false` benches a frame
  without deleting it.
- **The order in the file does not matter.** The sequence is sorted by capture
  time before rendering.
- **`stretch` is per-still and it is not optional.** The close-in frames render
  *black* under the pipeline's p1/p99 — that is why they were flagged bad in the
  first place. The five `triage` stretches are reused by name, so what you picked
  from on the review sheet is exactly what the film applies.
- **A still is rendered once and its PNG copied** for the rest of its hold.
  Re-rendering identical pixels 89 more times buys nothing, and ffmpeg still sees
  a gapless numbered sequence — no concat demuxer, no variable frame rate.
- **`inv dwell-options`** dumps all 19 dwell-flagged frames to
  `output/dwell-options/{selected,unselected}/`, whether or not they are in the
  film.
- **`inv excluded`** dumps all 86 rejected frames to `output/excluded/`, grouped
  by measured class, on the same five-stretch sheet.

The last inbound video frame moved ten frames earlier as asked, from
`C3492756_GEOMED` (10:51:46) to **`C3492646_GEOMED` (1980-11-12 09:55:46)**. That
has a useful side effect: it pulls `C3492654`, `C3492658` and `C3492707` inside
the dwell window, so they are no longer rendered as video and are available as
stills.

### The 19 dwell-flagged frames

Closest approach is **1980-11-12 23:46:10**. The window runs 11-12 09:55:46 →
11-15 08:19:47.

| time (UTC) | product | cam | filter | class | vs window |
|---|---|---|---|---|---|
| 11-05 23:02:10 | `C3473306` | NA | BLUE | banded | before |
| 11-07 00:00:34 | `C3476419` | NA | GREEN | banded | before |
| 11-08 15:58:58 | `C3481417` | NA | CLEAR | saturated | before |
| 11-08 16:11:46 | `C3481433` | NA | CLEAR | saturated | before |
| 11-09 06:10:10 | `C3483201` | NA | CLEAR | looks_ok | before **(selected)** |
| 11-09 06:19:46 | `C3483213` | NA | CLEAR | saturated | before |
| 11-09 20:31:46 | `C3484958` | NA | GREEN | banded | before **(selected)** |
| 11-10 14:07:46 | `C3487158` | NA | CLEAR | saturated | before |
| 11-10 17:41:22 | `C3487625` | NA | CLEAR | saturated | before |
| 11-10 17:52:34 | `C3487639` | NA | BLUE | saturated | before |
| 11-10 19:47:46 | `C3487903` | NA | CLEAR | saturated | before **(selected)** |
| 11-10 19:58:58 | `C3487917` | NA | BLUE | saturated | before |
| 11-12 10:04:34 | `C3492654` | WA | GREEN | looks_ok | **inside** |
| 11-12 10:07:46 | `C3492658` | WA | ORANGE | looks_ok | **inside** |
| 11-12 10:12:34 | `C3492707` | WA | VIOLET | looks_ok | **inside (selected)** |
| 11-16 02:27:47 | `C3503723` | NA | GREEN | banded | after |
| 11-16 03:34:59 | `C3503847` | NA | GREEN | banded | after |
| 11-16 04:27:47 | `C3503953` | NA | GREEN | banded | after **(selected)** |
| 11-16 04:51:47 | `C3504023` | NA | GREEN | banded | after |

**12 before the window, 3 inside, 4 after.** Sixteen of the nineteen are
narrow-angle; all sixteen are `is_used = 0` today, so they have no
`spice_geometry` and no `histogram_norm` — which is *why* the dwell renderer uses
identity placement and a named stretch rather than the pipeline's. It needs
nothing but the pickle.


## Decisions taken, and what is still open

**1. The five picks are a placeholder, and are now drawn at random.** With the
pool at 109, the five enabled entries are sampled with a fixed seed (11) from the
whole set rather than chosen, so nothing about the current selection carries any
judgement at all — that is the point, and it is recorded in the file's own
description so a later reader does not mistake it for a curated cut. They happen
to be `C3494206`, `C3494401`, `C3495626`, `C3496424`, `C3497511`, all wide-angle
`looks_ok` frames inside the window, one of them at closest approach exactly.
15 s of dwell. Enabling more is a one-word edit per entry.

**2. Held stills are scaled x2 to fill the screen, and never rotated.** The
source is 1000x1000 and the canvas is 2000x2000, so `DEFAULT_ZOOM = 2.0` maps one
onto the other exactly. This deliberately **ignores the scale schedule's zoom on
either side of the cut** — a held still is a picture being looked at, not a
moment in a flyby, so it simply fills the frame. (For the record the neighbours
happen to be 1.80x and 2.59x, so the cut does not jump much either; that is a
coincidence and not the rule.) Rotation is always zero. The per-entry `zoom`
override remains for a frame whose subject runs off the edge.

**3. The dwell section plays in chronological order, by rule — and option (a)
is the decision, not a placeholder.** The sequence is
sorted by `image_time` before rendering, whatever order
`dwell_sequence.json` lists — so reordering the hand-edited file by accident
cannot silently reorder the film. Entries with no known capture time sort last.

  What this does *not* fix: the section is chronological **within itself**, but
  not with respect to the film around it. Twelve of the nineteen candidates were
  captured days *before* the cut and four days *after*, so the video jumps back
  in time when the stills start. **Option (a) is accepted for now**, to be
  revisited later. Options (b) — move the window boundaries out to cover
  11-05 → 11-16 — and (c) — several dwell blocks, each at its own true time —
  are still the only ways to make the whole film monotonic in time, and neither
  is foreclosed: the timeline supports both.

**4. `output/`, not `outputs/`.** Confirmed. The dumps are at
`output/dwell-options/` and `output/excluded/`.

**5. What `inv excluded` does.** It renders **the 86 frames the hand review
marked `verdict: bad`** — one six-panel sheet each, the same five brightness
stretches as the triage, grouped by measured class into `output/excluded/`:

  | class | n |
  |---|---|
  | `banded` | 40 |
  | `blank` | 21 |
  | `looks_ok` | 9 |
  | `low_signal` | 7 |
  | `dc_offset` | 7 |
  | `saturated` | 2 |

  Its purpose is to make a rejection checkable: seeing a frame under five
  stretches at once is how you tell "there is nothing here" from "the normalizer
  destroyed it". The nine in `looks_ok` are the interesting ones — measurably
  normal frames that were rejected anyway.

  It covers **quality** exclusions only. It does not include the thousands of
  frames dropped by the camera-by-date rule or by `EXPORT_EXCLUDED_FILTERS` —
  those are excluded by *selection*, not by judgement about the picture, and
  mixing them in would bury the 86 that were actually judged. A separate dump for
  those is easy if you want it.

**6. Still open: the old bad list is what `qc` reads.** So a render today still
excludes 49 frames the review called good and still includes the 20 `KI-16`
frames that come out blank. The dwell section works regardless, because it reads
the labels directly and needs only the pickles.


## Follow-ups outside this turn

- `KI-16` (fresh-but-wrong C-kernel pointing) and `KI-17` (the bad list has no
  reasons and only one verdict) are now written up in `KNOWN_ISSUES.md`.
- **Whether the three `KI-16` sequences are all of them is unknown.** They were
  found by watching a render, not by a sweep.
- The `SPEC.md` future-work list has been reordered: the artifact catalogue is
  now item 3, and registration, brightness, filters, time-warp and telemetry
  shift to 4–8.
