# Turn 10 Plan

Implementation plan for `turns/10/brief.md`. A subtraction turn: one config
constant, one predicate in the frame selector, and the removal of a flag. No
stage runs, no schema change, no re-render.

## 1. Decisions taken

- The exclusion is a **row predicate in `select_frames`**, next to the existing
  instrument and date tests, not a SQL `WHERE` clause. The camera rule is
  already a Python predicate, and keeping both in one place is what makes the
  selection rules readable as a list.
- `filter_name` **stays in the selected columns.** It was added for `--filter`,
  but the exclusion needs it too, and it costs nothing.
- A **NULL `filter_name` is kept.** Nothing in the live DB has one, but the test
  fixtures do, and "unknown filter" should not silently mean "drop the frame".
  `None not in EXPORT_EXCLUDED_FILTERS` gives this for free — worth an explicit
  test rather than an accident.
- Comparison is **exact and case-sensitive**, matching PVL `FILTER_NAME` as
  stored. Every value in the DB is upper-case.

## 2. `config.py`

```python
# Filters excluded from every export recipe (turn 10). WA-only oddities: a
# designed methane/sodium photometry campaign plus CH4_JS riding inside routine
# colour sequences (turns/8/rare_filters.md). Narrow passbands and long
# exposures make brightness steps the normalizer cannot reconcile with their
# neighbours. Costs cadence, not continuity -- see KI-15.
EXPORT_EXCLUDED_FILTERS = ("SODIUM", "CH4_U", "CH4_JS")
```

## 3. `export.py`

- `select_frames(...)`: drop the `filter_name` parameter; add

  ```python
  if row["filter_name"] in config.EXPORT_EXCLUDED_FILTERS:
      continue
  ```

- `run_export(...)`: drop the `filter_name` parameter and the
  `label = f"{label}_{filter_name.lower()}"` line that suffixed the output
  directory.

## 4. `tasks.py`

Drop the `filter=None` parameter, the `filter_name=filter` pass-through, and the
`--filter NAME` sentence from the docstring.

## 5. Tests (`tests/test_export.py`)

The fixture `_add` gains a `filter_name` argument defaulting to `"CLEAR"`, and
`exportable` gains one excluded-filter row so the existing export tests would
notice if the rule stopped working.

New:

- **`select_frames` drops every excluded filter** and keeps the rest — build a
  DB with one row per filter name and assert the returned set.
- **A NULL `filter_name` survives.**
- **`run_export` renders one fewer frame** once an excluded row is present —
  i.e. the exclusion reaches the *rendered output*, not just the query. This is
  the `KI-10` lesson: assert the artifact, not the intermediate.

Nothing should still reference `filter_name=` as a keyword; a grep confirms.

## 6. Docs

- **`SPEC.md`**: remove `--filter` from the export signature, the flag
  paragraph, the output-directory listing, the task list and the *named recipes
  only* sentence. Add the filter exclusion as step 3 of *Shared by every
  recipe*, next to the camera rule. Update the frame counts (9,523 → 9,260) and
  the `centering` counts note where passthrough frames are affected.
- **`KNOWN_ISSUES.md`**: add `KI-15` for the cadence cost; amend `KI-13` to say
  5 of the 73 passthrough frames are CH4_JS and no longer render.

## 7. Order of work

1. `config`, `select_frames`, `run_export`.
2. `tasks.py`.
3. Tests, including the render-level one.
4. `uv run inv test`, `inv lint`.
5. Verify against the **live DB**: `select_frames` returns 9,260 with no
   excluded filter present.
6. `SPEC.md`, `KNOWN_ISSUES.md`.

## 8. Risks

- **The flag removal leaves a stale caller.** This is exactly the shape of the
  second `KI-10` instance (a deleted switch with live reads left behind). Ruff
  catches an undefined name but not a stale keyword argument, so step 5's grep
  and the full test run are the check.
- **Excluding at the wrong layer.** Doing this in QC would look equivalent and
  would cascade-dirty four stages. It is deliberately not done there.
- **Renders in `output/` are now stale** relative to the frame list. No frame is
  re-numbered until the next render, which is not this turn.
