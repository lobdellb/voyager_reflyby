# Turn 21 — plan

Builds §3's two items from `brief.md`: the offset clamp and the CoG-proximity
prior. §0's already-done edits (γ=0.25, always-annotate, camera-cutover) need
no further code, only the DB rebuild and render this plan ends with. §5's two
parked items are explicitly not built.


## 1. Config — `src/voyager_flyby/config.py`

Two new constants, next to `REGISTER_DRAG_HALFLIFE_S`:

```python
# Hard ceiling on the chain's cumulative offset from SPICE, in canvas px
# (turn 21 / KI-32, KI-35). A legitimate correction should never approach this
# -- SPICE's own error is tens of px (KI-5), the largest confirmed-real
# per-step motion is 230-260px (turn 19) -- so anything reaching it is a
# correlator/anchor failure, not a real correction. Radial clamp (magnitude,
# not per-axis), applied after the chain step and the drag both run, so it
# also backstops a bad CoG jump. Safety net only: does not fix a loss of lock,
# only bounds how far off-canvas it can push Saturn.
REGISTER_MAX_OFFSET_PX = 1000.0

# CoG-proximity prior for candidate selection (turn 21 / KI-35): a soft nudge
# toward whichever peak lands closer to the CoG-based drag target, added to
# (not replacing) the real-pixel agreement score used to rank candidates only
# -- the *reported* agreement (KI column, REGISTER_MIN_AGREEMENT threshold)
# stays the pure, unbiased real-pixel correlation.
#   candidate_score = agreement + REGISTER_ANCHOR_PRIOR_WEIGHT
#                                  * exp(-(distance_to_anchor / REGISTER_ANCHOR_PRIOR_SIGMA) ** 2)
# SIGMA solves exp(-(1000/sigma)**2) = 0.1 exactly: gentle at ordinary
# distances (0.977x at 100px), fades hard past a few hundred px. WEIGHT is
# 0.25x the correlation coefficient's true range ([-1, 1] -> range 2). Both
# are a first, deliberately mild try, not re-derived from a validation set --
# see KI-35. weight=0 recovers pre-turn-21 behaviour exactly.
REGISTER_ANCHOR_PRIOR_SIGMA = 1000.0 / math.sqrt(math.log(10))  # ~= 659.01
REGISTER_ANCHOR_PRIOR_WEIGHT = 0.5
```

`config.py` doesn't currently import `math`; add it. (Storing the literal
`659.0102...` instead of the expression was considered and rejected — the
expression documents *why* the number is what it is, which is the more
important fact to keep next to the constant.)


## 2. Correlator — `src/voyager_flyby/register.py`

### 2.1 `select_shift` gains an optional `anchor`

```python
def select_shift(
    a: np.ndarray, b: np.ndarray, anchor: tuple[float, float] | None = None
) -> PairShift:
```

`anchor`, when given, is a `(drow, dcol)` pair in the same *work-px* space as
`peaks` — i.e. "the candidate shift that would land exactly on the CoG
target." Inside the ranking loop (the one that already exists purely to pick
`rank` — the *reported* agreement is still recomputed afterward at full
resolution, untouched):

```python
for i, (dr, dc) in enumerate(peaks):
    score = agreement(ad, bd, dr / k, dc / k)
    if anchor is not None:
        d = math.hypot(dr - anchor[0], dc - anchor[1])
        score += config.REGISTER_ANCHOR_PRIOR_WEIGHT * math.exp(
            -((d / config.REGISTER_ANCHOR_PRIOR_SIGMA) ** 2)
        )
    if score > best:
        best, rank = score, i
```

No new import needed (`math` is already imported in this file). Docstring
gains a short paragraph naming this KI-35 and stating plainly that the
*reported* `PairShift.agreement` is never touched by the prior.

### 2.2 `measure_chain_step` threads `anchor` through, converted to work-px

```python
def measure_chain_step(
    prev_image, image, prev_zoom, zoom, prev_center, center,
    anchor: tuple[float, float] | None = None,
) -> PairShift:
    work = work_size(prev_zoom, zoom)
    a = prepare_working(*working_patch(prev_image, prev_zoom, *prev_center, work))
    b = prepare_working(*working_patch(image, zoom, *center, work))
    per = config.REGISTER_CANVAS_PER_WORK_PX
    anchor_work = (anchor[0] / per, anchor[1] / per) if anchor is not None else None
    res = select_shift(a, b, anchor=anchor_work)
    return res._replace(drow=res.drow * per, dcol=res.dcol * per)
```

`anchor` is accepted in *canvas* px (matching every other public quantity in
this module) and divided by `per` once, at the boundary — `select_shift`
itself stays purely in work-px space, matching `peaks`.


## 3. Stage — `src/voyager_flyby/stages/register.py`

Restructure the per-frame loop so `target` (the CoG drag target) is computed
once, before the seed/chain-step branch, and reused both as the correlator's
anchor and by the drag — currently it's computed only after, inside the drag
block, duplicating what the anchor needs:

```python
target = None
if row["cog_row"] is not None:
    target = (np.array([row["cog_row"], row["cog_col"]], dtype=float) - centre) * zoom

seed = state is None or chain_breaks(state["prev"], row) is not None
if seed:
    ...
else:
    ...
    anchor = None
    if target is not None:
        # the candidate shift that would land the new offset exactly on target:
        # offset_new = state["offset"] - (dr, dc)  =>  (dr, dc) = state["offset"] - target
        anchor = tuple(state["offset"] - target)
    res = register.measure_chain_step(
        image(prev["product_id"]), image(row["product_id"]),
        prev_zoom, zoom,
        (prev_centre[0], prev_centre[1]),
        (centre[0] + state["offset"][0] / max(zoom, 1e-6),
         centre[1] + state["offset"][1] / max(zoom, 1e-6)),
        anchor=anchor,
    )
    ...

if target is not None:
    offset = offset + alpha * (target - offset)

# the clamp (KI-32/KI-35): radial, after the chain step and the drag
mag = float(np.hypot(offset[0], offset[1]))
if mag > config.REGISTER_MAX_OFFSET_PX:
    offset = offset * (config.REGISTER_MAX_OFFSET_PX / mag)
```

The clamp is unconditional (runs on `seeded`/`chained`/`unmatched` frames
alike), matching the drag's own "runs on every frame" rule — a frame with no
CoG at all still gets clamped, it just has no drag pulling it.

No schema change: `register`'s columns are unchanged, only the values written
to them. Per `CLAUDE.md`, that means the table must be **dropped and
recomputed**, not `mark-dirty`ed — and as found in the γ=0.25 work, `register`
doesn't consult `mark-dirty`'s `pipeline_state` bookkeeping at all; it resumes
from its own `status IS NOT NULL` rows. So: `DELETE FROM register` (all rows),
then a full `RegisterStage().run(conn)` pass, on the **main** cache DB this
time — no separate copy. There is no old-gamma comparison left to protect;
`data/cache/voyager_cache_pre_gamma025_backup.sqlite` already preserves the
pre-turn-21 (γ=0.0) state if it's ever needed again.


## 4. Tests

- **`tests/test_register.py`**:
  - `test_select_shift_anchor_is_a_soft_nudge_not_an_override` — a fixture
    with two candidates of clearly different agreement; confirm the
    higher-agreement one still wins even when the anchor sits at the *other*
    candidate (the "not turn 19's mistake again" regression — an anchor must
    never out-vote a decisively better real match).
  - `test_select_shift_anchor_breaks_a_near_tie` — two candidates with
    deliberately close agreement; confirm the one nearer the anchor wins,
    and confirm `anchor=None` (or `REGISTER_ANCHOR_PRIOR_WEIGHT=0`, via
    monkeypatch) reproduces the pre-turn-21 choice on the same fixture — the
    regression that this is additive, not a replacement.
  - `test_select_shift_reported_agreement_excludes_the_prior` — anchor
    provided, assert `PairShift.agreement` matches a direct `agreement(a, b,
    drow, dcol)` call with no prior term mixed in.
  - `test_measure_chain_step_converts_anchor_to_work_px` — anchor given in
    canvas px, monkeypatch `REGISTER_CANVAS_PER_WORK_PX` to something other
    than 1.0, confirm the conversion happens (catches a unit mistake at the
    boundary rather than downstream).
- **`tests/test_register_stage.py`** (or wherever the stage-level tests live —
  confirm actual filename before writing): a synthetic case where the chain
  step's answer alone would exceed `REGISTER_MAX_OFFSET_PX`; assert the stored
  `canvas_drow`/`canvas_dcol` magnitude is clamped to exactly that value,
  direction preserved (dot product with the pre-clamp vector is positive and
  the ratio matches), and that the *next* frame's search uses the *clamped*
  position, not the pre-clamp one.
- Full suite green (`inv test`) before touching the real DB.


## 5. Documentation

- **`KNOWN_ISSUES.md`**: new `KI-35` — "Closing-WA loss of lock: a clamp and a
  CoG-proximity prior adopted, neither validated against a labeled set."
  Records both mitigations, their exact constants and derivations, explicitly
  states they're a first mild try per the user's own numbers (not re-derived
  from measurement), and cross-links `KI-32`/`KI-34`. Update `KI-32`'s status
  line to note turn 21 added mitigations (still "Open" until the archive
  comparison below is actually run and shows the tail improved, not just
  changed).
- **`SPEC.md`**: register section gains the clamp and the prior alongside the
  existing whitening-exponent paragraph (`KI-34`'s neighbour) — same
  treatment, same level of detail, same honesty about "adopted, not proven."
  Update the "Current result" table's own numbers after the rebuild (§6) —
  don't hand-wave post-turn-21 figures before they're measured.


## 6. Rebuild and render

1. Implement §1–§3, tests green, lint clean.
2. `DELETE FROM register` on the main DB (backed up already, see §3); full
   `RegisterStage().run(conn)` — background, ~46 min based on the γ=0.25 run's
   actual time (not the older 75 min estimate, which predates γ and the
   removal of the old bounded search).
3. **Measure before rendering**, same method as `KI-34`'s comparison: pull
   unmatched/agreement/offset-magnitude stats for the whole archive, and
   specifically for frames 05143–05419, against the pre-turn-21 numbers
   already recorded in `KI-32`/`KI-34`. This is the actual test of whether
   the clamp+prior helped, hurt, or merely changed the failure — report it
   plainly, including if it's a wash or worse, per this project's own rule
   about not asserting a plausible fix without checking it.
4. `inv export --name saturn_stabilized` (annotated by default, per §0) to a
   fresh `output/` directory. Given this box's memory ceiling killed a plain
   `ffmpeg` encode twice during the γ=0.25 render, encode via the same
   chunked-then-concat approach that worked there (~1,000-frame chunks,
   `-preset ultrafast`, lossless concat) rather than a single long-running
   `ffmpeg` process, unless `inv export`'s own encode happens to succeed
   directly — try the plain path first since it's the documented one, fall
   back to chunking only if it dies.
5. Report: the archive-wide before/after table, a specific look at
   05143–05419 (does it still lose lock, lose lock less, or not at all), the
   video path, and update `KI-32`/`KI-35`'s status once there's a real answer
   rather than a hope.


## 7. Not in scope

Everything in `brief.md` §5 (faster drag, truncated-frame approach) — parked,
not touched. No new notebook or diagnostic tooling beyond the plain SQL/pandas
checks already used for `KI-32`/`KI-34` — turn 20's notebook plan remains
unbuilt and is not this turn's job either.
