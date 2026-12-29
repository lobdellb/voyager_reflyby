# Turn 35 — one composable geometry model, with inputs that can't go stale silently

*Written by Claude from the conversation of 2026-10-25 → 2026-10-31. Every
question is resolved and folded in (§4). Implementation plan: `plan.md`.*

## 1. Direction

Today a frame's placement is built in three places: the `saturn_centered_scaled`
stage, a SQL fold of `register` inside `export.select_frames`, and a Python merge of
`register_override` inside `run_export` (see `turns/34/inventory.md`). The point
of this turn is **a re-org that lets later work move faster with fewer
mistakes.** The current film is mediocre and will be improved in later turns, so
matching it is not a goal in itself. It has two parts.

**A. One composable geometry model.**
- One standard way to store a layer's offsets, with one unit convention.
- **One function** that produces the final transform, with an `upto=<layer>`
  argument so that any intermediate stage's geometry (or render) can be requested.
- One standard way to get the previous/next N frames for cross-frame work.
- (Later) a way to store a calculation that is deliberately not used. The layer
  interface leaves room for it; it is not built now.

**B. Make stale inputs loud.** `KI-45` showed that the pipeline will render a
layer computed against a different upstream than the one it is combined with,
and that no test, check or status line notices. A single composer alone does not
fix that, so this turn also makes the pipeline **record what every stage
consumed, dirty itself when that changes, and refuse to render on a mismatch.**

**Behaviour is preserved as a check, not as a goal.** Comparing before and after
against the golden snapshot is the cheapest proof that moving code didn't break
anything. Any deliberate change is allowed if it is stated up front as the
expected diff (§5.5) and the actual diff matches. This turn is the first user of
that mechanism. Its expected diff is **no change to any frame's final placement.**

**Out of scope:** the `KI-45` repair (re-running `register` and `register_jump`;
its own turn, next); the lost-lock problem (the user has a plan for it); the
annotation tool, except for its save path (§2.3).

## 2. Geometry convention

A frame's placement is `(zoom, rotation_deg, center_row, center_col)`; the source
pixel at `center_*` lands at the canvas centre. There are three kinds of layer,
applied in **one fixed, explicitly written order: base → `register` → hand
override.** The order is defined once, in the composer's layer list, and documented
in SPEC.

### 2.1 Base (absolute) — `saturn_centered_scaled`

SPICE prediction plus the scale schedule. Gives `zoom0`, `rot0` and `center0`.
Scaling is part of the base, immediately following SPICE.

### 2.2 Translation deltas — `register`

A delta in **canvas px at base zoom** (`zoom0`), converted once, inside the
composer, by `center += delta / zoom0`. Row positive = down, col = right.
Translations commute with each other. `register` measures on an unrotated,
zoom-only view, and its shift is applied to the pivot before rotation, so the
rotation pivot is the registered Saturn centre, not a fixed canvas point.

`register` runs before the hand override and never sees it. A hand fix at frame N
does not carry to frame N+1; in a lost-lock stretch each frame is fixed on its own
(accepted in turn 31, `KI-43`; the user has a separate plan for lost lock).
The job of `register` is to get close enough that hand registration is easy.

### 2.3 Pin — the hand override

What a human approves in the tool is "this source pixel sits at the canvas centre".
That is a physical location in the image, independent of the zoom schedule and of
the `register` chain. So:

- **Translation is an absolute pin** (`pin_center_row/col`, source px). Where a pin
  exists, the composer uses it as the frame's centre, **whatever base and
  `register` say beneath it.** A `register` re-run therefore cannot move a frame
  the user has placed.
- **Rotation and scale stay deltas on the base** (`rot = rot0 + rot_delta`,
  `zoom = zoom0 * scale_factor`), applied once, last, about the centre. They come
  from the schedule. An absolute zoom would freeze that frame's zoom, and a later
  schedule change (such as turn 21's camera switch) would make it pop in size
  against its neighbours.
- **Each override stores the geometry it was authored against** (base zoom,
  rotation and centre, plus the `register` offset). This keeps an audit trail, and
  it means that if the base under a rotation or scale delta changes, the frame is
  **listed for review** rather than silently re-applied (§5.3).
- **The tool keeps working in deltas** until its own turn adapts it. On save, the
  delta is converted to a pin using the geometry the tool is displaying, and the
  authored-against stamp is written with it. This is the one in-scope tool change.
- **Migrating the 109 existing overrides.** `register_override` is irreplaceable,
  so its schema change is a one-off migration, not a drop-and-rerun. First, take a
  fresh `inv export-overrides`. Each pin is today's composed `final` centre (base +
  `register` + delta, the golden snapshot's `final`), and the stamp comes from the
  same row's base and `register` values. Verify that composing with the migrated
  pins reproduces the golden `final` for all 109. The JSON backup format gains the
  new columns, and `import-overrides` accepts both versions.

### Worked example (frame 4223, `C3455607_GEOMED`, from the golden snapshot)

| step | value |
|---|---|
| base | zoom 4.44584, rot 19.8269°, centre (499.5, 499.5) |
| + register `drow,dcol` = (46.2135, −9.2386) source px | centre (545.7135, 490.2614) |
| + override canvas (10, 10) → /4.44584 = (2.2493, 2.2493) | centre (547.9628, 492.5107) |
| → **pin** stored after migration | `pin_center` = (547.9628, 492.5107) |
| override rot −2.5° (delta) | rot 17.3269° |
| override scale 1.00802 (delta) | zoom 4.48152 |

Hand-checked against `effective_geometry`'s output. (This frame is one of the
`KI-45` frames: its `register.canvas_drow` is 232.39, which is `drow` × the *old*
zoom 5.029, not × 4.446.)

## 3. Findings that constrain the design (measured from `data/cache/golden/geometry_pre_refactor.json`)

- **8,808 film frames.** Every one has a base, a `register` row and non-zero base
  rotation (median |rot| 1.7°, max 52.4°).
- **All 109 overrides are in the film**, at frames 782–8367. Median |shift| is 30
  canvas px, p90 321, max 862. Base zoom of the overridden frames is 0.80–4.91.
- **Only 7 overrides rotate** (−2° to −3°, frames 4163–4226, inside the
  degraded-pointing window) and **2 rescale** (frames 4223 and 4865).
- **`centering`:** saturn 8,692; source 91; contradicted 25. **`register` status:**
  chained 8,788; seeded 13; unmatched 7.
- **`KI-45`, cause confirmed exactly.** Turn 21 moved `CAMERA_SWITCH_START`, which
  is also `SCALE_REGIME_B_START`, the `cut1` scale anchor. `register` was rebuilt
  against the not-yet-recomputed schedule. Turn 23 then recomputed the schedule
  (for rotation) without rebuilding `register`. `register` is outside
  `pipeline_state`, so nothing could flag it. As a result, 4,983 frames carry
  offsets measured at a zoom up to 14% different from the one they are rendered at.
  The visual cost is small (per-frame change: median 0.06 px, p90 2 px). The
  composer reads `register`'s source-px `drow/dcol` until the re-run turn, which
  keeps this turn's expected diff at zero.
- **Cost of over-dirtying.** A full `register` run is about 46 minutes (turn 21).
  The schedule takes seconds, and `register_jump` takes under a second.
- **How widely config is read.** Distinct `config.*` keys per module:
  `saturn_centered_scaled` 13, `scale_schedule` 15, `pointing_check` 5,
  `stages/register` 6, `register` 12, `register_jump` 2, `export` 23. Today
  `register` imports `export` for `select_frames`, so a static "every key the code
  can reach" rule would let an annotation font size dirty `register`. The
  frame-sequence object (Q3) removes that import.

## 4. Resolved in conversation

- **Q1, sequencing:** goal A, then goal B in this turn. The `KI-45` repair (re-run
  `register` and `register_jump`, take a new golden, review the diff) is **its own
  turn**.
- **Q2, tolerance:** final centre, rotation and zoom within 1e-6 px/deg of the
  golden snapshot for every frame. No pixel-identical PNG requirement; a few frames
  are rendered and inspected instead. This is a refactor check, not a fidelity goal (§1).
- **Q3, API:** a frame-sequence object loaded once, with
  `seq.transform(pid, upto=layer)` and `seq.window(pid, before=N, after=N)`. It
  replaces per-call SQL and removes the `register` ↔ `export.select_frames` cycle
  (`register` asks for `upto="base"`).
- **Q4, storage:** keep the stage tables. Give them a standard column set (layer
  values plus §5.3's stamps) and add a read-only view that unions the layers.
- **Q5, layer order:** base → `register` → hand override, written down once (§2).
  `register` deliberately comes first, so that hand registration starts close.
- **Q6:** profiles and dead-end layers are deferred. The layer interface (name,
  role = transform|measurement, values, stamps) leaves room for them.
- **Q7:** a new module, `placement.py` (`geometry.py` is taken by the limb ellipse).
- **Q8:** drop the stale `limb_fit` rows from `pipeline_state`.
- **Q9:** goal B is in scope (§5).
- **Q11, bootstrapping:** each stage records its config baseline the first time it
  runs under the new code. The §5.3 row stamps, which need no baseline, catch what
  is already stale.
- **Q12, overrides under a changed upstream:** the pin (§2.3).
- **Q13, code changes:** both a hand-bumped per-stage `VERSION` in the fingerprint
  and the §5.5 diff.
- **Config edits auto-dirty.** This reverses SPEC's current "Runtime config" rule,
  and the section is rewritten.

## 5. Design for goal B

Mechanisms 1–4 stop a stale input from reaching the film; 5 makes an unexpected
change visible during a turn.

### 5.1 Every stage goes through `pipeline_state`. No side doors.

- `register` records `pipeline_state` rows like every other stage, so `mark-dirty`
  and `--cascade` reach it. Its resume stays sequential: it resumes from the first
  frame without a row, and dirtying one frame dirties every later frame in the same
  chain.
- Recomputes happen through the stage task only. No `DELETE FROM …` plus a
  hand-called `run()`, and no script writing a stage table. This is a working rule
  in SPEC (and proposed for `CLAUDE.md`), backed by 5.3, which catches a violation
  after the fact.

### 5.2 Config fingerprints and auto-dirty

- Each stage declares its **config dependency set** plus its `VERSION`. When it
  completes, it records their **values** in a `stage_config` table
  `(stage, key, value_repr, recorded_at)`, so that a dirty message can name the key
  and give its old and new values.
- Every pipeline entry point (`run_with_deps`, `inv status`, `inv export`) compares
  current values with recorded ones. On a difference it marks the stage dirty with
  `--cascade` and prints, for example, `register: dirtied because
  SCALE_REGIME_B_START changed 1980-11-01 → 1980-10-25 (cascade: register_jump)`.
  What happens next depends on whether the stage is expensive (Q10).
- **The dependency set is checked by a test, not trusted.** An AST scan finds
  every `config.NAME` in the stage module and, transitively, in the `voyager_flyby`
  modules it imports. The test fails if the declared set misses any. Aliases are
  harmless because values are compared, not names. Keys whose value cannot affect
  output go in a per-stage exclusion list with a one-line reason. When in doubt,
  include the key.

### 5.3 Consumed-input stamps on every derived row

Every layer that consumes another layer's geometry stamps, per row, the upstream
values it used:

- `register`: base `zoom`, `center_row` and `center_col` (`zoom_used` exists
  already; the centre is new).
- `register_jump`: the `register` offset and the base geometry it combined.
- The hand override: its authored-against geometry (§2.3).

Stamps are compared with current upstream values (to 1e-9) at every entry point
that consumes the layers: stage tasks (through `run_with_deps`, which dirties the
stale rows), `inv export` and the annotation tool (which refuse), and `inv status`
(which reports). The check lives at the entry points, not inside the pure
composer, because `register` must be able to load its own base geometry to re-run
while its rows are stale. A mismatch names the frame, layer and field. For an
override, the pin still applies, because it is absolute by design. A mismatch
under a rotation or scale delta puts the frame on a review list. It does not
refuse.

### 5.4 Export refuses stale or incomplete inputs

`inv export` runs 5.2 and 5.3 and checks that every film frame has a row in every
layer, and it stops with the list of problems. `--allow-stale` renders anyway: it
writes the problems into the run directory and burns a banner into every frame.
`inv status` reports the same checks without stopping. The override review list
(5.3) is written to the run directory on every export.

**Consequence, intended:** on today's database 5.3 flags `register` (`KI-45`). From
the end of this turn until the re-run turn, `inv export` needs `--allow-stale`.

### 5.5 Geometry diff as a turn step

- `inv geometry-snapshot --tag T` writes per-frame, per-layer geometry (today's
  `scratch/geometry_snapshot.py`, promoted to a task).
- `inv geometry-diff A B` reports, per layer and per field, how many frames changed
  beyond tolerance, with the largest changes listed.
- **Workflow:** `plan.md` states the expected diff. The build takes a snapshot
  before and after, and checks the actual diff against that statement. This is
  proposed for `CLAUDE.md`'s workflow; the user decides whether to add it.

## 6. Verification

- **Expected diff: none.** `inv geometry-diff` between the pre-refactor golden and a
  post-build snapshot shows no frame's final centre, rotation or zoom changing by
  more than 1e-6. This also covers the 109 migrated pins.
- Render and inspect a few frames: one pinned with a rotation delta, one seeded,
  one source-centred.
- **Goal B must fail on today's database.** The new checks flag `register` and
  `register_jump` as stale through the zoom stamp. A check that passes on today's
  database is a broken check.
- Fixture tests that rebuild `KI-45`. Change a schedule config key, then run a
  downstream task, and assert that it dirties with the right message. Recompute the
  base table behind the pipeline's back, then compose, and assert that it raises.
  Change `register` under a pinned frame and assert that the pin holds.
- A config-key test, as in 5.2.

- **Q10, expensive stages:** stages carry an `expensive` flag. A cheap stage
  dirties and re-runs automatically. An expensive stage with pending work, whether
  dirtied or never run, prints why and exits until re-invoked with `--yes`.
  `inv export` refuses stale inputs either way, and `inv status` only reports.

## 7. Open

Nothing. Ready for `plan.md`.
