# Turn 3 — Brief

<!--
This file is the DELTA for this turn: what should be different when it's done.
It is not a description of the whole system — that lives in /SPEC.md, which is
updated at the end of the build.

Background and evidence for everything here: turns/3/about_spice.md
-->

## Goal

Capture Voyager 1's reconstructed camera pointing and trajectory from NAIF SPICE
kernels, and store per-image geometry for every usable Saturn frame — where
Saturn is in the frame, how big it is and what shape it projects, how far away we
are, which way the Sun is, how the rings are tilted and rolled, and which way
we're moving.

Done means: a new `spice` stage populates a `spice_geometry` row for
**essentially 100%** of `is_used` images — including the entire December
departure leg, for which OPUS has no data at all — and a diagnostic notebook
shows the predicted limb and ring circles landing on the actual planet across the
whole encounter.

This turn stores geometry. It does not change how the video is framed.


## Why now

The export is source-centered, so Saturn bounces around the frame — problem 6 in
the original intentions. Fixing that requires knowing where Saturn actually is,
and nothing in the pipeline currently does.

OPUS was supposed to supply this and can't: it covers 56% of usable images and
has nothing after 1980-11-21, because the Ring-Moon Systems node never generated
geometry summary tables for volumes VGISS_6116–6121 (`KI-4`). SPICE computes
geometry from kernels rather than reading precomputed tables, so the gap doesn't
exist for it.

A proof-of-concept validated the whole chain against real frames: predicted limb
and ring overlays track the actual planet, ring opening angle flips sign at the
Nov 12/13 ring-plane crossing, phase angle traces 14° → 137° → 118°, and
frame-to-frame movement of the predicted Saturn centre is ~6× smaller than raw
(64 px → 11 px median over 953 consecutive frames).


## Scope — what to build

1. **One `spice` stage** covering both kernel capture and geometry computation.
   Kernels (~40 MB) fetch to `data/external/spice/` at stage start if absent,
   following the existing external-data pattern: idempotent by file presence, a
   missing file overrides a "done" state. Kernel list in `about_spice.md` §2.
   Use `de440s.bsp` (31 MB), not `de440.bsp` (120 MB) — verify at build time
   that it covers 1980.

2. **Declare `spiceypy`** in `pyproject.toml`. It is currently installed by hand
   in `.venv` and would vanish on `uv sync`.

3. **Record kernel provenance** — filename, URL, bytes, sha256, fetched_at — so
   a result is traceable to the exact inputs that produced it. Kernels are
   versioned files that can be superseded upstream.

4. **Compute and store per-image geometry** in `spice_geometry`, keyed by
   `product_id`, for `is_used = 1` images only. Columns in `about_spice.md` §5.
   Store the raw C-matrix and state vectors alongside the curated columns, the
   way `pvl_json` and `opus_json` are stored, so adding a derived field later
   never means re-running against kernels.

5. **Store both Saturn radii** — equatorial and polar. Saturn is 10% oblate and
   visibly so; a single radius makes the diagnostic overlay wrong by ~10 px.
   Rationale and the ellipse reconstruction in `about_spice.md` §5.1.

6. **Wide CK tolerance plus a staleness column.** `SPICE_CK_TOLERANCE_SEC = 800`
   in `config.py`, giving essentially full coverage. Store `pointing_dt_s` — the
   actual offset to the record used — as the per-row quality signal. Records
   `KI-7`.

7. **Report coverage visibly.** The fraction of `is_used` images with pointing,
   and the distribution of `pointing_dt_s`, must be surfaced in at least: the
   stage's own run output, `inv status`, and `notebook-spice`. This is a headline
   health number, not a buried detail.

8. **`inv spice`** in `tasks.py`, dependencies declared, following the existing
   stage pattern.

9. **`notebook-spice`** diagnostic showing at minimum:
   - predicted limb (as an **ellipse**) + ring circles overlaid on sampled frames
     across the whole encounter, including December and closest approach
   - predicted Saturn centre and radius vs `image_time`
   - ring opening angle vs time — must cross zero at the Nov 12/13 crossing
   - phase angle vs time — must trace 14° → 137° → 118°
   - agreement with `opus_geometry` on the 56% overlap
   - coverage and `pointing_dt_s` distribution

10. **Fix `KI-1`** — point `opus_geometry.phase_angle_deg` at
    `SURFACEGEOsaturn_centerphaseangle1` instead of `…phase1`, then
    `inv mark-dirty opus` and re-run. This re-parses from the raw JSON already on
    disk; **no re-fetch of 17,364 responses.**

11. **Tests.** Pure-maths unit tests for the projection (hand-written C-matrix
    through the pixel arithmetic, no kernels needed) plus `@pytest.mark.integration`
    for anything reading kernels — matching the existing OPUS/Horizons convention
    and keeping `pre-commit` fast and offline-safe.


## Known issues addressed

| ID | Disposition | Notes |
|----|-------------|-------|
| KI-1 | **Fixed** | One-line map to `centerphaseangle1` + re-parse. No re-fetch |
| KI-4 | Worked around | SPICE replaces OPUS as geometry source; OPUS retained as regression check |
| KI-5 | Accepted, documented | ~30 px absolute / ~11 px frame-to-frame SEDR error is inherent. Refinement is a later turn |
| KI-7 | Accepted, mitigated | Wide tolerance + `pointing_dt_s` so degraded rows are identifiable rather than discarded |
| KI-2 | Deferred | SPICE handles time scales properly; the new stage doesn't inherit it. `horizons_state` still has it |
| KI-3 | Deferred | Same reasoning — this stage uses body centre 699 |
| KI-6 | Unblocked, not closed | `saturn_eq_radius_px` is the missing ingredient; the CoG confidence derivation is a single UPDATE later |


## Decisions already made

- **SPICE is authoritative for anything image-related. `horizons` survives.**
  Retiring it gains essentially nothing, and it is a genuinely independent
  trajectory solution (Horizons' 2022 refit vs the 1990s SPK; they differ
  ~1,500 km). All data sources stay available and documented.
- **Evaluate at shutter close, not mid-exposure.** Measured difference is
  0.0004 px median; mid-exposure additionally risks snapping to a neighbouring
  record (8 of 694 frames, 73–159 px error). `about_spice.md` §6.10.
- **Axis convention is `col = 500 + x`, `row = 500 + y`**, determined empirically
  against measured disc centres. Do not re-derive.
- **Plate scale comes from PVL `IMAGE.HORIZONTAL_PIXEL_FOV`** — 0.0004496 deg/px
  NA, 0.00337 WA — not the instrument kernels' nominal FOV.
- **Aberration correction is `LT+S`.**
- **CK instrument codes are `-31001` (NA) / `-31002` (WA)**, not the IK's
  `-31101` / `-31102`.
- **Match the CK on UTC, not on the label's clock count.** Tested; the label
  route is worse (71% vs 96.7% coverage). `about_spice.md` §6.5.
- **No derived flags stored** (`saturn_in_frame`, "pointing is good"). Raw values
  only, consistent with the CoG stage's precedent.
- **Only `is_used = 1` images get geometry.**
- **This turn does not change export framing.**


## Non-goals

- **Changing how the export frames or centres images.** Geometry is stored this
  turn and applied in a later one. The `basic` recipe stays source-centered.
- **Image-based refinement of the pointing.** Tempting, since `KI-5` leaves ~11 px
  of residual and `KI-7` leaves ~3% stale, but it's a separate stage with a
  separate failure mode. Keep the stored geometry purely kernel-derived and
  traceable; corrections layer on top later.
- **Analysis-by-synthesis.** Nothing is fitted to pixels this turn. Storing the
  polar radius is recording a known constant, not fitting a model.
- **Hough circles, limb fitting, or any pixel-based Saturn detection.**
- **Moon geometry.** `sat337.bsp` makes Titan/Rhea/Dione trivial to add later.
- **Retiring or rewriting the `opus` stage.** It becomes a regression check, not
  a casualty.
- **Fixing KI-2 / KI-3.** They affect `horizons_state`, which this turn doesn't use.


## Done when

- `spice_geometry` has a row for **essentially 100% of `is_used` images**,
  December included, and the coverage fraction is visible in the stage output,
  `inv status`, and `notebook-spice`.
- On the 56% where OPUS geometry exists, ring opening angle and phase angle agree
  with `opus_geometry` to **within 0.05°**.
- The overlay plot shows the predicted limb **ellipse** and ring circles landing
  on the actual planet for sampled frames across the encounter — including at
  least one December frame and one near closest approach.
- Ring opening angle **crosses zero** at the Nov 12/13 ring-plane crossing;
  phase angle traces **14° → 137° → 118°**.
- Frame-to-frame movement of the predicted Saturn centre is **~6× smaller** than
  raw, reproducing the proof-of-concept (64 px → 11 px median over a contiguous
  run of ~950 September frames).
- `opus_geometry.phase_angle_deg` reads from `centerphaseangle1`; `KI-1` marked
  Fixed in turn 3.
- `uv run pytest` passes; `uv sync` from clean gives a working `inv spice`.
- `SPEC.md` and `KNOWN_ISSUES.md` updated per `AGENTS.md` step 7 — including the
  optical-axis assumption stated explicitly as an assumption.


## References

- `turns/3/about_spice.md` — kernel provenance, computation chain, field menu,
  ten gotchas, validation numbers, and the shape / optical-axis explanations.
- `/SPEC.md` — sections touched: *Stages* (new subsection), *Storage*,
  *Runtime config*, *Diagnostic notebooks*, *Invoke tasks*, *Testing*.
- `/KNOWN_ISSUES.md` — KI-1 through KI-7.
- Prior turns: `turns/2/build.md` (frozen), `turns/1/`.
- NAIF kernels: `https://naif.jpl.nasa.gov/pub/naif/`
- Proof-of-concept scripts: `scratch/poc_*.py`, `scratch/jitter.py`,
  `scratch/stale.py`, `scratch/midexp.py` — gitignored and disposable, but they
  encode the validated approach.
