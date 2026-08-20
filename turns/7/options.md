# Turn 7 — options: de-rotation and brightness normalization

Discussion record. Not a spec. The question was whether to detect Saturn's exact
location and roll *before* doing brightness normalization, or after.

The short answer is that the question partly dissolves once the three quantities
are separated, because two of them are already known and only one is not.


## 1. What is already known, and how well

| quantity | source | accuracy |
|---|---|---|
| **Roll** (rotation about the camera→Saturn axis) | `pole_pos_angle_deg`, from the C-matrix | **~1.5° median** vs the pixels |
| **Ring opening angle** | `ring_opening_deg` | 0.0007° vs OPUS |
| **Saturn's size** | PCK radii + range | exact |
| **Saturn's position** | `saturn_col/row` | **~38 px median**, p90 82 (`KI-5`) |

Only *position* is materially uncertain. The roll — the thing that looked like it
needed detecting — is already in the database and already accurate, because the
C-matrix carries camera twist and the SEDR error affects pointing far more than
twist.


## 2. How much roll is there, actually

Measured on the **rendered frame sequence** (i.e. what a viewer sees, with no
time-gap filtering):

| | |
|---|---|
| p50 / p90 | 0.03° / 0.25° |
| **p95 / p99** | **2.8° / 7.0°** |
| max single step | 171.8° |
| transitions > 5° | **198** — roughly one every 1.6 s of video |
| transitions > 10° | 69 |
| max step before Nov 10 | **15.7°** |

**Correction to an earlier figure.** This was first reported as "p90 0.09°,
essentially constant between frames". That measurement filtered to frames less
than 10 minutes apart, which discards exactly the between-observation jumps that
appear in the video. The operator's read — that jumps of 10–15° are common enough
to distract — is the correct one.

**Two different quantities, easily conflated:**

- *How much Saturn rotates between frames*: large (multi-degree, occasionally
  tens of degrees). This is what you see.
- *How accurately we predict that rotation*: ~1.5°. This is what lets us cancel it.

Both are true at once, and it is the second that makes de-rotation viable.

**Where the motion is.** Total roll travelled (sum of |change|):

| period | frames | roll travelled | max single step |
|---|---|---|---|
| before Nov 10 | 5,310 | 1,607° | 15.7° |
| **Nov 10–12 (Titan + closest approach)** | **398** | **1,847°** | 25.0° |
| Nov 13–25 | 1,079 | 277° | 171.8° |
| after Nov 25 | 2,747 | 106° | 0.2° |

So the Titan/closest-approach window is intensely rolly — half the total motion
in 4% of the frames — but it is not the whole story: a comparable amount is
spread through the entire approach. Treating it as purely a Titan artifact would
be wrong.

**Caveat on the 1.5°.** Measured on 194 frames selected for reliability: fresh
pointing (|dt| < 2 s), narrow angle, Saturn 60–300 px radius, ring opening
6–30°, and bright material clearly elongated. It is *not* a whole-dataset figure.
In particular, frames with stale pointing (`KI-7`) will have roll as wrong as
their position. An early check should confirm the roll holds up outside this
subset.

*(A first pass reported p90 61°. That was the estimator failing, not SPICE: on
those frames the bright material is pinned near 96° in **frame** coordinates
regardless of the ring geometry — a frame-aligned banding artifact. Worth
remembering, because such artifacts will also affect brightness statistics.)*


## 3. Options for normalization

The original worry was that normalization needs a good Saturn mask, and the mask
needs a good position. Three ways to handle that.

### A — mask on the predicted position

Use a generous Saturn + rings region (2.27× Saturn's radius) around
`center_row`/`center_col`.

**+** No new work; uses what already exists.
**+** The error is under a quarter of the ring radius for **79%** of frames, and
under half for **91%**.
**−** Weakest exactly where it matters most: the smallest-Saturn frames at the
timeline extremes (Dec 15: error is 70% of the ring radius), which are also the
frames where whole-frame percentiles fail worst.
**−** The operator's judgement is that frame-to-frame instability makes the
images unsuitable for a "just Saturn" distribution. On the extremes that is right.

### B — drive the percentile from predicted *area*, with no mask

Saturn + rings covers a known fraction `f` of the frame — known **exactly**,
since it depends only on size, not position. Choose the percentile from `f`
rather than fixing it: ~99.5th when Saturn covers 2% of the frame, ~50th when it
fills it.

**+** **Needs no position at all**, so the dependency dissolves entirely.
**+** Fixes the actual defect — that a fixed percentile means different things at
different Saturn sizes — rather than working around it.
**+** Cheap, and exact precisely where A is weakest.
**−** Assumes the brightest material *is* Saturn. Breaks where Saturn is
off-frame (2.1% of frames) or a bright artifact dominates — and banding
artifacts demonstrably exist (§2).
**−** Yields a global scaling, not a true on-disc distribution.

### C — refine the position first, then mask precisely

**+** Pixel-accurate masks everywhere; the honest version of what was originally
wanted.
**+** The failure modes are **complementary**: refinement is easiest on far
frames (small clean disc on black), which is exactly where A is weakest, and
hardest near closest approach, where A is already excellent.
**+** Closes `KI-5` and `KI-7`.
**−** Much larger and riskier — a new detector with its own failure modes,
degenerate where Saturn overflows the frame.
**−** Mildly circular: an image-based detector wants consistent brightness, which
is the thing normalization would fix.
**−** Delays the most visible remaining defect behind a big project.

### D — de-rotate first, using the roll already in the database

Independent of all of the above, because roll is known and needs no detection.

**+** No detection project — a render-time transform using a stored column.
**+** Addresses a distraction already noticed in the video.
**+** Makes every later judgement easier: it is hard to assess brightness flicker
while the frame is rotating.
**+** Cheap to try and cheap to reverse.
**−** Deletes real spacecraft motion, which is an aesthetic choice, not
obviously right.
**−** Rotation resampling costs another interpolation pass (though it can be
folded into the existing scale resample rather than added on top).
**−** On stale-pointing frames the roll is as unreliable as the position, so it
will be wrong in the same places.


## 4. Recommendation

1. **De-rotate (D) first.** Apply the stored `pole_pos_angle_deg` and look at it.
   Independent of everything else, no detection required, and it answers a
   question that is currently only guessed at: how much of the perceived
   shakiness is rotation rather than translation.
2. **Then normalization via B**, with A layered on where it is reliable. B
   sidesteps the position problem rather than working around it.
3. **Then C when wanted.** Because normalization would read the centre through
   the existing `center_row`/`center_col` seam, refinement upgrades it by
   re-running a stage — no rewriting, no re-tuning.

The ordering is low-stakes precisely because of that seam. If normalization baked
in a centre, refinement would have to come first.


## 5. Open questions

1. **Lock the roll, or smooth it?** Fully locked means Saturn's pole is always up
   — very stable, but deletes 341° of real motion. Smoothed keeps the long-term
   sweep and removes the jumps. Same aesthetic question as the centring lock, and
   the earlier preference for keeping the moving frame edges suggests smoothing.
2. **What baseline?** "Pole up" is the obvious one; "ring plane horizontal" is
   another, and would keep the rings level, which may read better.
3. **The Titan/closest-approach window** carries half the total roll motion in 4%
   of frames. Should it be treated separately — the way the degraded-pointing
   window is — or handled by the same rule?
4. **Does the roll hold up outside the measured subset?** §2's caveat. Cheap to
   check before building anything.
5. **Rotating the frame moves the black margins.** With centring the margins
   already swing; adding rotation makes them swing and spin. That was liked
   before, but it compounds.
