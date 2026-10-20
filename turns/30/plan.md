# Turn 30 — plan

Builds `brief.md` in full: a persisted per-frame jump metric, and a batch
render of red/green overlay pairs into three percentile-ranked directories.
No notebook, no manual-alignment interaction, no change to `register.py`'s
own output (`export` renders exactly what it renders today).

## 0. One small refactor first — `drag_target`

`stages/register.py` currently computes the CoG drag target inline:

```python
target = (np.array([row["cog_row"], row["cog_col"]]) - centre) * zoom
```

This turn needs the identical quantity in a second place
(`register_jump`), and `KI-33` is the standing lesson about a second piece
of code assuming it reconstructs the stage's own state correctly and
silently drifting. So: extract it once, into `voyager_flyby/register.py`
(the math module, already home to `work_size`/`drag_alpha`/etc.) —

```python
def drag_target(cog_row, cog_col, center_row, center_col, zoom) -> np.ndarray | None:
    """The CoG drag target in canvas px, or None if cog_row is None."""
```

— and change `stages/register.py` to call it. Existing tests
(`tests/test_register.py`) must still pass unchanged; this is a pure
extraction, not a behavior change. `register_jump` then calls the same
function, so there is exactly one implementation of "target", not two that
can disagree.

## 1. `voyager_flyby/stages/register_jump.py` — the persisted metric

A new `Stage`, `name = "register_jump"`, `depends_on = ("register",)`.

```sql
CREATE TABLE IF NOT EXISTS register_jump (
  product_id   TEXT PRIMARY KEY,
  e            REAL,   -- distance from canvas position to CoG target
  delta_e      REAL,   -- e(t) - e(t-1) within the same chain; NULL at a chain seed
  shift_px     REAL,   -- hypot(shift_drow, shift_dcol); NULL unless status='chained'
  dtarget_px   REAL,   -- hypot(target(t) - target(t-1)); NULL at a chain seed
  attribution  TEXT    -- 'correlator' / 'anchor' / 'both' / 'n/a'
)
```

No `rank` column (computed on demand wherever it's needed — §3). No image
loads: everything comes from `register`, `saturn_centered_scaled`, and
`image_cog`, already in the DB, so this is seconds for the whole archive.

**Iteration**, mirroring `stages/register.py`'s own shape:

- walk frames in the same order `register.frames()` does (`export.select_frames`
  joined back onto raw `center_row`/`center_col` and `image_cog`) — not a
  fresh `ORDER BY image_time` query against `register` alone, because that
  would silently stop matching the moment `export`'s selection rules (camera
  cut, excluded filters, dwell window) diverge from a plain time order. This
  is the likeliest bug in this plan (§6) and gets its own test.
- for each frame, compute `e = hypot(*(canvas_offset - target))` where
  `canvas_offset = (canvas_drow, canvas_dcol)` from `register` and `target`
  is `drag_target(...)` from §0 (`None` when `cog_row IS NULL`, in which case
  `e`/`delta_e`/`dtarget_px`/`attribution` are all `NULL` for that frame — no
  CoG, no anchor, nothing to measure against);
- within a chain (same `chain_id` as the previous frame, i.e. not a seed —
  `chain_breaks` already encodes this and is reused, not re-derived),
  compute `delta_e = e(t) - e(t-1)`, `shift_px = hypot(shift_drow, shift_dcol)`
  (0.0 for the ratio below when `status='unmatched'`, stored as `NULL`),
  `dtarget_px = hypot(*(target(t) - target(t-1)))`;
- **attribution**, turn 20 §4.1's idea, concretely: `ratio = shift_px / (shift_px
  + dtarget_px + 1e-6)`. `correlator` if `ratio > 2/3`, `anchor` if `ratio <
  1/3`, else `both`. `n/a` for a chain seed (`delta_e IS NULL`). Relative, not
  an absolute px cutoff, per turn 20's own finding that a fixed threshold
  doesn't generalize across the 100–1,000px range these events span. The two
  ratio constants are config (`REGISTER_JUMP_CORRELATOR_RATIO = 2/3`,
  `REGISTER_JUMP_ANCHOR_RATIO = 1/3`), not hardcoded, so they can be retuned
  without touching the stage.

Resumable the same way `cog`/`register` are: `db.done_ids`/`db.mark_done`
per product_id, committed every `COMMIT_EVERY` rows. Because `delta_e` needs
the *previous* frame's `e`/`target`, a resumed run reconstructs that
starting state from the last completed row — same pattern
`stages/register.py` already uses for its own resume.

Add to `pipeline.registry()` after `RegisterStage()`.

## 2. `voyager_flyby/jump_triage.py` — the bucketed overlay render

New module, modeled directly on `triage.py`'s shape (candidate set → rendered
images in per-class directories → `index.csv`), since that already solves
"render a few thousand things for a human to flip through."

**Banding.** Rank every frame with a non-null `delta_e` by `delta_e`
descending (today: 8,795 such frames). Split by **count**, not by a
percentile *value* (avoids tie/off-by-one ambiguity at the cut):

| band | frames (today) | directory |
|---|---|---|
| worst 10% | 879 | `worst_10pct` |
| next 10% (10th–20th percentile) | 879 | `next_10pct` |
| best 50% (bottom half) | 4,397 | `best_50pct` |

The middle 20%–50% band (3,518 frames, 40%) is deliberately not rendered —
that's the point of a sanity-check sample rather than an exhaustive one.
Fractions are config (`REGISTER_JUMP_WORST_FRAC = 0.10`,
`REGISTER_JUMP_NEXT_FRAC = 0.10`, `REGISTER_JUMP_BEST_FRAC = 0.50`).

**Finding the prior frame.** For a flagged frame at position `i` in the
same `export.select_frames`-ordered list `register_jump` was built from
(§1), the prior frame is simply position `i - 1`. (Always valid: a frame
with a non-null `delta_e` is by definition not a chain seed, so it has a
predecessor in the same chain.)

**Rendering one pair**, as they'd actually appear in the exported film —
reusing `export`'s own placement rather than re-deriving it (the `KI-10`
lesson: a diagnostic that reimplements rendering can drift from what's
actually shown):

1. load both source pickles;
2. for each of (prior, current): `export.place_on_canvas(image, zoom,
   rotation_deg, center_row, center_col, canvas=config.EXPORT_CANVAS_SIZE,
   fill=p01)` → float32 canvas, using that frame's own `select_frames` row
   (already carries the register-corrected `center_row`/`center_col`, the
   zoom, the rotation, and `p01`/`p99`);
3. `export.rescale(canvas, p01, p99)` → uint8 grayscale canvas, for each;
4. **composite**: `np.stack([prior_u8, current_u8, zeros], axis=-1)` — prior
   in red, current in green, blue left at zero. Aligned content sums to
   yellow; misaligned content separates into red/green fringing;
5. caption (reusing `export._annotate`'s drawing, not reimplemented):
   `product_id`, frame number, `delta_e`, `attribution`, `shift_px`,
   `agreement`.

Written to `output/register_jump_triage/{band}/{product_id}.png`
(`product_id` of the *current*, jump-side frame — unique per band since the
bands partition the ranked population). Plus `index.csv` alongside, same
shape as `bad-image-triage`'s: `product_id`, `prior_product_id`,
`frame_number`, `band`, `e`, `delta_e`, `shift_px`, `dtarget_px`,
`attribution`, `agreement`, `candidate_rank`, `status`.

Nothing here writes to the database. Same discipline as `bad-image-triage`:
produces images and an index for a person to look at.

## 3. `tasks.py`

Two new tasks, both following `bad-image-triage`'s shape:

```python
@task(name="register-jump")
def register_jump(c):
    """Run the register-jump stage (persists e/delta_e/attribution per frame)."""
    _run_stage("register_jump")

@task(name="register-jump-triage")
def register_jump_triage(c, out=None):
    """Render worst-10% / next-10% / best-50% jump pairs as red/green overlays.

    Writes output/register_jump_triage/{band}/{product_id}.png plus an
    index.csv. Browse the three directories to find where real jumps start
    looking like jumps -- that's the whole point of the three-way split.
    """
    from pathlib import Path
    from voyager_flyby import config, jump_triage
    _run_stage("register_jump")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/register_jump_triage"
    counts = jump_triage.run(_connect(), out_dir)
    ...
```

## 4. `config.py` additions

```python
REGISTER_JUMP_CORRELATOR_RATIO = 2 / 3
REGISTER_JUMP_ANCHOR_RATIO = 1 / 3
REGISTER_JUMP_WORST_FRAC = 0.10
REGISTER_JUMP_NEXT_FRAC = 0.10
REGISTER_JUMP_BEST_FRAC = 0.50
```

## 5. Tests

- **`drag_target`** (§0): a couple of hand-computed cases, plus a test that
  `stages/register.py`'s existing behavior is unchanged post-extraction
  (the existing `test_register.py` suite already covers this if the
  refactor is a pure extraction — re-run it, don't just assume).
- **`register_jump` arithmetic**, on a tiny synthetic 2-chain `register`
  table (fabricated rows, no image I/O): one frame engineered to be a pure
  correlator jump (large `shift`, `target` barely moves) asserts
  `attribution == 'correlator'`; one pure anchor jump (status='unmatched',
  `shift_px` stored `NULL`, target moves a lot) asserts
  `attribution == 'anchor'`; a chain-seed row asserts `delta_e IS NULL` and
  `attribution == 'n/a'`; a frame with `cog_row IS NULL` asserts every
  derived column is `NULL`.
- **Frame-order agreement** (the likeliest-bug test, §6): on the real
  (or a small synthetic) dataset, assert the product-id sequence
  `register_jump` walked is identical, element for element, to
  `export.select_frames(conn)`'s. If `export`'s selection rules ever change
  without this stage changing too, this fails loudly instead of silently
  pairing the wrong "prior" frame in a render.
- **Resumability**: run the stage, mark one product dirty, rerun, assert
  only that row (and nothing upstream of it in its chain) changed — same
  pattern as `tests/test_register.py::test_the_stage_is_resumable`.
- **Banding**: on a small fabricated `register_jump` table with known
  `delta_e` values, assert the three bands' membership and counts match a
  hand-worked example — exact boundaries, no off-by-one.
- **`render_pair` produces the claimed pixels**, not just a file that
  exists (`KI-10`'s lesson, applied in advance): on two tiny synthetic
  frames with known, distinguishable intensities, assert the saved PNG's
  red channel equals the prior frame's rescaled intensity and the green
  channel equals the current frame's, pixel for pixel, and the blue channel
  is all zero.
- **`index.csv`**: row count matches rendered PNG count; columns match
  what's documented above.

## 6. The likeliest bug in this plan

**`register_jump` silently walking a different frame order than
`export.select_frames`.** `stages/register.py:frames()` already solved this
once — it takes its frame list *from* `export.select_frames` rather than
rebuilding a time-sorted query against `register`, specifically so it can
never drift out of step with what the film actually shows. It would be easy
to write `register_jump` against a simpler `SELECT * FROM register ORDER BY
image_time` instead (register itself has no `image_time` column — it would
need a join, adding its own chance to get the join condition subtly wrong)
and have it agree with the real order on every frame tested until an
excluded-filter or dwell-window edge case makes it disagree on one that
wasn't tested. Mitigated by reusing `export.select_frames` directly (not
reimplementing its selection rules) and by the frame-order-agreement test
in §5, which checks the whole sequence, not a sample.

## 7. Living docs

- **`SPEC.md`**: new subsection under *Registration*, describing
  `register_jump`'s table and formulas (mirroring how `KI-35`'s clamp is
  already described there), and a new subsection alongside *Bad-image
  triage* describing `register-jump-triage`'s output shape and the
  red/green overlay convention.
- **`KNOWN_ISSUES.md`**: a new entry recording that the correlator/anchor
  `attribution` is a **heuristic ratio split**, not an exact decomposition
  of the drag recurrence — exact pre-`KI-35`-clamp, and the clamp (which
  only fires at offsets >1,000 canvas px, rare) is not accounted for
  separately. Also note that this turn is diagnostic-only: `KI-32` stays
  open, and this is the ranking step that the still-to-be-designed
  hand-correction tool will consume, not a fix in itself.

## 8. Order of work

1. §0 `drag_target` extraction; re-run `test_register.py` to confirm no
   behavior change.
2. `stages/register_jump.py` + schema + tests (§5's arithmetic/resumability/
   order-agreement tests), wired into `pipeline.registry()`.
3. `jump_triage.py` + its tests (banding, pixel-level render check).
4. `tasks.py` entries.
5. Run `inv register-jump-triage` for real, look at a handful of PNGs in
   each of the three directories by eye — confirm the overlay is legible
   (yellow where aligned, red/green fringe where not) before calling this
   done. A render that runs is not a render that shows anything.
6. `SPEC.md`, `KNOWN_ISSUES.md`, `inv lint`, `inv test`.
