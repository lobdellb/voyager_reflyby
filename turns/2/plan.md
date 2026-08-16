# Turn 2 Execution Plan

## Outcome

Build a Python 3.12 pipeline that ingests the Voyager ISS GEOMED products,
records source facts without making usability judgments, applies explicit QC,
loads external geometry, computes normalization and center-of-gravity
diagnostics, and exports the fixed `basic` timelapse recipe. Every tracked stage
will be sequential, resumable, inspectable through SQLite, dirty-able at
product granularity, covered by tests, and paired with a Marimo diagnostic
notebook.

This is a greenfield implementation. The repository currently contains the raw
source-volume link and the curated bad-image input, but no `pyproject.toml`,
Python package, `tasks.py`, or tests.

## Ground rules

- Do not read or modify `retired/`.
- Do not use material from any turn other than `turns/2/`.
- Do not commit.
- Run Python tooling through `uv`.
- Keep runtime tunables in `src/voyager_flyby/config.py`.
- Do not add work from the non-goals in `build.md`.
- Never parallelize stages or products.
- Add Invoke tasks as functionality is introduced, with their dependencies
  declared through Invoke.

## Implementation sequence

### 1. Bootstrap the project and its quality gates

Create:

- `pyproject.toml` for a `src/`-layout Python 3.12 package.
- `uv.lock`.
- `src/voyager_flyby/__init__.py` and package subdirectories.
- `tests/` and `tests/fixtures/`.
- `.pre-commit-config.yaml`.
- `tasks.py`.

Declare only dependencies used by the implementation: NumPy, Pillow, a PVL
parser, an HTTP client, Invoke, Marimo, and the plotting/dataframe libraries
used by the notebooks. Put pytest, coverage, Ruff, and notebook-checking tools
in the development dependency group.

Replace the overly broad `data/` ignore rule with targeted ignores for derived
state (`data/cache/`, `data/external/`, `output/`, and `scratch/`) so curated
inputs remain naturally trackable. Configure Ruff, pytest, the `integration`
marker, coverage, and the pre-commit hooks described in `AGENTS.md`.

Acceptance:

- `uv sync` succeeds.
- A minimal package import and empty test run succeed.
- `uv run inv --list` can load `tasks.py`.

### 2. Implement configuration, SQLite, and pipeline orchestration

Create `src/voyager_flyby/config.py` with the constants and starter values from
`build.md`, including UTC-aware camera-switch datetimes.

Create `src/voyager_flyby/db.py` with:

- A connection factory using `sqlite3.PARSE_DECLTYPES`.
- Explicit Python 3.12-compatible adapters/converters for UTC-aware
  `datetime` values in `TIMESTAMP` columns.
- `pipeline_state` setup and helpers to query, insert, and delete completion
  records.
- Small transaction helpers needed by stages.
- `horizons_state_at()` with deterministic linear interpolation and clear
  out-of-range reasons.

Create `src/voyager_flyby/pipeline.py` with:

- A fixed registry for `ingest`, `qc`, `opus`, `horizons`, `normalize`, and
  `cog`.
- Each stage's declared `depends_on` tuple and whether its state is per-product
  or stage-scoped.
- Input-ID and completion checks, including stage-specific artifact checks.
- Transitive dependent traversal for dirty cascades.
- Product-aware cascade behavior: preserve a product ID through per-product
  descendants, but map it to `product_id = ''` when invalidating a
  stage-scoped descendant such as `horizons`.
- Status reporting as done/pending counts using each stage's actual input set.
- Validation of unknown stage names and invalid product use for stage-scoped
  stages.

The state row and relational output write will share one SQLite transaction.
For filesystem artifacts, write a temporary file in the destination directory
and atomically replace the destination before committing the state row. A
crash may therefore leave an untracked artifact that is safely overwritten on
retry, but must not leave a committed state row pointing at a missing newly
written artifact. The explicit missing-pickle and missing-OPUS-JSON checks
still override a pre-existing completion row.

Add focused tests for:

- Timestamp round-tripping as aware `datetime` objects.
- A second stage run doing no work.
- Missing-artifact override.
- Product and whole-stage dirtying.
- Cascades through the dependency graph, including the stage-scoped Horizons
  case.
- Status counts.
- Exact and midpoint Horizons interpolation plus both out-of-range edges.

### 3. Implement and test the source parsers

Create `src/voyager_flyby/io/pvl.py`:

- Parse complete PDS3 PVL labels, including nested objects, tuples, quantities,
  quoted values, and multiline values.
- Provide typed field extraction while retaining a JSON-serializable
  representation of the complete parsed label.
- Normalize only exact, case-insensitive sentinel values after trimming quotes
  and whitespace. Do not match sentinel substrings.
- Return `None` for absent nullable fields.
- Parse non-null image times to UTC-aware datetimes and exposure quantities to
  seconds.
- Raise contextual errors for structurally invalid labels and required fields.

Create `src/voyager_flyby/io/vicar.py`:

- Parse the embedded VICAR header from the image bytes.
- Treat the VICAR `LBLSIZE`, `RECSIZE`, `NL`, and `NS` values as authoritative.
- Decode the dataset's signed 16-bit sample format with the header-declared
  byte order and row stride.
- Detect unsupported organizations/formats and data truncated relative to the
  VICAR header.
- Return a two-dimensional `float32` NumPy array without imposing an expected
  shape.

Add tiny committed parser fixtures and tests covering:

- All configured PVL sentinels in bare, quoted, and mixed-case forms.
- Missing keywords and a legitimate value such as `UNKNOWN_MOON`.
- Typed timestamps and unit-bearing exposures.
- A malformed label.
- VICAR decoding and float32 casting.
- An 800x800 VICAR image paired with a PDS label claiming 1000x1000.
- Truncation relative to the VICAR header.

### 4. Build the two-pass ingest stage

Create `src/voyager_flyby/stages/ingest.py` and its table setup.

For each archive, in deterministic filename order:

1. Stream only labels beneath the archive's `DATA/` subtree.
2. Restrict candidates by the label filename ending in `_GEOMED.LBL`.
3. Parse candidates and fail on a missing/sentinel required `PRODUCT_ID` or
   `INSTRUMENT_NAME`.
4. Drop parsed products whose non-null instrument is not one of the two
   configured ISS instruments.
5. Preserve all nullable unknowns as SQL `NULL` and retain the full parsed PVL
   JSON.
6. In the second archive pass, locate and decode the corresponding `.IMG`
   member, record its VICAR-derived dimensions, assert the post-cast dtype, and
   atomically write the protocol-5 pickle.
7. Upsert the final metadata and completion state for each product.

Previously completed products with existing pickles are skipped. A completion
row with no pickle is pending and is rebuilt. Fatal archive, required-label,
or VICAR errors stop the run immediately while retaining products safely
completed by earlier transactions; they are not converted into row-level error
records.

Build the compressed `tests/fixtures/mini_volume.tar.gz` from highly
compressible synthetic image data so it remains small while containing:

- Multiple 1000x1000 GEOMED ISS products.
- A non-ISS product.
- A misleading `BROWSE/` label.
- An ISS product with `IMAGE_TIME = "UNK"`.
- An 800x800 product whose PDS label says 1000x1000.

Test the complete ingest contract, including exact row inclusion, NULL
handling, preservation of `"UNK"` in `pvl_json`, actual dimensions, pickle
shapes/dtypes, resumability, missing-pickle recovery, required-field failure,
and truncated-VICAR failure.

### 5. Build QC and establish the downstream input contract

Create `src/voyager_flyby/stages/qc.py`.

- Set all five QC columns for every `image_metadata` row from the curated list,
  exact Saturn target, non-null time, and actual decoded dimensions.
- Compute `is_used` as the conjunction specified in `build.md`.
- Treat NULL targets as non-Saturn.
- Re-evaluate the whole cheap table whenever the stage is dirtied and upsert a
  state row per metadata row.

Add truth-table tests for every exclusion input and their overlaps. Include the
two important independent cases: an otherwise usable 800x800 Saturn frame and
an otherwise usable untimed Saturn frame must both be excluded.

After this phase, downstream image-processing code may rely on `is_used = 1`
to guarantee a timestamp and an exact 1000x1000 image without repeating the
checks.

### 6. Build OPUS fetch and parse/load

Create `src/voyager_flyby/stages/opus.py`.

- Separate HTTP fetch from parse/load so committed response fixtures exercise
  parsing without a network.
- Query every ingested metadata product, not only `is_used` products.
- Skip an HTTP request when the raw product JSON exists.
- Atomically store each raw response.
- Verify the real API's identifier and field names during implementation,
  isolate any PVL-product-to-OPUS-identifier conversion at the request
  boundary, and document the verified mapping in `notebook-opus`.
- Upsert the curated nullable numeric fields and the complete response JSON.
- Commit a state row with the table write.
- Fail clearly on transport errors or structurally unusable responses rather
  than marking the product complete.

Commit a representative raw response fixture and test field mapping, nullable
fields, full-response retention, cached-fetch behavior, and resumability.
Mark a live-API test `integration` so it is excluded from normal pre-commit
runs.

### 7. Build Horizons fetch, load, coverage, and interpolation

Create `src/voyager_flyby/stages/horizons.py`.

- Compute the request interval from non-null metadata times plus the configured
  padding and fail clearly when no usable time bounds exist.
- Request Voyager 1 vectors relative to the Saturn barycenter at the configured
  cadence.
- Skip the request when `data/external/horizons/state.txt` already exists.
- Parse only the delimited vector-table body, convert times to aware UTC
  datetimes, and replace/upsert the seven specified state columns.
- Record the single `('horizons', '')` completion row with the load.
- Separately report null image-time rows and in-range/out-of-range non-null
  rows. Log out-of-range count and span without failing.

Commit a small raw response fixture and test request-window calculation,
parsing, cached-fetch behavior, coverage classifications, and stage-scoped
resumability. Keep the live request behind the `integration` marker.

### 8. Build normalization and center-of-gravity diagnostics

Create `src/voyager_flyby/stages/normalize.py`:

- Select only `is_used = 1`.
- Load each source pickle and calculate the configured percentiles over the
  border-excluded ROI.
- Store only `p01` and `p99`, with a state row in the same transaction.
- Expose a small rescale helper for display/export so the exact clipping and
  `uint8` conversion are tested once without creating normalized pickles.

Create `src/voyager_flyby/stages/cog.py`:

- Independently calculate local percentiles; do not depend on
  `histogram_norm`.
- Calculate the full-frame weighted centroid, RMS radial spread, and edge
  distance exactly as specified.
- Store NULL diagnostics and still complete the product when its image cannot
  be loaded or it has no usable intensity mass.

Use numerically stable float calculations and prevent NaN/inf from reaching
SQLite. Add tests for known percentile thresholds, clipping, a single delta,
uniform box, off-center Gaussian, zero mass, and a load failure.

### 9. Build the fixed `basic` export

Create `src/voyager_flyby/export.py`.

- Accept only the named `basic` recipe and optional annotation.
- Query the metadata/normalization join and apply the half-open date-window
  camera selection.
- Warn and skip unexpected instruments.
- Sort by `(image_time, product_id)`.
- Rescale to grayscale, place the fixed 1000x1000 source in the centered
  2000x2000 RGB canvas, optionally draw the three annotation lines, and write
  zero-padded frames.
- Create a new UTC-second-stamped output directory and never reuse an existing
  one.
- Invoke `ffmpeg` with an argument list rather than a shell command and surface
  missing-executable or nonzero-exit errors.
- Leave export entirely outside `pipeline_state`.

Test camera-boundary behavior, deterministic ordering, pixel placement,
annotation content, output naming, ffmpeg command construction, and absence of
export state rows. Mock ffmpeg in unit tests.

### 10. Wire the complete Invoke interface

Finish `tasks.py` with:

- `ingest`
- `qc`
- `opus`
- `horizons`
- `normalize`
- `cog`
- `run-all`
- `export --name basic [--annotate]`
- `mark-dirty <stage> [--product <pid>] [--cascade]`
- `status`
- Six stage-specific notebook launchers

Use Invoke pre-tasks to declare stage and notebook dependencies. Arrange
`run-all` in the deterministic order `ingest`, `qc`, `opus`, `horizons`,
`normalize`, `cog`; rely on resumability when shared dependencies are reached
more than once. Do not add a generic stage-range flag.

Add task-level tests with temporary configured paths to verify argument
validation, dependency declarations, output formatting, and routing to the
correct implementation.

### 11. Add the six Marimo diagnostic notebooks

Create:

- `src/analysis/notebook_ingest.py`
- `src/analysis/notebook_qc.py`
- `src/analysis/notebook_opus.py`
- `src/analysis/notebook_horizons.py`
- `src/analysis/notebook_normalize.py`
- `src/analysis/notebook_cog.py`

Implement every table, chart, timeline, thumbnail sample, overlay, and coverage
view listed in `build.md`. Keep database queries visible near their
visualizations, use deterministic sampling where practical, read paths and
constants from config, and make empty-data states explanatory rather than
crashing.

Validate every notebook with Marimo's strict checker without requiring the
full 33 GB dataset to be processed.

### 12. Documentation and final verification

Update `README.md` with:

- Environment setup.
- The stage graph and table/artifact map.
- The normal workflow and exact Invoke commands.
- Resumability, dirty/cascade behavior, and the need to dirty stages after
  config changes.
- External raw-cache behavior.
- Basic export prerequisites and output layout.
- How to launch each notebook and opt into integration tests.

Run and fix, in order:

1. `uv run ruff format --check .`
2. `uv run ruff check .`
3. `uv run pytest`
4. `uv run pytest --cov`
5. Strict Marimo checks for all six notebooks.
6. `uv run inv --list`
7. `pre-commit run --all-files`

Then run a temporary-path fixture pipeline through QC, normalization, CoG, and
a mocked export as an end-to-end acceptance test. The normal test suite must
not write to repository cache/output paths or require network access.

Full-volume ingest and the two live external fetches are operational acceptance
runs rather than default tests. Run them separately after the code gates pass
so a 33 GB local scan or thousands of OPUS requests is never an accidental
side effect of testing.

## Specification interpretations to review before execution

1. **Product IDs are preserved exactly from PVL.** A real source label was
   checked and contains `PRODUCT_ID = "C2783018_GEOMED.IMG"`. Therefore the
   checked-in bad-image list already uses the correct keys, despite the
   extensionless example in `build.md`. No extension will be stripped.
   Corresponding artifacts will naturally be named, for example,
   `C2783018_GEOMED.IMG.pkl` and `C2783018_GEOMED.IMG.json`.

2. **A missing required instrument fails a DATA/GEOMED label.** The early
   Pass-1 wording says to skip a missing instrument, but the later
   missing/unknown and error-handling sections explicitly classify missing
   required fields as fatal. This plan follows the later, more detailed rule;
   a present non-ISS instrument is skipped.

3. **Filesystem and SQLite writes cannot literally share one transaction.**
   Atomic replace followed by the SQLite commit gives the required recoverable
   invariant: state never intentionally commits before its artifact exists.

4. **UTC annotations should use one UTC designator.** Implementation should
   render an aware timestamp canonically as `...Z`, not append `Z` to
   `datetime.isoformat()` output and produce `...+00:00Z`.

5. **Degenerate normalization is handled explicitly.** If `p99 <= p01`, the
   display rescale returns a black frame and CoG records NULL diagnostics
   rather than emitting division warnings, NaNs, or invalid integer casts.

6. **Full external acquisition is not part of pre-commit.** Unit tests use
   committed fixtures; live OPUS/Horizons checks require the integration
   marker, and a full all-product OPUS run is launched deliberately.
