# Visual artifact catalogue, part 2 — findings from the turn-13 render

Continues `turns/12/artifact_catalog.md`, which settled the horizontal dropout
band (§1), the reseau residue (§2), vidicon read-out editing (§3) and telemetry
line loss (§4). Section numbering continues from there: this file starts at §7.

Source of the cases: the user watched
`output/export_saturn_stabilized_20260825_125156` in full and reported four
classes of remaining weirdness. This file diagnoses them. **Nothing here is
built or changed** — it is written to be read before deciding what, if anything,
to do.

**The headline: one of the four is a defect in the PDS archive itself.** The
raw spacecraft data is correct and the archive's calibrated product is wrong.
That is a different kind of finding from anything in part 1, where every cause
traced back to 1980 downlink physics.


## Summary

| § | user's description | cause | where it comes from | new? |
|---|---|---|---|---|
| 7 | "white horizontal bar through Saturn" | telemetry decoded as **random noise**, not lost | 1980 downlink | **new** |
| 8 | "NA→WA switch overexposes Saturn" | subject drops below 1% of frame, `p99` lands on sky | our stretch (`KI-12`) | known cause, new instance |
| 9 | "rings bright, then barely visible" | two different causes — see §9 | our stretch + the data | partly new |
| 10 | "Saturn suddenly small, then back" | **the archive's calibrated product is at half scale** | **PDS archive defect** | **new, and the most serious** |


---

# 7. Bright noise bands ("white bar through Saturn")

**Cause: settled.** Telemetry that arrived as *random bytes* rather than as
data. Distinct from `KI-25`, where the lines arrive as exact zeros.

**Examples:** frames `01341` `01538` `02530` `03197` `03884` `03885` `06912` =
`C3312248` `C3314230` `C3361927` `C3397333` `C3430151` `C3430157` `C3532224`.

## 7.1 Symptom

A bright band crossing the full width of the frame — sometimes a thin bar
straight through Saturn (`01341`), sometimes a block covering the bottom third
(`03197`, `03884`). Where `KI-25`'s band is black, this one is white and
visibly *speckled*.

## 7.2 Evidence — it is in `_RAW`, and it is noise

Measured on the 8-bit `_RAW` product, before any archive processing:

| product | bright runs (start line, length) |
|---|---|
| `C3312248` | (325, 10) |
| `C3314230` | (668, 20), (697, 2) |
| `C3397333` | (685, 115) |

The decisive measurement is the *distribution*, not the level. Comparing the
band against clean sky **in the same frame**:

| | mean | std | octile occupancy | adjacent-sample correlation |
|---|---|---|---|---|
| `C3312248` band | 123.7 | 75.3 | flat (0.115–0.154) | **+0.07** |
| `C3397333` block | 126.9 | 74.3 | flat (0.123–0.130) | **−0.00** |
| `C3312248` clean sky | 11.4 | 2.7 | all in the lowest octile | **+0.93** |

A uniform distribution over 0–255 has mean 127.5 and std 73.9. The bands match
both to within a percent, occupy all eight octiles evenly, and have **zero
correlation between neighbouring samples** — while real sky in the same frame
correlates at +0.93. These lines are not a faint scene, not a pedestal, and not
saturation. They are **decoded noise**: the receiver emitted random bytes.

## 7.3 Why this is a *third* downlink failure mode

Part 1 established that the Flight Data Subsystem answered 1980's bandwidth
limit two ways — editing the frame (`KI-27`) or recording it whole. This is a
third thing that goes wrong on the link itself:

| | in `_RAW` | after calibration | on screen |
|---|---|---|---|
| `KI-25` dropout | exactly **0** | large **negative** pedestal | black bar |
| **§7 noise band** | **uniform random 0–255** | large **positive** level | white speckled bar |

They are opposites, and they break the stretch in opposite directions: a
dropout drags `p01` down, a noise band pushes `p99` up. The turn-13 pedestal
floor fixes the first and does nothing for the second.

**Not 16-line quantized.** Run lengths are 10, 20, 2 and 115 and the starts do
not fall on 16-line boundaries, so this is the fine-grained loss granularity of
`turns/12/artifact_catalog.md` §4.2, not the whole-block one.

## 7.4 One of the seven is a different thing

`C3532224` (frame `06912`) has **no** bright rows by the row-median test. It is
a low-signal frame (`p99` = 212) whose own noise is amplified by the stretch —
closer to `KI-12` than to §7. It was reported in the same batch because it looks
similar on screen; it is not the same defect.

## 7.5 Prevalence — not measured, and the reason matters

**Six confirmed, found by watching.** The known list, for whoever picks this up:

| product | frame | what it looks like |
|---|---|---|
| `C3312248` | 01341 | thin noise bar straight through Saturn |
| `C3314230` | 01538 | thin bar plus a block across the bottom |
| `C3361927` | 02530 | block over the lower frame |
| `C3397333` | 03197 | block across the bottom third |
| `C3430151` | 03884 | speckled block |
| `C3430157` | 03885 | speckled block |

(`C3532224`, frame 06912, was reported with these but is §7.4 — a different
thing.)

**The clean detector only works on `_RAW`, and this is worth knowing before
anyone tries.** The zero-correlation test is decisive on the raw product and
completely destroyed by the archive's geometric correction: `GEOMA` resamples
800→1000 by interpolation, which *manufactures* correlation between neighbouring
samples. Measured on `C3312248`, the same band:

| | adjacent-sample correlation |
|---|---|
| in `_RAW` | **+0.07** (noise) |
| in `_GEOMED` | **+0.93** (indistinguishable from real scene) |

A GEOMED-side substitute was attempted — row median far above sky combined with
high-frequency power — and **it does not separate**: on `C3397333` the noise
block and the brightest genuine Saturn rows both measure 44–45× the sky's
high-frequency level. Bright noise and a bright planet look alike once
interpolation has smoothed the noise.

So a reliable census needs a sweep over `_RAW` across the 22 archives. That is
a real piece of work and it belongs with future work item 5, which is where the
result would actually be used. Deferred deliberately (user decision,
2026-08-26): document the known frames, do not act on them yet.

## 7.6 Treatment options (none implemented)

1. **Exclude the band from the percentiles**, exactly as the turn-13 floor does
   at the other end. A noise band is not scene content and should not set `p99`
   any more than a dropout should set `p01`. This is the symmetric fix and it is
   cheap.
2. **Fill the band**, as for `KI-25`. Same argument, same objection.
3. **Detect and drop the frame** where the band crosses Saturn — `01341` has a
   noise bar straight through the planet and no stretch will rescue it.

The zero-correlation signature makes (1) and (3) reliable in a way `KI-26`'s
level-based detector is not, because it does not depend on the frame's
brightness at all.


---

# 8. The camera switch overexposes Saturn

**Cause: settled, and it is ours, not the archive's.** This is `KI-12` — the
upper threshold landing on background — firing predictably at a camera cut.

**Examples:** frames `04519`–`04524`, 1980-10-28/29, the `CAMERA_SWITCH_START`
transition.

## 8.1 Measured

The `p1/p99` stretch works when the subject occupies enough of the frame for
`p99` to land *on* it. At the cut, the plate scale changes by 7.5×, so the
fraction of the **source** frame Saturn covers collapses:

| product | camera | Saturn as % of source frame | `p99` | disc DN | renders at |
|---|---|---|---|---|---|
| `C3449228` | NA | **44.8%** | 1270 | 1071 | 215/255 |
| `C3449412` | NA | 45.1% | 1617 | 676 | 107/255 |
| `C3449416` | NA | 45.1% | 806 | 445 | 141/255 |
| `C3449423` | **WA** | **0.8%** | 310 | 802 | **255/255** |
| `C3449437` | WA | 0.8% | 249 | 564 | **255/255** |
| `C3449451` | WA | 0.8% | 397 | 1105 | **255/255** |

Above the cut Saturn covers 45% of the frame, so the 99th percentile sits on the
planet and the disc renders with detail. Below it Saturn covers **0.8%** — under
one percent — so the 99th percentile sits on empty sky and the entire disc
clips to pure white.

`KI-12`'s wording is exact: *"a subject smaller than 1% of the frame, where p99
lands on empty sky"*. This is that, at 0.8%.

## 8.2 Why it "gets better over time"

Because Voyager is closing. Saturn grows in the wide-angle frame until it again
covers more than a percent or so, at which point `p99` climbs back onto the
planet and the exposure looks right again. Nothing recovers — the frames in
between are clipped, and clipping destroys information rather than
misrepresenting it.

## 8.3 Treatment

This is future work item 5's core problem and it should be fixed there rather
than patched here. The `triage` module already carries the alternative as a
named stretch: `wide` (p0.5/p99.9) exists precisely for this and is the panel
`KI-12` was written against. What item 5 needs is to choose the upper percentile
**per frame from the subject's predicted angular size**, which `spice_geometry`
already stores — the information is present, it is simply not consulted.

Note this is the *same* defect as the 1,135 residual frames identified in
`turns/12/artifact_catalog.md` §5.2 after the pedestal floor landed. It is now
the largest known brightness defect.


---

# 9. Rings brightly visible, then barely visible

**Two different causes wearing the same appearance.** The user gave two example
sets and they are not the same problem, which is worth separating before either
is acted on.

## 9.1 Second example (`07772`–`07775`) — this is §8 again

At `CAMERA_SWITCH_END` (1980-12-01 21:00):

| frame | product | camera | Saturn as % of source frame | `p99` |
|---|---|---|---|---|
| `07772` | `C3551023` | WA | **0.5%** | **37** |
| `07773` | `C3551030` | WA | 0.5% | 40 |
| `07774` | `C3551034` | NA | 28.9% | 980 |
| `07775` | `C3551041` | NA | 28.9% | 1273 |

The wide-angle frames have `p99` = 37–40 DN, so everything above 37 DN renders
white — the rings blow out and read as brilliant. The narrow-angle frames
immediately after have `p99` ≈ 1000, so the same rings render dark. The rings
did not change; the black-and-white points did, by a factor of 25.

Same root cause as §8, at the other camera cut. Fixing §8 fixes this.

## 9.2 First example (`05830`, `05880`–`05883`) — exposure and filter

Here the subject size is *not* the problem: all these frames have Saturn at
24–100% of the frame, so `p99` lands on the planet in every one. What differs is
the exposure and the passband, interleaved minutes apart:

| frame | product | filter | exposure | `p99` |
|---|---|---|---|---|
| `05830` | `C3497511` | VIOLET | 0.72 s | 821 |
| `05880` | `C3501811` | CLEAR | **15.36 s** | 1658 |
| `05881` | `C3501822` | CLEAR | **15.36 s** | 1664 |
| `05882` | `C3501934` | BLUE | **0.24 s** | 825 |
| `05883` | `C3502004` | VIOLET | 0.72 s | 596 |

A **64× exposure range** inside 90 minutes, through filters of very different
width. The long CLEAR frames record the rings far above the noise floor; the
0.24 s BLUE frame does not, and no per-frame linear rescale can put them on the
same footing, because the information is not equally present.

**This one is honestly not fully settled.** I measured the exposure and filter
spread and the resulting `p99`, but I did not isolate the ring surface
brightness itself — an annulus probe at 1.3–2.2 Saturn radii returned near-zero
median on every frame, because at these ranges the annulus is mostly gaps,
shadow and off-frame area. So *"the rings are genuinely near the noise floor in
the short exposures"* is the probable mechanism, not a demonstrated one. What
would settle it: measure the ring brightness inside the projected ring ellipse
(the geometry stage already stores what is needed to construct it) rather than
in a circular annulus.

Filter reconciliation is future work item 6 and explicitly waits until item 5
ships. **Exposure is not currently considered anywhere in the pipeline**, which
is worth recording on its own: `exposure_duration` sits in `image_metadata`,
unused.


---

# 10. Saturn suddenly small — an archive defect

**Cause: settled, and it is the most consequential finding in this batch. The
PDS archive's calibrated product is wrong. The raw spacecraft data is fine.**

**Examples:** frames `06833` `06834` (`C3520520`, `C3520527`), `06870`
(`C3530003`), `06924` `06925` (`C3532348`, `C3532355`). The user notes there are
others.

## 10.1 Symptom

Within a run of otherwise identical wide-angle frames, one or two show Saturn at
**half size**, offset toward the upper-left, on a noisier background. The
sequence returns to normal immediately afterwards.

## 10.2 It is not a real size change, and not our scaling

Adjacent frames of the same sequence are identical in every respect that could
change apparent size:

| | `C3520513` (normal) | `C3520520` (small) |
|---|---|---|
| time | 1980-11-21 16:41:23 | 16:46:59 (5.6 min later) |
| camera / filter / exposure / gain / scan / edit mode | WA / CLEAR / 2.880 s / LOW / 3:1 / 1:1 | **identical** |
| `HORIZONTAL_PIXEL_FOV` | 0.00337 | **identical** |
| distance to Saturn | 11.91 Mkm | 11.91 Mkm |
| SPICE predicted radius | 86.1 px | 86.0 px |

Every field of the PVL label is identical except the timestamps. Saturn's
angular size cannot change by a factor of two in 5.6 minutes, and our pipeline
applies the same `zoom` (3.88) to both.

## 10.3 Traced through the archive's own processing chain

Measured on the same sky area, with the predicted limb drawn at the same
angular radius on every panel
(`scratch/turn15/case4_stages_fixed.png`):

| stage | `C3520513` | `C3520520` | ratio |
|---|---|---|---|
| `_RAW` (800×800, 8-bit, as received) | extent 594 | extent 598 | **1.007** |
| `_CALIB` (800×800, 16-bit) | extent 309 | extent 146 | **0.472** |
| `_GEOMED` (1000×1000, what we ingest) | inherits it | inherits it | ~0.48 |

**The two `_RAW` frames are the same picture** — identical to within 1% at every
threshold from 100 to 240 DN, with the saturated crescent at area 3471 vs 3460
and centroids within 4 px. **The `_CALIB` products differ by a factor of two.**

Calibration is a per-pixel operation — subtract dark, divide by flat, scale. It
has no business resizing anything. Something in the archive's RAW→CALIB step
produced a geometrically shrunken image for these frames, and `GEOMA` then
faithfully reprojected the wrong picture.

The `GEOMA.TAB` reseau tables were checked and are **not** the culprit: they
differ between the two products only in the fourth decimal place.

### A correction, recorded because it nearly became a false finding

My first pass read `_CALIB` as big-endian starting one record late. The label
says `SAMPLE_TYPE = LSB_INTEGER` with the image at record 2 of 802×1600 bytes.
The byte-swapped read still produced *plausible-looking* images — the
solarised banding on the rings was the only tell — and would have supported the
same conclusion for the wrong reason. The numbers above are from the corrected
read. **Read the label before trusting a binary product**, and treat a
plausible-looking image as weak evidence that the read is right.

## 10.4 Prevalence

Scanned across 1980-11-21, measuring apparent extent against the SPICE-predicted
ring diameter for every wide-angle CLEAR frame:

```
71 of 73 frames        ratio 0.78 - 0.79     peak DN ~1010
 2 frames (C3520520,
           C3520527)   ratio 0.39            peak DN ~757
```

Utterly bimodal, with no intermediate cases — consistent with a discrete
processing failure rather than a continuous measurement effect. Note the peak DN
also drops to 0.75× on the affected frames, so whatever went wrong changed the
photometry as well as the geometry.

### The archive-wide search, and a detector that failed first

**The obvious detector does not work, and it is worth recording why.** Measuring
each frame's apparent extent (bounding box of the bright mask) against its
neighbours flagged **389** frames — almost all of them false. A single stray
bright pixel corrupts a bounding box, and in fainter frames that happens
constantly. The proof that it is broken: it scored two of the five
*hand-confirmed* half-scale frames as **larger** than their neighbours
(`C3520520` rel 1.39, `C3530003` rel 2.03). Exactly `KI-26`'s failure mode,
reached by a different route.

**What does work is the peak level.** The affected frames carry a peak DN of
733–739 where their neighbours sit at 960–1000, and the split is discrete:

```
WA CLEAR 2.88 s frames, n = 1232
   peak  400- 600 :     1
   peak  700- 760 :    18      <- every hand-confirmed frame is here
   peak  960-1000 :  1107
   peak 1000-1040 :    63
   peak >1040     :    43
```

Nothing at all between 600 and 700, or between 780 and 960. Generalising the
same test to every (camera, filter, exposure) population of 40+ frames:

| | |
|---|---|
| candidates archive-wide | **21** |
| all wide angle | 18 CLEAR/2.88 s, 2 CLEAR/0.96 s, 1 GREEN/1.92 s |
| dates | 1980-11-25 (8), 11-26 (7), 11-21 (2), 11-24 (1), plus 10-31, 11-12, 11-13 |

Written to `scratch/turn15/halfscale_candidates.json`.

**Confidence, stated honestly.** Five were confirmed by hand and four more were
spot-checked against pixels — all four measure 0.54–0.56 of predicted ring
diameter against controls at 0.77–0.78, so they are clearly undersized. The full
RAW→CALIB→GEOMED chain was traced on **one** frame, which is where the "exactly
half" figure comes from; I did not verify the precise scale factor on the other
twenty. This is a validated **candidate list**, not a census: populations under
40 frames were not examined, and the marker is calibrated per population, so a
lone affected frame in a small population would be missed.

## 10.5 Treatment options (none implemented)

Unlike everything else in both catalogues, **this one has a real fix available**,
because the correct data is on the volume:

1. **Re-derive the affected frames from `_RAW`.** The raw image is intact. We
   would have to apply our own dark/flat calibration and geometric correction,
   which is a substantial piece of work and duplicates what the archive is for —
   but it is the only option that *recovers* the frames.
2. **Detect and exclude them.** Cheap and reliable: the apparent-to-predicted
   size ratio is bimodal with a 2× gap, and a frame that disagrees with its
   immediate neighbours by a factor of two is unambiguous. Costs a handful of
   frames out of 9,186.
3. **Detect and rescale them.** Tempting and probably wrong — the photometry is
   also off by 0.75×, and resampling a half-scale image back up invents
   resolution the product no longer has.

(2) is the proportionate answer for the film. (1) is the right answer if these
frames turn out to be numerous or to fall somewhere that matters.

## 10.6 Worth reporting upstream

This is a reproducible defect in a public NASA/PDS dataset
(`VG1/VG2-S-ISS-2/3/4/6-PROCESSED-V1.1`), demonstrable from the volume's own
`_RAW` and `_CALIB` products. If a count comes out of the sweep, the Ring-Moon
Systems Node would plausibly want to know.


---

# 11. What I could not settle, and what would settle it

Stated explicitly so the gaps are not mistaken for conclusions:

- **§9.2's mechanism** is probable, not demonstrated. Needs ring brightness
  measured inside the projected ring ellipse.
- **§7 prevalence** is unmeasured; needs a `_RAW` sweep across the 22 archives.
  The zero-correlation test makes the detector reliable, which is not true of
  `bands.py` (`KI-26`).
- **§10 prevalence** is a validated candidate list of 21, not a census — see
  §10.4 for exactly how far it is trusted.
- **Why** the archive's calibration shrank those frames is unknown and probably
  undeterminable from the delivered products. What is established is *that* it
  did, and that the raw data is unaffected.


# 12. Decisions taken (2026-08-26)

The user read the above and decided:

| § | decision |
|---|---|
| 7 — noise bands | **Document only, do not act.** The list is §7.5; revisit at the brightness phase, where the `_RAW` sweep would earn its cost. |
| 8 — camera-cut overexposure | **Defer to the brightness/colour work.** It is `KI-12` and item 5 owns it. |
| 9 — ring visibility | **Defer to the brightness/colour work**, both causes. |
| 10 — archive half scale | **Document and exclude.** Not worth recovering ~20 frames. |

## 12.1 What was done for §10

Verification first, because excluding frames on a heuristic costs good pictures
if the heuristic is wrong. Of the 21 candidates, **18 confirmed and 3 were
rejected**:

- the 18 all sit in the peak-DN cluster (751–758) and measure 0.39–0.56 of
  predicted ring diameter against 0.77–0.78 for same-day, same-configuration
  neighbours. A contact sheet with the predicted limb overlaid
  (`scratch/turn15/halfscale_18.png`) shows the same signature on every one;
- the 3 rejects (`C3456709`, `C3493327`, `C3496342`) have peaks of 1015, 32759
  and 4210 — nowhere near the cluster. They were false positives of the
  per-population heuristic and are **not** excluded.

The 18 were added to `data/inputs/image_quality_labels.json` with
`triage_class: "archive_half_scale"`, `verdict: "bad"`, and the measurement as
their review record. `inv qc` then took `is_used` from **14,486 to 14,468**.

Downstream tables keep 18 orphan rows, which is the documented and harmless
outcome of flagging a product bad — they are never selected. No re-run of
`normalize`, `cog`, `spice` or `saturn_centered_scaled` is needed.
