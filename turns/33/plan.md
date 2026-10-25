# Turn 33 — plan (as-built)

*Written after the fact; see `brief.md`. This records what was implemented,
not a forward plan.*

1. `jump_triage.attribution_candidates(conn, n=None)`: take
   `ranked_jumps(conn)` (worst `delta_e` first), keep the first `n` rows for
   each of `correlator`/`anchor`/`both` (labelled `fail_*`), and the last `n`
   rows overall as `good`. Each candidate is `{"rank0", "band", **row}`, the
   same shape `candidates()` returns.
2. `jump_triage.run(..., cands=None)`: use `cands` if given, else
   `candidates(conn)`, so the existing render/caption/index loop is shared.
3. `config.ATTRIBUTION_EVAL_SAMPLE_N = 40`.
4. `tasks.attribution_eval` (`inv attribution-eval`): runs the
   `register_jump` stage first (per the dependency rule), builds the
   candidates, calls `jump_triage.run`, prints per-bucket counts.
5. Tests: bucketing by class plus `good` control; `n` caps each bucket.
6. `SPEC.md`: document the task alongside `register-jump-triage`.

Not done: no check of the rendered output against pixels or by eye was
recorded; no `KNOWN_ISSUES.md` change.
