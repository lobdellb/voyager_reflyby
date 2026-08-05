# Turn 2 Execution Plan

## Outcome

Build the first complete, traceable Voyager flyby pipeline from the current
greenfield repository: ingest GEOMED ISS products, classify usable Saturn
frames, collect OPUS and Horizons geometry, compute normalization and
center-of-gravity diagnostics, export the fixed `basic` timelapse recipe, and
provide one Marimo diagnostic notebook per tracked stage.

The implementation will preserve the stage boundaries in `build.md`: stages
run serially, declare dependencies, use SQLite tables and `pipeline_state` for
resumability, and leave scientific or aesthetic judgments to QC rather than
ingest. No work from the explicit non-goals will be introduced.

## Implementation decisions to settle at the boundaries

These details are necessary to turn the specification into robust code:

1. **Canonical product IDs.** PVL `PRODUCT_ID` values are the extensionless
   database key. The current `saturn_bad_images.json` entries end in `.IMG`, so
   canonicalize curated entries by stripping a terminal `.IMG`, reject invalid
   or duplicate canonical entries, and test this behavior. Keep filenames and
   database keys distinct everywhere else.
2. **Raw versus normalized PVL values.** Preserve a JSON-serializable mapping of
   the label's original values for `pvl_json`, while typed field access applies
   unknown-sentinel normalization. This allows an extracted value to become SQL
   `NULL` without losing the original `"UNK"` text.
3. **Filesystem/SQLite durability.** A pickle and a SQLite transaction cannot
   be literally atomic together. Write the pickle to a sibling temporary file,
   atomically rename it into place, then commit the metadata and state row in
   one SQLite transaction. A crash can leave an unreferenced pickle, but cannot
   mark a missing pickle complete; reruns overwrite the orphan safely.
4. **Degenerate brightness ranges.** Store equal percentile thresholds as
   measured. Centralize rescaling so `p99 <= p01` produces a black image instead
   of NaNs. CoG records NULL diagnostics for that zero-mass case. Cover both in
   tests.
5. **UTC rendering.** Store and retrieve aware UTC `datetime` values. Annotation
   text will use one valid UTC designator (`...Z`), avoiding `+00:00Z`.
6. **External schemas.** During implementation, capture one real OPUS response
   and one real Horizons vector response, verify the field mapping/endpoints,
   then commit only small sanitized response fixtures. Network tests remain
   integration-only.

## Phase 1: Bootstrap the package and development workflow

Create the project structure and dependency metadata before implementing
pipeline behavior.

- Add `pyproject.toml` for Python 3.12 with a `src` package layout. Include the
  runtime libraries needed for arrays, images, HTTP access, plotting/notebooks,
  and task execution, plus development dependencies for pytest, coverage,
  Ruff, and pre-commit.
- Generate and check the `uv.lock` through `uv`; configure Ruff, pytest markers
  (including `integration`), and coverage in `pyproject.toml`.
- Add `.pre-commit-config.yaml` with Ruff, the full non-integration pytest suite,
  coverage enforcement/reporting, and standard repository sanity hooks.
- Create `src/voyager_flyby/__init__.py`, `src/voyager_flyby/stages/`,
  `src/voyager_flyby/io/`, `src/analysis/`, `tests/`, and
  `tests/fixtures/`.
- Add the runtime paths from the specification to `.gitignore` without hiding
  `data/inputs/` or test fixtures.
- Add a minimal README describing setup via `uv`, the serial stage workflow,
  the cache/external/output locations, and the main `invoke` commands.
- Start `tasks.py` with verification tasks (`test`, `coverage`, `lint`, and
  `check`) so later feature tasks can declare them consistently.

Verification:

- `uv sync` creates a usable Python 3.12 environment.
- `uv run python -c "import voyager_flyby"`, `uv run ruff check .`, and an empty
  `uv run pytest` invocation succeed before feature work begins.

## Phase 2: Configuration, database primitives, and stage orchestration

Implement the shared foundation first so every stage uses one definition of
paths, timestamps, completion, dependency order, and dirtying.

### Configuration

- Add `src/voyager_flyby/config.py` with every path and tunable listed in
  `build.md`, including camera names, sentinel values, required PVL fields,
  expected shape, normalization settings, Horizons query settings, and export
  settings.
- Represent configured paths as `pathlib.Path` values rooted consistently at
  the repository working directory; keep values easily overrideable in tests.
- Add startup validation for coupled invariants such as
  `EXPORT_SOURCE_SIZE == INGEST_EXPECTED_SHAPE` and sensible percentile/margin
  values.

### Database layer

- Add `src/voyager_flyby/db.py` with a connection factory for
  `data/cache/voyager_cache.sqlite`, parent-directory creation, foreign keys,
  custom aware-UTC datetime adapters/converters, row access, and transaction
  helpers.
- Create `pipeline_state` exactly once through shared schema setup.
- Add helpers to list completed IDs, mark a product or stage complete, delete
  completion rows, count completion against a supplied input set, and query the
  surrounding Horizons rows.
- Implement `horizons_state_at(t)` as linear interpolation over the two nearest
  samples, including exact-sample, empty-table, single-sided, and out-of-range
  reason strings.

### Pipeline layer

- Add `src/voyager_flyby/pipeline.py` with the fixed stage registry and
  dependency graph:
  `ingest`; `qc -> ingest`; `opus -> ingest`; `horizons -> ingest`;
  `normalize -> ingest,qc`; `cog -> ingest,qc`.
- Define a small stage protocol/base class for schema setup, input discovery,
  pending-work calculation, execution, and status reporting. Keep stage runs
  serial; do not introduce executors or worker pools.
- Make pending calculation stage-specific and allow a stage to override the
  ordinary state-row test for required disk artifacts (ingest pickle and OPUS
  raw response).
- Implement dirtying by deleting state rows only. Support one product or all
  products and a deterministic transitive cascade. Reject a product argument
  for stage-scoped Horizons.
- Implement status as done/pending counts over each stage's current input set,
  with Horizons reported as one stage-scoped unit.

Tests:

- Timestamp round trips preserve aware UTC datetimes.
- A fake per-product stage runs once, skips its second run, reruns only a dirty
  product, and cascades only to transitive dependents.
- Missing required disk artifacts make otherwise completed products pending.
- The dependency graph rejects unknown stages and cycles.
- Horizons interpolation covers exact, between-row, and out-of-range cases.

## Phase 3: PVL and VICAR parsing

Implement and test the archive-format boundary independently of ingest.

### PVL

- Add `src/voyager_flyby/io/pvl.py` to parse streamed label bytes/text into a
  full raw mapping plus normalized field access.
- Normalize only exact, case-insensitive sentinel matches after quote and
  whitespace removal. Missing fields also return `None`; strings merely
  containing a sentinel substring remain unchanged.
- Add typed converters for UTC image timestamps and numeric exposure duration.
  A malformed non-sentinel typed value remains a structural parse error.
- Keep the full raw mapping JSON serializable so `pvl_json` preserves fields not
  promoted to columns and preserves original sentinel values.

### VICAR

- Add `src/voyager_flyby/io/vicar.py` to read the embedded VICAR header,
  validate `LBLSIZE`, `RECSIZE`, `NL`, and `NS`, derive the binary data offset
  and record layout from that header, decode the image, and return a contiguous
  `float32` NumPy array.
- Never size the read from the companion PDS label. Reject unreadable headers,
  unsupported sample encodings, inconsistent record geometry, and files
  truncated relative to the VICAR header.
- Keep the decoder path usable for both tar member streams and local fixture
  files without extracting an entire archive.

Fixtures and tests:

- Add tiny PVL fixtures for quoted/bare/mixed-case sentinels, absent values,
  substring non-matches, valid timestamps/exposures, and missing required
  fields.
- Add generated, highly compressible VICAR fixtures with truthful dimensions,
  a companion PDS label that falsely claims 1000x1000 for an 800x800 image, and
  a truncated payload.
- Assert that VICAR header dimensions and offsets win and every successful
  result is `float32`.

## Phase 4: Ingest

Add `src/voyager_flyby/stages/ingest.py` and its schema.

- Discover `.tar.gz` files deterministically beneath `SOURCE_FILES_DIR`.
- Stream each archive twice without unpacking it:
  1. Inspect only `.LBL` members beneath a `DATA/` subtree. Ignore `BROWSE/`,
     non-GEOMED basenames, and labels whose instrument is absent or not one of
     the two ISS cameras. Parse accepted labels, require non-sentinel
     `PRODUCT_ID` and `INSTRUMENT_NAME`, validate IDs are unique and safe as
     filenames, and retain the archive/member association needed for pass 2.
  2. Match each accepted product to its `.IMG` member, decode it from its VICAR
     header, cast/assert `float32`, and record its actual dimensions.
- Create `image_metadata` with all PVL, decoded-shape, and nullable QC columns
  specified in `build.md`.
- For each successfully decoded product, atomically write protocol-5 pickle,
  then upsert metadata and insert its ingest state row in one DB transaction.
  Stop the stage on a corrupt archive, required-field failure, missing/multiple
  image member, undecodable/truncated VICAR data, duplicate conflicting product,
  or post-cast dtype failure.
- Do not reject nullable unknowns, label/header shape disagreement, or any
  successfully decoded unexpected shape.
- On rerun, skip complete products with present pickles. A missing pickle makes
  the product pending even when its state row remains. Mark-dirty forces a
  re-decode regardless of an existing pickle.
- Log archive/product progress and harmless label/header disagreement at an
  appropriate level without adding an error column.

Tests:

- Build `tests/fixtures/mini_volume.tar.gz` from deterministic fixture inputs,
  keeping it small enough for repository hooks. Include full-size GEOMED ISS
  products, a non-ISS label, a BROWSE preview, an unknown-time dark frame, and
  an 800x800 product whose PDS label claims 1000x1000.
- Assert filtering, raw sentinel preservation, SQL NULL time, actual shape
  columns, pickle shapes/dtypes, state rows, rerun skipping, and missing-pickle
  recovery.
- Assert missing required fields and payload truncation stop the stage.

## Phase 5: Quality control

Add `src/voyager_flyby/stages/qc.py`.

- Load and canonicalize `SATURN_BAD_IMAGES_JSON` once per run, validating it is
  a JSON list of unique product identifiers.
- For every metadata row, set all five QC columns in one update using the exact
  predicates from `build.md`: hand flag, strict Saturn target, non-NULL time,
  exact decoded shape, and their conjunction in `is_used`.
- Process the whole table whenever the stage has any pending/dirty work, but
  write one QC state row per metadata product in the same transaction as its
  updated flags. Repeated full-table calculation is acceptable; state remains
  per product for cascade/status semantics.
- Treat `is_used = 1` as the downstream shape/time contract; downstream stages
  do not duplicate these checks.

Tests:

- Cover each individual predicate, NULL target, NULL time, off-shape rows,
  hand-list canonicalization, overlapping exclusion reasons, and the complete
  truth table.
- Explicitly cover an otherwise-valid 800x800 Saturn row and an otherwise-valid
  untimed full-size Saturn row; both must be unused.

## Phase 6: External geometry stages

### OPUS

- Add `src/voyager_flyby/stages/opus.py` and create `opus_geometry` with the
  curated columns and complete response JSON.
- For every metadata product, fetch its OPUS response only when the raw JSON is
  absent. Use bounded request timeouts, clear HTTP/API errors, and atomic raw
  file writes.
- Parse raw files independently from fetching, verify the exact live field
  names, tolerate nullable optional geometry values, upsert one row, and commit
  the OPUS state row transactionally.
- If state says complete but raw JSON is absent, fetch and parse again. If the
  stage is dirty but raw JSON remains, skip the network and parse it again.

### Horizons

- Add `src/voyager_flyby/stages/horizons.py` and create time-keyed
  `horizons_state`.
- Derive the query window from non-NULL image times plus configured padding.
  Fail clearly if no dated images exist.
- Fetch the configured Voyager/Saturn-barycenter vector table at the configured
  cadence only when `state.txt` is absent, using bounded requests and an atomic
  raw write.
- Parse and replace/upsert vector rows transactionally, then insert the sole
  `('horizons', '')` state row.
- After loading, separately report NULL metadata times and dated images outside
  vector coverage. Log out-of-range min/max spans without failing.
- Dirtying reruns parsing from a present raw file; changing query parameters
  requires the operator to remove/refetch the raw file or otherwise explicitly
  refresh it, consistent with file-presence idempotency.

Tests:

- Commit small sanitized OPUS and Horizons raw-response fixtures and test every
  curated field, timestamps, malformed/empty responses, upserts, and coverage
  accounting.
- Mock HTTP for retry-free unit tests. Add explicitly marked live integration
  tests for each service and exclude them from normal pre-commit execution.

## Phase 7: Derived image diagnostics

### Histogram normalization

- Add `src/voyager_flyby/stages/normalize.py` and create
  `histogram_norm(product_id, p01, p99)`.
- Select only `is_used = 1`, load each pickle, compute the configured
  percentiles on the border-excluded ROI, and transactionally upsert thresholds
  plus the stage state row.
- Add a shared rescaling helper used by notebooks, CoG where appropriate, and
  export so clipping, zero-range handling, and uint8 conversion are consistent.
- Do not write normalized image caches.

### Center of gravity

- Add `src/voyager_flyby/stages/cog.py` and create `image_cog` with the four raw
  diagnostic columns.
- Select only `is_used = 1`; independently calculate local percentiles on the
  configured ROI, rescale the full frame, and calculate intensity-weighted row,
  column, RMS radial spread, and minimum edge distance exactly as specified.
- Insert NULL diagnostics and continue when image loading fails or the scaled
  mass is zero/non-finite; still record the product's stage completion so one
  permanently unusable product does not loop forever.
- Keep the computation independent of `histogram_norm` and do not derive a
  confidence score.

Tests:

- Test normalization against a constructed image with known ROI percentiles,
  border exclusion, clipping, and a flat-image range.
- Test CoG using a delta, centered and off-center uniform boxes, an off-center
  Gaussian, edge-distance arithmetic, zero mass, and load failure.
- Assert both stages ignore unused rows and respect per-product resumability.

## Phase 8: Basic export

Add `src/voyager_flyby/export.py` with a recipe registry containing only
`basic`.

- Query used metadata joined to normalization thresholds, apply the half-open
  camera date window, warn/skip unexpected instruments, and sort by UTC time
  then product ID.
- Create `output/export_basic_{UTC yyyyMMdd_hhmmss}/images/`; fail rather than
  collide if two invocations somehow resolve to the same path.
- Rescale via the shared helper, paste each 1000x1000 grayscale source into the
  center of a 2000x2000 black RGB canvas, optionally draw the exact three-line
  annotation, and save five-digit sequential PNGs.
- Locate the configured font with a clear fallback/error policy that is tested;
  do not silently change annotation geometry.
- Invoke `ffmpeg` as an argument list with `check=True`, the configured frame
  rate/codec arguments, and the numbered input pattern. Surface missing ffmpeg
  and encoding failures clearly.
- Export remains untracked and always creates a new run; it does not use
  `pipeline_state` or CoG centering.

Tests:

- Exercise camera boundary dates, deterministic tie ordering, unexpected
  instruments, pixel placement, clipping/uint8 conversion, annotations, output
  naming, and recipe validation.
- Mock the ffmpeg subprocess in unit tests and add a small optional integration
  test for actual MP4 creation when ffmpeg is installed.

## Phase 9: Invoke task graph and operator commands

Complete `tasks.py` only after the Python APIs are stable.

- Add `ingest`, `qc`, `opus`, `horizons`, `normalize`, and `cog` tasks. Each task
  declares and invokes its upstream tasks; dependencies remain serial.
- Add `run-all` with a deterministic topological sequence. Shared dependencies
  may be invoked more than once because resumability makes repeats no-ops.
- Add `export --name=basic --annotate` with normalization/QC/ingest declared as
  prerequisites.
- Add `mark-dirty <stage> --product=<pid> --cascade` with argument validation and
  human-readable affected-stage/row counts.
- Add `status` with per-stage done/pending totals and an indication when required
  on-disk artifacts invalidate nominal completion.
- Keep every task callable as `uv run inv ...` and test task bodies separately
  from Invoke's thin argument adapters.

## Phase 10: Diagnostic Marimo notebooks

Create one importable Marimo application per stage:

- `src/analysis/notebook_ingest.py`: target/filter/instrument counts, NULL
  counts, decoded shape and label-vs-data disagreement table, daily timeline,
  random thumbnails, and closest-approach thumbnails.
- `src/analysis/notebook_qc.py`: individual and overlapping exclusion counts,
  used/unused daily timeline, and reason-labelled excluded thumbnails.
- `src/analysis/notebook_opus.py`: example record, geometry distributions, and
  metadata/OPUS join coverage.
- `src/analysis/notebook_horizons.py`: 3-D Saturn-centered trajectory, log-scale
  distance, speed magnitude, and image-time coverage overlay.
- `src/analysis/notebook_normalize.py`: p99 and dynamic-range timelines plus raw
  and rescaled comparisons.
- `src/analysis/notebook_cog.py`: centroid scatter, centroid/spread/edge
  timelines, and sampled thumbnails with centroid overlays.

For each notebook:

- Put reusable queries and image helpers in ordinary package modules where they
  can be unit-tested; keep notebook cells focused on exploration and display.
- Handle an empty or partially populated database with an explanatory panel
  instead of a traceback.
- Use deterministic random seeds/sampling where applicable.
- Add a dedicated `notebook-<stage>` Invoke task that declares the stage task as
  its prerequisite and launches `marimo edit` for the exact file.
- Add smoke tests that import each notebook and exercise its non-UI data helper
  functions against a temporary database.

## Phase 11: End-to-end verification and handoff

Verify incrementally, then run the complete repository checks.

1. Run focused tests after each phase with `uv run pytest <relevant tests>`.
2. Run `uv run ruff format .` and `uv run ruff check .`.
3. Run the full non-network suite with `uv run pytest` and the configured
   coverage command.
4. Run `uv run pre-commit run --all-files` and fix all failures.
5. In a temporary cache/external/output root, run the mini-volume path through
   `ingest -> qc -> normalize -> cog`, inspect status, exercise dirtying with
   and without cascade, and generate a mocked or short real basic export.
6. If network access is available, run the OPUS and Horizons integration tests
   once and record any live-schema mapping discovered in the corresponding
   diagnostic notebook/module comments.
7. Perform an opt-in smoke run against one real source archive before attempting
   all 22 volumes. Verify counts, sentinel handling, the known 800x800 product
   behavior when its volume is reached, raw-cache reuse, and restart behavior.
   Do not make a 34 GB full ingest part of the normal test suite.
8. Review `git diff` for accidental cache/output files and for any changes under
   read-only `source_files/`. Do not commit.

## Completion criteria

Turn 2 is complete when:

- Every command listed in `build.md` exists and declares/runs its dependencies.
- All six tracked stages create the specified tables/columns, process the
  correct input set, and obey per-product or stage-scoped resumability.
- Unknown nullable PVL values and unexpected decoded shapes survive ingest as
  data; QC independently records why each frame is or is not usable.
- Missing pickles and OPUS raw files override completion state as specified.
- Dirtying and transitive cascading are covered by tests and visible in status.
- OPUS/Horizons parsing is fixture-tested, with live fetches isolated behind the
  integration marker.
- Normalization, CoG math, camera selection, source-centered export, and ffmpeg
  invocation are deterministic and tested.
- Each stage has a functioning, empty-state-safe Marimo diagnostic notebook and
  its own Invoke launcher.
- Ruff, the full default pytest suite, coverage, and all pre-commit hooks pass.
- No prohibited non-goals, parallel execution, schema migration machinery,
  generated caches, source mutations, or commits have been introduced.
