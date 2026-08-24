# Turn 11 — brief

Covers future-work items **1** (hand-curated dwell section at closest approach)
and **2** (identify the frames that look like nothing), and records the findings
that came out of triaging a list of frames flagged while watching
`output/export_saturn_stabilized_20260822_125302`.

Started as a conversation record rather than a written-ahead brief, so it holds
findings and open decisions together. Frozen when the turn ends, as usual.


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
| last frame of inbound video | 5660 | `C3492756_GEOMED` | 1980-11-12 10:51:46 | WA | GREEN |
| first frame of outbound video | 5744 | `C3501443_GEOMED` | 1980-11-15 08:19:47 | WA | CLEAR |

Both confirmed by eye against the source pickles. 5660 is Saturn filling the
frame with a thin dark dropout line across the middle; 5744 is the crescent with
the rings from behind.

**The segment the dwell sequence replaces** is the 83 frames strictly between
them, 1980-11-12 10:57:22 → 1980-11-14 03:47:47, all wide angle. Closest
approach falls inside it. By filter: 26 VIOLET, 16 CLEAR, 13 ORANGE, 13 GREEN,
8 BLUE, 7 CH4_JS — 76 once the rare filters are excluded.

**70 of the 73 `passthrough_images.json` entries fell inside this segment.** That
confirms the reading in `SPEC.md`: the passthrough list is a first draft of the
dwell section, and the dwell machinery should absorb and retire it (`KI-13`).
The other 3 sat outside the endpoints and have been moved to the bad list, so
every remaining passthrough entry is inside the dwell span.

### Open questions

1. **What picks the dwell stills?** A hand-written ordered list of `product_id`s
   with a per-entry hold duration is the plainest thing that works and matches
   the existing curated-list convention. Anything cleverer should wait.
2. **Do the two endpoints belong to the video or the stills?** As written they
   are the last/first *video* frames, so the dwell sequence is strictly interior.
3. **Cut or transition?** The plainest-version-first rule says hard cut.
4. **Are the 83 interior frames dropped entirely**, or is the dwell selection
   drawn from them? Item 1 says "hand-picked selection of photos of the closest
   approach", which reads as: drawn from them, most discarded.


## Item 2 — triage of the 22 flagged frames

23 paths were given; `image_02438` appears twice, so 22 distinct frames.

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

Results: 86 bad, 69 good, 1 never labelled (`C3503923`), **18 flagged as
dwell-section candidates**. Nothing consumes the file yet.

The labels and `saturn_bad_images.json` now disagree about `C3492654`,
`C3492658` and `C3492707` — moved to the bad list earlier this turn as retired
passthrough entries, then called good and dwell-worthy by the hand review. The
hand review wins; reconcile when `KI-17` is addressed.


## State the DB is in

`saturn_bad_images.json` gained four entries (131 → 135) and `qc` has **not** been
re-run, so `is_used` in the database does not reflect the list. This is
deliberate: re-running `qc` invalidates the export frame numbering used
throughout this document, and the labelling pass will change the list again
anyway. The right moment is after the hand-audit:

    inv mark-dirty qc --cascade && inv run-all


## Follow-ups outside this turn

- `KI-16` (fresh-but-wrong C-kernel pointing) and `KI-17` (the bad list has no
  reasons and only one verdict) are now written up in `KNOWN_ISSUES.md`.
- **Whether the three `KI-16` sequences are all of them is unknown.** They were
  found by watching a render, not by a sweep.
- The `SPEC.md` future-work list has been reordered: the artifact catalogue is
  now item 3, and registration, brightness, filters, time-warp and telemetry
  shift to 4–8.
