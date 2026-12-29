# Visual artifact catalogue — working document

**Status: in progress. Four artifact families investigated and their causes
settled; two categories still open (§6). The largest single result is §5 — one
label-free change to the percentile stretch corrects the brightness harm of
every class found so far, with no classifier involved.**

This is the working file for future work item 3 ("Catalogue the visual
artifacts"). It is *not* frozen with turn 12 — it is meant to be appended to as
more artifact types are examined, and to be the thing you read to pick up where
the last session stopped.

Companion documents from turn 12: `flyover.md` (how the system works),
`spec_drift.md`, `code_review.md`, `design_review.md`.

---

## How to resume

1. **Read §5 first.** It is the actionable conclusion: every artifact class
   found so far harms the film through the same mechanism, and one change to
   the percentile stretch fixes all of them without any classification. It
   belongs to future work item 5.
2. The **causes** in §1, §3 and §4 are settled and evidenced; do not re-derive
   them. §4.2 corrects two claims in §1.2 — read it before trusting the 16-line
   quantization or the line-prefix decode.
3. The **detector** in `src/voyager_flyby/bands.py` is not trustworthy. See
   §1.6. The user's decision (2026-08-24) is to **hand-sort rather than keep
   tuning it**, so do not spend more effort on thresholds unless asked. §5 is
   the reason this matters less than it did: the brightness fix does not need
   the detector.
4. `inv band-review` renders the current classification into
   `output/horizontal_band/{has_band,no_band}/` for that hand sort.
5. New artifact categories get a new `## N.` section in this file, in the same
   shape: symptom → evidence → cause → prevalence → treatment → status. §6 has
   the method that has worked twice, in cost order — **metadata before
   archives**.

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

> **Superseded — see §4.2.** This decode did not reproduce on four other
> products; no prefix offset was found carrying a samples-per-line field. The
> conclusion below stands on the zero data and the archive's own text, which are
> independent of it. Use the zero-data test for anything new.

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

> **True of these four products only — see §4.2.** Other frames lose runs of
> 1–7 lines that start anywhere. There are at least two loss granularities.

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

> **Corroborated, and put in range, by §4.4.** An independent sweep counts
> **480 frames (3.31%)** losing 60 rows or more, and **1,365 (9.42%)** losing
> any interior rows at all. The two agree at the "band of consequence" size;
> the larger figure is the same artifact counted down to a few lines.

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

# 3. Vidicon read-out editing ("Saturn boxed in from both sides")

**Cause: settled, and it is not damage.** The spacecraft only ever read that
part of the vidicon. The dark side bars are the part of the target that was
never scanned out, to fit the image into a real-time downlink. It is declared
in the label — `EDIT_MODE_ID` — so unlike every other artifact in this
catalogue, **it needs no detector at all**.

**Examples:** export `export_saturn_stabilized_20260824_062848`, frames `04131`
`04133` `04135` `04265` `04405` `07897` `07905` `07913` `07921` `08045`-`08047`
`08612` `08613` `04679`-`04681` `04806`-`04808` `05146`-`05219` `05914` `05915`.

## 3.1 Symptom

Two dark bars, one hard against each side of the frame, with a bright central
strip carrying Saturn. The bars are *noisier* than the sky (the §1.2
signature — their noise is the dark frame's, none of it is the scene's), and
the sky between them renders mid-grey rather than black. The bar width takes
one of exactly two values.

## 3.2 Three of the batches are one artifact

The three separate questions — "Saturn looks boxed in from both sides", "what
are the bars here", "what is the deal with these vertical bars" — are the same
thing:

| batch | n frames | `EDIT_MODE_ID` | camera |
|---|---|---|---|
| "boxed in from both sides" | 14 | `1:2` (Oct), `3:5` (Dec) | narrow angle |
| "what are the bars" | 6 | `1:2` | wide angle |
| "these vertical bars" | 20 | `1:2`, `3:5` | wide angle |

Every frame in all three carries `EDIT_MODE_ID != "1:1"`, and no other frame in
any batch does. The split is exact.

## 3.3 Evidence — measured in `_RAW`, before any processing

The raw 800×800 product is zero outside a fixed, centred window of **samples
within every line**, on all 800 lines:

| product | `EDIT_MODE_ID` | non-zero raw samples | window | of 800 |
|---|---|---|---|---|
| `C3464831` | `1:2` | 400 on 798/800 lines | samples 200–599 | 1/2 exactly |
| `C3486438` | `3:5` | 480 on 800/800 lines | samples 160–639 | 3/5 exactly |

Both windows are centred on the line (200 = 800/4; 160 = 800/5). The ratio in
the label *is* the fraction of each line that was read.

After GEOMA the kept window lands at a fixed place in the 1000-px GEOMED grid.
Measured over **every** edited frame, not a sample:

| `EDIT_MODE_ID` | n | GEOMED kept columns | width (median) | width p5–p95 |
|---|---|---|---|---|
| `1:2` | 188 | 263–732 | 470 px | 398–471 |
| `3:5` | 920 | 216–780 | 565 px | 561–566 |

The window is stable to a pixel or two across the whole set, so a fixed
per-mode mask is sound. Pedestal depth in the bars: median −255 DN (`1:2`),
−154 DN (`3:5`).

## 3.4 What the archive says (public domain)

The PDS data dictionary shipped in the volume
(`VGISS_6101/DOCUMENT/PDSDD.TXT`) defines the keyword outright:

> The edit_mode_id element indicates **the amount of data read from an imaging
> instrument's vidicon**. '1:1' indicates the full-resolution of the vidicon.
> Example values: (Voyager) 3:4, 1:2, 1:3, 1:5, and 1:1.

The volume's instrument catalog (`CATALOG/VG1NINST.CAT`, identical modes in
`VG1WINST.CAT`) enumerates the flight modes, and the phrase that matters is
**"centered frame"**:

> Instrument Mode 'IM9' — Data Path Type: REALTIME — Scan rate (minor
> frame:line) is 3:1, **centered, approx. 480 pix/line** (Jupiter and Saturn)
>
> Instrument Mode 'IM4' — Scan rate is 1:1, **centered frame, 608 pix/line**
>
> Instrument Mode 'IM6' — Scan rate is 1:1, **centered frame, 440 pix/line**
>
> Instrument Mode 'IM8' — Scan rate is 1:1, **centered frame, 272 pix/line**
>
> Instrument Mode 'IM2' — **Data Path Type: RECORDED DATA PLAYBACK** — Scan
> rate is 1:1, **full frame image, 800 pix/line**

IM9's 480 pix/line is exactly our measured `3:5` window. The documented
"centered frame" widths (800, 608, 480, 440, 272, 160, 80) line up with the
data dictionary's ratios (1:1, 3:4, 3:5, 1:2, 1:3, 1:5, …); our `1:2` frames
measure 400 rather than the catalog's "approx. 440", and the catalog says
"approx.", so the measurement is taken as authoritative.

And the mechanism, from the same catalog's electronics section:

> The signal chain consists of the analog signal amplifiers, bandpass filters,
> and an eight bit analog-to-digital converter. **The digital output is sent to
> the Flight Data Subsystem (FDS) for editing.**

**Every edited mode is `REALTIME`; the full-frame mode is `RECORDED DATA
PLAYBACK`.** Editing is a downlink-bandwidth measure, and the archive says so
in the mode table. Confirmed against our own data: all 1,108 edited frames have
an Earth-received time ~1.4 h after the shutter (light time — real time), and
**not one** of them is a tape playback.

## 3.5 Why the boxes appear to dodge Saturn

They don't. The read window is always geometrically centred on the vidicon —
the catalog's "centered frame" — and the scan platform was aimed at Saturn, so
Saturn is near frame centre. The window did not avoid the planet; the pointing
put the planet inside the window. This is worth stating plainly because the
apparent intentionality is what makes the artifact look like a processing bug
rather than an instrument mode.

## 3.6 Prevalence — exact, from metadata

| | frames | share of 14,486 `is_used` |
|---|---|---|
| `1:2` | 188 | 1.30% |
| `3:5` | 920 | 6.35% |
| **any editing** | **1,108** | **7.65%** |

By month: Aug 0, Sep 0, Oct 41, Nov 435, Dec 632. Nothing before 1980-10-26 —
editing begins as the encounter's data volume rises.

**In the film as rendered:** 592 of the 9,186 video sources (6.4%) — 476 at
`3:5`, 116 at `1:2` — in **28 separate stretches**. The longest runs 208
consecutive frames (**6.9 s** at 30 fps, starting at output frame 7,554);
the next are 3.6 s, 1.7 s, 1.6 s and 1.4 s. This is not a speckle of odd
frames; it is several seconds at a time of Saturn in a box.

## 3.7 Why it wrecks the brightness — measured

Same mechanism as §1.4 and worse. The unread region is ~40–50% of the frame and
is far the darkest thing in it, so the export's `p1/p99` low threshold lands
inside it:

| product | mode | `p1` as-is → sky renders at | `p1` with the unread region masked → sky |
|---|---|---|---|
| `C3488737` | `1:2` | −514 → **56**/255 | 0 → **0**/255 |
| `C3470725` | `1:2` | −850 → **78**/255 | 0 → **0**/255 |
| `C3461703` | `1:2` | −204 → **40**/255 | 0 → **0**/255 |
| `C3560113` | `3:5` | −276 → **59**/255 | −24 → **6**/255 |
| `C3554209` | `3:5` | −267 → **76**/255 | −21 → **8**/255 |
| `C3559025` | `3:5` | −210 → **243**/255 | −5 → **10**/255 |

`C3559025` is the extreme: `p99` lands at 10 DN, so the frame renders as
near-white sky. And because edited and unedited frames interleave, the level
steps every frame — the same flicker `KI-22` was, from a different cause.

## 3.8 The label is not always right

Three frames carry `EDIT_MODE_ID = "1:1"` and visibly carry the `3:5` bars:

| product | time | measured left / centre / right DN |
|---|---|---|
| `C3517259` | 1980-11-20 14:54:11 | −164 / −4 / −171 |
| `C3517303` | 1980-11-20 14:59:47 | −178 / −1 / −146 |
| `C3535304` | 1980-11-26 15:00:35 | −177 / −5 / −146 |

Their kept window (GEOMED columns 216–780) is the `3:5` window to the pixel.
These were found by looking for a column-direction pedestal on frames the label
called unedited, so the sweep is what caught them; there may be more among
frames where a row-direction dropout masks the test. **Consequence for the
fix:** a treatment keyed purely on `EDIT_MODE_ID` misses these three. The
floor-clamped percentile in §5 does not, because it never consults the label.

## 3.9 Treatment

Two independent halves, and they are worth keeping separate because one is
required and the other is taste.

1. **Stop the unread region setting the brightness.** Required — it is the
   larger harm, exactly as in §1.4. Either mask by `EDIT_MODE_ID` (exact for
   1,105 of 1,108) or use the label-free floor in §5 (exact for all of them,
   plus every other class). **Prefer §5.**
2. **Stop the bars being visible.** Optional. The clean way is to treat an
   edited frame as a *smaller source frame*: crop the source to its read window
   before placement. The crop is centred, so the frame centre — and therefore
   `center_row` / `center_col`, the SPICE geometry and the scale schedule — is
   unchanged, and the export's existing fill-with-`p01` path renders the
   uncovered canvas black. The bars stop being bars and become the moving black
   margin the film already has and `SPEC.md` already calls wanted. No new
   concept, no new stage, no per-frame hand work.

Nothing here needs a frame discarded. All 1,108 are good pictures of Saturn
that were transmitted narrow.

---

# 4. Telemetry line loss, generalised — the "big swatch" and "many thin lines"

**Cause: settled — it is §1's artifact across its full range.** §1 characterised
one size of it. The two remaining batches are the same physical event at the
extremes: one enormous loss, and many small ones.

**Examples:** "big swatch" — frames `00451` `00565` `00679` `03967` =
`C3273347` `C3279251` `C3285153` `C3434033`. "Lots of lines" — frames `04175`
`04974`-`04976` `04986` `04989` = `C3442004` `C3480150` `C3480157` `C3480204`
`C3480526` `C3480636`.

## 4.1 The three flavours, measured in `_RAW`

| flavour | product | lost lines | runs | run lengths |
|---|---|---|---|---|
| §1 mid-size band | `C3250021` | 96 | 1 | 96 |
| **leading loss ("big swatch")** | `C3273347` | **474** | **1** | one run, lines **0–473** |
| **fine-grained ("many lines")** | `C3442004` | 132 | **25** | 1,2,3,4,5,6,7,41 |
| fine-grained | `C3480150` | 108 | 14 | 2,3,5,6,7,8,15,16,24 |

The "big swatch" is not a swatch laid over the image. It is the **first 59% of
the frame never arriving**: raw lines 0–473 are exactly zero, in one unbroken
run, and everything from line 474 on is complete. Saturn is in the surviving
part, which is why the frame reads as a picture with a lid on it. In GEOMED the
boundary lands at row 578–617, and it is the same boundary in three frames
taken days apart (578, 578, 580) because the loss is the same size, not because
anything is fixed in detector coordinates.

## 4.2 Correction to §1.2 — the 16-line quantization does not generalise

§1.2 reports every measured loss as "a whole multiple of 16 image lines
starting on a 16-line group boundary". That holds for its four products. It is
**false for both new flavours**:

| product | lengths all ≡ 0 mod 16 | starts on a 16-boundary |
|---|---|---|
| `C3273347` | no (474) | yes (line 0) |
| `C3442004` | no (1,2,3,4,5,6,7,41) | no (starts mod 16 spread over 2,5,7,8,15) |
| `C3480150` | no (2,3,5,6,7,8,15,16,24) | no |

So there are at least two loss granularities: whole telemetry blocks (§1) and
individual lines (§4). Treat §1.5's height histogram — the spike at 91–107
GEOMED rows — as describing the block-loss flavour only.

**Also not reproducible:** §1.2's line-prefix decode. Searching all 224 prefix
byte offsets in both endiannesses on `C3273347`, `C3442004`, `C3464831` and
`C3486438` found **no** offset carrying a samples-per-line field that reads 800
on full lines and 0 on empty ones — including the stated 174–175. On
`C3273347` no prefix byte at all is constant-and-different between the 474
empty lines and the 325 full ones. The prefix is *sparser* on empty lines (~6
non-zero bytes vs ~14), so something is there, but not the documented field at
the documented place. This does not overturn §1's conclusion, which the zero
data, the 16-line quantization and the archive's own text establish
independently. **Use the zero-data test, not the prefix**, for anything new; it
is direct and it worked on every product tried.

## 4.3 The downlink path — what it explains, and what it does not

`EARTH_RECEIVED_TIME − IMAGE_TIME` separates cleanly into two populations:
~1.35–1.6 h (one-way light time — **real-time downlink**) and 3 h to weeks
(**tape-recorded playback**). 2,483 of 14,486 `is_used` frames (17.1%) are
playbacks.

Line loss tracks it:

| | n | frames with interior line loss |
|---|---|---|
| recorded playback (lag > 4 h) | 2,483 | **21.6%** |
| real time (lag ≤ 4 h) | 12,003 | **6.9%** |

A 3.1× difference — and it is concentrated in the large losses rather than
spread evenly, which is the part that matters:

| flavour | n | share that are playbacks (base rate 17.1%) |
|---|---|---|
| **leading loss ("big swatch")** | 88 | **85.2%** |
| ≥60 rows lost | 480 | 57.7% |
| any interior loss | 1,365 | 39.3% |
| **fine-grained, ≥5 separate runs** | 125 | **16.0%** |

The "big swatch" is a playback artifact almost to the exclusion of anything
else — 85% against a 17% base rate, and all four of the batch's examples are
playbacks, at 12.0, 14.0, 14.0 and 27.2 h. Losing the first 59% of a frame is
what a playback that started late looks like.

The fine-grained flavour is the opposite and the finding is worth stating
plainly because it contradicts the tidy version of the story: at 16.0% it sits
**at** the base rate, so it is not a playback artifact at all. Many small losses
scattered through a frame is a marginal real-time link, not a tape problem. Two
mechanisms, not one.

*(An earlier pass reported 74.6% vs 8.7% here. That counted the universal
top-edge run of §4.4, which is present on essentially every frame and turned a
near-universal feature into an apparent correlation. The interior-only figures
above are the honest ones.)*

This is the coherent story the two artifacts share, and it is the archive's own
division: the FDS **edits** an image to fit a real-time link (§3), and **records
it whole** otherwise (`IM2`, "RECORDED DATA PLAYBACK, full frame image, 800
pix/line") — where what can go wrong instead is losing part of the playback.
Two artifacts, one constraint: 1980 downlink bandwidth.

## 4.4 Prevalence

Measured over the frame **interior** (GEOMED rows 70–930) against an absolute
threshold of −30 DN on the row-median profile. The interior restriction is
load-bearing: **every** frame carries a lost run at the very top — §1.2's
universal 19 raw lines, the thin dark arc across the top of every exported
frame — and counting it flags the whole archive.

| | frames | share of 14,486 `is_used` |
|---|---|---|
| **interior line loss, any amount** | **1,365** | **9.42%** |
| … 3–8 rows | 634 | 4.38% |
| … 9–19 rows | 109 | 0.75% |
| … 20–59 rows | 142 | 0.98% |
| … 60–199 rows | 344 | 2.37% |
| … 200–499 rows | 120 | 0.83% |
| … 500+ rows | 16 | 0.11% |
| ≥ 20 rows lost | 622 | 4.29% |
| ≥ 60 rows lost | 480 | 3.31% |
| ≥ 5 separate runs (fine-grained) | 125 | 0.86% |
| leading loss ("big swatch") | 88 | 0.61% |

**This corroborates `KI-25` rather than replacing it.** Its 3.0% figure came
from `bands.py`, which is tuned for a band of consequence; the ≥60-row count
here is **3.31%**, from an independent measurement. The two agree. The 9.42%
total is the same artifact counted down to a few lines, most of which nobody
would notice.

Union with §3, since some frames carry both: **2,387 frames, 16.5%** of
`is_used` carry either line loss or read-out editing.

Validated by eye rather than asserted (`KI-26`'s lesson): a six-per-bucket
sheet with the flagged rows outlined is `scratch/artifacts/validate.png`. What
it showed, and what the numbers above already reflect, is that the un-restricted
count was dominated by the universal top-edge run.

**Known residual false positive:** 25 frames sit below the threshold over ≥90%
of the interior, which is not line loss but a whole-frame negative pedestal —
`triage`'s `dc_offset` class, and `KI-26`'s first named failure. They are
excluded from every figure above.

## 4.5 Treatment

Unchanged from §1.7 and still unbuilt, with one addition:

1. **Keep the loss out of the percentiles** — see §5, which now covers this
   flavour and §3's as well.
2. **Fill lost lines to the local sky level** so they stop reading as black
   bars. Undoing a dark-current subtraction applied to absent data, not
   inventing scene content.
3. **Discard only where the loss crosses Saturn.** Computable from the geometry
   stage, not hand-judged.

For the "big swatch" flavour specifically, (3) is the operative one: losing
59% of the frame leaves a real picture only when Saturn is in the surviving
part — which, in all four examples, it is.

---

# 5. One treatment covers every class, and needs no classifier

The single most useful result of this batch. Every artifact in §1, §3 and §4
harms the film the same way — a region built from **absent data carries a large
negative pedestal**, the export's `p1` lands inside it, and the whole frame is
relevelled. The bar or box being visible is the lesser problem in all of them.

That shared mechanism has a shared fix that requires no detection, no
classification, and no label: **compute the percentiles only over pixels above
an absolute floor.** Calibration removes the dark current, so a healthy sky sits
within a few DN of zero and nothing real sits far below it — the same argument
that made `bands.py` use an absolute threshold, applied where it actually pays.

With `FLOOR = −40 DN`, the level the sky renders at (0 = black):

| class | product | sky now | sky floored |
|---|---|---|---|
| §3 edit `1:2` | `C3464831` | 108 | **6.8** |
| §3 edit `1:2` | `C3503628` | 139 | **10.7** |
| §3 edit `3:5` | `C3559025` | 243 | **10.5** |
| §3 edit `3:5` | `C3557421` | 100 | **11.1** |
| §4 leading loss | `C3273347` | 180 | **6.9** |
| §4 leading loss | `C3279251` | 145 | **6.1** |
| §4 fine-grained | `C3442004` | 44 | **1.5** |
| §4 fine-grained | `C3480150` | 60 | **6.8** |
| §1 band | `C3250021` | 66 | **2.5** |
| §1 band | `C3255641` | 104 | **6.6** |

Five artifact classes, one line of code, no thresholds to tune per class.

**Safety, measured on 400 random unedited frames** — the test that matters,
because a fix that quietly damages the 93% is not a fix:

| | median | p5 | p95 |
|---|---|---|---|
| Δ `p01` | 0.00 | 0.00 | +35.05 |
| Δ `p99` | 0.00 | 0.00 | +13.00 |
| Δ sky level (0–255) | **0.00** | −9.89 | **0.00** |
| fraction of ROI excluded | 0.00 | 0.00 | 0.03 |

The floor changes nothing on a healthy frame (median Δ zero on every measure)
and — the property worth relying on — **it never makes a frame brighter**: the
p95 of Δ sky is 0.00, so the correction is one-sided. The 17 of 400 frames
where it excluded >5% of the ROI are frames that carry an artifact of their own.

**Where it belongs.** Future work item 5 (the brightness map), which is
replacing the percentile stretch anyway — the §1.7 sequencing note applies
unchanged. It is a change to `normalize`'s ROI, so it needs
`inv mark-dirty normalize && inv normalize`, and nothing else in the pipeline
moves. `KI-25`'s "blocked in practice on `KI-26`" no longer holds: the
brightness half of `KI-25` does not need the detector that `KI-26` says is
untrustworthy.

**What it does not do.** It fixes the relevelling, not the visibility. The black
bar and the dark side boxes are still on screen afterwards; §3.9 (2) and
§4.5 (2) are the treatments for that, and they are separable and optional.

## 5.1 Built in turn 13 — measured on the real archive

`turns/13/plan.md` is the build. `NORMALIZE_PEDESTAL_FLOOR_DN = -40.0` in
`voyager_flyby.stretch`, shared by the `normalize` stage and
`triage.stretch_pipeline`. All 14,486 frames re-normalized and compared against
a copy of the previous `histogram_norm`:

| | |
|---|---|
| thresholds changed | 6,806 (47.0%) |
| … of the 188 `1:2` frames | **188 / 188** |
| … of the 920 `3:5` frames | **919 / 920** |
| frames rendered **brighter** | **0** |
| frames rendered darker | 4,790 |
| frames pushed to degenerate thresholds | **0** |

The zeros are the ones that matter. One-sidedness was a predicted property of
the design and it holds on the real archive, not just on 400 sampled frames — so
the change could be applied to every frame without reviewing them.

Sky level across the archive (0 = black): p90 **125.8 → 46.5**, p99 249.1 →
191.2. Of the 3,192 frames whose sky rendered above 30/255, the median drops
from 101.6 to 37.7.

The one `3:5` frame the floor did not touch, `C3489443`, simply has no pixel
below −40: its unread flanks are not deeply negative. Nothing fired; there was
nothing to do.

## 5.2 What the floor does **not** fix, now cleanly separated

1,135 frames (7.8%) still render sky above 100/255, and the floor is not
failing on them — it applied (`p01 >= -40` on 1,133 of the 1,135). They are a
different defect that the fix has now isolated:

| | these 1,135 | everything else |
|---|---|---|
| median `p01` | −8 | — |
| median `p99` | **4** | — |
| median dynamic range `p99 − p01` | **12 DN** | **861 DN** |

A frame with 12 DN of range has essentially no signal, so `p99` lands on sky
noise and the noise is stretched across the full output range. That is the
**upper** threshold failing, which is `KI-12` (`C3494104`, the faint ring frame)
and belongs to item 5 proper. All 1,135 are narrow angle, at a median exposure
of 3.84 s against 1.92 s for the rest — long exposures of something faint.

This is worth stating as a result rather than a caveat: before the floor, the
lower- and upper-threshold failures were mixed together in one population of
"washed-out frames". They are now separable, and only the second remains.

---

# 6. Categories not yet examined

> **Continued in `turns/15/artifact_catalog.md`**, which picks up the numbering
> at §7 and diagnoses four more classes found by watching the turn-13 render:
> bright *noise* bands (§7 — the opposite of §1, lines decoded as random bytes
> rather than lost), the camera-cut overexposure (§8, `KI-12` at 0.8% subject
> size), ring visibility (§9, two causes), and a **defect in the PDS archive
> itself** (§10 — the `_CALIB` product at half scale while `_RAW` is correct).
> §7 closes "bright bars" and "noise" below.

From item 3's original wording, still open: **bright bars** and **noise**.

"Cut-off" and "incomplete" are now settled — both are §4, telemetry line loss,
which is also what §1 is. The remaining two may not be separate artifacts
either; check them against §4 first.

One lead already in hand for "noise": the fine-grained frames of §4 also carry
isolated saturated pixels (`C3480150`: 1,975 samples ≥250 DN, of which 1,899
are **single** pixels wide). But their rate is **not** elevated against clean
frames from the same day (flagged median 44, others median 0 but p90 93 and max
18,055), so isolated hot pixels are not what distinguishes those frames and the
speckle wants its own investigation rather than being folded into §4.

Method that settles a new class, in order of cost:

1. **Check the metadata first.** `EDIT_MODE_ID`, `SCAN_MODE_ID`,
   `SHUTTER_MODE_ID`, `EARTH_RECEIVED_TIME − IMAGE_TIME` and `EXPOSURE_DURATION`
   are all in `image_metadata` / `pvl_json`. §3 was settled this way before a
   single archive was opened.
2. **Then the `_RAW` zero pattern**, which is direct. Do *not* rely on the line
   prefix (§4.2).

```
tar -xzf source_files/VGISS_61NN.tar.gz --occurrence \
    VGISS_61NN/DATA/CNNNNNXX/CNNNNNNN_RAW.IMG
# 804 records of 1024 bytes: 1 VICAR header, 2 engineering table,
# 4..803 image (800 lines of 224 prefix + 800 data), 804 extension header
```

3. **The volume's own `CATALOG/` and `DOCUMENT/`** are more useful than the web
   and are already local. `CATALOG/VG1NINST.CAT` and `VG1WINST.CAT` enumerate
   every flight instrument mode with its data path; `DOCUMENT/PDSDD.TXT` defines
   every label keyword. Both settled §3. Web search on Voyager edit modes
   returned nothing the volume did not already state better.

## 6.1 Artifacts of this investigation, on disk

- `scratch/artifacts/sweep.sqlite` — per-frame row/column pedestal geometry for
  all 14,486 `is_used` frames.
- `scratch/artifacts/recount.sqlite` — the interior-only recount behind §4.4.
- `scratch/artifacts/{sweep_geomed,recount,validate,look}.py` — the sweeps, the
  validation sheet, the contact-sheet helper.
- `scratch/artifacts/verify_floor.py` + `histogram_norm_before.sqlite` — the
  §5.1 before/after comparison. The backup copy is what makes "0 frames rendered
  brighter" checkable rather than asserted; keep it until the render is judged.
- `scratch/artifacts/before_after.png` — ten real frames under the old and new
  thresholds, one over the other.
- `scratch/artifacts/validate.png` — flagged rows outlined, six frames per
  loss-size bucket.
- `scratch/artifacts/raw/` — extracted `_RAW` products and the volume's
  `CATALOG/` and `DOCUMENT/` directories.
