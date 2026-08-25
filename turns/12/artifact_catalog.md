# Visual artifact catalogue — working document

**Status: unfinished. One artifact type investigated, cause settled, automatic
classification abandoned as unreliable.**

This is the working file for future work item 3 ("Catalogue the visual
artifacts"). It is *not* frozen with turn 12 — it is meant to be appended to as
more artifact types are examined, and to be the thing you read to pick up where
the last session stopped.

Companion documents from turn 12: `flyover.md` (how the system works),
`spec_drift.md`, `code_review.md`, `design_review.md`.

---

## How to resume

1. Read §1 below. The **cause** of the horizontal dark band is settled and
   evidenced; do not re-derive it.
2. The **detector** in `src/voyager_flyby/bands.py` is not trustworthy. See
   §1.6. The user's decision (2026-08-24) is to **hand-sort rather than keep
   tuning it**, so do not spend more effort on thresholds unless asked.
3. `inv band-review` renders the current classification into
   `output/horizontal_band/{has_band,no_band}/` for that hand sort.
4. New artifact categories get a new `## N.` section in this file, in the same
   shape: symptom → evidence → cause → prevalence → treatment → status.

---

# 1. Horizontal dark band ("dropout band")

**Cause: settled.** Lost telemetry. Real, in the archive, documented by the
archive. Not introduced by this pipeline.

**Examples:** export `export_saturn_stabilized_20260824_062848`, frames
`00004` / `00039` / `00050` / `00107` = products `C3250021_GEOMED`,
`C3251819_GEOMED`, `C3252555_GEOMED`, `C3255641_GEOMED`.

## 1.1 Symptom

A black horizontal bar 60–110 GEOMED rows tall crossing the full width of the
frame at an arbitrary height. The sky around it renders mid-grey rather than
black. Where the bar crosses Saturn it removes a slice of the planet.

## 1.2 Evidence — traced through the whole PDS chain

Worked on `C3250021` (frame 00004), confirmed on the other three.

| product | what is in the band |
|---|---|
| `_RAW` (800×800, 8-bit) | lines 365–448 **exactly zero** |
| `_CLEANED` | still zero — `RESSAR77`'s interpolation did not touch an 84-line gap |
| `_CALIB` (16-bit) | **−93.5 DN**, noise σ 10.6 against a sky σ of 5.2 |
| `_GEOMED` (1000×1000) | ~97 rows at −93 DN |

The negative pedestal is **not data**. It is the dark-current frame being
subtracted from zeros and then flat-fielded, which is also why the band is
*noisier* than the sky: all of its noise is the dark frame's, and none of it is
the scene's.

### The line prefix proves it is telemetry, not scene

Each `_RAW.IMG` line carries 224 prefix bytes that the PDS label calls
"undocumented engineering information". They are documented in the original EDR
volumes, and were decoded directly:

| prefix bytes | meaning | value in the band |
|---|---|---|
| 174–175 (copy at 222–223) | samples present in this line | `0` (vs `800`) |
| 120–121 | line number, 1…800, monotonic | present and correct |
| 26–27 | line-group counter, steps every 16 lines | present |

The line numbers are intact through the band: the lines were *expected* and
arrived empty. The samples-present field is the archive's own flag for it.

### The loss is quantized to 16 image lines

Measured on the four sample products:

| product | flagged run (0-based raw lines) | length | mod 16 | starts on a group boundary |
|---|---|---|---|---|
| C3250021 | 355–450 | 96 | 0 | yes |
| C3251819 | 563–642 | 80 | 0 | yes |
| C3252555 | 403–466 | 64 | 0 | yes |
| C3255641 | 403–482 | 80 | 0 | yes |

Every run is a whole multiple of 16 lines and every run starts exactly on a
boundary of the 16-line group counter. Whole telemetry blocks were lost.

**Also universal:** every frame carries a 19-line "no samples" run at the very
top (raw lines 0–18). Warped by GEOMA, that is the thin dark arc visible across
the top of every exported frame. Same artifact, systematic, harmless.

## 1.3 What the archive says (public domain)

From `VGISS_5102/DOCUMENT/PROCESSING.TXT` — note this is the **Jupiter** volume;
the Saturn volume `VGISS_6101` is worded differently and does **not** contain
this passage. `SPEC.md` item 3 previously cited it as if it were in the volume
we actually ingest:

> RESSAR77 also attempts to interpolate smoothly across missing data. Missing
> data can be recognized by sets of horizontal lines that contain nothing but
> zeros in the raw images. When the interpolation is applied over a narrow strip
> of lost pixels, the results of the interpolation are usually reasonable.
> However, interpolations across larger bands of lost pixels, or those involving
> large changes in brightness, can introduce distracting artifacts.

The cause, and why nothing repaired it, from the **Saturn** volume
`VGISS_6101/DOCUMENT/PROCESSING.TXT` §(3) VGRFILLIN:

> Some Voyager images (primarily from Neptune) contain incomplete lines **due to
> limits on the downlink data rate**. VGRFILLIN fills in these lines by
> interpolating between the adjacent lines. This step was included for forward
> compatibility with the other volumes of this series; **it has generally no
> effect on Saturn images.**

So the archive's own repair pass is a documented no-op on our data. That is why
the zeros survive to `_GEOMED`.

Field-level confirmation, from the original EDR volume documentation
(`vg2-n-iss-2-edr-v1.0/vg_0009/document/volinfo.txt`): line-record bytes 809–810
are "Number of missing minor frames not present in line", and bytes 833–836 give
the "first/last valid pixel … not artificially set to zeros by MIPL processing".

Note the archive distinguishes **incomplete lines** (partial, what VGRFILLIN
addresses) from **whole missing lines** (what we have). Some of our frames may
carry both — see §1.6.

## 1.4 Why it wrecks the brightness, measured

The band is ~10% of the frame and is the darkest thing in it, so the export's
`p1/p99` ROI stretch puts its low threshold **inside the band**:

| frame | band rows | p1 as-is → sky renders at | p1 with band masked → sky |
|---|---|---|---|
| 00004 | 10.1% | −113 → **69**/255 | −4 → **6**/255 |
| 00039 | 11.3% | −151 → **54**/255 | −10 → **4**/255 |
| 00050 | 10.0% | −284 → **53**/255 | −14 → **5**/255 |
| 00107 |  9.7% | −126 → **106**/255 | −8 → **14**/255 |

This is the concrete instance of item 5's diagnosis that "artifacts in the image
mess up the color scaling". It is not cosmetic: one bad region relevels every
other pixel in the frame, and because affected and clean frames interleave, it
also flickers.

## 1.5 Prevalence

Current best estimate, from `inv band-review` over all 14,486 `is_used`
products: **439 frames, 3.0%**. Treat as approximate — see §1.6.

The height histogram carries the telemetry signature: a sharp spike at **91–107
GEOMED rows (~200 frames)**, which is 73–86 raw lines, i.e. five 16-line blocks.
Secondary clusters at 20–30 rows (one to two blocks) and a tail of large losses
up to 786 rows.

Earlier figures in this conversation that are **wrong** and should not be
reused: 16.7% and 13.4% (both inflated by counting GEOMA's zero padding at the
frame edges), and 17.5% (inflated by the baseline bug in §1.6).

## 1.6 The detector, and why it is not trusted

`src/voyager_flyby/bands.py`, task `inv band-review`, tests
`tests/test_bands.py` (15 tests, passing).

Detection is on the **row-median** profile, over the middle half of the columns,
within the frame footprint:

- *Row median, not mean* — Saturn's limb moves the mean of the rows it crosses;
  a dropped line moves the whole width at once.
- *Middle half of the columns* — GEOMA pads the resampled frame with exact zeros
  in a barrel shape, so the corners are padding.
- *Footprint first* — padding is exactly zero, a dropout is not (it holds the
  pedestal), so exact-zero testing separates them. Without this the frame edge
  is flagged on any frame whose sky sits above 0.
- *Absolute threshold, against zero* — calibration removes the dark current, so
  sky sits within a few DN of zero and scene content is brighter. A dropout is
  the only thing that can be far *below* zero.

### Two bugs already found and fixed, worth not repeating

1. **Baseline taken from the frame's own median.** On any frame where Saturn
   covers more than half the width — most of closest approach — the median row
   level *is the planet*, so the empty sky beside it was flagged as a 400-row
   band several hundred DN "below sky". The frame was flagged for the one part
   of it that was healthy. This put ~2,100 false positives into the first
   render. Fixed by the absolute threshold. Regression test:
   `test_a_planet_filling_most_of_the_frame_does_not_make_the_sky_a_band`, plus
   its converse so the fix cannot pass by going blind.
2. **The original limb test used a disc too small to move the median**, so it
   encoded the assumption instead of challenging it, and passed throughout.

### What is still wrong — the reason this is unfinished

The user reviewed the corrected output and found **false positives on both
sides**. Known specific weaknesses:

- **Frame-wide negative pedestals leak through.** `C3502104_GEOMED` (dark
  CH4_JS frame near closest approach) has a "band" of 786 rows at −71 DN that
  contains the planet. This is `triage`'s `dc_offset` class, not a dropout. The
  `MAX_FOOTPRINT_FRACTION = 0.85` guard missed it at 83%.
- **34 detected bands contain real scene content** (>2% of pixels above 50 DN).
  A true dropout is uniformly the pedestal. Worst: `C3467705` (20.5% bright),
  `C3482050` (17.2%), `C3464332` (15.4%). Some of these are probably the
  archive's *incomplete lines* — partial-line losses — which is a genuinely
  different artifact that this detector was not designed for.
- **Multi-dropout frames are under-reported.** `C3343201_GEOMED` is threaded
  with ~8 thin dark lines; only one 20-row band cleared threshold. "1 band" badly
  undersells a partially-received frame.
- **False negatives exist**, per the user's review; not yet characterised.

**Decision (2026-08-24): stop tuning, hand-sort instead.** The user will sort
`output/horizontal_band/` by eye. A hand list is the intended source of truth,
in the same spirit as `saturn_bad_images.json` / `image_quality_labels.json`.
The detector's value from here is as a *candidate generator* for that sort, not
as a classifier.

## 1.7 Treatment options (none implemented)

Proposed, discussed, **not built**:

1. **Mask the band out of the percentile calculation.** The cheap and honest
   fix; recovers the correct stretch (right-hand column of the §1.4 table).
   Fixes the relevelling of the *whole frame*, which is the larger harm.
2. **Fill the band with the local sky level** so it stops reading as a black
   bar. This is undoing an artifact of dark subtraction on absent data, not
   inventing scene content — defensible. It is *not* interpolation across the
   gap, which the archive explicitly warns produces "distracting artifacts" over
   large bands.
3. **Exclude only frames where the band crosses Saturn.** The geometry stage
   already gives Saturn's centre and apparent radius, so the overlap is
   computable rather than hand-judged. In the four sample frames, 00039 and
   00050 miss the planet entirely and would be fine after (1)+(2); 00004 and
   00107 cut the disc and cannot be rescued by any stretch.

The shape of the conclusion: **this artifact mostly does not require discarding
frames. It requires the stretch to stop seeing it.** At ~3% of frames, and only
a fraction of those crossing the planet, the salvage rate should be high.

Sequencing note: (1) belongs with future work item 5 (the brightness map), which
is where the percentile stretch is being replaced anyway. Doing it before item 5
risks building it twice.

## 1.8 Artifacts of this investigation, on disk

- `output/horizontal_band/{has_band,no_band}/` — the review render, 439 + 600
  PNGs. Filenames lead with height and depth so the directory sorts worst-first;
  detected rows are outlined on each frame. `no_band/` holds only *near-misses*
  (a band under threshold) — it is a sample, not the full negative class, since
  reviewing 14,000 obviously-clean frames finds nothing.
- `src/voyager_flyby/bands.py`, `tests/test_bands.py`, `inv band-review`.

---

# 2. Reseau-removal residue ("smeary spots") — settled previously

Already resolved and written up in `SPEC.md` future work item 3 and `KI-18`. Not
repeated here.

---

# 3. Categories not yet examined

The user has more batches to supply. From item 3's original wording, still
open: **cut-off frames**, **bright bars**, **noise**, **incomplete frames**.

Note that "cut-off" and "incomplete" are likely to be the *same underlying
cause* as §1 — telemetry loss — differing only in how much was lost and where.
Check the `_RAW` prefix samples-per-line field first for any of them; it settles
the question in one measurement. The method that worked:

```
tar -xzf source_files/VGISS_6101.tar.gz VGISS_6101/DATA/C325XXXX/C32500XX_RAW.IMG
# 804 records of 1024 bytes: 1 VICAR header, 2 engineering table,
# 4..803 image (800 lines of 224 prefix + 800 data), 804 extension header
```
