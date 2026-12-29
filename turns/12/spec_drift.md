# SPEC.md vs. the code as built — turn 12 audit

Method: read `SPEC.md` end to end, then read every module under
`src/voyager_flyby/`, `tasks.py`, and the checked-in inputs. Every numeric claim
in `SPEC.md` that could be checked was checked against
`data/cache/voyager_cache.sqlite` and against the shipped render in
`output/export_saturn_stabilized_20260824_062848/`.

**Headline: the spec is in unusually good shape.** Every count, every ratio, and
every frame index it quotes is correct. The discrepancies below are all
*narrative* — places where the prose describes an older behaviour or an
idealised one — plus one case where the spec describes a stricter rule than the
code enforces.

---

## What was verified and is correct

| `SPEC.md` claim | Measured | ✓ |
|---|---|---|
| 17,364 products, 14,572 Saturn-targeted, 86 flagged bad, 14,486 `is_used` | identical | ✓ |
| labels file: 245 reviewed, 159 good, 86 bad, 109 dwell candidates | identical | ✓ |
| `centering`: 13,965 `saturn`, 521 `source` | identical | ✓ |
| export frame list = 9,186 (6,384 NA, 2,802 WA) | identical | ✓ |
| filter counts 1,742 BLUE / 1,672 GREEN / 1,655 VIOLET / 1,588 CLEAR / 1,290 ORANGE / 1,239 UV | identical | ✓ |
| dwell splices 450 held frames → 9,636 output frames, 5:21 @30fps | identical; `frames.csv` has 9,636 rows | ✓ |
| dwell inserted after output frame 5,419 | first dwell row is frame 05420 | ✓ |
| second cutover lands at output frame 7,774 | `frames.csv` frame 07774 = 1980-12-01T21:00:35Z, NARROW ANGLE | ✓ |
| 93 `is_used` frames inside the dwell window; triage candidate set = 245 | identical | ✓ |
| `horizons_state_at` is called by no stage | confirmed (tests only) | ✓ |
| "two, and only two" hand-curated inputs | `data/inputs/` holds exactly those two files | ✓ |
| de-rotation sign convention (pole lands on its leg's target) | verified numerically: `place_on_canvas(..., +30°)` moves a feature from PA 90° to PA 118.7°, so `rotation_deg = target − pole_pa` does land the pole on `target` | ✓ |

The test suite passes: **258 passed, 34 deselected** (`uv run pytest`).

---

## D-1 — Ingest error handling: the spec says "fail the run", the code recovers

**Severity: material.** This is the one place where the spec is *stricter* than
the code, which is the dangerous direction.

`SPEC.md` §Ingest, *Error handling*:

> Any unrecoverable error — corrupt tarball, unparseable `.LBL`, undecodable
> `.IMG`, **unexpected image shape/dtype** — fails the whole stage and stops the
> run. No partial ingest.

and §Ingest Pass 2:

> Assert shape `(EXPORT_SOURCE_SIZE, EXPORT_SOURCE_SIZE) == (1000, 1000)` and
> dtype `float32`. **Any deviation fails the run.**

`stages/ingest.py:250-263` does not fail on a shape deviation. It prints a
warning, **deletes the Pass-1 `image_metadata` row**, and continues:

```python
if image.shape != expected:
    print(f"[ingest] WARNING: {member.name} is {image.shape}, not {expected}; rejecting product")
    conn.execute("DELETE FROM image_metadata WHERE product_id = ?", (product_id,))
    conn.commit()
    continue
```

The module docstring documents this as a deliberate exception (800×800
reduced-readout GEOMED products whose labels still claim 1000×1000). The
decision looks right; **`SPEC.md` was never updated to record it.** Only the
dtype check still fails hard.

A second-order consequence worth writing down: a product rejected this way is
*deleted* rather than flagged, so there is no record anywhere in the database
that it exists. `inv status`'s ingest "pending" count and the labels file are
both silently reconciled by an unlogged `DELETE`.

**Fix:** amend §Ingest with the reduced-readout exception, say the row is
deleted, and add a `KI-` entry for the invisibility of the rejects.

---

## D-2 — OPUS `phase_angle_deg` slug is stale in the spec

`SPEC.md` §OPUS geometry, column table:

| `phase_angle_deg` | REAL | `SURFACEGEOsaturn_phase1` |

`stages/opus.py:43` uses `SURFACEGEOsaturn_centerphaseangle1`, with a long
comment explaining why: `…phase1` is the footprint *minimum*, low by a median of
0.09° and up to 4.56°. `KNOWN_ISSUES.md` records this as **KI-1, fixed in turn
3**. So the spec table has been wrong for nine turns, and it is wrong in a way
that reintroduces the exact defect KI-1 closed if anyone rebuilds from it.

**Fix:** one-cell edit in the spec table, plus the footprint-bounds note.

---

## D-3 — "Each stage gets a diagnostic Marimo notebook" is not true

`SPEC.md` §Architecture, guiding principles:

> Each stage gets a **diagnostic Marimo notebook** launchable via its own
> `invoke` task.

There are eight stages and seven notebooks. `saturn_centered_scaled` — the stage
that decides where every frame lands, how big it is, and how far it is rotated —
has none. The spec's own §Diagnostic notebooks list only enumerates seven, so
the document contradicts itself rather than contradicting the code.

This matters more than a missing file: it is the stage whose output is hardest
to check in SQL and easiest to check by eye, and the *reason* `notebook-spice`
exists is stated in the spec as "numbers can agree while a sign convention is
flipped, a ring ellipse landing on the actual rings cannot". The same argument
applies with more force to a stage that rotates the picture.

**Fix:** either soften the principle to "every stage that needs one", or build
`notebook-saturn-centered-scaled`. Recommend the latter — see
`design_review.md`, where it also becomes the acceptance test for the margin bug
in `code_review.md`.

---

## D-4 — Camera selection is global, not a property of one recipe

`SPEC.md` §Export, recipe table:

| `saturn_centered_scaled` | … **Inside a degraded-pointing window it selects wide angle** and places source-centred |

`export.select_camera` (`export.py:64-76`) is called from `select_frames`, which
builds **one frame list shared by every recipe in the run** — by design, so that
`--compare` is honest. The degraded-window wide-angle override therefore applies
to `basic` and `saturn_centered` too.

The spec attributes to a recipe something that is in the shared selection layer.
That is not just pedantry: it means `basic` — described as "source-centered;
every frame lands at the same canvas coordinates" — silently swaps camera for
three days in late October for a reason (untrustworthy C-kernel records) that
`basic` never consults. `basic` is supposed to be the control.

**Fix:** move the sentence out of the recipe table into the *Shared by every
recipe* list, step 2, and say plainly that the control recipe inherits it.

---

## D-5 — The `has_pointing = 0` fallback path described does not exist for the scaled recipes

`SPEC.md` §Export:

> A frame with no `spice_geometry` row, or with `has_pointing = 0`, falls back to
> source-centered placement and is counted in the run summary.

True for `basic` / `saturn_centered` (`_place_saturn_centered` checks
`has_pointing` explicitly). Not the mechanism for `saturn_centered_scaled` /
`saturn_stabilized`: `_place_saturn_centered_scaled` (`export.py:261-265`) tests
only whether `zoom` and `center_row` are non-NULL. A `has_pointing = 0` frame
gets a `saturn_centered_scaled.fallback_row()` — `zoom = 1.0`, centre =
(499.5, 499.5) — from the *stage*, so it renders source-centred as promised but
**is never counted as a fallback in the run summary.**

Currently unobservable (`has_pointing = 1` on all 14,486 rows), which is
precisely why it can rot unnoticed. The spec's "the current stabilized render
reports 0 fallbacks — every frame has geometry" is accidentally true.

**Fix:** spec should say the fallback moved upstream into the stage for the
scaled recipes, and that the export's fallback counter only covers the unscaled
ones. Better: have the stage record `is_fallback` so the count is real.

---

## D-6 — `fallback_row()` claims regime "A" for every epoch

Not a spec/code disagreement so much as a spec omission with a false value
behind it. `saturn_centered_scaled.fallback_row()` (`:134-152`) hardcodes
`"regime": "A"` regardless of `image_time`. `SPEC.md` documents `regime` as one
of four schedule regimes keyed to the encounter; a December frame with no
geometry would be stored as an approach frame. Nothing reads it today, and the
column is NOT NULL so something had to go there — but `NULL` would have been
honest and the column is nullable in spirit if not in DDL.

**Fix:** make `regime` nullable and write NULL in the fallback; note it in the
spec.

---

## D-7 — Resumability: "same transaction" is aspirational for ingest

`SPEC.md` §Resumability, rule 4:

> On success, inserts one `pipeline_state` row per processed `product_id` **in
> the same transaction as its data write**.

and §Ingest:

> insert a `pipeline_state('ingest', product_id, now)` row *in the same
> transaction* as the `image_metadata` upsert + pickle write.

Ingest is a two-pass design: Pass 1 upserts metadata and commits at the end of
the pass (`ingest.py:174`); Pass 2 writes the pickle to a temp file, renames it,
calls `mark_done`, and commits (`:268-274`). Metadata and completion are
therefore in **different transactions**, separated by a full second streaming
pass over a 2.5 GB tarball. A pickle write is a filesystem operation and cannot
join a SQLite transaction at all.

The design is sound — the rename is atomic, `_done_with_pickles()` treats a
missing pickle as pending, so the crash-safety property the spec wants is
delivered by a different mechanism. The prose just describes a mechanism that
isn't there.

**Fix:** restate as "completion is recorded only after the pickle exists on disk;
a missing pickle overrides a done row", which is what actually holds.

---

## D-8 — Stale comment in `config.py` about the second cutover

`config.py:104`:

```python
CAMERA_SWITCH_END = datetime(1980, 12, 1, 21, tzinfo=UTC)  # WA->NA; lands at video 04:07
```

`SPEC.md` says 04:19, and the shipped `frames.csv` confirms 04:19 (frame 7,774 ÷
30 fps = 259.1 s). The spec is right and the code comment is stale — it predates
the dwell section's 450 spliced frames.

---

## D-9 — `triage.py`'s module docstring describes a deleted file

`triage.py:3`:

> `saturn_bad_images.json` records a verdict with no reason attached…

That file was deleted in turn 11 (`KI-17`), and `SPEC.md` §Storage says so
explicitly. The docstring's *argument* is still correct and worth keeping; only
the filename is wrong. Same class of rot as D-2: the reasoning survived the
refactor, the referent didn't.

---

## D-10 — Undocumented failure modes of `--limit`, `--since`, `--until`

`SPEC.md` §Export presents these as innocuous:

> `--limit N` truncates the frame list for a quick look, as do `--since` /
> `--until`. **Neither reshapes a pipeline.**

They do reshape it, because the dwell section is spliced by *position* in the
already-truncated list (`export.py:676`, `:692-693`). This is a genuine bug and
is written up as **CR-2** in `code_review.md`; noted here because the spec makes
a claim of safety that the code does not honour.

---

## Smaller notes

- §Storage does not mention that `db.connect()` also enables `PARSE_COLNAMES`
  (needed for `MIN(image_time) AS "lo [TIMESTAMP]"` in the Horizons coverage
  check) or the 30 s `busy_timeout`.
- §Export's `export.py` module docstring documents only `basic` and
  `saturn_centered`; two more recipes have shipped since it was written.
- `render_dwell_canvas`'s docstring says "source-centred, **unzoomed**,
  unrotated" while the function takes a `zoom` argument that every current entry
  sets to 2.0. `SPEC.md` gets this right.
- §Export says `--compare` is "~40% faster than two runs". Unverified here; the
  shared-pickle mechanism it credits is real.
- §Deliberately not implemented lists "Cross-stage or intra-stage parallelism" —
  accurate, and the reason `inv export` takes two hours.

---

## Recommended spec edits, in priority order

1. **D-1** — ingest's reduced-readout exception (a rebuild from the spec would
   crash on real data).
2. **D-2** — the OPUS phase-angle slug (a rebuild from the spec would silently
   reintroduce KI-1).
3. **D-10 / CR-2** — fix the code, then the spec's safety claim becomes true.
4. **D-4, D-5** — move the camera rule and the fallback story to where they
   actually live.
5. **D-3** — decide whether the notebook principle is a principle.
6. D-6 through D-9 — one-line corrections.
