# Turn 19 — registration: no holding, full-resolution, global search

*Written by Claude from the user's instructions of 2026-08-29. The three changes
in §1 are the user's. The measurements in §4 are mine, and two of them contradict
the instructions as literally stated — §3 is the important one. §6 is the single
decision I need before this can be built as asked.*

Future work item 4, third pass. Turn 17 measured a residual against SPICE and
high-passed it within short runs; turn 18 replaced that with a chain plus a
centre-of-gravity drag, which is the current code and is a large improvement.
This turn changes three things about the chain.


## 1. What I want to be different

1. **No holding.** Remove both reasons a frame is currently held — the time-gap
   rule and the weak-agreement rule — and with them the blind-frame counter and
   the reseed. Every frame chains onto its predecessor.
2. **One canvas pixel per working pixel.** Correlation currently happens at
   `REGISTER_CANVAS_PER_WORK_PX = 4`, so the measurement quantum is four canvas
   pixels — larger than the residual being chased. Go to 1:1, and do something
   reasonable at the two camera cutovers.
3. **Search the whole space.** `REGISTER_MAX_SEARCH_WORK_PX` bounds the peak
   search to ±40 working px = ±160 canvas px around the previous frame's
   position. Saturn can appear anywhere; search everywhere.

The user's reading of `REGISTER_MAX_SEARCH_WORK_PX` in (3) is correct. It is the
half-width of the search window on the phase-correlation surface, centred on zero
shift, and zero shift means "where the previous frame's corrected centre put it".


## 2. Where the film is now

The current `register` table, over the 9,168 rendered frames:

| status | frames | |
|---|---|---|
| `chained` | 8,478 | 92.5%, median agreement **0.841**, p10 0.512 |
| `held` | 686 | 7.5% — 39 by the gap rule, 647 by weak agreement |
| `seeded` / `reseeded` | 4 | |

The held population is not marginal. Its median agreement is **0.058** against
0.841 for chained pairs, and only 13.6% of it reaches even 0.20. These are pairs
with no measurable relationship, not near-misses — which is the fact that makes
change (1) sharper than it looks.


## 3. The three changes are not independent, and two of them cancel

**The search bound and the agreement gate are the same defence.** The bound
decides where to look; agreement decides whether to believe what was found.
Removing both leaves nothing at all choosing between the true peak and a
spurious one, and a phase-correlation surface over a 2000 px canvas has many
spurious peaks.

Measured, on 14 pairs that currently chain *well*, comparing today's bounded 4:1
search against an unbounded 1:1 one:

- the answer moves by more than 20 canvas px on **43%** of them, up to 260 px;
- on 4 of the 14 the unbounded answer is plainly worse — agreement
  **0.91 → 0.09**, **0.58 → 0.00**, 0.87 → 0.60, 0.53 → 0.21. In each of those
  the bounded search was right and the global maximum is an artifact;
- on 2 of the 14 the unbounded answer is plainly *better* — 0.36 → 0.54 and
  0.47 → 0.75, both at shifts of 230–260 canvas px that the bound had truncated.
  **The bound is genuinely costing us real motion**, which is the user's point
  and it is correct.

So changes (1) and (3) applied literally and together would damage frames that
are currently fine, in order to rescue frames that are currently held. That is
not a reason to refuse either change. It is a reason to give agreement a
different job.


## 4. What the measurements say

### 4.1 Agreement should select, not refuse

Instead of a gate that rejects a shift, use agreement to **choose** among
candidates: take the strongest handful of well-separated peaks from the *global*
correlation surface, compute the ordinary correlation coefficient at each, and
keep the best. The search is then genuinely global, nothing is refused, and the
thing making the decision is the measure turns 17 and 18 both established as the
trustworthy one.

Measured against the bounded search on the same 14 good pairs: **improved on 4**
(0.36→0.68, 0.47→0.98, 0.47→0.64, 0.69→0.94), **unchanged within 0.04 on 9**, and
**worse on 1** (0.53→0.37, where the true peak was not among the candidates).
Critically, all four collapses of §3 are recovered — 0.09 → 0.91, 0.00 → 0.57,
0.60 → 0.84, 0.21 → 0.37.

On 10 currently-held pairs: **7 of 10 rescued to 0.35 or better**, from a
starting median of 0.058. Three do not improve at any shift (best agreement
−0.05, −0.02, 0.13); two of those three are at zoom > 5.

This is what makes removing the gate viable. It cuts the unmatchable population
from 7.5% of frames to roughly 2%.

### 4.2 One remaining ambiguity in that result

One rescued pair scores 0.53 at a shift of **−730 canvas px** (−299 source px at
its zoom of 2.44). That may be a real slew, or it may be Saturn's rings aligning
with themselves one ring apart. A global search will produce answers like this
and there is no gate left to catch them. Noted rather than resolved.

### 4.3 The camera cutovers need nothing camera-specific

There are exactly **two** camera changes in the rendered sequence:

| | | |
|---|---|---|
| NA 1980-10-28 23:58, zoom 0.69 | → | WA 1980-10-29 00:01, zoom 5.19 |
| WA 1980-12-01 20:54, zoom 4.95 | → | NA 1980-12-01 21:00, zoom 0.66 |

The December cut **correlates fine as it is** — agreement 0.55, small shift. The
October cut fails completely: agreement −0.04, claiming a 625 canvas px shift.

I tried the obvious treatment — blurring the sharper side down to the coarser
side's effective resolution, which at a 7.5× plate-scale step is a 5 canvas px
kernel — and it does nothing: −0.04 → −0.04 at the failing cut, 0.55 → 0.57 at
the working one. **So the reasonable thing at a cutover measures out as nothing
special**, and I do not propose to build resolution matching.

The October cut fails for a reason that has nothing to do with the camera:
**1980-10-29 00:00 is the first instant of `DEGRADED_POINTING_WINDOWS`**, where
the schedule stops placing frames on SPICE's prediction and places them on the
frame centre instead (`centering = 'source'`). The two frames either side of that
pair are positioned by different rules, so their content genuinely does not
correspond. No correlator should be expected to bridge it.

That suggests the right break rule is not about cameras at all: **break the chain
where `centering` changes.** There are 10 such pairs in the rendered sequence
(8 around the four `contradicted` clumps, 2 at the degraded window's edges), and
the October camera cut is one of them. Ten breaks over 9,168 frames leaves the
chain essentially unbroken — turn 17's failure was 4,546 breaks, three orders of
magnitude away from this.

### 4.4 1:1 costs nothing in quality and a great deal in time

Quality: on good pairs, agreement is **0.778 at 4:1 against 0.770 at 1:1** — no
loss, and the finer quantum is real.

Time, measured on this machine:

| working array | per frame | over 9,168 frames |
|---|---|---|
| 320² at 4 canvas px (today) | ~0.07 s | ~10 min |
| 1024² at 1 canvas px | 0.28 s | ~43 min |
| 2048² at 1 canvas px | 1.31 s | **~3.3 h** |
| adaptive (1024² when the pair's zoom ≤ 1, else 2048²) | ~0.6 s | **~90 min** |

Adaptive sizing works because the source frame at canvas scale is only 660–1000
canvas px across for the 70% of frames with zoom ≤ 1, so a 1024² array already
contains the entire frame with margin. Every change to a correlation dial costs
one of these sweeps.

### 4.5 "The entire space" has a hard ceiling at high zoom

Phase correlation on an N×N array cannot express a shift beyond ±N/2; past that
it wraps. A 2048² array at 1 canvas px per working px covers the whole 2000 px
canvas, and for the 70% of frames at zoom ≤ 2 that is the whole source frame as
well. At zoom 5 the source frame is **5,190 canvas px** across, so the array
holds 40% of it.

What that means concretely: the search covers **everything that can appear on
screen, plus half a canvas in every direction**, but not literally the whole
source frame at high zoom. Content outside the canvas is never rendered, so I
believe this is the right place to stop — but it is a departure from "search the
entire space" as written, so it is Q3 below.

### 4.6 Two things that turned out not to matter

- **The reseau grid.** At 4:1 the downsample suppressed it for free; at 1:1 it is
  not suppressed, and it is stationary in source coordinates — the same failure
  mode as GEOMA's padding. Measured: a 5 px box blur changed the selected shift
  on **0 of 24 pairs**. `KI-18`'s correlator warning is now unconfirmed for the
  third time.
- **Resolution matching at the cut** — §4.3.

One thing that *does* need attention: with a full-canvas array, the global Hann
window in `prepare_working` suppresses the frame edges, which is exactly where a
Saturn that "can appear anywhere" would be. The measured fix for the zero-padding
lock was the **validity-mask taper**, not the Hann — the Hann only handles the
patch crop boundary, which barely exists once the array contains the whole frame.
I propose dropping the global Hann and keeping the taper.


## 5. What this changes about failure

Worth stating plainly, because it is the substance of change (1).

**Holding does not freeze Saturn on the canvas.** The stored offset is a
correction *relative to SPICE's own predicted centre*, so holding the offset
constant means the frame inherits SPICE's frame-to-frame motion for that one
step. The current behaviour on a failed pair is therefore "fall back to the
prediction for one frame" — an error of median 9.6 px and p90 40.6 px, bounded
and known.

Removing holding replaces that with whatever the correlator returns. Measured on
pairs that do not match at any shift, that is a jump of **345, 545 and 625 canvas
px** in the three cases sampled — an order of magnitude worse than the jitter
being removed, and injected as a single-frame lurch that the drag then bleeds off
over ~100 frames (3.3 s of video) at the current 1 s half-life.

For the ~98% of frames the selector handles this never arises. For the residual
~2% it is the whole question, which is Q1.


## 6. Questions

| | question | my recommendation |
|---|---|---|
| **Q1** | On a pair where the best candidate still scores ~0 — no shift matches at all — what should happen? (a) apply it anyway, as instructed; (b) seed the chain there, placing that frame on SPICE outright; (c) keep a hold, but at a threshold near zero rather than today's 0.25, so it fires on ~2% of frames instead of 7.5% | **(c)**, at ~0.10. It is the same mechanism you asked me to remove, but it would fire on a twentieth of the frames it fires on now, and every one of them is a pair with no measurable relationship. (a) is buildable and I will build it if you want it; it will put three-hundred-pixel lurches in the film |
| **Q2** | Break the chain where `centering` changes — 10 pairs, including the October camera cut? | **Yes.** Those pairs are positioned by different rules, so their content does not correspond by construction |
| **Q3** | Is "everything that can appear on screen, plus half a canvas either side" an acceptable reading of "search the entire space" at high zoom? | **Yes.** Covering the full source frame at zoom 5 needs an 8192² array — 16× the cost of 2048², which is already 3.3 h |
| **Q4** | Accept ~90 min per measurement sweep (adaptive sizing), against ~10 min now? | **Yes**, but it makes dial-turning expensive, so the dials should be settled in one pass |
| **Q5** | Drop the global Hann window, keeping the validity-mask taper (§4.6)? | **Yes** — the taper is the part that was measured to work, and the Hann actively fights "Saturn can be anywhere" |

Q1 is the only one that blocks. The plan is written assuming (c); switching to
(a) is deleting one comparison.


## 7. Not in scope

- The drag. Its half-life, and whether the centre-of-gravity target is itself
  injecting motion (`turns/18/how_this_works.md` §10 raises this and it is still
  unverified), are untouched here.
- Rotation and scale, which stay with SPICE and the schedule.
- Anything about the brightness map — items 5 and 6.
- Resolution matching at the camera cut, measured useless in §4.3.
