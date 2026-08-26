# Turn 17 — frame-to-frame registration

*Written by Claude, reviewed and answered by the user 2026-08-26. §7 records the
decisions. §8 records what changed after the answers came in, because two
measurements taken while writing this contradict things the brief originally
said — including one claim I made confidently and got wrong.*

**Depends on turn 16** (the upper-threshold fix) only in sequence, not
technically. The user chose to do that first so this turn's output is easier to
judge.

Future work item 4. Reverses *Deliberately not implemented* → **image-based
registration**, on the terms `SPEC.md` already sets out under *Scope reversals*:
SPICE geometry stays the absolute reference, and registration corrects the
frame-to-frame component only.


## 1. What I want to be different

The film shakes. Saturn is centred on a SPICE prediction that carries ~11 px of
frame-to-frame error (`KI-5`), and that error is visible as a jitter on every
frame of the video. Measured on the current render, as the centroid of Saturn's
bright mass moves between consecutive output frames:

| segment | Saturn's displayed diameter | median step | p90 step | p90 as % of diameter |
|---|---|---|---|---|
| approach, narrow angle | 205 px | 12.4 px | 67.8 px | **33%** |
| mid-encounter, wide angle | 716 px | 22.3 px | 74.2 px | 10% |
| departure, narrow angle | 375 px | 13.9 px | 31.1 px | 8% |

The median matches `KI-5`'s stated ~11 px almost exactly, so this is genuine
positional error rather than a measurement artifact. It was checked against the
obvious confound — that changing brightness moves the measured centroid without
moving Saturn — and that is not what is happening: the bright-area change on
steps over 40 px is 7% against 5% across all pairs.

**The approach is the worst and it is the longest part of the film.** 4,921
frames, where the p90 shake is a third of Saturn's diameter.

I want that gone, or mostly gone. What "mostly" means is §7 Q2 and it is a
decision for the user.


## 2. Why this and not the brightness map

Both were candidates. The dependency arguments in each direction turn out to be
weaker than they look, so the ordering falls to which defect is worse.

**Registration does not need the brightness work.** A correlator should run on
the calibrated float data with its own local normalisation and high-pass, not on
rendered `uint8` frames. Built that way, the display brightness map is invisible
to it. This also dissolves a cost `SPEC.md` currently accepts on the record —
*"items 5 and 6 change what those pixels look like, so registration will likely
want a second pass"* — which is avoidable by construction rather than a price to
pay. **Building it this way is a requirement of this turn, not an optimisation.**

**The brightness work does not need registration.** Its principal fix is to
choose the upper percentile from Saturn's predicted angular size, and that needs
a mask over a disc 100–800 px across. SPICE already localises that to ~30 px.
Registration would not improve it, because registration produces frame-to-frame
*shifts*, not an absolute position.

So: jitter is on every frame and reaches a third of Saturn's diameter; the
remaining brightness defects are concentrated in ~8% of frames plus two camera
transitions. Jitter first.


## 3. This is a different problem from the one we solved before

Worth stating because it changes the design, and because the last attempt's
shape is the natural thing to reach for again.

Previously there was no absolute reference, so registration had to **chain**
frame-to-frame shifts. Chaining accumulates drift, which is why the brightness
centre-of-gravity was then used to drag Saturn back to the middle — the CoG was
doing drift correction, not measurement.

Now SPICE supplies an absolute anchor on every frame. Registration only has to
remove the residual *around a known-good prior*. That means:

- **no chaining**, so no accumulated drift;
- **no CoG re-centring**, because there is no drift for it to correct — which is
  just as well, since `KI-6` documents that the intensity-weighted centroid is a
  poor estimator of Saturn's centre, pulled by the rings and the lit limb and
  essentially uncorrelated with SPICE on far frames. `SPEC.md`'s item 4 text
  says `KI-6` "has to be resolved for the CoG half to work"; I am proposing we
  do not need the CoG half at all (§7 Q3);
- the job is a **local correction**, which is a materially easier and more
  robust problem than tracking.

Also already done: item 4's text includes *"Detecting a pointing solution that
contradicts the pixels belongs to this item."* That shipped in turn 14
(`pointing_check`, `KI-16`). It is not in scope here.


## 4. The shape I propose

A new stage that measures, per frame, a small `(Δrow, Δcol)` correction to
Saturn's predicted position. `saturn_centered_scaled` adds it when computing
`center_row` / `center_col`. Everything downstream already reads that one point
and needs no change — the same property that let turn 14 add a third centring
mode without touching the export.

**Translation only.** Rotation comes from the C-matrix twist and is *accurate* —
`SPEC.md` records that predicted ring ellipses align with the real rings across
the full 341° range, and turn 7 measured de-rotated output level at −1.3° ± 4.7°.
Scale comes from the schedule and is continuous by construction. Neither needs
image measurement. (§7 Q4 asks whether you agree.)

**Measured on de-rotated, high-passed float.** Three preprocessing steps, each
for a specific documented reason:

1. **De-rotate by the known `rotation_deg` before correlating.** Saturn's roll
   steps by up to 15° between adjacent frames; that decorrelates the rings badly
   and we already know the angle, so there is no reason to make the correlator
   cope with it.
2. **Window the frame edge away.** This is the measured trap — see §8.1. GEOMA
   pads the resampled frame with exact zeros in a barrel shape, giving a
   100%-contrast boundary at *identical coordinates in every frame*. Because it
   never moves, the correlator locks onto it and reports zero motion. A Hann
   window fixes it; cropping the border does not. `KI-18`'s reseau grid was
   originally named here as the largest trap and that was wrong: smoothing at
   9 px, which would suppress a 2–5% grid, changes the answer not at all. The
   same reasoning covers the user's question about **truncated Saturn** — a
   planet running off the frame edge aligns to that same stationary boundary.
3. **Mask the known artifact regions.** The read-out editing window is *exactly*
   known from `EDIT_MODE_ID` — `1:2` keeps GEOMED columns 263–732, `3:5` keeps
   216–780 — so 7.6% of frames carry high-contrast vertical edges at fixed
   columns that need no detection, only masking. Dropout and noise bands
   (`KI-25`, `KI-29`) are high-contrast *moving* horizontal edges, which is the
   worse kind of false feature; since `KI-26` says the band detector is not
   trustworthy, mask generously rather than precisely.


## 5. Where it must refuse to answer

A correlation is only meaningful between frames that are actually comparable.
The stage must decline, and record that it declined, when:

- **the cadence gap is too large.** Median frame-to-frame gap is 5.6 min but p90
  is 39 min and the maximum is 4,277 min — 71 hours (`KI-15`). Across that,
  Saturn's size and phase have changed and a correlation means nothing.
- **the camera changes.** A 7.5× plate-scale step; correlating across it is
  meaningless.
- **the pointing is already refused** — inside a degraded-pointing window
  (`centering = 'source'`) or on a contradicted frame (`'contradicted'`). There
  is no prediction there to correct.
- **the correlation peak is weak or ambiguous.** A blank frame, a frame that is
  mostly dropout, a frame where Saturn is a handful of pixels. The stage should
  store the peak strength so "we did not trust this one" is a query, in the same
  spirit as `pointing_dt_s` and `pointing_offset_radii`.

Refusing means falling back to the SPICE prediction unmodified, which is exactly
today's behaviour — so a refusal can never make a frame worse than it is now.


## 6. What success looks like

- Frame-to-frame movement on the approach falls substantially from its p90 of
  68 px. I have deliberately not written a target; see §7 Q2.
- **No frame moves further from Saturn than it is today.** The correction is a
  small local adjustment to a good prior; a registration that displaces a frame
  by hundreds of pixels has failed, not succeeded, and should be refused.
- The film is watched. `SPEC.md`'s standing aesthetic is that pacing and motion
  are judged by watching, and that *"a little residual motion reads as real
  footage from a real machine; a perfect lock reads as CGI."*
- A before/after number per regime, measured the way §1 was measured, so the
  claim is checkable rather than asserted.


## 7. Decisions (user, 2026-08-26)

| | question | decision |
|---|---|---|
| Q1 | how much motion should remain | **Near zero — "very smooth, perhaps within a pixel or two."** Last time it got startlingly smooth for most frames; expect the same. |
| Q2 | hard lock first, or smoothed from the start | **Smoothed from the start.** Do not ship an unsmoothed pass to look at first. |
| Q3 | drop the CoG re-centring | **Yes, drop it.** Pull Saturn toward the SPICE-based centre, not the brightness centroid. |
| Q4 | translation only | **Yes.** Rotation stays with the C-matrix; the user will watch and decide later whether it needs image measurement. |
| Q5 | correlate against neighbours or same-filter frames | **Neighbours.** The user does not expect the filters to matter much — but see §8.2, where the measurement disagrees. |
| Q6 | separate stage or inside `saturn_centered_scaled` | My judgement: **separate stage**, so the measurement is inspectable in SQL and re-runnable without recomputing the schedule. |
| Q7 | rescue the degraded-pointing window | **Yes, try.** Will need a wider search, since there is no usable prior there. |
| Q8 | brightness fix first | **Yes** — that is turn 16. |

Q1 and Q2 both **supersede `SPEC.md`**, which currently says *"a little residual
motion reads as real footage from a real machine; a perfect lock reads as CGI"*
and *"the plainest version first, every time. Hard lock before smoothing."* The
user's instruction is explicit: *"We are going beyond the originally defined
functionality so the SPEC.md will need to follow."* Both aesthetic rules are to
be amended as part of this build, not quietly contradicted.

### Additional requirements from the review

- **Wide search, not a bounded nudge.** *"I wouldn't 100% trust the SPICE error,
  I think it would be best to give it a wide scan to make sure we still find
  Saturn if the SPICE location is way off."* See §8.3 — this is right, and it
  needs to be reconciled with the fact that a wide search is also how the
  correlator produces its worst answers.
- **Mask the pedestal and the zero bars.** The missing-data regions
  (`KI-25`, `KI-29`) and the read-out editing flanks (`KI-27`) must be excluded
  from the correlation, not merely tolerated.
- **Truncated Saturn.** The user asks whether frames where Saturn runs off the
  frame edge need special handling. **They do**, and it is the same problem as
  §8.1: the frame boundary is identical in every frame, so it is a stationary
  feature that pulls the answer toward zero shift.

---

## 8. What the measurements changed

Three things were measured while writing this. All three change the design, and
the first is a correction to something §4 originally asserted.

### 8.1 I had the biggest trap wrong — it is the frame edge, not the reseau grid

§4 originally said the reseau residue (`KI-18`) was *"the single largest trap"*,
on the strength of `KI-18`'s own note that *"a correlator that is not high-passed
above ~100 px will find it"*. I repeated that without testing it. **It is not
what dominates.**

Phase-correlating adjacent source frames, mean-removed and otherwise unfiltered:

```
pair 02000->02001   strongest peak at EXACTLY (0,0), strength 0.068
                    next peak (+20,+36) at 0.033  -- half as strong
```

The correlator confidently reports **no motion**. Testing the candidate fixes
one at a time:

| preprocessing | reported shift |
|---|---|
| raw, mean removed | **(0, 0)** ← wrong |
| + crop 120 px border | **(0, 0)** ← still wrong |
| + Hann window | (+20, +36) ← correct |
| + Hann window + 9 px smoothing | (+20, +36) — no further change |

**A Hann window fixes it; cropping does not; smoothing changes nothing.** That
identifies the culprit as the *frame boundary* — GEOMA's barrel-shaped zero
padding, a 100%-contrast edge at identical coordinates in every frame — and not
the 2–5% reseau grid, which smoothing at 9 px would have suppressed if it
mattered.

This matters beyond bookkeeping: had we designed around the reseau grid we would
have added a high-pass filter, not fixed the problem, and had a correlator that
still reported zero motion. **`KI-18`'s warning is plausible but remains
unconfirmed; the frame edge is measured.**

### 8.2 Adjacent frames may be too dissimilar to correlate (contradicts Q5)

Q5 was answered "correlate against neighbours, the filters won't matter much".
The measurement disagrees, at least in the departure leg. Six consecutive frames
there:

```
GREEN 1.44s -> UV 15.36s -> VIOLET 1.92s -> BLUE 1.44s -> GREEN 1.44s -> UV 15.36s
```

A **10× exposure swing** alternating frame by frame, through very different
passbands. Whole-image Pearson correlation between adjacent sources:

```
0.18, 0.20, 0.47, 0.08, 0.30
```

That is a weak match to build a registration on. Raw Pearson is a crude measure
and proper normalisation should improve it considerably — but it is a real risk
to the "neighbours" choice rather than a theoretical one, and it is worth
building the same-filter option as a fallback that can be switched on per
regime if the neighbour version proves unreliable there.

### 8.3 Naive phase correlation is not good enough, and its confidence lies

Validating the correlation against SPICE's own frame-to-frame prediction — where
agreement means we are measuring real motion, and the difference is the error
registration exists to remove — over 26 adjacent pairs:

```
residual |correlation - SPICE|:   median 41 px   p90 151 px
```

That is far larger than the ~11 px error we are trying to correct. Breaking it
down, the failures come in two kinds and **both can carry high confidence**:

| pair | correlation | SPICE | peak/next ratio |
|---|---|---|---|
| 02002→02003 | (+30, −33) | (+17.9, −17.4) | 6.30 — confident, ~20 px off |
| 02005→02006 | (−214, +137) | (−6.9, +51.9) | 1.38 — 224 px spurious shift |
| 08903→08904 | **(0, 0)** | (−13.4, −136.2) | **3.88 — confidently wrong** |

A peak-to-next-peak ratio does **not** separate good answers from bad: 3.88 on a
zero-lock that missed 137 px of real motion. So the confidence measure has to be
something else, and the obvious candidate is agreement with SPICE itself.

**This resolves the tension between the user's "wide scan" and a bounded
correction.** They are both right, for different frames:

- where SPICE is trusted (`centering = 'saturn'`, 13,940 frames) the prior is
  good to ~11 px frame-to-frame and ~30 px absolute, so a correlation demanding
  a 224 px correction is a *detector failure, not a discovery*. Bound it, and
  refuse rather than apply;
- where SPICE is refused (`'source'` 521, `'contradicted'` 25) there is no prior
  to bound against, so the search must be wide — and that is precisely Q7's
  rescue case, which is why Q7 is the harder half of this turn.

The headline: **this turn is not "run phase correlation and apply the answer".**
The measurement above is what that would produce, and it is worse than doing
nothing. The work is in the preprocessing, the masking, and the gate.

---

## 9. Explicitly not in scope

- Rotation or scale refinement (Q4). The user will judge rotation by watching.
- Anything about the brightness map, filters or exposure beyond what registration
  needs internally. Items 5 and 6; turn 16 takes the first slice.
- Sub-pixel perfection for its own sake. The target is Q1's "within a pixel or
  two", which is about what the film looks like, not about the estimator.
