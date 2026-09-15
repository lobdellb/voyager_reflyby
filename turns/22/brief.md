# Turn 22 — a limb-fit signal for truncated frames

*Written by Claude from the user's instructions of 2026-09-12, given
conversationally. §1 restates the user's direction, including two ideas
raised and rejected in conversation before this file existed. §2 is the
detailed design the user asked to see spelled out. §3 is what's still open.*

Follows directly from `KI-32`/`KI-35`: turn 21's clamp and CoG-proximity prior
measurably shrank the closing-WA loss-of-lock (unmatched 43%→2.5% on the
affected segment) but did not fix it — the offset still runs elevated through
most of that segment, just bounded rather than unbounded. A second experiment
strengthening the prior (weight ×1.33, sigma ×0.67) has since finished and
**made it worse, not better**, on every measure checked, archive-wide and on
the target segment specifically (unmatched 7→9, segment median offset
419.7px→573.7px, segment longest elevated run 42→58 frames — full numbers in
`KI-35`). Not adopted; discarded rather than rendered.

**Why, checked directly, not just observed:** the two Gaussians cross at
**318 canvas px** — below that distance the stronger/narrower prior gives
*more* credit to a near-anchor candidate than before, beyond it *less* credit
to a far-anchor one, so "narrower" is a trade, not a uniform strengthening.
Reconstructed from stored columns for this segment's 268 chained frames (no
correlation recompute needed — `anchor = previous_offset - target`, compared
against the stored winning shift): the **winning candidate sits a median
360px from the anchor**, and is beyond the 318px crossover **57% of the
time** — only 8% sit under 100px, where a tighter prior would have helped.
Near closest approach, the true answer routinely sits several hundred px from
wherever the raw per-frame CoG happens to be at that instant, so trusting the
anchor *more* and penalizing distance *harder* is backwards for most frames
in exactly this regime.

This is direct evidence for, not just motivation toward, this turn's
direction: the anchor's *per-frame precision* is the limiting factor, not how
hard the prior leans on it — which is exactly what a more accurate
(geometric, not photometric) anchor would fix, and exactly why continuing to
search over `WEIGHT`/`SIGMA` is treated as closed (§4) rather than reopened.


## 1. Direction, from conversation

Three ideas were on the table for handling frames where Saturn's disk
overflows the canvas (large-Saturn, near closest approach — the same regime
`KI-32`/`KI-35` already describe):

1. **Fit Saturn's limb directly**, instead of correlating frame content.
2. Trust CoG/SPICE outright above a size threshold, skipping correlation.
3. ~~A velocity-aware prediction instead of pure previous-frame.~~

**(3) is rejected, plainly, not revisited.** The user's correction: SPICE's
prediction is already a good estimate and it has already been pushed as far
as it usefully goes — extrapolating motion from the chain's own noisy
correlator history would not beat what SPICE already provides, and repeatedly
proposing it wasn't landing. Dropped from future discussion of this problem.

**(2) is not a new direction — it's already what's being exploited.** The
user's point: turn 21's clamp and (especially) the CoG-proximity prior already
*are* a soft version of "lean on CoG/SPICE more" — the prior explicitly pulls
candidate selection toward the CoG target, and the strengthened-prior
experiment is leaning on that same lever harder still. Measuring "does a hard
threshold that drops correlation entirely help" would be re-testing a version
of the thing already partially in place, not a genuinely different signal.

**(1) is the direction** — a genuinely different, correlator-independent
source of truth. §2 spells it out in enough detail to confirm it matches what
the user has in mind before any plan gets written.

**This has been tried before, and it did not go well.** The user recalls a
prior attempt at limb-fitting, history on a branch/upstream not visible from
here: too many free parameters, poor match quality, tried a few times without
success. Not a reason to abandon the idea, but a reason to take the failure
mode seriously rather than assume this attempt is automatically better. The
user separately endorsed the center-only framing in §2 ("I like your idea to
only try to detect the center") — which is directly responsive to "too many
parameters": fixing shape and rotation from SPICE and solving for center alone
is a 2-parameter fit, not a 5-parameter one, and that reduction is the main
thing distinguishing this attempt from whatever the prior one did, as far as
either of us knows. Worth being honest that we don't actually know why the
prior attempt failed in detail — only that it did — so §2's "deliverable"
change (diagnostic images, not integration) exists specifically to find out
early and cheaply whether this attempt is heading the same way.


## 2. The limb-fit design

**What it computes.** Per frame, independently of every other frame — no
chain, no history, order doesn't matter — detect Saturn's limb (the disk/sky
edge, the highest-contrast feature in these images by a wide margin) and fit
it to recover a real, geometric centre. Not a correlated shift, not a
brightness centroid: a shape fit against known geometry.

**Almost everything the fit needs already exists in `spice_geometry`.**
`saturn_eq_radius_px`, `saturn_polar_radius_px` (the projected semi-minor
axis — oblateness and viewing angle already folded in by the existing SPICE
stage) and `pole_pos_angle_deg` (the projected ellipse's rotation) together
define the *entire predicted ellipse* — center, both axes, rotation — before
this turn writes a line of new geometry code. That changes what the fit has
to do: it does not need to discover Saturn's shape from the image, only
correct the *position* of a shape it's already confident about.

**Algorithm, per frame:**

1. Start from the SPICE-predicted ellipse (center from `saturn_row/col`, axes
   and rotation from the three fields above) as a strong prior.
2. Build an edge map (gradient magnitude or a robust threshold — this edge is
   not subtle) and keep candidate points in an annulus around the *predicted*
   radius, at the *predicted* orientation.
3. Fit for **center only** (2 degrees of freedom), holding shape and rotation
   fixed from SPICE, via a robust method (RANSAC or similarly robust
   least-squares) to reject rings, moons, cosmic rays, the terminator.
4. Store the result — center, plus a confidence measure (visible arc angle,
   fit residual) — in a new per-frame table, same shape as `image_cog`.

**Why center-only, not a full ellipse fit:** it's the least ambitious fit that
answers the actual question, and it stays well-posed on a *partial* arc —
exactly the truncated case this turn is about. A full 5-DOF fit (shape +
position at once) needs much more of the limb visible to be numerically
stable; a fit that already trusts the shape only needs enough arc to pin down
two numbers, so a Saturn overflowing three of the four canvas edges can still
be fit cleanly from whatever quarter remains.

**Two more hazards, from the user, not previously on this project's radar for
this purpose:**

- **A handful of frames have no SPICE data at all** — no `spice_geometry` row,
  or `has_pointing = 0` (the existing degraded-pointing-window fallback,
  `KI-7`, already handles this for placement by going source-centered). The
  limb fit's whole design leans on SPICE's predicted ellipse as the starting
  point; a frame with nothing there has no prior to search around. Step 0,
  before anything else: check for a usable `spice_geometry` row and skip the
  fit outright (recorded as "no fit attempted", not a failed fit) rather than
  guess at an unseeded search — a blind search is a different, harder problem
  than this design solves, and it's reportedly a handful of frames, not worth
  building for.
- **A handful of frames apparently have the wrong orientation** — a rotation
  about the camera→Saturn axis that doesn't match what's assumed, per the
  user's recollection. This is worth flagging as a real tension rather than
  quietly picking a side: `SPEC.md`'s existing de-rotation section states the
  opposite in general — "the roll is **accurate**: it comes from the
  C-matrix's twist component, and predicted ring ellipses align with the real
  rings across the full range of orientations... needs no detection, only
  applying." Both can be true at once — accurate in aggregate, wrong on a
  handful of outliers never specifically surfaced because nothing downstream
  before now cared as much about orientation as a shape fit does. The user
  suggested detecting it "using some sort of matrix operation," unsure of the
  method. One concrete, cheap option: the fit code already has to locate real
  limb points; measuring the observed ellipse's rotation from those points
  (even though the production fit only *solves* for center) and comparing it
  to the predicted `pole_pos_angle_deg` is nearly free to add as a diagnostic
  column, and turns "a handful of frames, not sure which" into a sorted list.

**Where it plugs in — a real fork, not resolved here (§3 Q1):**

- **(A) Better anchor.** Feed the limb centre into turn 21's existing
  drag/prior machinery in place of CoG. Small, low-risk, reuses what's
  already built and tested — and fixes `KI-6` (CoG's bias from the rings and
  the lit limb) as a side effect, everywhere, not just near closest approach.
- **(B) Primary registration signal.** Skip content correlation where the fit
  is confident; the frame-to-frame offset becomes the difference between two
  independently-fit limb centres. Phase correlation becomes the *fallback*
  for low-confidence frames, inverting today's structure (correlation
  primary, CoG a slow drag). This is the complete fix for truncation — it
  removes the correlator from the loop for exactly the frames that break it,
  rather than improving the anchor pulling on a correlator that's still
  struggling — but it changes what "registration" means in this pipeline
  more than (A) does.

**Leaning (A), with a possible third option — final call after the images
(Q1, updated).** The user's expectation is that (A), a drop-in replacement for
CoG, is the most likely outcome, but with a hybrid worth keeping open: fall
back to CoG specifically on frames where the limb fit fails, rather than
committing whole-hog to either pure (A) or pure (B). Not decided yet either
way — deliberately, given the prior attempt's history above, deciding before
looking at real fit quality would be exactly the mistake worth avoiding this
time.

**The one risk worth naming before building anything:** the ring-plane
crossing lands right around Nov 12/13 — essentially *inside* the dwell-window
boundary, i.e., inside the exact segment this turn exists to fix.
`ring_opening_deg` near zero means the rings go edge-on and sit close to the
limb in projection, which is precisely when limb/ring separation is hardest.
The fit's weakest case and the problem's worst case are not independent.
`ring_opening_deg` is already computed and stored, so detecting proximity to
this hazard costs nothing — but it means the fit should be validated
specifically against frames from *this* window before being trusted there,
not validated somewhere easy and assumed to generalize.


## 2.1 This turn's actual deliverable: diagnostic images, not a video, not a pipeline change

The user's explicit change of scope: this turn does **not** produce a
rendered video, and does **not** integrate the fit into `register`/`export`.
It produces **one PNG per selected frame**, written to an `output/` directory
the same way `export` does, showing the fit well enough to judge it by eye
before either of §2's fork options gets built. Concretely, per image:

- the source frame, rendered at a size that shows the whole canvas region
  around Saturn (reusing `export`'s placement/rescale code, not
  reimplementing it — the `notebook-centering` panel already sets this
  precedent);
- the SPICE-predicted ellipse (center, both axes, rotation) overlaid, e.g. a
  dashed outline;
- the edge points the fit actually used, and separately the points it
  rejected as outliers (rings, noise, terminator) — distinguishing "the fit
  ran and this is why" from "the fit ran and got it right";
- the fitted centre marked distinctly from the SPICE-predicted centre, so the
  correction vector is visible at a glance; the existing brightness CoG
  plotted too, for comparison against the anchor it might replace;
- a caption: product id, image time, confidence (visible arc angle, fit
  residual), the correction distance (fitted vs. SPICE-predicted centre), and
  — per the orientation hazard above — the observed-vs-predicted rotation
  residual, even though the production fit doesn't use it.

**Frame selection (Q5, answered): every image that would have appeared in the
video** — the full `export.select_frames` list, not a curated sample. The
user has their own tooling to browse a large image set efficiently, so there
is no reason to pre-filter down to "interesting" frames and risk missing
something outside the guessed-at hazards. One de-duplication worth doing
regardless: the dwell hold repeats one source image across ~90 rendered
frames (`SPEC.md`, dwell section) — fitting it 90 times would be pure waste,
so this runs once per **distinct source product**, not once per rendered
output frame, which naturally still covers every frame that would have been
in the video since the dwell repeats are identical anyway.


## 3. Open questions

| | question |
|---|---|
| **Q1** | *(Leaning (A), final call deferred — see §2 "Leaning (A)" above.)* Most likely a drop-in replacement for CoG, possibly mixed with a CoG fallback where the limb fit fails on specific frames. Decided once the diagnostic images are reviewed, not before. |
| **Q2** | *(Answered: yes — §2.1 is the concrete form.)* |
| **Q3** | *(Answered: not a relevant question yet.)* Nothing is being corrected or rendered from the limb fit this turn — it's purely a comparison of "what the limb finds" against reality (SPICE, CoG, the eye). Fallback policy on low confidence only matters once something is actually wired up to use the fit (a later turn, after Q1). The confidence measure is still captured per frame either way, for that later decision. |
| **Q4** | *(Answered by the result itself: finished, recorded in `KI-35` — a clean regression, not a wash. See the intro above.)* |
| **Q5** | *(Answered: every image that would have appeared in the video.)* See §2.1 — the full `export.select_frames` list, deduplicated by source product so the dwell hold isn't fit ~90 times over. |
| **Q6** | *(Open — user's call, asked back.)* The user could identify the specific handful of wrong-orientation frames from memory/records. My take: worth doing if it's genuinely cheap, because it turns "does the automated rotation-residual heuristic actually work" from an assumption into a checked fact — hand it a known-bad case and see whether it gets flagged, rather than trusting a heuristic that's only ever been run against cases it might be tuned to agree with (the exact mistake `CLAUDE.md` warns about). Not a blocker either way — the heuristic runs and surfaces its own outliers regardless, this would only let us confirm it's finding the *right* ones. |


## 4. Not in scope

- Any pipeline integration — neither fork option in §2, not even the safer
  (A). This turn ends at diagnostic images the user has looked at; the next
  turn's brief is where Q1 gets answered and something actually gets wired
  into `register`/`export`.
- A rendered video of any kind.
- Further tuning of `REGISTER_ANCHOR_PRIOR_WEIGHT`/`_SIGMA` — the strengthened
  experiment's clean regression (Q4, `KI-35`) is treated as a closed line of
  inquiry, not a value to keep searching over.
- Turn 21's parked faster-drag idea (`turns/21/brief.md` §5.1) — still parked,
  not reopened by this turn.


## 5. A new parked follow-on, from turn 23

While investigating this turn's Q6 (the orientation hazard), the user's
flagged frame list turned into its own turn — `turns/23/brief.md`,
`KI-36` — which fixed most of it (rotation carry-forward instead of
zeroing) but left a genuine residual: the three-day degraded-pointing window
(1980-10-29..31, ~90 frames) still wobbles, because neither position nor
rotation has a trustworthy record there, and a single held value can't track
real frame-to-frame variation it never measures.

**Decision, made in turn 23, recorded here since it depends on this turn's
outcome**: don't build a dedicated rotation-registration fix for that window.
If this turn's center-only limb fit works well, extending it to also report
orientation (a full ellipse fit recovers rotation alongside center, close to
a free byproduct) and applying it in `centering != "saturn"` windows is the
natural next move — `register`'s 0.97–0.99 agreement in that exact window is
a good sign the image content itself supports it. If the limb fit doesn't
work well enough to be worth it, this residual stays as `KI-36` describes it.


## 6. Built, run over the archive, results

`turns/22/plan.md` was implemented in full: `voyager_flyby.limb_fit` (the
maths), `stages/limb_fit.py` (the `image_limb` table), `limb_fit_diagnostic.py`
(the PNG renderer), `inv limb-fit` / `inv limb-fit-diagnostic`. One bug was
caught by the partial-arc test before this ever touched a real image — the
robust centre iteration's median-vs-mean defect, `KI-37` — full suite green
(393/393) before the archive run.

**`inv limb-fit` over all 8,808 distinct source frames** (deduplicated per
§2.1): `fit` 8,781, `insufficient_arc` 27, `no_spice` 0 (every frame had a
usable `spice_geometry` row — the first hazard in §2 turned out not to bite).
`correction_px` (fitted vs. SPICE-predicted centre): median 16.5, p90 38.1,
max 56.9. `residual_px`: median 19.1, p90 24.3. `rotation_residual_deg`
(diagnostic only): mean absolute 20.1°, min −86.7°, max 152.0° — noisy, as
its own docstring warns; not a precision measurement.

**A limitation found by running this over the whole archive, not caught by
synthetic tests: the fit is systematically worse on small/distant Saturn than
on large/near Saturn, and not by a little.** `correction_px` as a *fraction*
of `saturn_eq_radius_px` runs backwards from what "a real correction" should
look like:

| `saturn_eq_radius_px` | n | mean `correction_px` | mean `correction_px / a` |
|---|---|---|---|
| < 50 px | 581 | 34.2 | **0.77** |
| 50–100 px | 2,606 | 24.8 | 0.33 |
| 100–150 px | 1,733 | 22.1 | 0.18 |
| 150–250 px | 2,731 | 11.3 | 0.06 |
| 250–500 px | 1,120 | 9.3 | 0.03 |
| ≥ 500 px | 10 | 9.8 | 0.02 |

Root cause, checked directly on the single worst frame (`C3254355_GEOMED`,
`a` = 72.6 px, `correction_px` = 56.9 — 78% of its own radius) and confirmed
by looking at its diagnostic image, not just its numbers: `detect_edge_
points`'s search window (`search_px=40`, fixed) does not scale with `a`, and
on this frame the SPICE-predicted position is off by enough that the "used"
points visibly form a band *across* the disk rather than around its edge —
the radial scans locked onto the **terminator** (day/night boundary, a real
but wrong strong gradient) instead of the limb, and the fit converged
confidently anyway (180/180 used, 0 rejected) because nothing in the design
checks a detection against an independent scale or confirms it's the outer
edge. `C3449423_GEOMED`, checked the same way, shows the design working as
intended when the window *does* bracket the true edge: a near-perfect fit
(`correction_px`=13.5, `residual_px`=0.5), with 7 real ring-edge points
correctly found and rejected as outliers rather than confused for the limb.
**This means the frames with the largest apparent "corrections" are
disproportionately the ones least likely to be real** — the opposite of what
a reader skimming `correction_px` sorted descending would assume. Recorded
as `KI-38`, not fixed here (out of scope, §4) — a natural fix (`search_px`
scaled to `a`) is straightforward but is a pipeline-integration decision, not
a diagnostic-run one.

The ring-plane-crossing hazard named in §2 was also confirmed exactly as
anticipated, not just by the `insufficient_arc` count: `C3492632_GEOMED`'s
image shows a near-total-frame-filling, ring-band-crossed close-up with
Saturn's edge visible only in one corner — 7 real detections found there,
correctly reported `insufficient_arc` (one point short of `MIN_POINTS_FOR_
FIT=8`) rather than fabricating a centre from a sliver of arc.

**One piece of evidence relevant to `KI-36`'s parked decision**, spot-checked
rather than exhaustively analyzed (a full validation is the next turn's job,
not this one's): several frames inside the degraded window (1980-10-29..31)
have `observed_rotation_deg` landing close to the ~17–20° trusted range
`KI-36` describes (e.g. 17.9°, 13.4°, 16.3°), noticeably closer than SPICE's
own untrusted `pole_pos_angle_deg` there (~27–30°) — in the same direction
`KI-36`'s ~9° baseline-offset finding predicted. Other frames in the same
window are far off (one at 162.8°, a 133° residual) — consistent with
`observed_rotation_deg` being a crude, per-frame PCA estimate rather than a
robust one. Suggestive, not conclusive; the diagnostic images are what let
this be checked by eye rather than by further statistics.

**`insufficient_arc` frames worth a specific look**: two of the 27
(`C3492632_GEOMED`, `C3492646_GEOMED`, both 1980-11-12 ~09:44–09:56) are
inside the ring-plane-crossing window §2 named as the fit's weakest case
ahead of time — `n_used` 7 and 5, below `MIN_POINTS_FOR_FIT`. The other 25
cluster in late August/September, all with `arc_coverage_deg = 0.0` (zero
detections at all) — worth checking in the diagnostic images for whether
these are genuinely blank/uncorrelatable frames or an edge-detection miss.

**Diagnostic images**: `inv limb-fit-diagnostic` rendered all 8,808 rows to
`output/limb_fit_{timestamp}/images/image_{product_id}.png` (~4.1 GB, ~168
ms/image). Not yet reviewed by the user — that review is what decides Q1.
