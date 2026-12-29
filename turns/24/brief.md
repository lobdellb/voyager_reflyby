# Turn 24 — a six-filter, time-aligned brightness comparison

*Written by Claude from the user's instructions of 2026-09-21, given
conversationally. §1 restates the motivation and what was checked before
writing this. §2 is the proposed shape. §3 is open questions for discussion
before a plan gets written.*

## 1. Motivation and what's already been checked

The user is about to pursue analysis-by-synthesis for Saturn-position
detection (rendering a model Saturn from `spice_geometry` and matching it to
real frames with phase correlation — the direction from this session's
earlier discussion, not yet its own turn/brief). Before deciding how many
photometric parameters that renderer needs per filter, the user wants to
*look at* how the six used filters (BLUE, VIOLET, GREEN, CLEAR, ORANGE, UV)
actually differ in brightness on Saturn, the rings, and the background —
roughly time-aligned, six panes at once, rather than eyeballed one video at a
time.

**This has not been built before**, and what was tried is a different tool:
turn 10 built one *separate* single-filter video per filter, judged not
useful because each was too temporally sparse to read as motion, and removed
(`SPEC.md` "Not built" list, `git log`: `ca1b3e8`, `476310c`). Those were not
time-aligned against each other and were built to watch motion, not to
compare brightness across filters at the same moment. No multi-filter
compositing has ever existed — the "Not built" list is explicit that
filters are "processed identically and interleaved; nothing combines them."

The open, not-yet-started future-work item this is closest to is item 6 in
`SPEC.md`, "Reconcile the spectral filters" — the user's own prior framing:
some filters "stand out... due to different types of reflection... makes the
video seem blinky." That item was explicitly gated on two non-spectral
flicker sources being fixed first (`KI-22` border-stepping, `KI-25`/`KI-27`
missing-data sky jumps), specifically so a filter-comparison tool would
measure the real spectral effect and not those artifacts. **Both are fixed**,
so the gate is clear. This turn is not item 6 itself (no correction is
proposed here) — it's the measurement step item 6 says has to come first,
now repurposed to also serve the renderer's photometry.

**Cadence varies enormously by filter** (median gap between consecutive used
frames of that filter, whole archive): CLEAR 5.6 min, BLUE 24.0 min, GREEN
24.0 min, VIOLET 102.4 min, ORANGE 123.2 min, UV 123.2 min. Max gaps between
same-filter frames run into hundreds of hours in places. Any "nearest frame
per filter" matching has to have an explicit staleness policy — see Q3.

**Normalization actively works against this tool's purpose.** `normalize`
computes a per-image `(p01, p99)` percentile stretch (`histogram_norm`) and
export always displays through it. That's designed to make each frame use
the full display range regardless of source brightness — which would erase
exactly the cross-filter brightness differences this tool exists to reveal.
Reusing export's normal display path, as-is, would hide the signal. See Q4.

**Relevant prior art to reuse, not reinvent:**
- `export.crop_resize` / the `RECIPES` placement functions
  (`export.py:244-330`) — turn 22's limb-fit diagnostic already established
  the precedent of reusing export's placement/rescale code for a
  non-pipeline diagnostic image rather than reimplementing it.
- `export.select_frames` and its `--compare` pattern (one frame list, N
  variants rendered from it) — structurally the closest existing thing,
  though `--compare` varies *placement recipe*, not filter.
- `triage.py`'s panel-sheet compositor (`_sheet`, `PANEL_PX`,
  `Image.new` + paste-per-panel + caption) — the closest existing code for
  laying out multiple rendered images into one composite frame with labels.

**A schema note relevant to placement, not brightness:** `register` only has
rows for the 8,808 frames `export.select_frames` already selects (it calls
`select_frames` internally — this is `DRIFT.md` finding 2, an existing,
already-documented inconsistency, not something this turn needs to fix).
`saturn_centered_scaled`, by contrast, has a row for every `is_used` image
regardless of filter, including the three excluded filters. So every
candidate frame for this tool has a SPICE/CoG-based placement
(`saturn_centered_scaled`) even where it lacks `register`'s frame-to-frame
correlation refinement. That's an acceptable placement quality for a
diagnostic tool (see Q5 on the excluded filters specifically).

## 2. Proposed shape (updated after §3 answers below)

Not a new pipeline stage, no new stage table, no `pipeline.py` wiring — this
is a diagnostic tool in the same non-pipeline-integrated spirit as turn 22's
limb-fit diagnostic: a script/task that reads existing tables and produces a
video to look at, nothing feeding back into `register`/`export`/`normalize`,
and no measurement/statistics extraction this turn (Q1, Q6).

**Per output instant**, spread coarsely across the whole mission (Q2): find
the nearest-in-time `is_used` frame for each of the six export filters
(BLUE, VIOLET, GREEN, CLEAR, ORANGE, UV — not the three excluded ones, Q5),
with no staleness cutoff (Q3 — a frame from far away in time is fine; this
isn't trying to reconstruct a single moment, just to compare how each filter
renders). Render each pane exactly the way current renders already do:
same placement recipe and the same per-image `histogram_norm` percentile
stretch as `saturn_stabilized`, nothing new invented for display scaling
(Q4). Composite the six into one 2×3 (or 3×2) grid frame, filter fixed to
the same grid position across the whole run, captioned per pane with filter
name and actual timestamp. Assemble the grid frames into a video (ffmpeg,
same pattern export already uses).

**One implementation decision not asked as a question, stated here as an
assumption rather than left implicit:** candidate frames per filter are
drawn from the full `is_used` pool for that filter (17,364-image pool minus
exclusions), not narrowed to `export.select_frames`'s camera-selected
subset — the per-instant camera choice that governs the real film doesn't
matter for a filter-brightness comparison, and narrowing to it would reopen
gaps Q3 just decided don't matter. Consequence: a candidate frame may lack a
`register` row (register only covers the export-selected 8,808), in which
case its pane uses `saturn_centered_scaled` placement alone, without
register's frame-to-frame refinement. That's a placement-precision
compromise, not a brightness one, and this tool doesn't need chain-precision
framing to answer the brightness question it's for.

## 3. Questions — answered

**Q1 — Deliverable: video, numbers, or both?**
**Answered: video only, no numbers this turn.**

**Q2 — What time cadence drives the grid?**
**Answered: a coarse spread across the whole mission**, per the lean above —
plan should pick a concrete interval (e.g. every 6–12 hours) rather than
leave it open.

**Q3 — Staleness policy for "nearest frame per filter."**
**Answered: no staleness limit.** A pane drawn from far away in time is fine
for this use case — this tool compares how filters render, not what Saturn
looked like at one precise moment. No cutoff, no dt-based exclusion. (Still
worth captioning the actual timestamp per pane, per §2, so a viewer can see
when each pane is actually from — that's display, not a policy.)

**Q4 — Normalization / brightness scale.**
**Answered: scale it the way all the other recent renderings do** — i.e. the
existing per-image `histogram_norm` percentile stretch, not a new global or
raw-DN scheme. §2 updated accordingly. Worth flagging once, not re-arguing:
this means each pane is independently contrast-stretched, which can mask
some of the absolute cross-filter brightness difference the tool is
ultimately in service of — but consistency with how every other render in
this project displays images is the explicit call here, and it's still far
more informative than nothing.

**Q5 — Include the three excluded filters (SODIUM, CH4_U, CH4_JS)?**
**Answered: no.** Six panes, the six export filters only.

**Q6 — Measurement ROI: disk vs. rings vs. background.**
**Answered: not this turn.** No ROI split, no measurements — moot given Q1.
Explicitly called out as its own rabbit hole, left for a possible later turn.

**Q7 — the limb-fit code not being on this branch.**
**Acknowledged, already known.** `SPEC.md` is corrected (§ "Deliberately not
implemented"): the limb/ellipse-fit direction is now recorded as tried
twice and rejected, with the branch name
(`build2_claude_dumb_limb_idea`) noted as where the code actually lives.
`KNOWN_ISSUES.md` still narrates it as a live pending direction
(`KI-7`, `KI-36`) — untouched here, out of scope for this turn since only
`SPEC.md` was asked for.

## 4. Not in scope

- Any change to `export`, `register`, or `normalize` — this is read-only
  against existing tables.
- The renderer itself (rendering a synthetic Saturn from `spice_geometry`) —
  this turn produces qualitative visual context for that design, not the
  renderer.
- Any brightness/statistics measurement (Q6) — explicitly deferred, possibly
  its own future turn.
- Updating `KNOWN_ISSUES.md`'s `KI-7`/`KI-36` narration of limb-fit as a live
  direction — only `SPEC.md` was in scope for that correction (Q7).
- Any correction to filter brightness in the actual export/film (`SPEC.md`
  future-work item 6) — this turn is purely a look, not a fix.
