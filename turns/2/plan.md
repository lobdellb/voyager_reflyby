# Voyager Saturn Flyby — Execution Plan

## Outcome

Build the turn-2 pipeline as a fresh Python 3.12 project: six sequential,
resumable stages backed by one SQLite database, fixed-recipe export, one Marimo
diagnostic notebook per stage, Invoke entry points, and a comprehensive
synthetic test suite. The implementation will follow `build.md` as the source
of truth and will not introduce any of its listed non-goals.

The repository currently has no `pyproject.toml`, `tasks.py`, `src/`, or
`tests/`, so this plan includes the project scaffold as well as the pipeline.

## Implementation decisions that apply across the plan

- Keep stage execution serial. Invoke dependencies and the internal stage
  registry will both use the declared dependency graph; neither stage nor
  per-image work will use concurrency.
- Make database connections explicit inputs to lower-level functions where
  useful, while public commands use `config.DB_PATH`. This permits isolated
  temporary databases in tests without introducing a second configuration
  system.
- Preserve the unnormalized parsed PVL mapping in `pvl_json` so literals such
  as `"UNK"` survive. Use normalized field-access helpers only when populating
  typed database columns.
- For ingest, write each pickle to a temporary file and atomically replace its
  destination before committing the transaction containing the metadata
  upsert and `pipeline_state` row. A crash before the database commit can leave
  only a harmless orphan pickle, which the pending product overwrites; a
  committed state row therefore never depends on a partially written pickle.
- Dirtying deletes only completion state, not output rows or raw external
  responses. Re-execution upserts derived rows and reuses existing raw response
  files, as specified.
- Keep network fetch tests opt-in with `@pytest.mark.integration`. The default
  suite will test parsers and loaders against committed fixtures.
- Do not add migration machinery. Schema changes during this build are handled
  by deleting the development database and rerunning.

## 1. Scaffold the project and declare dependencies

Create:

- `pyproject.toml` for a Python 3.12 `src`-layout package, runtime
  dependencies, development/test dependencies, pytest markers, coverage
  settings, and Ruff configuration.
- `src/voyager_flyby/__init__.py`, `src/voyager_flyby/stages/__init__.py`, and
  `src/voyager_flyby/io/__init__.py`.
- `tests/fixtures/` and the initial test package structure.
- `.pre-commit-config.yaml` with Ruff, Ruff formatting, the full default pytest
  suite, coverage, and standard file/JSON/YAML sanity hooks.
- A concise `README.md` covering setup, stage order, cache/output locations,
  the main Invoke commands, dirtying semantics, integration-test invocation,
  and the requirement for an installed `ffmpeg`.

Add the libraries needed for NumPy image handling, PVL parsing, HTTP access,
Pillow export, Invoke, Marimo, and notebook plotting. Generate and retain the
`uv.lock` file for reproducible setup.

Verification:

- `uv sync`
- `uv run python -c "import voyager_flyby"`
- `uv run ruff check .`

## 2. Implement configuration, database access, and pipeline control

### Configuration

Add `src/voyager_flyby/config.py` with every constant listed in `build.md`,
including paths, instrument identifiers, PVL sentinels/required fields, shape,
normalization, Horizons, camera switching, export, and annotation settings.
Avoid duplicate tunables elsewhere.

### Database

Add `src/voyager_flyby/db.py` to:

- Open SQLite with parent-directory creation and
  `detect_types=sqlite3.PARSE_DECLTYPES`.
- Register explicit UTC-aware `datetime` adapters/converters.
- Create and query `pipeline_state`.
- Expose helpers to read completion sets, record completion in a caller-owned
  transaction, and remove completion rows.
- Implement `horizons_state_at(t)` with exact-hit handling, linear
  interpolation between surrounding samples, and descriptive out-of-range or
  no-data reasons.

Each stage module will own the `CREATE TABLE IF NOT EXISTS` statement for its
output table. Shared setup will own only `pipeline_state`.

### Pipeline registry and dirty tracking

Add `src/voyager_flyby/pipeline.py` with:

- A fixed registry for `ingest`, `qc`, `opus`, `horizons`, `normalize`, and
  `cog`, including their direct dependencies and whether completion is
  per-product or stage-scoped.
- Cycle-checked topological dependency traversal.
- Serial dependency execution.
- Pending/done accounting based on each stage's actual input population.
- `mark_dirty(stage, product_id=None, cascade=False)`, with validation of stage
  names and transitive downstream traversal.
- Status reporting that distinguishes the Horizons singleton from per-product
  stages.

Tests:

- Round-trip aware UTC timestamps as Python `datetime` objects.
- Run a fake stage twice and prove the second pass does no work.
- Exercise one-product dirtying, whole-stage dirtying, direct dependencies,
  transitive cascade, invalid stage/product combinations, and status counts.
- Test Horizons exact, interpolated, empty, and out-of-range lookups.

## 3. Implement and test the input parsers

### PVL

Add `src/voyager_flyby/io/pvl.py` to parse label bytes/text into a JSON-safe raw
mapping and provide field extraction that:

- Treats absent values and exact, case-insensitive, stripped/quoted sentinel
  values as `None`.
- Does not null values that merely contain a sentinel substring.
- Parses non-null image timestamps into UTC-aware datetimes.
- Parses non-null exposure durations as floats.
- Raises a contextual error for absent/sentinel required fields and invalid
  non-null typed values.

### VICAR

Add `src/voyager_flyby/io/vicar.py` to:

- Read the embedded VICAR header and derive `LBLSIZE`, `RECSIZE`, `NL`, `NS`,
  sample representation, and byte order from it.
- Locate and size image data solely from the VICAR header, never the companion
  PDS label.
- Detect a payload truncated relative to its own header.
- Return the decoded array cast to `numpy.float32`, retaining the actual
  `NL × NS` shape.

Fixtures and tests:

- Small PVL fixtures covering all quoted/bare/case variants of every sentinel,
  absent optional and required values, typed fields, and
  `TARGET_NAME="UNKNOWN_MOON"`.
- Tiny synthetic VICAR fixtures for ordinary decoding, header/data offsets,
  byte representation, a PDS/VICAR dimension disagreement, and truncation.

## 4. Implement ingest

Add `src/voyager_flyby/stages/ingest.py` with the `image_metadata` schema and a
deterministic two-pass walk of each `.tar.gz` archive:

1. Stream only `DATA/**/*.LBL` members.
2. Reject non-`_GEOMED` basenames, validate both required fields for every
   remaining `DATA/` GEOMED label, and then skip recognized non-ISS instrument
   values. A missing/sentinel instrument or product ID is a stage error, as
   required by the parser and ingest tests.
3. Parse accepted labels and upsert their PVL-derived metadata without marking
   them complete.
4. In the second pass, find the matching `.IMG` for each accepted product,
   decode it from the VICAR header, assert the post-cast `float32` invariant,
   record actual dimensions, atomically write the protocol-5 pickle, and commit
   the metadata plus completion state.
5. Skip completed products whose pickle exists; treat a missing pickle as
   pending even when completion state exists.
6. Raise contextual errors for unreadable archives/labels/images, missing
   required fields, missing matching images, header-declared truncation, and
   internal dtype violations. Do not reject nullable metadata or unexpected
   but readable dimensions.

Build a compact, committed `tests/fixtures/mini_volume.tar.gz` containing the
specified full-size products, non-ISS product, `BROWSE/` decoy, unknown-time
product, and label/VICAR-disagreeing 800×800 product. Use compressible
synthetic pixels so the fixture remains small.

Tests will assert all smoke-test outcomes in `build.md`, required-field and
truncation failures, idempotence, missing-pickle recovery, and retry safety
after a failed product.

## 5. Implement QC and establish the downstream eligibility contract

Add `src/voyager_flyby/stages/qc.py` with the five QC columns and logic to:

- Validate and load `SATURN_BAD_IMAGES_JSON` as a list of product IDs.
- Process the currently pending metadata rows (all rows after a whole-stage
  dirty).
- Set each independent reason flag and compute `is_used` as the conjunction
  specified in `build.md`.
- Update the row and its QC completion marker in one transaction.

Tests will cover bad-list membership, exact Saturn matching, null target/time,
expected and unexpected dimensions, every input to the `is_used` truth table,
the correctly-timed 800×800 Saturn case, the untimed 1000×1000 Saturn case,
per-product retry, and whole-table rerun.

## 6. Implement local image-analysis stages

### Histogram normalization

Add `src/voyager_flyby/stages/normalize.py` with the `histogram_norm` table.
For each pending `is_used=1` product, load the pickle, calculate configured
percentiles over the border-cropped ROI, and atomically upsert thresholds plus
completion state. Keep application of the rescale as a small reusable function
for export/notebook display without writing derived image pickles.

Handle `p99 == p01` deterministically when applying thresholds so constant
images cannot generate NaNs or warnings; retain the measured equal thresholds
in the table.

### Center of gravity

Add `src/voyager_flyby/stages/cog.py` with the exact local-rescale,
full-frame-weighted centroid, RMS spread, and edge-distance formulas from
`build.md`. Persist null diagnostics and a successful completion marker when
mass is zero or a pickle cannot be loaded, while allowing structural/programming
errors to remain visible.

Tests:

- Known percentile thresholds and proof that the excluded border does not
  influence them.
- Constant-image rescale behavior.
- CoG for a delta, symmetric box, off-center Gaussian, zero-mass image, and a
  case that catches incorrect parenthesization of the spread formula.
- Filtering to `is_used=1`, resumability, and completion with null diagnostics.

## 7. Implement external geometry stages

### OPUS

Add `src/voyager_flyby/stages/opus.py` with separate fetch and parse/load
functions:

- Fetch one raw response per metadata product, skipping files already present
  and using temporary-file plus atomic-replace writes.
- During implementation, inspect a real response from the current OPUS API,
  confirm the exact field paths for the five curated values, and record the
  confirmed mapping in code and the notebook.
- Preserve the complete response as canonical JSON in `opus_json`.
- Treat a completion row with a missing raw file as pending.
- Upsert parsed data and per-product completion together.

### Horizons

Add `src/voyager_flyby/stages/horizons.py` with separate fetch and parse/load
functions:

- Derive the padded fetch interval only from non-null image times and fail with
  a useful message if no such times exist.
- Request Voyager 1 vectors relative to the Saturn barycenter at the configured
  cadence, retain the raw text atomically, parse the `$$SOE`/`$$EOE` vector
  block into aware UTC rows, and replace/upsert the loaded time series
  transactionally.
- Use the singleton `('horizons', '')` completion marker.
- Log null-time rows separately from timestamped rows outside loaded coverage,
  including the out-of-range span, without failing the stage.

Add small committed raw-response fixtures and parser/load tests for valid,
nullable, malformed, and no-coverage cases. Add separately marked live API
tests that verify response shape without making exact numeric values brittle.

## 8. Implement the fixed `basic` export

Add `src/voyager_flyby/export.py` to:

- Accept only the named `basic` recipe and optional annotation.
- Create a unique UTC-second output directory and refuse accidental collision
  rather than overwrite an existing run.
- Query used images joined to normalization thresholds, apply the half-open
  wide-angle date window, warn/skip unknown instruments, and sort by
  `(image_time, product_id)`.
- Apply stored normalization safely, make RGB 2000×2000 canvases, paste the
  source at the fixed center, optionally draw the three configured annotation
  lines, and write five-digit PNG frame names.
- Invoke `ffmpeg` as an argument list with the configured frame rate/arguments,
  check its return status, and produce `video.mp4`.

Tests will isolate selection/order/camera switching, pixel rescaling/pasting,
annotation content, output naming, empty input, unknown instruments, equal
thresholds, and the exact mocked `ffmpeg` command. No test will require an
installed encoder.

## 9. Add stage diagnostics

Create:

- `src/analysis/notebook_ingest.py`
- `src/analysis/notebook_qc.py`
- `src/analysis/notebook_opus.py`
- `src/analysis/notebook_horizons.py`
- `src/analysis/notebook_normalize.py`
- `src/analysis/notebook_cog.py`

Each notebook will implement every chart/table/grid listed in `build.md`, read
the shared configured database/cache paths, show an actionable empty-state
message, and avoid mutating pipeline data. Common thumbnail loading/rescaling
may live in a small `src/analysis` helper to keep notebook code readable.

For the ingest shape report, extract the PDS `LINES`/`LINE_SAMPLES` values from
the preserved raw `pvl_json`. For QC, report overlapping exclusion reasons
rather than forcing each row into only one bucket. For CoG, overlay coordinates
using the documented row/column convention.

Verification:

- `uv run marimo check --strict` on all six notebook files.
- Import each notebook in an isolated test configuration with an empty
  temporary database to catch import-time failures.

## 10. Wire the Invoke interface

Add `tasks.py` entries for all commands in `build.md`:

- Stage tasks: `ingest`, `qc`, `opus`, `horizons`, `normalize`, `cog`.
- Orchestration: `run-all`, preserving one topological serial order.
- Operations: `mark-dirty`, `status`, and `export --name basic [--annotate]`.
- Diagnostics: the six `notebook-*` launchers.

Use explicit Invoke task dependencies so running any downstream task first
runs its prerequisites; resumability makes repeated dependency calls cheap.
`export` depends on normalization, and each notebook depends on its
corresponding data-producing stage. Keep OPUS and Horizons in `run-all` even
though CoG does not consume them in this turn, because they are declared
turn-2 pipeline stages.

Tests will use Invoke's programmatic runner or subprocess calls against
temporary configuration to verify command registration, argument validation,
dependency order, serial execution, status output, and dirty cascades.

## 11. Final verification and acceptance

Run the complete local gate and fix all failures:

1. `uv sync`
2. `uv run ruff check .`
3. `uv run ruff format --check .`
4. `uv run pytest`
5. the configured coverage run and report
6. `uv run marimo check --strict` for all diagnostic notebooks
7. `uv run inv --list`
8. `pre-commit run --all-files`

Then run a command-level smoke pipeline against the mini-volume fixture in a
temporary workspace: ingest → QC → normalize → CoG → status → dirty one
product with cascade → rerun → basic export with mocked or available ffmpeg.
Confirm database types, table/state counts, pickle shapes/dtypes, PNG names and
dimensions, and idempotent second runs.

The 34 GB real-data ingest and thousands of live OPUS requests are operational
runs, not part of the default automated gate. After the code gate passes, run
real-data validation deliberately:

1. Run `inv ingest`, `inv qc`, `inv normalize`, and `inv cog`; compare ingest
   shape counts and QC exclusions with the known anomalies in `build.md`.
2. Open the four corresponding notebooks and visually check timelines,
   thumbnails, normalization, and CoG diagnostics.
3. Run Horizons and its notebook, confirming timestamp coverage.
4. Run OPUS in a restartable session, inspect API failures/coverage, and open
   its notebook.
5. Produce one annotated `basic` export, verify frame ordering/camera switch,
   and play the resulting video.

Do not commit any changes; hand the completed worktree and verification results
back to the user.
