# Options for fixing the missing centering data

Discussion record from watching the turn-5 `saturn_centered_scaled` video. Not a
spec — the decision it reaches is specified in `turns/6/plan.md`.

**Symptom, as observed:** around 2:30 in the 5.4-minute video the tracking of
Saturn gets dramatically worse, to the point that the pointing feels "totally
wrong or random". It recovers at about 2:41–2:42, when the video switches to the
wide-angle camera. Everything before 2:30 is surprisingly well centred.


## 1. Diagnosis

The symptom maps exactly onto `KI-7`.

| | |
|---|---|
| Cut 1 (narrow → wide) | frame 4904 = **02:43** in the video |
| Frames with stale pointing (\|dt\| > 60 s) | concentrated in **02:20–02:40** |
| Of the 345 stale frames in the whole video | **343 fall in that one stretch** |

The Voyager C-kernel has a genuine three-day hole over **1980-10-29 to 10-31**.
For frames inside it, `ckgp` returns the nearest pointing record it can find —
up to **767 seconds** (12.8 minutes) away, from an observation where the scan
platform was aimed somewhere else. The prediction is not *degraded*; it is
*unrelated*. "Random" is the correct description.

Two things make it look worse there than the raw error suggests:

- Saturn fills **66–104% of the narrow-angle frame** in that window, so it is
  truncated by the frame edge and the visible slice changes shape as it drifts.
- The narrow-angle source covers only **34% of the canvas** at that point in the
  scale schedule, so the black margins swing around too.

It clears at 02:43 because the kernel gap ends around Nov 1 *and* that is the
camera cutover, and the wide-angle frames after it have fresh pointing.


## 2. Options considered

### 2.1 Interpolate pointing across the gap — rejected, tested

Interpolate Saturn's predicted position from the bracketing *fresh* frames.

**Measured and rejected.** On 60 gap frames, against Saturn positions found by
cross-correlation:

| | median error | p90 |
|---|---|---|
| Borrowed (stale) prediction | 471 px | 819 px |
| Smooth interpolation | **2264 px** | 7566 px |

Smoothing is *worse*, and better on only 27% of frames. The platform genuinely
was slewing during the gap — which is precisely why the neighbouring records
point elsewhere. Interpolating would invent a camera motion that did not happen.

*Caveat:* Saturn nearly fills the frame there, so disc cross-correlation is
poorly conditioned (a 2264 px error inside a 1000 px frame is a degenerate fit).
Read these as "borrowed is bad and smoothing does not rescue it", not as precise
figures.

### 2.2 Drop the stale frames — viable, not chosen

345 frames, 3.5% of the video, ~11 seconds. Contiguous, so it leaves a jump
rather than scattered dropouts; the scale schedule limits the step in displayed
size to ~21%. Cheap — a one-line filter. Rejected for now because it discards
three days of real imagery to avoid a problem that has a better answer.

### 2.3 Use the wide-angle camera through the gap — **chosen**

The original argument for this was that a given pointing error is 7.5× smaller
in wide-angle pixels. **That argument does not survive the rescale.** For a
0.02° pointing error:

| | source px | × zoom | canvas px |
|---|---|---|---|
| Narrow angle | 44.5 | 0.676 | **30.1** |
| Wide angle | 5.9 | 5.069 | **30.1** |

Identical, because canvas error is `e / σ` and the output scale σ carries no
camera term. The zoom exactly cancels the plate-scale advantage — the same
property that makes the cutover pop-free works against us here.

**But wide angle helps anyway, for a different reason: framing.** During the gap
the canvas covers 1.330° of sky:

| | source covers | as % of canvas | Saturn as % of its own FOV |
|---|---|---|---|
| Narrow angle | 0.450° | **34%** | **84%** |
| Wide angle | 3.370° | **253%** | 11% |

The narrow-angle source is *smaller than the canvas*, so black margins swing
around and Saturn is truncated by the frame edge. The wide-angle source is 2.5×
the canvas: it covers the frame completely and Saturn occupies 11% of it, so it
stays whole with room to wander. The same 30 px of error appears as an intact
planet drifting rather than a fragment sloshing behind moving borders.

**Cost:** 20% of native resolution in that window, and 3.2× fewer frames
(390 → 122), so the video moves faster through those three days.

### 2.4 Stop re-centring inside the gap — **chosen**

If the pointing record is unrelated to reality, centring on it actively injects
noise. The better estimate of where Saturn is comes from the mission itself: the
scan platform was *aimed* at Saturn, so Saturn should sit near the boresight,
i.e. near the frame centre.

**Measured on all 122 wide-angle frames in the gap:**

| | |
|---|---|
| Saturn's mean position | **(481, 482)** — frame centre is (499.5, 499.5) |
| Scatter | σ_row 43.5 px, σ_col 35.0 px |
| Distance from frame centre | median **49 px**, p90 93, max 106 |
| Visible half-window when source-centred | ±197 source px |
| **Frames with Saturn inside the visible window** | **121 / 121 = 100%** |

So source-centring is not a degraded fallback here — it is a *better estimator*
than the kernel. Saturn never leaves frame, and the residual drift (~49 px
source, ~250 canvas px after zoom) is smooth real platform motion rather than
random jumps between unrelated observations.

### 2.5 Image-based refinement — the real fix, deferred

Find Saturn in the pixels and correct the prediction. This is the outstanding
`KI-5` / `KI-7` work. Everywhere else in the flyby the geometry is good enough
that refinement is polish; in this window it would be the only source of truth.
Deliberately deferred — the decision is to make this stretch watchable now and
solve it properly later.


## 3. Decision

Inside the degraded-pointing window (1980-10-29 → 11-01):

1. **Select wide-angle frames** instead of narrow-angle.
2. **Do not re-centre** — place source-centred, using the mission's own aim.
3. **Keep the scale schedule unchanged.** Because displayed size depends only on
   σ, swapping cameras mid-regime changes a frame's zoom but not its apparent
   size, so no pop is introduced. This is the σ formulation from turn 5 paying
   off in a way it was not designed for.

Deferred: image-based refinement (2.5), which will eventually supersede both.


## 4. Consequences to watch

- **Two transitions** at the window edges, where centring switches between
  Saturn-locked and source-locked. Saturn will step from canvas centre to
  wherever it sits in the frame — median 49 source px, which at zoom ≈ 5.07 is
  ~250 canvas px. Visible, but far smaller than the current chaos.
- **268 fewer frames**, so those three days pass ~3× faster.
- **Softer imagery** for that stretch, at 20% of native resolution.
- The much smaller **Dec 9 cluster** (2 frames) is left alone; it is not worth a
  window.


## 5. Appendix — where the numbers come from

All measured against the populated cache DB, joining `image_metadata`,
`spice_geometry`, `histogram_norm` and `saturn_centered_scaled`, over the
9,802-frame export set. Saturn positions in §2.1 and §2.4 were measured from the
pickled images by thresholded centroid / disc cross-correlation.
