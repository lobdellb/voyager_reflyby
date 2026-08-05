# Turn 2 Multi-Agent Execution Plan

## Purpose

Implement `turns/2/build.md` bit by bit with narrowly scoped agents. Agents may
develop independent parts in parallel, but the finished pipeline itself must
always execute stages serially.

There is no contradiction between this plan and the specification's “no
cross-stage or intra-stage parallelism” rule: that rule governs pipeline
runtime behavior. This plan parallelizes development only.

`turns/2/build.md` remains the product specification and `turns/2/plan.md`
remains the implementation reference. This document controls assignment,
sequencing, ownership, validation, and handoff.

## Rules for every agent

Each implementation agent receives only its task packet, the relevant section
of `build.md`, and the frozen interfaces produced by its prerequisites. It
should not redesign unrelated stages.

- Use `uv` for Python, tests, linting, and Invoke commands.
- Add focused tests with the implementation; testing is part of the task.
- Never commit.
- Do not read or change another directory under `turns/` and never read or
  change `retired/`.
- Do not mutate `source_files/` or run tests against the normal cache, external,
  or output locations. Tests use temporary roots and temporary SQLite files.
- Do not add runtime concurrency, schema migrations, or any other non-goal from
  `build.md`.
- Modify only the files assigned to the task. If a shared interface needs to
  change, stop and send a change request to the integration owner.
- Do not run a global formatter, global pre-commit, or the full suite while
  sibling agents are actively writing. Run the task's focused validation only.
- Finish with a handoff listing changed files, public interfaces/schema
  decisions, exact commands and results, assumptions, untested optional checks,
  and requested shared-file changes.

## Ownership and validation model

Agents share a working tree, so file ownership is exclusive within a wave.

The integration owner alone edits these collision-prone files:

- `pyproject.toml` and `uv.lock`
- `.pre-commit-config.yaml`, `.gitignore`, and `README.md`
- `tasks.py` and `tests/test_tasks.py`
- package and stage `__init__.py` files or registries
- shared `tests/conftest.py`, except for its initial assignment to T01; after
  T01 closes, it is frozen and returns to integration-owner control

Feature agents own one production module or notebook plus its specifically
named tests and fixtures. They do not opportunistically refactor another
agent's files.

Every task moves through these states:

```text
pending -> in progress -> ready for validation -> closed
                                      |              ^
                                      +-- reopened --+
```

An implementation agent can only mark a task **ready for validation**. A task
is closed after all of the following:

1. The implementer passes the task's focused pytest and Ruff commands.
2. A validator reviews the diff for the task contract, tests, non-goals, and
   exclusive file ownership, then reruns the focused commands.
3. The workflow integration checkpoint, when applicable, adds and tests the
   task's Invoke entry in `tasks.py`.
4. All writers in the wave stop, and the validator passes the wave gate:

   ```bash
   uv run ruff check .
   uv run pytest -m "not integration"
   ```

No mandatory test may be skipped or xfailed to close a task. Live OPUS,
Horizons, real-ffmpeg, and real-archive tests may be availability-gated, but
their offline fixtures and mocked equivalents are mandatory. A wave-gate
failure reopens the narrowest responsible task.

At most three worker agents should edit concurrently so the primary agent can
coordinate, review handoffs, and freeze the tree for validation.

## Dependency overview

```text
T00 Bootstrap/config
├── T01 DB primitives ── T04 Pipeline engine ── T05 Ingest ─┬─ T06 QC ── T09 Normalize ─┬─ T10 CoG
│                                                           │                           └─ T11 Export
│                                                           ├─ T07 OPUS
│                                                           └─ T08 Horizons
├── T02 PVL parser ──────────────────────────────── T05
└── T03 VICAR decoder ───────────────────────────── T05

T12–T17 notebooks depend on their corresponding completed stages.
T18 end-to-end testing depends on T05, T06, T09, T10, and T11.
T19 specification audit depends on all feature and notebook tasks.
T20 final validation depends on every task and resolved audit finding.
```

Workflow checkpoints are serial and occur at each marked boundary. The same
workflow-integration agent may be reused for them because it is the sole owner
of `tasks.py`.

## Wave 0 — Shared bootstrap and frozen configuration

### T00: Project bootstrap, tooling, and configuration

This task is serial and is the prerequisite for all other work.

Owns:

- Shared project/tooling files listed above
- `src/voyager_flyby/config.py`
- initial package directories and `__init__.py` files
- `tests/test_package.py` and `tests/test_config.py`

Implements:

- Python 3.12 `src`-layout packaging and pinned `uv` environment.
- Runtime and development dependencies, pytest integration marker, Ruff,
  coverage, and pre-commit configuration.
- Every constant from `build.md`, using test-overridable paths and validating
  coupled shape, percentile, and margin invariants.
- The initial README and ignore rules without hiding `data/inputs/`.
- Initial Invoke verification tasks: `test`, `coverage`, `lint`, and `check`.
- A real package/config smoke test; do not expect empty pytest to pass because
  pytest exits with status 5 when it collects no tests.

Focused validation:

```bash
uv sync
uv run python -c "import voyager_flyby"
uv run pytest tests/test_package.py tests/test_config.py
uv run ruff check tasks.py src/voyager_flyby/config.py tests/test_package.py tests/test_config.py
```

Wave gate: focused validation plus the repository-wide offline pytest and Ruff
commands. Freeze the configuration names before releasing Wave 1.

## Wave 1 — Independent low-level formats and persistence

Run T01, T02, and T03 in parallel. Their file sets do not overlap.

### T01: SQLite and pipeline-state primitives

Owns:

- `src/voyager_flyby/db.py`
- `tests/conftest.py`
- `tests/test_db.py`

Implements only:

- Connection creation, parent directory setup, rows, transactions, and
  aware-UTC timestamp adapters/converters.
- The exact `pipeline_state` schema and CRUD/list/count helpers.
- The `horizons_state_at()` interpolation helper, including reason strings.
- The common temporary-database fixture needed by later tests.

Does not implement stage orchestration or real-stage schemas.

Required tests cover UTC type/awareness round trips; state insert, list, delete,
and count; temporary-path creation; and exact, interpolated, empty,
single-sided, and out-of-range Horizons lookup.

Focused validation:

```bash
uv run pytest tests/test_db.py
uv run ruff check src/voyager_flyby/db.py tests/conftest.py tests/test_db.py
```

### T02: PVL parsing

Owns:

- `src/voyager_flyby/io/pvl.py`
- PVL-only files under `tests/fixtures/pvl/`
- `tests/test_pvl.py`

Implements only streamed label parsing, the raw JSON-serializable mapping,
exact unknown-sentinel normalization, typed UTC timestamp/exposure conversion,
and required-field errors. Extracted sentinel values become `None`, while
`pvl_json` can still preserve the original `"UNK"` value.

Required tests cover every configured sentinel in quoted, bare, and mixed-case
forms; missing values; substring non-matches such as `UNKNOWN_MOON`; raw-value
preservation; valid typed values; malformed non-sentinel typed values; and
missing required fields.

Focused validation:

```bash
uv run pytest tests/test_pvl.py
uv run ruff check src/voyager_flyby/io/pvl.py tests/test_pvl.py
```

### T03: VICAR decoding

Owns:

- `src/voyager_flyby/io/vicar.py`
- VICAR-only files/builders under `tests/fixtures/vicar/`
- `tests/test_vicar.py`

Implements only VICAR header parsing, header-derived dimensions and offsets,
record/payload validation, supported sample decoding, and contiguous `float32`
output from either streams or local files. It never trusts PDS-label dimensions
to size the read.

Required tests cover a truthful small image; a PDS/VICAR dimension disagreement;
`LBLSIZE` and `RECSIZE`; dtype and contiguity; invalid or unsupported headers;
invalid record geometry; and a payload truncated relative to its own header.

Focused validation:

```bash
uv run pytest tests/test_vicar.py
uv run ruff check src/voyager_flyby/io/vicar.py tests/test_vicar.py
```

Wave gate: freeze the three public APIs after focused review and run the full
offline suite and repository Ruff.

## Wave 2 — Pipeline orchestration

### T04: Serial pipeline engine, dirtying, and status

Depends on T01. T02 and T03 need only have passed their own gates; T04 does not
modify them.

Owns:

- `src/voyager_flyby/pipeline.py`
- `tests/test_pipeline.py`

Implements only:

- The fixed stage names and dependency DAG.
- A small stage protocol, per-product versus stage-scoped pending work, and an
  artifact-aware pending hook.
- Serial dependency execution with no executors or workers.
- One-product/all-product dirtying, deterministic transitive cascade, stage
  validation, and status counts.

Use fake stages in tests. Cover first run, second-run no-op, selective dirty,
all-product dirty, cascade/non-dependent exclusion, unknown stages, cycle
rejection, artifact loss, serial execution order, and rejection of a product
argument for stage-scoped Horizons.

Focused validation:

```bash
uv run pytest tests/test_db.py tests/test_pipeline.py
uv run ruff check src/voyager_flyby/pipeline.py tests/test_pipeline.py
```

Workflow checkpoint W02:

- The workflow owner adds and tests `mark-dirty` and `status` adapters only
  after the APIs freeze.
- Run `uv run inv --list` and adapter tests, then the wave gate.

## Wave 3 — Ingest and the metadata contract

### T05: Ingest

Depends on T01–T04. Run this task alone because its `image_metadata` schema is
the contract for most remaining agents.

Owns:

- `src/voyager_flyby/stages/ingest.py`
- ingest-only files under `tests/fixtures/ingest/`, including the mini volume
- `tests/test_ingest.py`

Implements the two-pass streamed archive traversal, `DATA/`/GEOMED/ISS filters,
required and nullable PVL handling, `.IMG` matching, actual VICAR dimension
recording, protocol-5 `float32` pickles, atomic pickle replacement followed by
transactional metadata/state updates, and missing-pickle recovery.

Required tests include:

- BROWSE and non-ISS exclusion.
- `IMAGE_TIME = "UNK"` becoming SQL NULL while raw JSON preserves it.
- A dishonest 1000x1000 PDS label whose VICAR image is accepted at 800x800.
- Full-size and off-size pickle round trips and state rows.
- Second-run skip, mark-dirty re-decode, and missing-pickle reprocessing.
- Missing required fields, corrupt tar, missing/multiple image members,
  conflicting duplicate products, and truncated VICAR payload all stopping the
  stage without a false completion row.

Focused validation:

```bash
uv run pytest tests/test_db.py tests/test_pvl.py tests/test_vicar.py tests/test_pipeline.py tests/test_ingest.py
uv run ruff check src/voyager_flyby/stages/ingest.py tests/test_ingest.py
```

Workflow checkpoint W03: add and test `inv ingest`, then run the wave gate.
Freeze `image_metadata` before releasing Wave 4.

## Wave 4 — Independent consumers of ingested metadata

Run T06, T07, and T08 in parallel. Each uses the frozen metadata schema and
must not edit ingest or DB foundations.

### T06: Quality control

Owns `src/voyager_flyby/stages/qc.py` and `tests/test_qc.py`.

Implement the five exact QC predicates, full-table recalculation, and
per-product state. Canonicalize the checked-in bad-list filenames by stripping
a terminal `.IMG`, validating invalid or duplicate canonical IDs before use.

Tests cover every predicate and conjunction, NULL target/time, overlapping
reasons, bad-list canonicalization, an otherwise-valid 800x800 Saturn row, an
otherwise-valid untimed Saturn row, recalculation, and resumability. Add an
ingest-to-QC mini-volume assertion proving off-shape and untimed decisions.

Focused validation:

```bash
uv run pytest tests/test_ingest.py tests/test_qc.py
uv run ruff check src/voyager_flyby/stages/qc.py tests/test_qc.py
```

### T07: OPUS geometry

Owns `src/voyager_flyby/stages/opus.py`, OPUS-only response fixtures, and
`tests/test_opus.py` plus an optional marked live integration test.

Implement the OPUS table, every-metadata-product input set, raw-file-presence
fetch policy, bounded HTTP request, atomic raw writes, exact field parsing,
complete response preservation, transactional upsert/state, and artifact-aware
resumption. Verify live field names when network access is available.

Tests cover all curated fields, nullable values, malformed/empty responses,
mocked timeout/HTTP failure, raw caching, absent-raw override, dirty reparse
without HTTP, and transactional state.

Focused validation:

```bash
uv run pytest tests/test_opus.py -m "not integration"
uv run ruff check src/voyager_flyby/stages/opus.py tests/test_opus.py
```

### T08: Horizons state

Owns `src/voyager_flyby/stages/horizons.py`, Horizons-only response fixtures,
and `tests/test_horizons.py` plus an optional marked live integration test.

Implement non-NULL query-window derivation with padding, raw-file-presence
fetch policy, bounded HTTP request, atomic raw write, vector parsing,
time-keyed upsert/load, the single stage-scoped state row, and separate NULL
time/out-of-range coverage reporting. Do not edit interpolation owned by T01.

Tests cover all vector fields and UTC times, malformed/empty responses,
padding and NULL exclusion, no-dated-image failure, timeout/HTTP failure,
caching and dirty reparse, state scope, and coverage counts/spans. Regress the
DB interpolation tests.

Focused validation:

```bash
uv run pytest tests/test_db.py tests/test_horizons.py -m "not integration"
uv run ruff check src/voyager_flyby/stages/horizons.py tests/test_horizons.py
```

Workflow checkpoint W04: add and test `inv qc`, `inv opus`, and `inv horizons`;
then freeze all writers and run the wave gate.

## Wave 5 — Shared image math and normalization

### T09: Image rescaling and histogram normalization

Depends on T06. This task runs before CoG and export so one agent owns and
freezes shared rescaling behavior.

Owns:

- `src/voyager_flyby/image_ops.py`
- `src/voyager_flyby/stages/normalize.py`
- `tests/test_image_ops.py` and `tests/test_normalize.py`

Implement border-excluded percentile calculation; clipping; float/uint8
rescaling; deterministic `p99 <= p01` black output without NaNs; the
`histogram_norm` table; used-row filtering; and per-product resumability. Do
not create normalized pickle caches.

Tests use constructed arrays with known thresholds, border-only extremes,
clipping, flat values, unused rows, reruns, and dirty products.

Focused validation:

```bash
uv run pytest tests/test_image_ops.py tests/test_normalize.py
uv run ruff check src/voyager_flyby/image_ops.py src/voyager_flyby/stages/normalize.py tests/test_image_ops.py tests/test_normalize.py
```

Workflow checkpoint W05: add and test `inv normalize`, then run the wave gate
and freeze `image_ops.py`.

## Wave 6 — CoG and export

Run T10 and T11 in parallel. Both consume but do not edit the frozen image
helper.

### T10: Center-of-gravity diagnostics

Owns `src/voyager_flyby/stages/cog.py` and `tests/test_cog.py`.

Implement local-percentile/full-frame intensity weighting, centroid, correctly
parenthesized RMS spread, edge distance, used-row filtering, and per-product
state. It must remain independent of `histogram_norm` and must not derive a
confidence score. Load failure or zero/non-finite mass writes all NULL
diagnostics and a completion row.

Tests cover a delta, centered/off-center boxes, off-center Gaussian, edge
arithmetic, ROI versus full-frame behavior, zero/non-finite mass, load failure,
unused rows, rerun, and dirtying.

Focused validation:

```bash
uv run pytest tests/test_image_ops.py tests/test_cog.py
uv run ruff check src/voyager_flyby/stages/cog.py tests/test_cog.py
```

### T11: Basic export

Owns `src/voyager_flyby/export.py` and `tests/test_export.py`.

Implement only the named `basic` recipe: used/normalized query, half-open
camera-date choice, deterministic ordering, shared rescaling, centered
1000x1000-to-2000x2000 RGB composition, optional exact annotation, timestamped
run directory, five-digit PNGs, and checked ffmpeg argument-list invocation.
It does not use pipeline state or CoG.

Tests cover both camera boundaries, timestamp ties, unexpected cameras,
placement/pixels, flat rescaling, annotation lines and one valid UTC designator,
font policy, output collision, unknown recipe, exact mocked ffmpeg arguments,
and missing/failing ffmpeg. A real ffmpeg smoke is optional.

Focused validation:

```bash
uv run pytest tests/test_image_ops.py tests/test_export.py
uv run ruff check src/voyager_flyby/export.py tests/test_export.py
```

Workflow checkpoint W06: add and test `inv cog`, `inv export`, and serial
`inv run-all`; assert declared prerequisites and order, then run the wave gate.

## Waves 7 and 8 — Stage-specific diagnostics

Assign one notebook to one agent so each agent thinks about only one stage.
Run at most three notebook agents simultaneously.

Each notebook task owns exactly:

- `src/analysis/notebook_<stage>.py`
- `src/voyager_flyby/diagnostics/<stage>.py`
- `tests/test_notebook_<stage>.py`

The integration owner creates the diagnostics package `__init__.py` before the
wave; notebook agents do not edit shared package files or `tasks.py`.

Every notebook task must implement only the views listed in `build.md`, keep
queries/calculations in its testable helper module, handle empty and partially
populated databases with an explanatory result, use deterministic sampling,
and pass import/helper smoke tests. Browser launch is a manual smoke, not a unit
test gate.

Wave 7, run in parallel:

- **T12 — ingest notebook:** counts, NULLs, label-versus-decoded shape table,
  daily timeline, deterministic random and closest-approach thumbnails.
- **T13 — QC notebook:** individual/overlapping exclusion reasons, used/unused
  timeline, and reason-labelled excluded thumbnails.
- **T14 — OPUS notebook:** example row, three distributions, and join coverage.

Wave 8, run in parallel:

- **T15 — Horizons notebook:** 3-D trajectory, log distance, relative speed,
  and in/out-of-range image-time overlay.
- **T16 — normalization notebook:** p99/dynamic-range timelines and raw/rescaled
  examples with thresholds.
- **T17 — CoG notebook:** centroid scatter/timelines, spread/edge timelines, and
  sampled thumbnails with centroid overlays.

Focused validation for each task:

```bash
uv run pytest tests/test_notebook_<stage>.py
uv run ruff check src/analysis/notebook_<stage>.py src/voyager_flyby/diagnostics/<stage>.py tests/test_notebook_<stage>.py
```

Workflow checkpoints W07 and W08: after each notebook wave, add the corresponding
`notebook-<stage>` commands with stage prerequisites, verify exact Marimo paths,
and run the wave gate. After W08, run `uv run inv --list` and confirm every
command in `build.md` is present.

## Wave 9 — Integration test and specification audit

Run T18 and T19 in parallel after every feature, notebook, and workflow
checkpoint has closed. T19 is read-only, so it cannot collide with T18.

### T18: Temporary-root end-to-end test

Owns `tests/test_end_to_end.py` and only its dedicated fixtures.

Build an offline integration test that exercises:

```text
ingest -> qc -> normalize -> cog -> status
```

It must also prove the second run is a no-op, one-product dirtying, transitive
cascade, missing-pickle recovery, and a mocked basic export. Assert all writes
stay in temporary cache/external/output roots and `source_files/` remains
unchanged. Failures in production behavior are returned to the owning feature
agent rather than hidden in test setup.

Focused validation:

```bash
uv run pytest tests/test_end_to_end.py
uv run ruff check tests/test_end_to_end.py
```

### T19: Read-only specification and scope audit

Prefer an agent that did not implement the pipeline. It changes no files.

Trace every stage, schema column, dependency, resumability rule, command,
notebook view, test requirement, and non-goal in `build.md` to an implementation
and test. Report omissions, accidental scope, runtime concurrency, shared-cache
writes, schema mismatches, or untested edge cases with exact file locations.

The integration owner routes each finding to the narrowest owning task. T19
closes only when all accepted findings are fixed and their focused plus wave
gates are rerun.

Wave gate: full offline suite and repository Ruff after all audit fixes.

## Wave 10 — Independent final validation

### T20: Final verifier and handoff

This is a validation assignment, not a broad fix-up assignment. Prefer an agent
who did not own shared integration files.

Run:

```bash
uv run ruff format --check .
uv run ruff check .
uv run pytest -m "not integration"
uv run inv coverage
uv run pre-commit run --all-files
uv run inv --list
```

Then, using isolated temporary roots:

- Run the mini-volume workflow through Invoke in dependency order.
- Confirm the second run skips, status counts are correct, and product/all-stage
  dirtying and cascade behave correctly.
- Generate a mocked or short real `basic` export.
- If services are available, run marked OPUS and Horizons integration tests.
- If ffmpeg is available, run the real short-video smoke.
- Optionally smoke-test one real source archive with isolated cache/external/
  output roots. Do not run all 34 GB as a normal gate.
- Inspect `git status` and `git diff` for generated caches, output files,
  source mutations, unrelated changes, prohibited-directory changes, or a
  commit.

Optional checks must record whether they passed or why they were unavailable;
they do not replace mandatory offline coverage. Any failure is assigned back to
the narrowest owner. After a fix, rerun that task's focused gate, its dependent
integration checks, and the complete final gate.

## Completion condition

The build is ready for user review only when T00–T20 and every workflow
checkpoint are closed, the specification audit has no unresolved accepted
findings, all mandatory final commands pass, optional-check status is recorded,
the runtime pipeline remains strictly serial, and no agent has committed.
