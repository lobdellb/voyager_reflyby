# Turn 25 — a synthetic Saturn renderer, rendered side by side with the real flyby

*Written by Claude from the user's instructions of 2026-09-21, given
conversationally. §1 restates the direction and the two things already agreed.
§2 reports what turns out to already exist and be reusable — found while
grounding this brief, and it changes the shape of the work. §3 is open
questions.*

## 1. Direction, from conversation

This session opened with a request to brainstorm Saturn-position detection,
given that a prior limb-fit attempt (turn 22, on the orphan
`build2_claude_dumb_limb_idea` branch — see `SPEC.md`'s *Deliberately not
implemented*) failed: on real frames its candidate edge points were dominated
by rings, the terminator, and noise rather than the limb, worst on exactly
the truncated near-closest-approach frames it was meant to help most.

The recommendation, agreed on: **analysis-by-synthesis over more feature
extraction** — render a model Saturn from `spice_geometry` and align it to
the real frame with the same phase-correlation machinery `register` already
uses, rather than deciding point-by-point which edge pixels belong to the
limb. Whole-image matching dissolves the correspondence problem the limb fit
never solved, instead of adding more logic to the exact step that broke.

**This turn is Phase 1 only: build the renderer, validate it by eye against
the real footage, build nothing that fits or matches anything.** Two points
from that conversation, agreed and carried into this design:

1. **Don't chase photometric realism.** `KI-38` (found this session, via
   `inv filter-compare`) showed CLEAR frames from the approach phase
   (1980-08-23..11-08) are genuinely overexposed at source — not a
   normalization bug, a real compressed signal. Cross-filter brightness in
   general is unreconciled (`KI-37`, `SPEC.md` future-work item 6). Trying to
   match the synthetic render's brightness to any specific real filter is a
   rabbit hole this turn doesn't need — the eventual matching step is
   whitened phase correlation, which cares about structure, not absolute
   brightness. A plausible, generic photometric model (limb darkening, a
   flat ring albedo) is enough for v1.
2. **Decide up front what the real frame is placed by, for a fair test.**
   Two options were on the table: place the real frame by whatever this
   pipeline currently trusts (corrected/registered), or place both real and
   synthetic by **SPICE's raw, uncorrected prediction**. The second was the
   agreed choice — it tests the actual regime the renderer needs to work in
   later (searching around SPICE's prediction, not something already
   corrected), rather than testing against an answer partially derived from
   a different method.

Scope, restated explicitly (mirrors turn 22's diagnostic-only discipline,
which the user endorsed by name in conversation): **this turn ends at a
video to look at.** No fitting, no correlation, no CNN, no pipeline
integration, nothing feeding into `register`/`export`. Whether/how the
renderer gets wired into matching is a later turn's decision, made only
after this one shows the model is actually good — same "look before you
build" structure turn 22 used, one level earlier in the pipeline.


## 2. What already exists — found while grounding this brief

This changes the estimate: most of the hard projection math is **already
built, tested, and running** in this codebase, as a byproduct of the SPICE
stage's own diagnostic notebook. It has just never been used to fill
anything in, only to draw wireframes over real frames.

**`voyager_flyby.spice_geom`** (pure numpy, no kernels, already unit-tested):
- `project_to_pixel(cmat, vec_ref, plate_scale_deg_px, origin=None)` — any
  3D J2000 vector (from the spacecraft) → `(col, row)` pixel, or `None` if
  behind the camera.
- `ring_plane_points(pole_j2000, saturn_pos, radius_km, n=361)` — points on a
  ring circle of a given radius in Saturn's true equatorial plane, as
  spacecraft-relative vectors ready for `project_to_pixel`. Docstring:
  *"avoids any ellipse approximation"* — it projects real 3D points, not a
  fitted ellipse.
- `projected_polar_radius_px` / the disk's oblateness math.

**`src/analysis/notebook_helpers.py`** (backs `notebook-spice`):
- `limb_ellipse_points(col, row, eq_radius_px, polar_radius_px, pole_pa_deg)`
  — the disk limb as an ellipse, using columns already stored per-row in
  `spice_geometry` (no new computation needed for the disk's shape at all).
- **`render_overlay(row, size, draw_caption)`** — for one frame, reads
  `cmatrix_json` and `state_json` (`saturn_pos_km`, `saturn_pole_j2000`)
  straight out of `spice_geometry`, calls `ring_plane_points` for each of
  `config.SPICE_RING_RADII_KM`, projects every point, and draws the three
  ring circles plus the limb ellipse **as coloured wireframe lines over the
  real frame**. Already confirms, per its own docstring, that the stored
  `cmatrix_json`/`state_json` are sufficient to reconstruct projected
  geometry without touching SPICE kernels again.

So every frame's `spice_geometry` row already carries everything needed to
reproject Saturn's disk and rings exactly as the original SPICE computation
saw them — this turn does not add any new SPICE/geometry computation, only
turns an existing wireframe into a **filled, shaded raster on its own
canvas**, instead of line art drawn on top of the real frame. Concretely,
new work is:

- Filling the limb ellipse with a disk (grayscale intensity, with simple
  limb darkening — not colour; the real frames are monochrome per filter, so
  a colour wireframe is fine for an overlay diagnostic but wrong for
  something meant to be compared structurally against real pixels).
- Filling the ring annuli between successive `ring_plane_points` contours,
  including a plausible ring albedo relative to the disk.
- **Occlusion**: `render_overlay` draws full ring/limb *outlines* regardless
  of what's in front of what, because a wireframe doesn't need to know. A
  filled render does — the ring passes behind the disk on the far side, and
  the disk's own far limb is invisible. This is genuinely new logic, not
  something to port from the overlay code (§3 Q2).
- A terminator (§3 Q3) — the overlay draws none.
- Rendering onto a blank canvas at the frame's own placement, rather than
  drawing over the real pixel array — so it can sit next to (or blend with)
  the real frame rather than replacing it.


## 3. Questions — answered

**Q1 — Rings: exact projected points, or an ellipse approximation?**
**Answered: exact projected points (polygons).** `ring_plane_points` +
`project_to_pixel`, reused as-is; three filled polygons (one per
`config.SPICE_RING_RADII_KM` radius), not a fitted ellipse. The disk's shape
is not affected by this choice — it stays the existing ellipse
(`limb_ellipse_points`, already-stored columns), never in question (§ above:
an ellipsoid's silhouette is exactly an ellipse from any angle; a flat
ring's projected circle degenerates toward a line right at the ring-plane
crossing, which is why the two don't get the same treatment).

**Q2 — Occlusion: how much geometric correctness for v1?**
**Answered: whatever gives a fairly accurate image** — concretely, real
depth-based occlusion (a ring point that projects behind the disk's
silhouette, along the camera boresight, is not drawn there), applied by the
*same* method uniformly across the whole mission, including through the
ring-plane crossing. No special-casing that window in advance — render it
with the same logic everything else uses, then look closely at the result
there specifically (§1's "look before you build" instinct, and turn 22's
warning not to assume a technique validated elsewhere generalizes to that
window).

**Q3 — Terminator: real (even if simple) shape, or a fully-lit placeholder?**
**Answered: my lean — build a real (simple) terminator.** `phase_angle_deg`
and `sun_pos_angle_deg` (already stored, already used elsewhere in this
pipeline) drive a standard crescent/gibbous terminator construction. Lit-side
photometry stays a simple, untuned limb-darkening law (§1's first agreed
point — shape is in scope this turn, absolute brightness calibration is
not).

**Q4 — Frame list and cadence: match the real film, or sample coarser?**
**Answered: match the real film exactly.** Full cadence, reusing
`export.select_frames()` directly (same 8,808-frame set, same
camera-selection/dwell-exclusion rules already solved there) — not a
`filter_compare`-style coarse sample. Render cost gets measured with a
`--limit` smoke test before committing to a full run (same discipline as
turn 24's plan), since this is ~25x turn 24's frame count and, unlike
`filter_compare`, loads a real pickle for every single frame.

**Q5 — Layout: side-by-side panes, an overlay, or both?**
**Answered: side-by-side.** Two panes, real | synthetic, the `--compare`
shape (`export.py`, two variants over one frame list) — not the
wireframe-overlay-on-real pane I'd also proposed keeping (it extends
`render_overlay`'s existing approach almost for free, but wasn't chosen;
noted here so it isn't quietly reintroduced in the plan).

**Q6 — Output shape: one video, or per-hazard-window clips plus a
whole-mission pass?**
**Answered: whole mission video.** No separate windowed outputs — scrub to
a date range in any video player instead.


## 4. Not in scope

- Any matching/correlation/registration using the synthetic render — this is
  Phase 1 (build + look), Phase 2 (does it help `register`/`KI-32`/`KI-36`)
  is a later turn's decision.
- A CNN or any learned component — still the fallback if analysis-by-synthesis
  doesn't pan out, not attempted here.
- Any pipeline integration: no new stage, no new table, no change to
  `register`/`export`/`normalize`. Diagnostic video only, same as turn 22 and
  turn 24.
- Tuning the synthetic model's brightness to match any specific real filter
  (§1) — a plausible generic photometric model only.
- Fixing `KI-7`, `KI-32`, `KI-35`, or `KI-36` — this turn produces the tool
  that might eventually inform a fix, not the fix itself.
