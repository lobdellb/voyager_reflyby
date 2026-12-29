# Contributing

The rules for changing code, how to check a change, and how the documentation is
kept. Work is done in turns; what the spec is, and the turn workflow, are in
`AGENTS.md`. Read `docs/code-structure.md` first for where things are.

## Rules for code

- **Python 3.12, run through uv**: `uv run pytest`, `uv run inv <task>`.
- **Every piece of functionality gets an invoke task** in `tasks.py`, and the
  task declares and runs its dependencies. A task that needs a stage's output
  runs it through the pipeline (`pipeline.run_stages`), so it gets the stale-input
  checks and the expensive gate.
- **Every diagnostic notebook** (Marimo, in `src/analysis/`) gets its own task to
  launch it.
- **Write tests as a matter of course.**
- **Every tunable goes in `src/voyager_flyby/config.py`.**
- **Heavy caches go under `data/cache/`**, one subdirectory per kind of file.
- **Experiments go in `scratch/`** (gitignored). An investigation worth keeping
  as a record goes in `studies/`, listed in `studies/README.md`; the pipeline
  never imports it and it has no tests.
- **Replaced code is deleted, not kept in the tree.** Add a `HISTORY.md` entry
  saying what it was, why it went, and the commit or tag that still holds it.

## Changing a stage

- **No side doors.** A stage's table is written only by that stage, run through
  its task. Never `DELETE FROM` a stage table and call `run()` by hand, and never
  bypass `db.mark_done`.
- **A code change that alters a stage's output: bump the stage's `VERSION`.**
  The bump dirties the stage and everything downstream of it. Forgetting is easy;
  the geometry snapshot diff (below) is the backstop for the geometry layers.
- **A new config key needs no declaration.** A stage's fingerprint is derived
  from the config keys its code can reach, so reading a new key dirties the stage
  automatically. Don't read config through `getattr(config, name)`: the scan
  cannot see it.
- **A new data file read by a stage** is not fingerprinted (only config values
  are). Say in `docs/operating.md` that editing it needs `inv mark-dirty`.
- **A schema change means dropping the table and re-running the stage.** There
  are no migrations. The one exception is appending a nullable column, which
  `db.ensure_columns` does in place; list it at the end of the stage's `COLUMNS`.
  `register_override`, the hand pins, is never dropped: changing its shape needs
  a verified one-off migration.
- **Flagging a product bad leaves orphan rows** in downstream tables. Nothing
  selects them, so they are harmless, but a check that a table has exactly one
  row per used frame will fail. Check coverage, not equality.

**Adding a stage:** subclass `pipeline.Stage` (or `WholeFilmStage` for one
computed over the whole film) with its `name`, `depends_on`, `table` and
`VERSION`; set `expensive` and `cost` if it is slow; list any location-only
config keys in `config_exclude`, each with a reason; write each product's rows and
its completion row in one transaction; add it to `pipeline.registry()`; give it
a task in `tasks.py`; describe it in `docs/reference/stages.md` and in the stage
table there.

## Checking a change

- **`uv run inv test`** runs the default suite; **`uv run inv test
  --integration`** adds the tests that need the network, the SPICE kernels or the
  populated database. **`uv run inv lint`** runs ruff. These are the same checks
  pre-commit runs.
- **pre-commit** runs ruff, the full test suite with coverage, and the standard
  sanity hooks (no large files, valid JSON and YAML). Keep the ruff version in
  `.pre-commit-config.yaml` equal to the pin in `pyproject.toml`: two versions
  format some code differently, and the hook and `inv lint` then undo each other.
- **The geometry snapshot diff.** Before a change that could move frames,
  `uv run inv geometry-snapshot --tag before`; after it,
  `uv run inv geometry-snapshot --tag after` and
  `uv run inv geometry-diff before after`. The diff reports frames added,
  removed or reordered, and per layer the frames whose zoom, rotation or centre
  changed, with the largest changes. `--expect-none` makes any difference an
  error. Compare it with the change the plan said to expect. Snapshots are kept in
  `data/cache/golden/`, which is never deleted with the rest of the cache.
- **Check the artifact you claim.** A renderer change is checked against
  rendered pixels, not only against the values in the database. Defects have
  shipped because the stored values were verified and the rendered film was not.
- **Check that every edit actually applied.** Prefer editing tools that fail
  when the text is not found. A scripted string replacement silently does nothing
  when its target is absent, and `ruff format` can rewrite the line breaks a
  pattern relied on; if replacing by script, assert the target is present first.

### Writing tests

- **Test the rendered artifact** wherever the claim is about what the film
  shows. For example, a test asserts on the rendered PNG that a missing-data
  region leaves the sky black.
- **Reproduce measured failures**, not just the happy path. The tests that carry
  weight are the ones built from something that was once wrong while still
  producing plausible numbers: a correlator scored at the negated shift, a
  selector that would silently take the global maximum, a metric that a defect
  could lower.
- **Synthetic inputs with known answers** for pure maths: centroids of known
  shapes, planted shifts and rotations, a planted rotation episode.
- **Cases where a guard must not fire** are as important as the ones where it
  must.
- Fixtures, the integration marker and the shared helpers are described in
  `docs/code-structure.md`, *Tests*.

## Keeping the documentation

Each kind of document has one job. The manuals in `docs/` together are the spec
(`AGENTS.md`, *The spec*).

| Document | Holds | Kind |
|---|---|---|
| `README.md` | What the project is, the quick start, the map of the docs | Manual |
| `docs/design.md` | Goals, aesthetic choices, engineering principles, what is deliberately not done | Manual |
| `docs/how-it-works.md` | The whole system, conceptually | Manual |
| `docs/setup.md` | Setting up a computer | Manual |
| `docs/building-the-film.md` | Building the film, and rebuilding from nothing | Manual |
| `docs/operating.md` | Day-to-day operation: how to do things | Manual |
| `docs/code-structure.md` | Where things are, and the shared machinery | Manual |
| `docs/reference/*.md` | Each stage, render and tool in rebuild detail | Manual |
| `CONTRIBUTING.md` | Rules for code, checking a change, keeping the docs | Manual |
| `AGENTS.md` (`CLAUDE.md` links to it) | What the spec is, the turn workflow, and extra rules for coding agents | Manual |
| `KNOWN_ISSUES.md` | Defects, compromises and limitations, each with a stable `KI-N` id | Record |
| `HISTORY.md` | What was tried, adopted, dropped or declined, and why | Record |
| `FUTURE_WORK.md` | What is planned, with stable item numbers | Record |
| `turns/N/` | Each turn's brief, plan and results | Record, frozen |

**Rules:**

1. **One home per fact.** Anywhere else, link to the home rather than restating
   it. (The repository layout is the deliberate exception: it is drawn in
   `README.md` and in full in `docs/code-structure.md`.)
2. **Links point from records to manuals, not back.** `KNOWN_ISSUES.md`,
   `HISTORY.md` and `FUTURE_WORK.md` cite the manuals. The manuals describe the
   system as it is and never cite a `KI-N` id, a turn number or a particular
   `HISTORY.md` entry. A manual states the consequence directly ("after editing
   the labels file, run `inv mark-dirty qc`"), not which issue says so. It may
   send the reader to `HISTORY.md` or `KNOWN_ISSUES.md` as a whole.
3. **Manuals are in the present tense.** No history, no "this turn", no plans.
   Turn numbers and dates of decisions belong in the records.
4. **Numbers that change with the data** (counts, coverage) are either given
   with the month they were measured, or left to `inv status`.
5. **Task options are documented in the task's docstring** (`inv --help <task>`).
   The manuals name tasks where they are used, not every flag.

**What to update in a build** — the spec, `KNOWN_ISSUES.md`, `HISTORY.md` and
`FUTURE_WORK.md` — is step 7 of the workflow in `AGENTS.md`.

## Commits

The repository owner does all committing.
