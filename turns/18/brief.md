# Turn 18 — registration by chaining, with a centre-of-gravity drag

*The design is the user's, given in conversation on 2026-08-26 and restated here.
Turn 17 attempted the same item a different way and did not work; §5 says why,
because the difference is the whole point of this turn.*

Future work item 4, second attempt.


## 1. What I want

The film to be **sublimely smooth** — the user's word for what this approach
produced before, on a worse dataset than we have now.

Each frame is aligned to the one before it by correlation, so consecutive frames
match *by construction*. That is where the smoothness comes from, and it holds
even when an individual correlation is mediocre: a wrong-but-consistent
alignment still looks smooth, it just drifts. The drift is then bled off by
gently pulling Saturn's brightness centre-of-gravity back toward the centre of
the frame.

SPICE seeds the chain and gives each search a starting point. It does **not**
define each frame's position.


## 2. Why SPICE cannot do this on its own

This turn exists because `KI-5`'s headline figure is a median that hides the
distribution, and I spent turn 17 designing around it as though it described the
whole thing. Measured over 120 consecutive narrow-angle pairs, unfiltered, with
a wide search:

```
median  9.6 px    p75 15.9    p90 40.6    p99 72.0    max 80.9
20% of pairs disagree by more than 20 px
 8% by more than 50 px
```

`KI-5` says "~11 px frame-to-frame". That is the median and it is right; the tail
is not in the issue at all. One pair in five is off by more than 20 px, which on
a 205 px Saturn is a fifth of the planet, and near closest approach the scale
schedule multiplies the error by up to 5.6×. **SPICE is a ballpark, not a lock**,
and no amount of bounding a correction to a bad prior fixes that.

What SPICE keeps doing, and must: the scale schedule (which is what makes
apparent size continuous across the camera cuts), the rotation, camera
selection, and the `KI-16` contradicted-pointing guard. Only the *centre* moves
to registration.


## 3. The shape

**Correlate in output scale, not source scale.** Each frame is resampled by its
own `zoom` before correlating. Two consequences, and the second is the reason
this turn can do something turn 17 could not:

- the measured shift is in **canvas** pixels, which is the unit that matters
  visually. Turn 17 measured in source pixels and bounded them there, so a 3 px
  correction became 17 canvas px at zoom 5.6 and the wide-angle segment got
  *worse* rather than better;
- **the camera change stops being a break.** The plate scales differ by 7.5×,
  but the scale schedule already resamples both cameras to a common output
  scale — that is what `saturn_centered_scaled` is for — so after the zoom the
  two sides of the cut are directly comparable. The chain runs straight through.

**Brightness-proof correlation.** The correlator must find its peak where the
images line up, regardless of pedestal or scaling. Each patch has its median
subtracted and is divided by a robust scale, so neither a DC offset nor a
brightness multiplier moves the answer. This is what keeps registration
independent of turn 16 and of future work item 5: those change how a frame is
*shown*, not what this measures.

**Chain, then drag.** Position is `previous + measured shift`. Separately, and
slowly, the centre point is pulled toward the frame's brightness
centre-of-gravity, with a **configurable half-life of about one second** of
video. That is the whole drift-control mechanism: no per-run high-pass, no
resets.


## 4. Where the chain breaks, and what happens when a correlation fails

**It breaks in one place: the dwell window.** The video is cut there anyway, so a
discontinuity is invisible, and it keeps the closest-approach frames — where
Saturn overflows the frame and the centre-of-gravity stops meaning anything —
from feeding the drag.

**It does not break at a camera change** (§3), and it does not break on a failed
correlation. A failure **holds** the current offset and lets the drag keep
working. Resetting to SPICE mid-sequence is precisely what made turn 17 jumpy,
and holding is safe here because the drag is always pulling, so a held offset
cannot run away.

SPICE is the fallback only where the chain cannot be established at all — the
first frame of a sequence, or after too many consecutive blind frames.


## 5. What turn 17 did instead, and why it failed

Recorded because the two designs look similar and are not.

Turn 17 measured the *residual* against SPICE — patches cut around each frame's
predicted position, so a perfect prediction reads (0,0) — integrated those
residuals within a "run", and subtracted a running mean.

**The measurement was fine.** Re-correlating 60 pairs after applying the
correction, alignment improved from a median of 10.08 px to **2.56 px**.

**The architecture was not.** A run ended whenever a pair was not comparable, and
there were 4,546 such breaks, giving 1,956 runs with a **median length of 3
frames**. Since each run's correction was mean-removed independently, the
residual error was a different constant in every run: three frames aligned, a
step, three more. The jitter was relocated to run boundaries rather than removed.
Measured on the render, median frame-to-frame movement improved 37% on the
approach and got *worse* in the wide-angle segment.

Three specific errors, all of which this turn avoids by construction:

1. **Resetting.** Every break restarted the alignment. Chaining never resets.
2. **Source-pixel units.** The bound was 35 source px, which is ~200 canvas px at
   zoom 5.6. Working in canvas px removes the problem rather than tuning it.
3. **Trusting the prior.** A correction demanding more than 55 px was refused as
   a "detector failure" — 416 of them. Given §2, most of those were real.


## 6. What is worth carrying over from turn 17

Measured, and independent of the chaining question:

- **The Hann window.** Raw phase correlation locks onto GEOMA's barrel-shaped
  zero padding — a 100%-contrast boundary at identical coordinates in every
  frame — and confidently reports *no motion*. Cropping does not fix it; a Hann
  window does. This is the single most important preprocessing step and it is
  not obvious. (`KI-18` blamed the reseau grid; smoothing at 9 px, which would
  suppress a 2–5% grid, changes the answer not at all.)
- **Masking** the missing-data regions (`KI-25`, `KI-29`, below the pedestal
  floor) and the read-out-editing flanks, which are known exactly from
  `EDIT_MODE_ID`.
- **Agreement as the confidence** — the plain correlation coefficient at the
  claimed shift. Peak strength is not a confidence: a zero-lock scored 3.88
  peak-to-next while missing 137 px of real motion. Neither is bidirectional
  consistency, which is satisfied *identically* because the reversed phase
  correlation surface is the point reflection of the forward one; two pure-noise
  frames passed it with a disagreement of exactly 0.0.


## 7. Success

- The film is smooth to the eye. That is the acceptance test and it is the
  user's to make.
- Measured: frame-to-frame movement of Saturn in the rendered film, per regime,
  against the turn-15 baseline (approach p90 **68 px** on a 205 px Saturn; mid
  wide-angle median 22 px; departure p90 31 px).
- Saturn stays near the centre of frame across the film — the drag's job — with
  no visible wander and no sudden jumps.
- Where the chain cannot run, frames are no worse than they are today.


## 8. Accepted costs

- **The measurement is sequential.** Frame N+1's search starts from frame N's
  corrected position, so the stage cannot be split into "measure everything, then
  resolve". Resumability means checkpointing the running chain. The user has
  accepted this.
- **Re-measuring costs ~40 minutes** every time the correlation changes.
- **The centre-of-gravity is a biased estimator of Saturn's centre** (`KI-6`):
  pulled by the rings and by the lit limb at high phase. The bias is accepted
  because the drag is slow — a *consistent* bias just places Saturn slightly off
  centre, which is invisible, whereas a noisy estimator would inject jitter. The
  half-life is what makes a biased estimator usable here.


## 9. Not in scope

- Rotation and scale, which stay with SPICE and the schedule.
- The absolute placement of the film: the drag defines "centred", and it is
  defined by the centre-of-gravity, not by SPICE.
- Anything about the brightness map (items 5 and 6). Turn 16 took the first slice
  and this turn is deliberately independent of it.
