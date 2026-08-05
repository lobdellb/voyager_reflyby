# Turn 2 Multi-Agent Execution Plan

## Interpretation

There is no blocking contradiction in the request.

- "No cross-stage parallelism" in `build.md` governs the runtime pipeline: an
  invocation must never run two stages concurrently.
- This plan uses parallelism only while implementing independent files and test
  suites. Agents working concurrently must have disjoint ownership.
- "Bit-by-bit by separate agents" means each task below gets a fresh agent with
  a narrow prompt. An agent is not asked to understand or implement the entire
  system. Integration and final validation are separate tasks.
- No agent may commit, read another turn directory, read `retired/`, or modify
  `source_files/`.

## Coordination rules

### Shared-worktree discipline

All agents work in the same uncommitted worktree, so parallel tasks are allowed
only when their **Owned files** entries do not overlap.

1. The coordinator assigns one task per agent and tells it exactly which files
   it owns. An agent must ask before editing any other file.
2. Cross-cutting files (`pyproject.toml`, `uv.lock`, `tasks.py`, shared test
   configuration, and `README.md`) have a single owner at a time. Stage agents
   expose ordinary Python entry points but do not wire Invoke tasks themselves.
3. Agents must preserve all pre-existing worktree changes and must not run
   formatters over files outside their ownership.
4. A dependency is considered available only after its validation gate has
   passed. Downstream agents do not build against half-finished upstream work.
5. If an implementation exposes an unplanned interface problem, the agent
   reports it to the coordinator. The coordinator either sends a tightly scoped
   follow-up to the owning agent or pauses dependents and revises this plan; a
   downstream agent does not redesign an upstream module unilaterally.
6. Runtime stage order remains serial everywhere, including tests and
   `run-all`. Parallel implementation must not introduce thread/process pools or
   concurrent stage scheduling.

### Definition of done for every task

No task is closed merely because files were written. Every task uses this gate:

1. **Implementer checks:** the task agent runs Ruff on its owned Python files,
   its focused pytest file(s), and any directly affected upstream/downstream
   tests. Commands run through `uv`.
2. **Handoff:** the agent reports changed files, public interfaces, test commands
   and results, and any assumptions or remaining risks. It must explicitly state
   that it did not commit.
3. **Independent validation:** the coordinator or a separate validation agent
   reviews the task against its acceptance criteria, reruns the focused tests in
   a new process, and runs the current complete offline suite to catch shared-
   worktree regressions.
4. **Closure:** close the task only when both focused tests and the current
   offline suite pass. A skipped test, collection warning, unexplained xfail, or
   reduced assertion is not a pass.
5. **Failure routing:** return a failure to the original task agent with the
   exact failing command and output. After a fix, repeat the whole gate. If that
   agent is no longer available, create a small remediation task owning only the
   failed component.

The standard validation commands are:

```bash
uv run ruff check <owned Python files and focused tests>
uv run pytest <focused test paths>
uv run pytest -m "not integration"
```

At the end of each wave, also run the complete offline coverage command and
`pre-commit`; these wave gates catch interactions among tasks completed in
parallel.

## Stable component boundaries

The bootstrap and core tasks finalize the precise call signatures, but all
later agents work to these boundaries:

- `config.py` is data only. Tests override paths through function arguments or
  monkeypatching; stage modules do not copy tunables.
- `db.py` owns connection creation, datetime persistence, `pipeline_state`
  primitives, and Horizons interpolation.
- `pipeline.py` owns the fixed stage graph, dependency traversal, pending/done
  state interpretation, dirty/cascade behavior, and status calculations.
- Each `stages/<name>.py` owns its table setup, eligibility query, processing,
  and completion writes. It exposes a synchronous `run(...)` callable; it does
  not invoke another stage.
- `tasks.py` alone turns stage callables into serial Invoke dependency chains.
  A00 declares the complete task/dependency skeleton with lazy imports so every
  specified feature has an Invoke entry before its implementation task closes;
  A14 completes and validates the operator-facing behavior after the stage APIs
  exist.
- `io/` modules contain no database or pipeline policy.
- Notebook modules read outputs; they do not mutate stage tables or trigger
  pipeline work internally.
- Tests use temporary databases/directories. Live network access appears only
  in tests marked `integration`.

## Task graph

The graph below is the authoritative scheduling dependency graph. Tasks on the
same wave may run concurrently only after all listed prerequisites pass.

```text
A00 bootstrap
 |
 +--> A01 database + pipeline state core
 +--> A02 PVL reader
 +--> A03 VICAR reader
          |
          +----------------------+
                                 v
                         A04 ingest stage
                         /       |       \
                        v        v        v
                     A05 QC   A06 OPUS  A07 Horizons
                      /  \
                     v    v
                  A08 norm A09 CoG
                     |
                     v
                  A10 export

A04 + A05 ----------> A11 ingest/QC notebooks
A06 + A07 ----------> A12 external-geometry notebooks
A08 + A09 ----------> A13 image-metric notebooks

A05+A06+A07+A08+A09+A10+A11+A12+A13
                     |
                     v
              A14 Invoke integration
                     |
                     v
              A15 docs and operator UX
                     |
                     v
              A16 independent final validation
```

## Agent tasks

### A00 — Project bootstrap and test harness

**Focus:** Create the runnable Python project and declarative Invoke skeleton
without implementing pipeline behavior.

**Owned files:** `pyproject.toml`, `uv.lock`, `.pre-commit-config.yaml`,
`src/voyager_flyby/__init__.py`, `src/voyager_flyby/config.py`, package
`__init__.py` files, `src/analysis/__init__.py`, `tests/conftest.py`,
`tests/test_config.py`, and an initially minimal `tasks.py`.

**Work:**

- Configure Python 3.12, the `src/` packages, runtime dependencies, notebook
  dependencies, Invoke, Ruff, pytest, pytest-cov, and the integration marker.
- Add every build-specified tunable to `config.py`, using UTC-aware values and
  `Path`-friendly path constants.
- Configure pre-commit for Ruff, the full offline pytest suite, coverage, and
  file-sanity hooks.
- Declare all build-specified task names and dependency relationships in
  `tasks.py`, using imports inside task bodies so `inv --list` works before the
  implementations exist. Task bodies may initially fail with a precise
  "component not implemented" message. A14 owns completing argument handling,
  status/dirty output, notebook launching, and orchestration tests.
- Provide shared temporary-path/database fixtures only when they do not require
  unimplemented `db.py` behavior.

**Focused validation:** dependency lock succeeds; package/config imports work;
`uv run pytest tests/test_config.py`; Ruff passes on owned Python files; the
configured integration marker produces no unknown-marker warning.

**Acceptance:** a later agent can add a module and test without modifying project
configuration, and its required Invoke entry is already declared. If a later
task truly needs a missing dependency or task signature, it requests a small
coordinator-owned A00 follow-up rather than editing cross-cutting files
concurrently.

### A01 — SQLite and resumable pipeline core

**Prerequisite:** A00.

**Focus:** State mechanics only; no archive, image, or network processing.

**Owned files:** `src/voyager_flyby/db.py`,
`src/voyager_flyby/pipeline.py`, `tests/test_db.py`, and
`tests/test_pipeline.py`.

**Work:**

- Implement the configured SQLite connection, UTC-aware `TIMESTAMP` round trip,
  `pipeline_state` schema, state query/write/delete helpers, and transaction
  conventions.
- Define the six-stage registry and exact dependency graph from `build.md`.
- Implement deterministic serial dependency traversal, per-product versus
  singleton state, pending inputs, missing-artifact overrides supplied by a
  stage, dirtying, transitive cascade, and status primitives.
- Implement `horizons_state_at` for exact hits, linear interpolation, empty
  coverage, and both out-of-range sides. Tests may create the table directly;
  A07 will own its production schema.
- Specify product-specific cascade behavior in tests: propagate the product
  through per-product descendants and clear a stage-scoped descendant's
  singleton marker.

**Focused validation:** datetime/type tests, transaction rollback, idempotent
schema creation, graph ordering, run-twice skip, all/product dirty, cascade,
singleton, artifact override, status, and Horizons interpolation tests all pass.

**Acceptance:** stage agents can rely on stable connection/state APIs and do not
need to edit either core module.

### A02 — PVL label reader

**Prerequisite:** A00.

**Focus:** Parse labels and typed values; no ingest policy.

**Owned files:** `src/voyager_flyby/io/__init__.py`,
`src/voyager_flyby/io/pvl.py`, PVL-only files under `tests/fixtures/pvl/`, and
`tests/test_pvl.py`.

**Work:**

- Parse the Voyager label subset while preserving the complete parsed mapping
  needed for JSON storage.
- Implement safe lookup, exact case-insensitive unknown-sentinel normalization,
  absent-field `None`, UTC timestamp parsing, and numeric parsing.
- Keep required-versus-nullable policy out of this module.

**Focused validation:** ordinary nested/flat values, every quoted and bare
sentinel in mixed case, absent fields, legitimate values containing sentinel
substrings, timestamps, numeric units/value extraction as required by the
labels, and malformed input behavior.

**Acceptance:** A04 can obtain raw/preserved data and typed nullable values
without special-casing the known dark frame.

### A03 — VICAR image reader

**Prerequisite:** A00.

**Focus:** Decode one embedded VICAR image correctly from its own header.

**Owned files:** `src/voyager_flyby/io/vicar.py`, VICAR-only files under
`tests/fixtures/vicar/`, and `tests/test_vicar.py`. Coordinate with A02 before
editing `io/__init__.py`; normally no edit is needed.

**Work:**

- Parse `LBLSIZE`, `RECSIZE`, `NL`, `NS`, sample format, and byte order from the
  embedded header.
- Validate offsets and byte counts against the VICAR declarations and return a
  two-dimensional `float32` NumPy array.
- Never accept dimensions from a PDS `.LBL` as decode input.

**Focused validation:** representative sample encoding/byte order, padded
headers and records, exact shape/dtype, an 800x800 VICAR payload paired in the
test with a misleading 1000x1000 PDS claim, malformed header, unsupported
format, and truncation relative to the VICAR header.

**Acceptance:** the parser distinguishes readable irregular data from genuinely
unreadable/truncated data using only the VICAR header.

### Wave 1 integration gate

After A01, A02, and A03 pass individually, a validation agent runs the full
offline suite, coverage, and pre-commit. It also reviews public imports for
cycles and ensures A02/A03 did not duplicate sentinel, required-field, or QC
policy. Resolve failures before starting A04.

### A04 — Two-pass ingest stage

**Prerequisites:** A01, A02, and A03.

**Focus:** Archive-to-metadata/pickle ingestion only.

**Owned files:** `src/voyager_flyby/stages/__init__.py`,
`src/voyager_flyby/stages/ingest.py`, ingest-only fixture builders and files
under `tests/fixtures/ingest/`, and `tests/test_ingest.py`.

**Work:**

- Create `image_metadata` exactly as specified.
- Stream deterministic two-pass archive processing restricted to `DATA/`,
  accept only ISS `_GEOMED` labels, and match each accepted label to its image.
- Enforce required fields while storing nullable/sentinel fields as NULL and the
  complete parsed label as JSON.
- Decode using VICAR dimensions, persist actual rows/columns and protocol-5
  `float32` pickles, and never reject a readable unexpected shape.
- Use temporary-file plus atomic replacement for the pickle and transactionally
  pair metadata with its state marker. Treat a missing final pickle as pending.
- Fail the stage on corrupt archives, unparseable structure, missing required
  fields, missing/mismatched IMG products, VICAR truncation, or an impossible
  post-cast dtype.

**Focused validation:** mini-volume happy path, `BROWSE/` exclusion, non-ISS
exclusion, `_GEOMED` filter, unknown-time NULL plus raw JSON preservation,
800x800 actual dimensions despite the PDS claim, pickle protocol result/dtype,
restart skip, missing-pickle redo, required-field error, truncated image error,
and interrupted-write recovery.

**Acceptance:** the complete mini-volume ingests without the two historical
crashes, while structural failures still stop the run.

### A05 — QC stage

**Prerequisites:** A01 and A04.

**Focus:** Turn recorded metadata into explicit usability decisions.

**Owned files:** `src/voyager_flyby/stages/qc.py` and `tests/test_qc.py`.

**Work:**

- Validate and load `saturn_bad_images.json`.
- Recompute all five QC columns for all metadata rows when run.
- Apply strict target equality, non-NULL time, exact decoded shape, hand flag,
  and the complete four-input `is_used` predicate.
- Write each metadata update and completion marker together. Preserve full-table
  recomputation after QC is dirtied.

**Focused validation:** each exclusion reason alone, all combinations, NULL
target, NULL time, wrong shape, list validation, multi-reason count inputs,
Saturn 800x800 rejection, untimed full-size Saturn rejection, rerun skipping,
and dirty/recompute after the curated list changes.

**Acceptance:** `is_used = 1` is a tested contract guaranteeing Saturn target,
timestamp, expected shape, and no hand flag.

### A06 — OPUS geometry stage

**Prerequisites:** A01 and A04.

**Focus:** One external service, its durable cache, and its table.

**Owned files:** `src/voyager_flyby/stages/opus.py`, OPUS response fixtures
under `tests/fixtures/opus/`, and `tests/test_opus.py`.

**Work:**

- Separate fetch from parse/load, with bounded timeouts and contextual errors.
- Cache one raw JSON per ingested product, skipping existing files.
- Verify the current real OPUS endpoint and exact field mapping once, then load
  the curated columns and complete JSON with a per-product marker.
- Treat a missing raw response as pending despite state; dirtying alone retains
  and reparses the cache.

**Focused validation:** offline response mapping, optional NULL fields,
product-association validation, malformed/error responses, cache hit/miss,
missing-cache override, transactional upsert/state, run-twice behavior, and a
separately marked live integration test.

**Acceptance:** all offline tests pass and the live test is run once if the
service is reachable. A live outage is recorded as an external validation block,
not hidden by weakening offline assertions.

### A07 — Horizons state stage

**Prerequisites:** A01 and A04.

**Focus:** One external service, time-series loading, and coverage reporting.

**Owned files:** `src/voyager_flyby/stages/horizons.py`, Horizons fixtures under
`tests/fixtures/horizons/`, and `tests/test_horizons.py`.

**Work:**

- Compute the padded request window from non-NULL image times and fail clearly
  when no usable time exists.
- Fetch/cache the configured Voyager 1 state-vector response relative to Saturn
  barycenter at the configured cadence.
- Parse and transactionally load the exact `horizons_state` schema, run the
  non-fatal coverage audit, and record only the singleton stage marker.
- Report NULL-time rows separately from out-of-range rows and include the latter
  span. Use A01's interpolation helper rather than duplicating it.

**Focused validation:** request bounds/padding, parser types/units, malformed
tables, cache hit/miss, atomic reload, singleton skip/dirty, no-timestamp error,
inside/outside coverage counts/spans and logging, plus a marked live integration
test. Rerun A01's interpolation tests as a directly affected neighbor.

**Acceptance:** offline service parsing and coverage behavior pass; live-service
status is reported under the same policy as A06.

### A08 — Histogram normalization stage

**Prerequisites:** A01 and A05.

**Focus:** Calculate and store only per-image percentile thresholds.

**Owned files:** `src/voyager_flyby/stages/normalize.py` and
`tests/test_normalize.py`.

**Work:**

- Select only `is_used = 1`, load its pickle, calculate configured percentiles
  over only the border-trimmed ROI, and store `histogram_norm` plus state.
- Preserve equal measured thresholds; do not create another image cache.
- Rely on QC's timestamp/shape contract without introducing a second policy.

**Focused validation:** known percentiles, exclusion of border pixels, used-only
selection, exact table values, flat image, state transaction, second-run skip,
one-product dirty, and manual config-change rerun behavior.

**Acceptance:** outputs are thresholds only and are reproducible after dirtying.

### A09 — Center-of-gravity stage

**Prerequisites:** A01 and A05.

**Focus:** Independent CoG calculation and raw diagnostics only.

**Owned files:** `src/voyager_flyby/stages/cog.py` and `tests/test_cog.py`.

**Work:**

- Recalculate local percentiles, rescale the full frame, and compute weighted
  row/column centroid, correctly parenthesized RMS radius, and nearest-edge
  distance.
- Store NULL diagnostics and continue for load failure, invalid/zero percentile
  span, zero mass, or non-finite math; mark the attempted product complete.
- Do not depend on `histogram_norm`, Horizons, or invent `cog_confidence`.

**Focused validation:** analytic delta, uniform box, off-center Gaussian,
border-in-centroid behavior, spread parenthesization, edge arithmetic, flat/zero
mass, non-finite/load failure, NULL persistence, used-only selection, state, and
rerun behavior.

**Acceptance:** each stored diagnostic is independently meaningful and no
confidence scalar exists.

### Wave 2 integration gate

Once A05–A09 finish, a validation agent runs all focused suites, the complete
offline suite, coverage, and pre-commit. It performs a temporary mini-volume
flow through ingest, QC, normalize, and CoG twice, then dirties one product and
checks the exact rerun set. OPUS/Horizons use fixtures at this gate. A06 and A07
may run in parallel with A05; A08/A09 begin only after A05 closes.

### A10 — Basic export recipe

**Prerequisite:** A08.

**Focus:** Produce fixed source-centered PNG frames and one ffmpeg video.

**Owned files:** `src/voyager_flyby/export.py`, export-only fixtures if needed,
and `tests/test_export.py`.

**Work:**

- Query the metadata/normalization join and implement the exact half-open camera
  date window, strict instrument selection, warning/skip behavior, and total
  ordering.
- Render normalized grayscale sources into centered RGB canvases, optionally add
  the three annotation lines, and write timestamped/five-digit output paths.
- Emit one unambiguous UTC suffix rather than `+00:00Z`.
- Render flat percentile ranges black with a warning, reject empty selections,
  and surface missing assets, ffmpeg, and subprocess failures.
- Invoke ffmpeg from an argument list using only fixed recipe/config settings.

**Focused validation:** both camera boundaries, tie ordering, filtering/warning,
  clipping and uint8 conversion, pixel placement, flat frame, annotation text,
  RGB mode, path/frame numbering, empty selection, ffmpeg arguments, missing
  executable, and nonzero exit.

**Acceptance:** only the named `basic` recipe exists and it is neither DB-tracked
nor CoG-centered.

### A11 — Ingest and QC diagnostic notebooks

**Prerequisites:** A04 and A05.

**Focus:** Diagnose archive contents and exclusions.

**Owned files:** `src/analysis/notebook_ingest.py`,
`src/analysis/notebook_qc.py`, notebook-specific helper files prefixed
`src/analysis/ingest_qc_`, and `tests/test_notebooks_ingest_qc.py`.

**Work:** implement every specified ingest and QC chart/table/grid, including
NULL counts, label-versus-VICAR dimensions, overlapping exclusion reasons,
deterministic sampling, closest-approach images, and useful empty-state views.

**Focused validation:** notebook import/compile, SQL/data-helper results against
a temporary representative database, deterministic samples, unexpected-shape
detail, overlapping-reason counts, and empty tables. Interactive plots need not
be snapshot-tested.

**Acceptance:** both notebooks can open against partial or complete stage data
without mutating it or crashing on an empty result.

### A12 — External-geometry diagnostic notebooks

**Prerequisites:** A06 and A07.

**Focus:** Diagnose OPUS coverage and Horizons trajectory/time coverage.

**Owned files:** `src/analysis/notebook_opus.py`,
`src/analysis/notebook_horizons.py`, notebook-specific helper files prefixed
`src/analysis/external_`, and `tests/test_notebooks_external.py`.

**Work:** implement the example/geometry distributions, match coverage, 3-D
trajectory, log-distance, speed, and timestamp coverage overlay specified in
`build.md`, with clear empty-state messages.

**Focused validation:** imports, helper queries/calculations, distance/speed
magnitudes, match counts, in/out-of-range classification, empty-state behavior,
and timestamp typing against fixtures.

**Acceptance:** both notebooks explain external-data coverage without requiring
network access when opened against cached/loaded fixtures.

### A13 — Normalize and CoG diagnostic notebooks

**Prerequisites:** A08 and A09.

**Focus:** Diagnose brightness thresholds and raw CoG behavior.

**Owned files:** `src/analysis/notebook_normalize.py`,
`src/analysis/notebook_cog.py`, notebook-specific helper files prefixed
`src/analysis/image_metrics_`, and `tests/test_notebooks_image_metrics.py`.

**Work:** implement the threshold/range timelines, raw-versus-rescaled examples,
CoG position/timeline/spread/edge plots, and time-sampled CoG overlay grid, with
deterministic sampling and NULL-safe/empty-state behavior.

**Focused validation:** imports, rescale helper, threshold ranges, deterministic
selection, NULL CoG filtering, overlay coordinates, and empty tables.

**Acceptance:** displays apply thresholds on demand and never create an
additional derived-image cache or a confidence score.

### Wave 3 integration gate

After A10–A13 pass, validate all four components concurrently completed in this
wave with the complete offline suite, coverage, and pre-commit. Use a temporary
fixture database to import all six notebooks in one process and render a small
export with ffmpeg mocked, catching shared analysis/import assumptions before
task wiring begins.

### A14 — Invoke task and orchestration integration

**Prerequisites:** A05 through A13.

**Focus:** Wire already-tested callables; do not rewrite stage algorithms.

**Owned files:** `tasks.py` and `tests/test_tasks.py`. A narrowly justified test
fixture addition is allowed only with coordinator approval.

**Work:**

- Add `ingest`, `qc`, `opus`, `horizons`, `normalize`, `cog`, `run-all`,
  `export`, `mark-dirty`, `status`, and six `notebook-*` tasks.
- Declare and execute exact dependencies. Ensure converging dependencies do not
  redo already-complete work and all runtime execution is serial.
- Make basic export depend only on its real tracked prerequisites, not OPUS,
  Horizons, or CoG.
- Validate stage/product/cascade arguments; print precise dirty results and
  eligibility-based done/pending status, including the Horizons singleton.
- Launch each notebook only after its corresponding stage task succeeds.

**Focused validation:** declared dependency graph, actual serial call order,
`run-all` branch coverage, duplicate-path behavior, task argument errors,
export dependency scope, dirty output, status counts, singleton display, and
notebook launch command construction.

**Acceptance:** every operator action in `build.md` is available through
`uv run inv ...`, and no task introduces ad-hoc export flags or concurrency.

### A15 — Documentation and operator experience

**Prerequisite:** A14.

**Focus:** Document only behavior proven by previous tasks.

**Owned files:** `README.md` and `tests/test_readme_commands.py` if a lightweight
command/documentation consistency test is useful.

**Work:** document setup, fixed stage graph, tables/artifacts, serial execution,
resumability and dirty examples, cache-removal semantics, status, default and
integration tests, all notebooks, ffmpeg, and the `basic` export. Clearly mark
live-service tests and full-dataset runs as opt-in/operational.

**Focused validation:** every documented Invoke task exists; copied test/task
commands parse and show help without starting a costly stage; links and paths
exist; out-of-scope features are not presented as implemented.

**Acceptance:** a new operator can discover the safe commands without reading
source code or accidentally triggering network/full-dataset work.

### A16 — Independent end-to-end validation

**Prerequisite:** A15.

**Focus:** Audit and verify; do not add features.

**Owned files:** none initially. The validator may create only ignored scratch
logs/artifacts. Any code failure is routed back to the owning task as a scoped
follow-up.

**Work and gates:**

1. Review the implementation against every completion criterion in `build.md`
   and confirm no code reads `retired/`, other turn directories, or writes
   `source_files/`.
2. Run `uv sync --all-groups`, Ruff, the entire offline pytest suite with
   coverage, and `uv run pre-commit run --all-files` until all pass without
   unexplained skips/warnings.
3. In a fresh temporary cache, run the fixture pipeline twice and assert the
   second run performs no tracked work. Test one-product dirty, whole-stage
   dirty, and transitive cascade, including singleton invalidation.
4. Run the marked OPUS and Horizons live tests once. If a service is unavailable,
   preserve the error and report the external block; do not alter offline tests
   to accommodate it.
5. Run a real-data canary using selected archives in a separate cache. Explicitly
   cover the known unknown-time dark frame and the 800x800 Iapetus frame, then
   inspect status and all six notebooks.
6. If time and network budget permit, run `uv run inv run-all` across all 22
   archives. Treat this roughly 34 GB plus per-product network run as operational
   validation, not as a substitute for the deterministic test suite.
7. Produce a small annotated `basic` export from populated data and use ffmpeg
   tooling to verify frame count, dimensions, framerate, codec readability, and
   playback ordering.

**Acceptance:** automated gates are green, the canary proves the two motivating
regressions, runtime stages remain serial, and any unperformed expensive/live
check is called out explicitly rather than implied to have passed.

## Parallel scheduling waves

The coordinator should use no more agents than available slots and should keep
one slot available for coordination/validation when practical.

| Wave | Parallel implementation assignments | Required gate before next wave |
| --- | --- | --- |
| 0 | A00 alone | Bootstrap focused tests |
| 1 | A01, A02, A03 | Wave 1 integration gate |
| 2a | A04 alone | Ingest focused tests and offline suite |
| 2b | A05, A06, A07 | Each focused gate; QC must close before 2c |
| 2c | A08 and A09 in parallel; A06/A07 may still finish if slots permit | Wave 2 integration gate |
| 3 | A10, A11, A12, A13 as dependencies become ready | Wave 3 integration gate |
| 4 | A14 alone | Task integration focused tests/full suite |
| 5 | A15 alone | Documentation validation |
| 6 | A16 independent validator | Final acceptance report |

This schedule maximizes useful parallelism without giving two agents the same
file or asking an agent to infer an unstable upstream interface.

## Coordinator checklist

For every assignment, the coordinator's prompt includes:

- the task ID and only that task's scope;
- its owned files and explicit forbidden files;
- the relevant `build.md` subsection, stable boundaries, and accepted upstream
  interfaces rather than the whole architecture when possible;
- the exact focused validation commands;
- the requirement to preserve unrelated edits, never commit, and report before
  expanding scope.

The coordinator maintains a task ledger with `pending`, `in progress`,
`implemented`, `validation failed`, or `closed`. Only `closed` satisfies a
dependency. At most one task is `in progress` per agent, and validation failure
returns the task to `in progress` rather than spawning overlapping fixes.

## Decisions to confirm before execution

The earlier plan made the following implicit edge cases explicit, and this
agent plan retains them:

- Put the pickle at its atomic final path before committing metadata/state; an
  orphan without state is safe to overwrite, while state without a pickle is
  pending.
- Product-specific cascade propagates the product through per-product
  descendants and clears any stage-scoped descendant singleton.
- CoG stores NULL diagnostics but marks the product complete for degenerate or
  unloadable images.
- Export renders equal-threshold images black with a warning.
- Annotation timestamps contain a single valid UTC indication, not `+00:00Z`.

None blocks scheduling, but they are deliberate policies rather than direct
quotes from `build.md`. Revise them before A01/A09/A10 if different behavior is
desired.
