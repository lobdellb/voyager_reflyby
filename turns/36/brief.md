# Turn 36 — re-run of `register` and `register_jump` (the `KI-45` repair)

*Work done by Bryce, directly, without a brief or plan. This note was written
afterwards by Claude from the database and output directory, at Bryce's
request; only the "Bryce's assessment" line comes from Bryce.*

## What was done

| when (UTC) | what |
|---|---|
| 2026-10-31 20:10 → 21:33 | `register` re-run on all 8,808 film frames, against the current schedule |
| 2026-11-01 14:52 | `register_jump` re-run |
| 2026-11-01 14:53 | full `saturn_stabilized` export: `output/export_saturn_stabilized_20261101_145323/` (no `stale.txt`, so no `--allow-stale` problems; `override_review.txt` empty) |

## Result

- `inv status` reports no config or stamp mismatches.
- `register` status: chained 8,784, seeded 13, unmatched 11 (was 8,788 / 13 / 7;
  9 frames went chained → unmatched and 5 went unmatched → chained).
- Base geometry did not change on any frame. All 109 pinned frames kept their
  final geometry (largest change 5.7e-14).
- 4,958 of the 8,699 unpinned frames moved by more than 1e-6. In canvas px: median
  0.84, p90 26, p99 499, max 1,348. 248 frames moved more than 100 px, all between
  1980-10-08 and 1980-11-12.

**Bryce's assessment:** watched the video; it looks the same as before.

## Measured against

`data/cache/golden/geometry_pre_refactor.json`, using `placement.snapshot` on the
live database. No new golden snapshot was written at the time.

## Follow-up (by Claude, 2026-11-02, at Bryce's request)

- Took the new baseline, `data/cache/golden/geometry_post_rerun.json`.
- Switched the `register` adapter from `drow * base.zoom` to `canvas_*`, the last
  step for closing `KI-45`. The one-off override migration keeps the old reading
  (`placement.load_legacy_register`), so it still gives correct pins on an old
  database.
- Updated `SPEC.md` and `KNOWN_ISSUES.md`: closed `KI-45`, updated `KI-51`, `KI-52`
  and `KI-53`, and added `KI-56` and `KI-57`.
- Wrapped two long lines in `src/analysis/notebook_cog.py` so `inv lint` passes.
