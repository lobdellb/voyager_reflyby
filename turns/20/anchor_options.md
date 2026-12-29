# Anchors: alternatives to the brightness centre of gravity

*Turn 20, item 2. A comparison of options, not a decision. Nothing here is built
this turn — the point is to have the list, and the criteria, in front of us when
the two notebooks have been used.*

The chain aligns each frame to its predecessor, which is smooth but drifts. The
**anchor** is what the drift is bled off toward: the stage pulls the canvas centre
toward the brightness centre of gravity with a 1 s half-life
(`REGISTER_DRAG_HALFLIFE_S`, `a = 0.023` per frame). `KI-6` says the
intensity-weighted centroid is a poor estimator of Saturn's centre and the stage
uses it anyway, on the argument that slowness makes a biased estimator safe.


## 0. What the anchor actually has to do

Stating this first, because it rules out about half the obvious ideas.

**Bias is nearly free. Noise is not.** A consistent offset places Saturn slightly
off centre, which nobody can see. Frame-to-frame *variation* in the anchor is
multiplied by `a` and injected into the film as motion. And the user's constraint
— gradual drift from the sun/spacecraft geometry needs no correction — says the
same thing from the other side: we are buying low-frequency truth, not accuracy.

So the ranking criterion is **frame-to-frame noise**, then coverage, then bias.

**And frame-to-frame noise is measurable with no ground truth at all.** That is
the single most useful fact in this document: every candidate below can be ranked
over the whole archive before anyone marks a single centre by hand. Ground truth
is needed only to separate the finalists on bias.

### 0.1 The estimator we have is the accurate one, and the jumpy one

Measured over the 9,168 rendered frames, against the chain's own position — which
is content-tracked, so it is the best available estimate of where Saturn is — in
canvas px:

| | distance from the chain's position | frame-to-frame movement of that distance |
|---|---|---|
| **centre of gravity** | **58.6** (p90 246) | **40.0** (p90 131) |
| **SPICE prediction** | 142.5 (p90 309) | 13.2 (p90 68) |

An ordinary bias/variance split. SPICE is **smooth but wrong**; the centre of
gravity is **2.4× closer to the truth and 3× jumpier**. The film is visibly more
stable anchored on the centre of gravity, which is the accuracy column; the noise
column is real too, at 40 canvas px against the 12.8 canvas px of jitter the
chain removes.

**The design already handles this, and that is the point.** The drag is a
low-pass filter: at `a = 0.023` the anchor's frame-to-frame noise is multiplied by
0.023 and vanishes (~1 px median), while its low-frequency accuracy survives
intact. Nothing here is broken.

**So the prize is not accuracy — it is variance, on an estimator we already
trust.** The half-life is set by how noisy the anchor is, not by how accurate it
is. Drift control is slow because it has to be. A quieter anchor of the same
accuracy buys a shorter half-life and therefore tighter drift control, for
nothing. Every option below should be read against that, and a candidate that
improves accuracy while costing variance is not obviously a win.

Two things the noise is *not*:

- **Not the filter.** 84% of consecutive pairs change filter, so a passband-
  dependent centroid would alternate. Filter-*unchanged* pairs move the target a
  median 62 px against 42 px for changed ones — the wrong way round.
- **Not simply Saturn getting bigger.** Sorted by displayed radius the median is
  flat (38 / 50 / 47 canvas px across 50–150, 150–400 and 400–1500 px radius);
  only the p90 climbs (95 / 174 / 337). So the typical frame is equally noisy at
  every scale and the *tail* is where the size dependence lives.


## 1. The free option, which should be measured before anything else

### 1.1 Low-pass the anchor rather than replace it

The drag wants low-frequency truth. Nothing says it has to consume the estimator
raw. Running the existing centre of gravity through a centred rolling median
first, measured on the archive:

| smoother | anchor moves per frame (median) | p90 | how far it moves the anchor |
|---|---|---|---|
| none (today) | 44.2 px | 151.9 | — |
| rolling median, 5 frames | 9.7 px | 53.7 | 24 px |
| **rolling median, 15 frames** | **4.3 px** | **25.3** | 40 px |
| rolling median, 31 frames | 1.9 px | 11.2 | 46 px |
| rolling median, 61 frames | 1.0 px | 5.9 | 48 px |

A 15-frame (half-second) window cuts the noise **ten-fold** and displaces the
anchor by a median 40 canvas px — which is precisely the bias we were told is
acceptable, and is a small fraction of Saturn's displayed radius everywhere
except the far approach.

This is a handful of lines, changes no measurement, and may make the rest of this
document unnecessary. **It should be measured first and it is the cheapest thing
on the list.** A median is the right smoother rather than a mean because the
failure mode being suppressed is a spike, not Gaussian noise.

Caveat: a centred window makes the anchor non-causal, which is fine offline but
means the stage must read ahead. Trailing windows work too and cost a lag.

### 1.2 Drag toward the SPICE prediction instead — rejected on measurement

Listed because it is the obvious cheap alternative and because ruling it out is
informative. The stored offset is a correction *relative to* SPICE's prediction,
so "drag toward SPICE" is a leak of the offset toward zero with no estimator at
all — the cheapest possible option.

**It is the wrong trade, and §0.1 says why.** SPICE is the quiet estimator
(13.2 canvas px against 40.0) but it sits **142 canvas px from the truth against
the centre of gravity's 58.6**. Since the drag already low-passes away the noise
we would be buying, the trade is: give up 2.4× in accuracy to remove a term that
`a` has already made ~1 px. That is paying in the currency that matters for one
that does not, and it matches what is visible — the film is far more stable
anchored on the centre of gravity than on SPICE.

Its one genuine virtue is having no failure mode of its own, where the centroid
has several (§2). Keep it as the **fallback** for frames where a better estimator
declines to answer, not as the anchor.


## 2. Cheap repairs to the centroid

Each of these keeps the intensity centroid and removes one specific thing that
pulls it. All are cheap enough to sweep the archive.

**2.1 Subtract the sky, don't rescale it.** `compute_cog` percentile-rescales to
[0, 1] and takes the centroid of everything, so sky pixels carry mass whenever
`p01` lands below the true background. When the subject is small that mass is most
of the frame and it drags the centroid toward the geometric centre — by a
frame-dependent amount, because `p01`/`p99` are per frame. This is my leading
suspect for the bulk of the 44 px and it is the smallest fix on the list:
estimate the background, subtract it, zero everything below a few robust
deviations.

**2.2 Exclude the blanked bands.** `KI-25` and `KI-27`: telemetry dropouts blacken
~3% of frames and vidicon read-out editing blanks **40–50% of 1,108 frames**. A
centroid over a frame with half of it blanked is displaced enormously, and the
blanked fraction changes from frame to frame. `register.prepare_working` already
rejects these pixels (`REGISTER_DROPOUT_SIGMA`); `cog` does not. Reusing that same
test is nearly free and is my leading suspect for the p99 and the max.

**2.3 Take the mask centroid, not the intensity centroid.** Centroid of
`{I > t}` rather than of `I`. Removes the pull of the bright limb at high phase,
which is `KI-6`'s central complaint. `pointing_check` already does exactly this
and `KI-16`'s note says why: it sidesteps the pull from rings and background.

**2.4 Largest connected component only.** Kills contributions from a moon, a
noise band (`KI-29`), or a corner of ring caught at the frame edge. Cheap with a
simple flood fill; the risk is that Saturn and its rings are sometimes *not*
connected at low ring-opening angles.

**2.5 Compress the intensities.** Centroid of `sqrt(I)` or of `clip(I, p50, p90)`
sits between 2.3 and today's estimator, with one dial instead of a threshold.

These are worth doing in the order 2.2, 2.1, 2.3 — the first two are suspected
causes of the measured noise, the third is a suspected cause of bias.


## 3. Estimators that use the geometry we already have

These aim at Saturn's actual centre rather than at a proxy, and they exist
because `spice_geometry` already stores everything needed to predict the ring
system's projected shape per frame.

**3.1 Ring-ellipse registration.** The rings are concentric with Saturn's centre
by construction — no phase term, no limb-brightness term, and they are the
highest-contrast structure in most frames. Render the predicted ring circles from
`cmatrix_json` / `state_json` (the notebook helpers already do this, for the
turn-3 overlay), then solve for the **translation only** that best matches the
image. Orientation and scale come from SPICE and are trustworthy; it is position
that is not.

This is the option `KI-11` recommends by name, and the machinery is the machinery
already in `register.py` — a correlation against a synthetic template instead of
against the previous frame. It is the strongest candidate that is not a research
project, and it degrades gracefully: at low ring opening angle the ellipse
collapses toward a line and constrains one axis well and the other poorly, which
is detectable and can be down-weighted rather than silently wrong.

**3.2 Limb fit.** Detect the limb, fit an ellipse with oblateness and pole angle
held at their predicted values, solve for centre. Excellent when the disc is
whole and the phase is low. Fails on crescents, where the terminator is not the
limb, and on overflow near closest approach — so it needs 3.1 or 3.3 as a
fallback and is probably not worth building on its own.

**3.3 Full synthetic-model matching.** Render a shaded disc (Lambert or Minnaert)
plus rings at the predicted phase angle and geometry, and correlate. This
subsumes 3.1 and 3.2 and is the only option that produces an *absolute* answer —
which means it is also the thing that would close `KI-5`'s 38 px absolute error
rather than merely stabilising against it. It is the right long answer and the
most work, and it should not be attempted until the notebooks have shown what
actually goes wrong.


## 4. Estimators that need no model at all

**4.1 Point-reflection symmetry.** Saturn's rings are centrosymmetric about the
planet's centre, and the disc is too apart from phase shading. So the centre is
the point `p` maximising the similarity of `I(x)` and `I(2p - x)` — and that is
one correlation of the image against its own 180° rotation, with the peak
location giving `2p` directly. One FFT, no model, no threshold, no SPICE.

Attractive because it is cheap, needs nothing we do not have, and its bias is a
*phase* effect that varies slowly over days — the exact class of drift we have
agreed to tolerate. Unknowns: how it behaves when Saturn overflows the frame
(the visible region is then a truncated slice and its symmetry centre is not
Saturn's), and whether the reseau grid (`KI-18`, stationary and itself roughly
symmetric) contributes a spurious peak. Both are measurable in an afternoon,
using the correlation machinery this turn's notebook already builds.

**4.2 Edge-energy centroid.** Centroid of `|grad I|` instead of `I`. Limb and ring
edges are roughly symmetric about the centre, and gradient magnitude is invariant
to brightness scale and pedestal — so it is immune to the normalizer entirely.
Cruder than 4.1 but almost free, and a useful cross-check because it fails
differently from everything else on this list.


## 5. How to choose

**Stage 1 — noise, no ground truth needed.** Compute every candidate over the
9,168 rendered frames and rank on **both** columns of §0.1's table: frame-to-frame
movement, and distance from the chain's content-tracked position. Neither needs
ground truth, and reporting only the first is the mistake this document made in
its first draft — it would have scored SPICE as the best anchor available. This
eliminates anything unusable and costs one sweep. Report coverage in the same
pass: an estimator undefined on 5% of frames needs a stated fallback.

**Stage 2 — bias, on a marked sample.** Stratify ~50 frames across displayed size,
phase angle, ring opening angle and camera; mark Saturn's centre by hand (or fit
3.3 and confirm by eye — the turn-3 ring overlay is already good enough to judge
against). Report each candidate's error distribution, and separately its error
*variation within a day*, which is the part that matters.

**Stage 3 — the decision is a pair, not an estimator.** The anchor and the
half-life trade against each other: a quieter anchor permits a shorter half-life
and therefore tighter drift control. Whatever wins Stage 1 should be re-tuned
against `REGISTER_DRAG_HALFLIFE_S` rather than dropped into the current setting.

**My ordering.** §1.1 first — it is nearly free, it attacks the column that
actually needs attacking, and it may settle the whole question. Then §2.2 and
§2.1, because the noise looks like it has a mundane cause and those are the two
mundane causes; both are also *repairs* rather than replacements, so they keep
the accuracy the current anchor already has. Then §4.1, the best ratio of quality
to effort among the real estimators. §3.1 is the strongest principled option and
the one to build if the cheap ones disappoint; §3.3 is the right answer to a
bigger question and should wait for it to be asked.

**What I would not do:** swap the centroid for a differently-shaped centroid on
the strength of `KI-6`'s bias warning alone. §0.1 measures the centre of gravity
as the *most accurate* estimator we have — 2.4× better placed than SPICE — so a
replacement has to beat it on accuracy, not merely be better motivated. Options
2.3–2.5 are worth trying as noise repairs and should be judged on the noise
column; if one of them costs accuracy to buy quiet, it has made the §1.2 mistake
in a subtler form.
