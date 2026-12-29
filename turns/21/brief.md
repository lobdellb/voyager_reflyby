# Turn 21 — recovering from a lost lock near closest approach

*Written by Claude from the user's instructions of 2026-09-12, given
conversationally rather than as a pre-written document — restated here per the
project's turn discipline. §1 is the user's; §2–§3 are mine; §4 is the
question list to iterate on before `plan.md`. Revised twice on 2026-09-12: once
with answers to the first question round (§0 added, §4 trimmed), and again
after the user rejected the smoothed-CoG-anchor idea in §3.2 outright (with
domain reasoning this file now records) and specified the prior's weight and
sigma directly — both now concrete values in §3.2, not open questions.*

This picks up directly from `KI-32` (large ungated shifts near closest
approach) and `KI-34` (the γ whitening change, found to deepen `KI-32`'s tail
rather than fix it). Turn 20's original plan (dedicated
`notebook-register`/`notebook-register-decay` notebooks) was never built; the
diagnosis instead came from direct queries against the `register` table,
recorded in `KI-32`/`KI-34` rather than in those notebooks — see §0.

**Recap of the mechanism**, since every item in §1 is a response to it: each
frame's search is centered on the *previous* frame's corrected position plus
the *chain's own running offset* — never on anything independent. A step
doesn't ask "is my reference position actually right," only "how far did
content move from wherever I currently think I am." So an error, once made,
becomes the unquestioned baseline for the next step rather than being flagged.
This is harmless as long as Saturn stays inside the search patch's field of
view (~1,024 canvas px radius at this zoom); once accumulated error plus real
motion approaches that radius, the true answer can fall outside the search
entirely, and what gets matched instead (noise, a spurious peak) tends to push
the error further out rather than correcting it. The CoG drag is the only
independent anchor, but it is slow (half-life 30 frames) and this segment
never gets 30 quiet frames before the next large perturbation arrives.


## 0. Already done, folded into this turn

Three edits landed before this brief existed, in the same conversation that
led to it, and are now attributed to turn 21 rather than left as
undocumented session edits (user: "document the γ=0.25 matter in this turn"):

1. **`REGISTER_WHITENING_GAMMA` adopted at 0.25** (was full PHAT, 0.0). Found
   by chasing one bad pair (frames 02135→02136 of an earlier render, a
   GREEN→UV filter change), adopted after a full-archive `register` comparison
   at both settings. Not a strict improvement — the motivating pair goes from
   0.00 to 0.92 real-pixel agreement, but the archive's tail gets worse
   (unmatched 0.6%→1.6%, worst applied offset 2,023→2,941px) — and it's the
   reason `KI-32`'s closing-WA segment got re-examined and localized to frames
   05143–05419, which is what the rest of this brief is about. Full writeup:
   `KI-34`.
2. **Frame/time/product-id annotation is now on by default** for `inv export`
   (`--no-annotate` to turn it off). Every frame under review needs to be
   identifiable without a second `frames.csv` lookup.
3. **`CAMERA_SWITCH_START` moved from 1980-11-01 to 1980-10-25 21:29:22**,
   bringing the NA→WA camera cutover 450 rendered frames (15.0s of finished
   video) earlier, by request. Simulated against `export.select_frames` and
   verified exact, not estimated. Side effects: the render is ~360 frames
   (12s) shorter overall (WA coverage is sparser than NA's in the reclaimed
   stretch), and the camera switch no longer coincides with the
   degraded-pointing window's `centering` change, so `register`'s
   chain-break count there is unverified until `register` is re-run.

All three are implemented, tested (367/367), and documented in
`SPEC.md`/`KNOWN_ISSUES.md`; none are rendered into a fresh video yet. They
change the `register` table and the frame list, so the one fresh full
re-render this turn eventually needs (§6) covers these too, not just §3's two
items.


## 1. What I want to be different

**Decided, in scope for this turn:**

1. **Clamp the applied offset.** Saturn's placement should never need to move
   more than about 1,000 canvas px from its baseline (SPICE) position — that's
   the point at which a nominally-centered placement's center would exit the
   2,000px canvas outright. Cap it there, or a little under, rather than
   letting it run to the 2,000–2,900px we're currently seeing.
2. **A prior favoring candidates near the centre of mass.** Bias the
   correlator's candidate selection toward whichever peak lands closer to the
   CoG-based target, on top of picking on real-pixel agreement.

**Explicitly deferred, by user decision — not this turn:**

3. A faster drag (shortening `REGISTER_DRAG_HALFLIFE_S` toward 20 frames).
4. A different approach entirely for highly-truncated frames (Saturn's disk
   overflowing the canvas).

Both kept as notes in §5 below so they aren't lost, not as active design —
"leave the other possibilities as a note so I'll remember" (user, this turn).


## 2. One clarification worth being precise about

The user's framing — "the workflow knows Saturn won't completely leave the
frame, the furthest translation needed is on the order of the frame's own
size" — is **not currently true as a guarantee**, but it is true as a
*physical fact about how wrong a real correction should ever need to be*, and
that's exactly why item 1 is safe to add.

Nothing in the code today stops the offset from growing without bound — the
2,941px maximum measured in `KI-34`'s archive comparison already exceeds the
full 2,000px canvas, which is only possible because it's a correlator/anchor
failure, not a real correction. SPICE's own documented error is tens of
canvas px typically (`KI-5`: 9.6px median, 40.6px p90, 80.9px max
frame-to-frame; ~38px median absolute bias); the largest *confirmed-real*
single-step motion turn 19 found was 230–260px. Given that budget, a
legitimate accumulated correction should never come remotely close to 1,000px
— so clamping there costs nothing on any frame that's actually working, and
directly bounds the worst failure mode. It's a safety net, not a fix for the
underlying loss of lock.

**This is a different lever from the bounded search radius turn 19 removed**,
and doesn't reintroduce that problem. That bound truncated the correlator's
*per-step candidate search* (rejecting real 230–260px motions before they
could even be measured). What's proposed here clamps the *cumulative applied
offset* — the running total after the chain step and the drag — which can
still measure and apply any real per-step motion; it only stops the running
total from drifting somewhere physically implausible.


## 3. Assessment of the two in-scope items

### 3.1 The clamp (item 1) — sound, cheap, and worth doing regardless of the other items

Recommend: clamp the **magnitude** of the final per-frame offset (canvas px,
after the chain step and the drag both run), preserving direction rather than
clamping each axis independently — a radial cap, not a box. Doing it after
both the chain step and the drag also means it backstops a bad *CoG* jump
(target itself briefly wrong), not just a bad correlation — defense in depth
for whatever combination produced the runaway.

What it does **not** do: fix the loss of lock itself. A clamped frame is still
wrong for as long as the underlying error persists — Saturn would sit stuck
near whatever the clamp allows rather than flying off-canvas, which is a real
improvement (bounded is much better than unbounded) but not a cure. Best paired
with something that shortens *how long* it stays wrong — §3.2, or the parked
faster-drag idea in §5.1 if that gets revisited later.

**Value: 1,000px, decided (Q1).** I'll still run the cheap archive check as
part of `plan.md`/build — not to relitigate the number, but to record, per
`CLAUDE.md`'s own lesson, *what* it clips (does any frame that's currently
fine anywhere in the 9,168-frame archive exceed 1,000px?) rather than adopting
it blind.

### 3.2 A CoG-proximity prior on the correlator (item 2) — the more mechanistically direct of the two, with one real risk

This is the only proposal that touches the actual failure (bad candidate
selection) rather than its downstream symptom. Right now `select_shift` picks
purely on real-pixel agreement among the candidate peaks; there is no
positional preference at all. Adding one directly targets what we saw in the
05143–05419 segment: shifts that carry Saturn *away* from where its own
brightness centroid says it should be.

**Smoothing the anchor: considered, rejected (Q2, revised).** The first draft
of this brief proposed feeding the prior from a smoothed (rolling-median)
anchor rather than raw per-frame CoG, worried that CoG's frame-to-frame
movement (turn 20: median 40px, p90 131px, archive-wide) was noise that would
otherwise leak into candidate selection. **The user corrected this, and it's
right:** CoG drifting gradually as Saturn's orientation to the spacecraft
changes is *real signal*, not noise — the position relative to frame centre is
*supposed* to change smoothly over the film, and smoothing it would fight that
rather than clean anything up. CoG has exactly two real failure modes: noisy/
degraded images (where it's still fine unless Saturn's disk is *small* in the
frame) and Saturn *truncation* — Saturn large in the frame, at or beyond the
canvas edges. The second one is precisely this segment's regime, and nothing
about it says CoG itself goes bad there; it's the correlator that fails.

Checked directly against the 05100–05440 window: raw CoG's own frame-to-frame
step is **smaller** in the "bad" (large-Saturn) stretch than in the clean
stretch right before it (median 62.5px vs 111.3px), and canvas-space Saturn
size only weakly correlates with CoG's step size (r=0.24) — so there's no
evidence CoG itself gets worse as Saturn gets bigger. CoG's step *is* somewhat
elevated specifically on the register table's own bad frames (median 88px on
`unmatched` frames, 54px on huge-shift `chained` frames, vs 24px on quiet
frames) — but even that elevated figure is an order of magnitude smaller than
the hundreds-to-thousands-of-px errors the prior exists to discourage. CoG
stays a comparatively stable reference right through the regime that breaks
the correlator, which is exactly the user's point and exactly why it doesn't
need smoothing to be trustworthy as an anchor here.

**Resolution: use raw, already-computed `image_cog.cog_row`/`cog_col`
directly.** No new precompute step, no new table or column, no smoothing
window to choose — the prior reads the same value the drag already reads. This
also makes the earlier Q6/Q7 (where to store a smoothed anchor, what window
size) moot; they're dropped.

**Q3, clarified: what "soft" means, plus the sharpness knob you asked for.** A
*hard* tie-break would be a cutoff — reject any candidate farther than some
distance from the anchor outright, which risks exactly turn 19's lesson (2 of
14 pairs needed a large, real 230–260px motion that a hard positional filter
could equally reject as "too far away"). A *soft* one instead adds a bonus/
penalty term to each candidate's agreement score, continuously, so a
much-better real match can still win even when it's farther from the anchor —
nothing is ever excluded outright, only nudged.

You asked for a parameter controlling how sharply that nudge falls off with
distance — that's a real, well-formed ask and worth building explicitly rather
than baking a fixed falloff shape into the formula. Concretely:

```
candidate_score = agreement + weight * exp(-(distance_to_anchor / sigma) ** 2)
```

Two knobs, doing two different jobs:

- **`sigma`** (canvas px) — *exactly* the sharpness parameter you asked for:
  how quickly the bonus fades with distance. Small `sigma` → only candidates
  very close to the anchor get any real credit (closer to a hard filter in
  effect, without ever fully excluding anything); large `sigma` → a gentle,
  wide preference that barely discriminates.
- **`weight`** — how much the prior can move the outcome at all, independent
  of its shape. `weight=0` recovers today's behaviour exactly.

**Values for a first, mild try, both from your spec, computed exactly:**

- **`sigma = 659`** canvas px, solving `exp(-(1000/sigma)**2) = 0.1` exactly
  (`1000/sqrt(ln 10)`). At this sigma the bonus is essentially unmoved for
  ordinary small distances (0.977× at 100px, 0.562× at 500px) and fades hard
  past a few hundred px (0.10× at 1,000px, 0.0056× at 1,500px, ~0× at the
  canvas span) — gentle where candidates normally sit, discouraging only where
  something is trying to fling Saturn a long way from its own brightness.
- **`weight = 0.5`**, i.e. 0.25 × 2, reading "the range of agreement" as the
  correlation coefficient's true range, [-1, 1]. (If you meant the practical,
  empirically-observed range instead — agreement rarely goes far below 0 for
  anything resembling a real candidate — that's closer to `weight = 0.25`.
  Went with the literal range; flag it if you meant the other.)

**Worth flagging plainly, not softening:** at `distance=0` this adds a full
`+0.5` to a candidate's score. Agreement for a real match usually sits
0.8–0.99, but a spurious, low-confidence candidate that happens to land near
the anchor (agreement, say, 0.05) would score 0.55 — comfortably beating a
real match at modest distance and middling agreement (e.g. agreement 0.4 at
700px scores 0.4 + 0.5·0.32 ≈ 0.56, close enough that it isn't a clean win
either way). So "mild" is right by comparison to a hard filter, but this is a
real, first-order effect on selection near the anchor, not a subtle tie-break
— worth the same archive check as the clamp value (§3.1) before trusting it,
not adopting the arithmetic on faith.

Both become config constants (`REGISTER_ANCHOR_PRIOR_SIGMA = 659.0`,
`REGISTER_ANCHOR_PRIOR_WEIGHT = 0.5`), starting values for `plan.md`/build to
validate against the archive — same measure-before-adopting treatment the
whitening exponent got in `KI-34`.

## 4. Questions

All of round one is resolved: Q1 (clamp=1,000px), Q2 (no smoothing — raw CoG,
directly), Q4 (γ=0.25/annotate/cutover folded into this turn, §0) from the
first pass; Q5 (Gaussian form confirmed — "a gaussian window thing is fine")
and the weight/sigma values (§3.2) from this pass. Q6/Q7 (smoothed-anchor
storage and window size) are moot now that there's no smoothed anchor.

Nothing genuinely open remains before `plan.md`, beyond the two "worth
checking, not deciding" flags already called out in §3.1 and §3.2 (the clamp
value against the archive; the prior's near-anchor behaviour against the
archive) — both framed as build-time validation, not open design questions.


## 5. Parked for later (not this turn) — kept so they aren't lost

### 5.1 A faster drag

`REGISTER_DRAG_HALFLIFE_S = 1.0` (30 frames at `EXPORT_FRAMERATE`=30) is
`α ≈ 0.0228` (decay 0.977/frame). A 20-frame half-life is `α ≈ 0.0341` — about
1.5× more aggressive. Concretely: recovering *any* error to 5% of its size
takes about 4.3 half-lives — **~130 frames at 30, ~86 frames at 20**. That's a
genuine ~33% cut in recovery time for a single event, not nothing.

But it doesn't touch the actual problem in this segment, which isn't recovery
speed for one error — it's that **new large errors keep arriving faster than
even the current drag can clear them**, repeatedly, for 276 frames straight.
Speeding up the drag helps once perturbations stop; it does nothing about
their rate of arrival, and it isn't free: `α` is a single global constant, so
a faster drag also passes more of CoG's raw frame-to-frame *movement* into
every stretch of the film, not just this one — and per §3.2's correction, that
movement is largely real signal, not noise to be filtered out, so there's no
smoothing trick available to dodge this cost the way there might have been.
Any half-life change is a straight trade against that, to be measured
directly (does the quiet 99% of the film get visibly jitterier?) rather than
assumed away.

### 5.2 A different approach for highly-truncated frames

Topic only, not designed. Candidate directions for later: fitting Saturn's
limb (a strong, high-contrast edge that stays usable even when the disk
overflows the canvas, unlike whole-frame content correlation) to a
circle/ellipse directly; tracking the ring system's known geometry instead of
the disk; or simply trusting CoG/SPICE outright, without the correlator, above
some measured truncation threshold, since content correlation may be closer to
ill-posed than merely difficult once Saturn dominates the entire frame.


## 6. Not in scope

- §5's two parked items — deferred by explicit user decision this turn, not
  merely unscheduled.
- Building §3's two in-scope items — this is the brief; `plan.md` comes after
  §4's questions are answered.
- A fresh full re-render. One is going to be needed regardless (γ=0.25, the
  annotate default, and the camera-cutover move already change the frame list
  and the `register` table), but it should happen once, after this turn's
  design is settled, not once per edit.
