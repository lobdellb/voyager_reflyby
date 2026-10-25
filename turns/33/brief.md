# Turn 33 — `inv attribution-eval`: a by-eye check of `register_jump.attribution` (outcome: did not work out well)

*Written by Claude, retroactively. This work was built conversationally
rather than through brief → plan → build, and was never given a turn record
at the time. It was found uncommitted in the working tree (SPEC.md, config,
jump_triage, tasks, tests) after turn 32 had been committed, and the user
then judged that it "didn't work out great". This file records what was
attempted and what was left behind, so the next turn starts from an accurate
picture. §3 is deliberately thin: the user has not yet said what specifically
went wrong, and nothing below should be read as a diagnosis.*

## 1. What was attempted

`register_jump.attribution` classifies each large registration jump as
`correlator`, `anchor`, or `both` (see `KI-42` — it is a heuristic, not an
exact decomposition). The goal was a quick way to check by eye whether that
classification is doing what it claims, separate from `register-jump-triage`
(which buckets by percentile and answers "which frames need hand-correcting").

`inv attribution-eval [--out DIR] [--n N]` renders the same red/green
overlay as `register-jump-triage`, bucketed by attribution instead:

- `fail_correlator`, `fail_anchor`, `fail_both` — the worst `N` frames (by
  `delta_e`) of each attribution value;
- `good` — the `N` *least* jumpy ranked frames, as a control group.

`N` defaults to `config.ATTRIBUTION_EVAL_SAMPLE_N` (40). Output goes to
`output/attribution_evaluation/{bucket}/{product_id}.png` plus `index.csv`.
Read-only with respect to the database.

## 2. What was left in the tree

Uncommitted at the time of writing, now staged (not committed):

- `src/voyager_flyby/jump_triage.py` — `attribution_candidates(conn, n)`;
  `run()` gained an optional `cands` argument (default behaviour unchanged).
- `src/voyager_flyby/config.py` — `ATTRIBUTION_EVAL_SAMPLE_N`.
- `tasks.py` — the `attribution-eval` task.
- `tests/test_jump_triage.py` — two tests (bucketing + `good` control;
  `n` caps each bucket).
- `SPEC.md` — the task documented in the jump-triage section and task list.

## 3. Outcome / open questions

- The user's assessment, after looking at the output: the discriminator
  was useless. The `attribution` labels were wrong and showed no apparent
  relationship to what the frames actually show. That is a finding about
  `register_jump.attribution` itself, not about the sampling or rendering
  in `attribution-eval` -- the tool did its job of exposing it.
- This contradicts `KI-42`'s earlier framing of `attribution` as "a
  reasonable first cut for sorting by eye". `KI-42` has been updated to
  say so.
- Not yet established: *why* it fails (the ratio heuristic itself, the
  clamp, a wrong premise about the two causes being separable, or the
  inputs). Not investigated this turn.
- It was not decided whether to keep, rework, or remove the feature. Until
  that is decided, `SPEC.md` continues to describe the code as it exists.
- The docstrings cite `KI-33`, which is about `notebook-centering`'s
  correlation-surface ordering — not obviously the right id for this
  feature. Worth correcting whichever way the next turn goes.
