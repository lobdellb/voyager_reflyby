# Turn 2 Plan: Build the Resumable Voyager Flyby Pipeline

## Goal and starting point

Build the pipeline described in `turns/2/build.md` from a clean repository: ingest
Voyager ISS GEOMED products, apply QC, collect external geometry, compute histogram
and center-of-gravity diagnostics, expose every operation through Invoke, provide a
basic source-centered video export, and add one Marimo diagnostic notebook per
stage.

The current checkout contains the source archives and curated bad-image input, but
does not contain `pyproject.toml`, `tasks.py`, `src/`, or `tests/`. This is therefore
a new implementation rather than an adaptation of the retired pipeline. Nothing
under `retired/` will be read or reused.

## Implementation principles

- Keep stage orchestration in `pipeline.py`, persistence in `db.py`, format parsing
  in `io/`, and stage-specific behavior in `stages/`.
- Use `product_id` as the only per-image identity after label parsing. Do not carry
  archive member paths into downstream table contracts.
- Make all SQL writes parameterized and transactional. Enable foreign keys, return
  `sqlite3.Row` objects, and register UTC-aware timestamp adapters/converters on
  every connection.
- Treat files and SQLite as a coordinated but non-atomic pair: write files through
  a temporary path and atomic rename, then record completion in the same database
  transaction as the corresponding data row. A file without a completion row is
  harmless and will be replaced; a completion row without its required file is
  treated as pending.
- Keep execution serial both within and across stages. Invoke dependencies and the
  stage registry will define one canonical dependency graph.
- Keep network fetching separate from parsing/loading so committed response
  fixtures can exercise all parsing without network access.
- Do not add schema migration machinery. Each stage owns idempotent `CREATE TABLE
  IF NOT EXISTS` statements; incompatible schema changes require dropping tables.

## Build sequence

### 1. Scaffold the Python project and runtime configuration

- Add `pyproject.toml` for Python 3.12 with the package rooted at `src/`.
- Add runtime dependencies for arrays, image export, HTTP access, structured PVL
  parsing, Invoke, and Marimo diagnostics, plus development dependencies for
  pytest, coverage, Ruff, and pre-commit.
- Configure Ruff, pytest, the `integration` marker, and default test discovery.
  Network integration tests will not run in the ordinary suite.
- Add `.pre-commit-config.yaml` matching the repository policy: Ruff, full pytest,
  coverage, and standard file/JSON/YAML sanity hooks.
- Create the package/module layout from the specification, including `__init__.py`
  files and `src/analysis/`.
- Add every starter setting from `build.md` to `src/voyager_flyby/config.py`, using
  `pathlib.Path` values rooted consistently at the repository working directory.
  Keep all later tunables in this module.

### 2. Implement the database and pipeline foundation

- In `db.py`, implement connection creation, UTC-aware `datetime` round-tripping,
  common transaction handling, and creation of `pipeline_state`.
- Add small helpers to query completed IDs, mark completion, remove completion
  rows, and calculate per-stage done/pending counts without embedding stage
  algorithms in the database layer.
- Define a `Stage` contract and registry in `pipeline.py` containing the six fixed
  stage names and their dependencies. Validate the graph at import time and expose
  deterministic topological and transitive-dependent traversal.
- Implement serial stage execution: initialize its schema, compute its current
  input IDs, subtract valid completed IDs, process pending work, and record state
  only after a successful output write.
- Implement dirtying for one product or an entire stage, with optional downstream
  cascade. Product-scoped cascade removes that product from per-product stages and
  the empty-string row from any affected stage-scoped stage.
- Implement status reporting using each stage's actual input-set definition so
  `done` and `pending` reflect QC filters and missing required artifacts rather
  than raw `pipeline_state` counts alone.
- Unit-test timestamp fidelity, graph validation/order, repeat-run skipping,
  missing-artifact recovery, product/all dirtying, cascade behavior, and the
  stage-scoped Horizons sentinel.

### 3. Implement and test the PDS readers

- In `io/pvl.py`, wrap a real PVL parser behind a small API that accepts label
  bytes/text and returns a JSON-serializable mapping. Normalize PVL scalar types
  without losing the original keys needed for `pvl_json`.
- Parse required ingest fields explicitly, including UTC `IMAGE_TIME` and exposure
  duration in seconds, and raise contextual errors naming the archive member and
  missing/invalid field.
- In `io/vicar.py`, parse the VICAR system label and decode image records using its
  declared dimensions, sample format, byte order, record size, binary prefix, and
  binary-header metadata. Reject unsupported encodings rather than guessing.
- Derive tiny PVL and VICAR fixtures from representative source formats, then add
  parser tests for valid data, malformed labels, unsupported VICAR formats,
  endianness, dimensions, and dtype conversion.

### 4. Build the ingest stage and mini-volume fixture

- Create the `image_metadata` schema exactly as specified, with nullable QC
  columns and `TIMESTAMP` for `image_time`.
- Discover `.tar.gz` archives in stable path order and stream members with
  `tarfile`; never unpack full archives to disk.
- First pass: parse `.LBL` members, accept only the two configured ISS instruments
  and products whose base name ends in `_GEOMED`, validate required metadata, and
  build a product-to-label/member index. Reject conflicting duplicate product IDs.
- Second pass: match each accepted product to exactly one `.IMG`, decode it, cast
  to `float32`, enforce `(1000, 1000)`, pickle with protocol 5 through an atomic
  temporary file, upsert metadata, and record ingest completion.
- Skip a completed product only when both its state row and pickle exist. Missing
  images, duplicate matches, corrupt archives, parse failures, and unexpected
  image properties fail the run with archive/member context; completed products
  from earlier transactions remain resumable.
- Add a deterministic, highly compressible `tests/fixtures/mini_volume.tar.gz`
  containing 2-3 valid 1000x1000 GEOMED products, a non-ISS product, and a
  non-GEOMED ISS product. Keep its fixture builder in the test support code so the
  archive can be reproduced and reviewed without checking in large raw arrays.
- Test metadata fidelity, filtering, pickle shape/dtype/protocol compatibility,
  rerun skipping, and recovery when a completed pickle is removed.

### 5. Build QC, normalization, and center-of-gravity stages

- QC: validate that the curated JSON is a list of product ID strings, recompute all
  three flags for every metadata row, and upsert QC completion rows in the same
  transaction. Tests will cover the full bad-list/target truth table and dirty
  reruns after the input list changes.
- Normalization: query only `is_used = 1`, load each pickle, compute configured
  percentiles over the border-trimmed ROI, and upsert only `p01`/`p99` plus state.
  Validate that the border leaves a non-empty ROI and percentile values are finite.
- CoG: independently compute its local percentile stretch over the same ROI, then
  calculate centroid, weighted RMS spread, and edge distance over the full frame.
  Insert a row of NULL diagnostics when the image cannot be read, the thresholds
  are non-finite/degenerate, or total mass is zero, and still mark that product as
  processed as required by the specification.
- Share only low-level image loading and ROI validation helpers; do not make CoG
  depend on `histogram_norm`.
- Test normalization against known percentile data and CoG against a delta, a
  uniform box, an off-center Gaussian, a zero image, and a degenerate constant
  image. Assert row/column orientation and the exact spread formula.

### 6. Build OPUS fetch and parse/load

- Implement a small OPUS client in `stages/opus.py` with explicit timeout,
  response-status validation, and atomic raw JSON writes per product.
- During implementation, fetch or inspect one real response to confirm the query
  identifier and exact field names. Keep the mapping localized and preserve the
  entire response in `opus_json`.
- Split the runner into `fetch` (skip an existing raw file) and `parse/load` (read,
  validate, map nullable numeric fields, upsert geometry, mark complete).
- Make a state row invalid when its raw response is absent, even if the parsed DB
  row remains.
- Add raw response fixtures for normal, missing/`N/A`, malformed, and no-result
  cases. Mock HTTP in ordinary tests; put the one live request behind the excluded
  `integration` marker.

### 7. Build Horizons fetch, parse/load, and interpolation

- Derive the padded UTC range from min/max image times and issue a Voyager 1 vector
  request relative to the Saturn barycenter at the configured cadence. Validate
  the HTTP response and atomically save `data/external/horizons/state.txt`.
- Parse only the Horizons vector table between its data sentinels, converting all
  times to aware UTC datetimes and all six position/velocity components to floats.
- On load, replace `horizons_state` contents transactionally so a changed raw file
  cannot leave stale time rows, then record `('horizons', '')`.
- Run the non-fatal coverage query after loading and log both the count and range
  of image timestamps outside vector coverage.
- Implement `horizons_state_at(t)` with exact-hit handling and linear interpolation
  between adjacent rows. Return `(None, reason)` for an empty table, a naive input,
  or an out-of-range time.
- Test raw parsing, stage-scoped resumability, table replacement, coverage logging,
  exact/between/out-of-range interpolation, and a mocked fetch. Keep the real JPL
  request in an excluded integration test.

### 8. Implement the fixed `basic` export recipe

- Query the metadata/normalization join, apply the half-open camera switch window,
  warn and skip unknown instruments, and sort by `(image_time, product_id)`.
- Create the UTC timestamped output tree, rescale each source image from its stored
  thresholds, paste it source-centered into a black grayscale canvas, convert to
  Pillow RGB, optionally annotate the three specified lines, and write five-digit
  PNG frame names.
- Treat degenerate stored thresholds as an explicit export error with the product
  ID rather than emitting invalid arithmetic. Resolve the configured font once and
  fail with a useful message if annotation was requested but it is unavailable.
- Invoke `ffmpeg` as an argument list with `check=True`, using the configured frame
  rate and codec arguments. Fail before invoking it when the recipe produces zero
  frames.
- Test camera boundary dates, stable tie ordering, canvas placement/pixel values,
  RGB output, annotation text, output naming, unknown instruments, and the exact
  mocked ffmpeg command. Export remains outside `pipeline_state`.

### 9. Add Invoke entry points and diagnostic notebooks

- Add `tasks.py` entries for every command in `build.md`. Stage tasks will declare
  and run their upstream Invoke prerequisites; `run-all` will use those same tasks
  in graph order rather than maintaining a second dependency list.
- Make `mark-dirty`, `status`, and `export` thin adapters over package APIs with
  validated stage/recipe names and useful console output.
- Add one valid Marimo application per stage under `src/analysis/`, implementing
  every table, timeline, distribution, trajectory, thumbnail, and overlay listed
  in the specification. Keep notebook queries read-only and reuse package image
  loading/rescaling helpers where appropriate.
- Add one explicit `notebook-<stage>` task per notebook, each launching Marimo
  through `uv run`/the active environment with its file path.
- Test task collection and dependency declarations without launching notebooks;
  compile/import every notebook in the normal test suite.

### 10. End-to-end verification and documentation

- Add an isolated end-to-end test using temporary config paths and the generated
  mini volume: ingest -> QC -> normalize -> CoG -> basic frame generation, with
  OPUS/Horizons HTTP and ffmpeg mocked at their boundaries.
- Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`, and
  `uv run pytest --cov`. Fix all failures rather than weakening checks.
- Run `uv run inv --list` and task-level smoke tests for `status`, `mark-dirty`, and
  notebook command construction.
- Run the pre-commit suite over all files as the final local gate.
- Do not run the full 33 GB ingest or live network integration tests as part of the
  ordinary verification pass. Report those as explicit operator-run validation
  steps, along with the `ffmpeg` system prerequisite.
- Update `README.md` with setup, task inventory, fixed stage graph, dirty/recovery
  semantics, external-service behavior, and the commands for ordinary versus live
  integration verification.

## Edge-case policies to preserve during implementation

- `p99 <= p01` is invalid for display scaling. CoG records NULL diagnostics for
  that product; export fails with context. The normalization stage may store equal
  finite thresholds because its contract is to preserve the measured values.
- A CoG image-load failure is intentionally converted to NULL diagnostics and a
  completed state row, matching `build.md`; other stages fail on missing/corrupt
  required image data unless their section explicitly says otherwise.
- Dirtying changes only `pipeline_state`. It does not delete output rows or raw
  external files; rerunning overwrites table rows, while fetch remains idempotent
  by raw-file presence.
- The OPUS stage includes every ingested image, whereas QC, normalization, CoG,
  and export use their explicitly stated filters. Horizons remains one
  stage-scoped operation based on the complete ingested time range.
- All logs and exceptions identify stage and product ID, plus archive/member or
  external path where relevant, so a failed serial run is diagnosable.

## Completion criteria

The turn is complete when all specified files, schemas, stage/task entry points,
notebooks, export behavior, and tests exist; the non-integration suite and
pre-commit pass; reruns skip valid completed work; dirty/cascade behavior is proven
by tests; and no code or state from the retired implementation has been restored.
