# Turn 34 — Inventory: how a frame ends up centred (and who owns what)

*Read-only survey, written 2026-10-25 from the code as it stands at commit
`b7868c9`. Nothing here changes behaviour. File:line refs are to that commit.*

## 1. One-paragraph picture

A frame's final placement on the canvas is **four numbers** — `zoom`,
`rotation_deg`, `center_row`, `center_col` (the source pixel that lands at the
canvas centre). They are built up in **three layers**, each stored somewhere
different and each applied at a different place:

```
 L1  saturn_centered_scaled   SPICE prediction → zoom, rotation, center   (stage, table)
 L2  register                 + chained correlation offset, CoG-dragged   (stage, table)
 L3  register_override        + hand-correction deltas                    (NOT a stage; table)
                                   │
                                   ▼
        export.run_export  →  RECIPES[name](row)  →  Placement  →  place_on_canvas  →  PNG → ffmpeg
```

`center_row_final = L1.center_row + L2.drow + L3.canvas_drow / zoom_L1`
(L2 is stored in source px as `drow`; L3 is stored in *canvas* px and divided
by zoom — see §5 for the unit seam). Rotation: `L1.rotation_deg + L3.rotation_delta_deg`.
Zoom: `L1.zoom * L3.scale_factor`. `register` touches only translation.

## 2. Inputs the layers read (upstream of all three)

| Stage / module | Table | What the centring code takes from it |
|---|---|---|
| `stages/spice.py` + `spice_geom.py` | `spice_geometry` | `saturn_row/col` (predicted Saturn centre in source px), `saturn_eq/polar_radius_px`, `pole_pos_angle_deg`, `plate_scale_deg_px`, `has_pointing`, `pointing_dt_s` |
| `stages/cog.py` | `image_cog` | `cog_row/col` — intensity-weighted centroid; used **only** as the drag target / correlator anchor in L2 (KI-6: a poor estimator of the true centre) |
| `stages/normalize.py` | `histogram_norm` | `p01/p99` — brightness only, not geometry |
| `stages/qc.py` | `image_metadata.is_used` | which frames exist |
| `data/inputs/*.json` | — | dwell sequence / quality labels (decide which frames are in the film; the dwell window also breaks the register chain) |

`stages/opus.py` and `stages/horizons.py` are **not** on the centring path
(diagnostic cross-checks only).

## 3. L1 — `saturn_centered_scaled` (the schedule)

- **Entry:** `inv saturn-centered-scaled` → `stages/saturn_centered_scaled.py`
  (`SaturnCenteredScaledStage`). Table `saturn_centered_scaled`, one row per
  `is_used` image.
- **Pure maths:** `scale_schedule.py` — `regime_for`, `output_scale`, `zoom_for`
  (scale continuity across the 7.5× camera change); `centering_for` →
  `'saturn' | 'source' | 'contradicted'`; `center_point` (SPICE prediction, or
  frame centre when untrusted); `rotation_for` / `tilt_target_for` (hold the
  pole at a per-leg angle).
- **Pointing sanity:** `pointing_check.py` (`contradicts_pixels`) flags frames
  whose own pixels disprove the SPICE prediction (KI-16) → `centering='contradicted'`.
- **Rotation carry-forward** across untrusted rows is done in the *stage*, not in
  `rotation_for` (KI-36, `config.SCALE_ROTATION_CARRY_FORWARD`).
- **Degraded-pointing window** `config.DEGRADED_POINTING_WINDOWS`
  (1980-10-29 → 11-01): centre = frame centre, `centering='source'`.
- **Stored:** `regime, theta_deg, output_scale_deg_px, zoom, scaled_saturn_*,
  centering, rotation_deg, center_row, center_col, paste_*, crop_window_px,
  pointing_*`.

## 4. L2 — `register` (automatic frame-to-frame chain)

- **Entry:** `inv register` → `stages/register.py` (`RegisterStage`). Table
  `register` (`drow/dcol` source px, `canvas_drow/dcol` canvas px, `shift_*`,
  `agreement`, `candidate_rank`, `chain_id`, `status ∈ seeded|chained|unmatched`).
- **Maths:** `register.py` (pure numpy/PIL, no DB). Call graph:
  `measure_chain_step` → `work_size`, `working_patch`, `prepare_working`,
  `select_shift` (→ `correlation_surface` [whitened phase correlation,
  `REGISTER_WHITENING_GAMMA`], `candidate_peaks`, `agreement`, anchor prior);
  `drag_target`, `drag_alpha`; `constrained_shift` (small-radius search —
  used by L3, not by the stage). `src/voyager_flyby/REGISTER_METHODS.md` is an
  older per-function reference (verify against code before trusting).
- **Per-frame algorithm** (`stages/register.py:run`): seed or chain → anchor =
  `offset − drag_target` → correlate vs. previous frame's *corrected* patch →
  `offset -= shift` → CoG drag `offset += α(target − offset)` → radial clamp
  `REGISTER_MAX_OFFSET_PX` (KI-35).
- **Chain breaks** (`chain_breaks`): dwell window boundaries, and any change of
  `centering` between consecutive frames.
- **Frame list:** taken from `export.select_frames` so the chain covers exactly
  the rendered frames (lazy `from voyager_flyby import export` inside
  `frames()`); the stage then **re-reads the raw `center_*` from
  `saturn_centered_scaled`** because `select_frames` already adds
  `register.drow` — otherwise the stage would feed on its own output.
- **Known limits:** KI-32 (large ungated jumps near closest approach), KI-34
  (whitening γ tradeoff), KI-35 (clamp + prior are mitigations, not cures),
  KI-41 (confident-but-wrong large matches on low-texture frames). Per memory,
  more correlator preprocessing (edge/gradient emphasis) has already been tried.

## 5. L2.5 — measuring how bad the chain is (`register_jump`)

- **Entry:** `inv register-jump` → `stages/register_jump.py`
  (`RegisterJumpStage`, depends on `register`). Table `register_jump`
  (`e, delta_e, shift_px, dtarget_px, attribution`).
- Pure arithmetic over `register`, `saturn_centered_scaled`, `image_cog`;
  no image I/O. `e` = distance from canvas centre to the CoG drag target;
  `delta_e` = its frame-to-frame rise = the visible lurch.
- `attribution` (`correlator|anchor|both`) is a heuristic (KI-42); the
  turn-33 attempt to eyeball it (`inv attribution-eval`) *did not work out* —
  treat `attribution` as dead weight unless revived.
- **Consumers:** `jump_triage.py` (`ranked_jumps`, `candidates`, `render_pair`,
  `run`) → `inv register-jump-triage` (percentile-bucket red/green overlays) and
  the annotation tool's work queue.

## 6. L3 — `register_override` (hand corrections)

- **Entry:** `inv annotate-jumps` → `annotate_server.create_app` (Flask, only
  module importing Flask; static front-end in `annotate_static/`) →
  `annotate.py` (Flask-free core: `ranked_group`, `frame_context`,
  `ellipse_canvas_points`, `auto_register`, `get/save_override`).
- **Table `register_override`:** `canvas_drow/dcol`, `rotation_delta_deg`,
  `scale_factor`, `auto_refined`, plus provenance of the flag. **Not a stage:**
  no `pipeline_state`, not in `reset-derived`, no checked-in backup (KI-44).
  Deltas are *on top of* L1+L2, not absolute; only translation is chained by
  L2, so rotation/scale fixes do not propagate (KI-43).
- **Where it is applied:** `export.effective_geometry` (the single formula;
  `annotate.py` re-exports it) — called from `export.run_export` (real film)
  and `annotate.auto_register`/server previews. The queue itself
  (`register_jump`) is computed **without** overrides, so it never "sees" a
  correction as having fixed anything.
- `auto_register` reuses `register.working_patch/prepare_working/constrained_shift`
  to refine a manual placement against the prior frame.

## 7. Where it all joins — export

- **Entry:** `inv export [--name RECIPE]` → `export.run_export`.
- `export.select_frames` (`export.py:~540`): the single frame list used by
  `register`, `register_jump`, `jump_triage`, `annotate`, and the film. It
  LEFT-JOINs `spice_geometry`, `saturn_centered_scaled`, and (if the table
  exists) `register`, folding **L2 into `center_row/col` in SQL**
  (`center_row + COALESCE(register.drow, 0.0)`). This is where L1+L2 meet.
- `run_export` then loads `register_override` rows and, per frame, merges
  `effective_geometry(row, override)` over the row (**L3 applied here**).
- `RECIPES` (`export.py`): `basic`, `saturn_centered` (raw SPICE, no zoom),
  `saturn_centered_scaled` (L1 zoom/centre + L2 + L3, **no rotation**),
  `saturn_stabilized` (same + `rotation_deg`). Only the last two consume
  L1/L2/L3; **the "real" film recipe is `saturn_stabilized`** if you want
  tilt held, `saturn_centered_scaled` if not. Recipe → `Placement` →
  `place_on_canvas` / `crop_resize` → PNG → `ffmpeg_exe`.
- The dwell section (`dwell.py`, `inv dwell-*`) is placed by identity and
  bypasses all three layers.

## 8. Diagnostics / side branches (not on the production path)

| Thing | Entry | Relation |
|---|---|---|
| `src/analysis/notebook_centering.py` | `inv notebook-centering` | frame selector + correlation-surface panels; imports `register` internals (KI-33: assumes `df` ordering matches the chain) |
| `notebook_cog.py`, `notebook_spice.py` | `inv notebook-cog/-spice` | inspect L0 inputs |
| `experiments/synth_*.py` | `inv synth-compare / -sweep / -translation-detect[-reroll]` | synthetic Saturn renders; call `register.select_shift` directly as ground-truth test of the correlator. Turns 25–29. Independent of the DB layers |
| `filter_compare.py` | `inv filter-compare` | brightness comparison video; not registration |
| `triage.py`, `bands.py` | `inv bad-image-triage`, `inv band-review` | quality, not centring |

## 9. Pipeline order (what must be run, in what order)

```
ingest → qc → spice ─┬→ saturn_centered_scaled → register → register_jump → (annotate-jumps) ─┐
         cog ────────┘                                                                         ├→ export
         normalize ────────────────────────────────────────────────────────────────────────────┘
```
`register_override` sits beside the chain; `export` is the only thing that
reads all of it. `inv mark-dirty saturn_centered_scaled --cascade` re-runs
register + register_jump but, correctly, never touches `register_override` —
so overrides keyed to a now-different base geometry silently stay (they are
deltas).

## 10. Seams worth discussing before any refactor

These are observations, not decisions.

1. **Composition is implicit and split across three places.** L1 in a stage,
   L2 folded in by SQL inside `export.select_frames`, L3 merged in Python inside
   `run_export`. There is no single function "final geometry for frame X";
   `annotate.py` reconstructs it by calling `effective_geometry` itself.
2. **Mixed units.** `register.drow/dcol` are *source* px; `register.canvas_*`
   and `register_override.canvas_*` are *canvas* px, converted by `/zoom` at
   each use site.
3. **Circular-ish dependency.** `register` (stage) depends on `export.select_frames`
   for its frame list; `select_frames` depends on the `register` table.
   Currently held together by a lazy import and "re-read raw centre" workaround
   (`stages/register.py:frames`).
4. **Two ways of expressing a correction**: automatic chained offset (L2,
   stateful, resumable) vs. independent per-frame deltas (L3). Their semantics
   differ (chained vs. per-frame; KI-43), and L3 doesn't feed back into L2 — a
   hand fix at frame N does not move frames N+1…, which keep the chain they
   measured against the *unfixed* N.
5. **Quality/diagnostic of L2 ignores L3.** `register_jump` ranks pre-override
   geometry, so the queue doesn't shrink as you fix things.
6. **Provenance:** L1/L2 are re-derivable tables with `pipeline_state`; L3 is
   irreplaceable human work with no backup (KI-44) and no run/version tag, so
   two renders can't be told apart by which corrections they used.
7. **Recipe confusion:** the recipe name decides which layers apply
   (`saturn_centered_scaled` ignores rotation). Overrides' `rotation_delta_deg`
   has no effect under it.
8. **Dead-end code:** `register_jump.attribution`, `inv attribution-eval`
   (turn 33), probably `REGISTER_JUMP_*_RATIO` config; candidates to retire.

## 11. Reading order for the code

1. `scale_schedule.py` (short, pure) → `stages/saturn_centered_scaled.py`
2. `register.py` top-to-bottom → `stages/register.py`
3. `export.select_frames`, `export.effective_geometry`, `export.RECIPES`,
   `export.run_export` (≈ lines 540, 627, 320, 745+)
4. `stages/register_jump.py` → `jump_triage.py`
5. `annotate.py` → `annotate_server.py`
6. SPEC.md sections: "Scale continuity" (667), "Frame-to-frame registration"
   (881), "Registration-jump ranking" (1140), "Export & compilation" (1201),
   "Jump-correction annotation tool" (1744).
