# Turn 2 Execution Plan

## Outcome

Build the Voyager flyby pipeline described in `build.md` as a new Python 3.12
project: six resumable, sequential stages; SQLite-backed provenance and dirty
tracking; raw-response and image caches; a fixed `basic` export recipe; one
Marimo diagnostic notebook per stage; Invoke entry points; and a fixture-driven
test suite.

This is a greenfield implementation. At the start of the turn the repository
has the source archives and curated bad-image input, but no `pyproject.toml`,
package, tasks, or tests.

## Specification decisions to preserve during implementation

- Treat the PVL `PRODUCT_ID` value as an opaque key and preserve it verbatim.
  Real labels use values such as `C2783018_GEOMED.IMG`; do not strip the `.IMG`
  suffix. The checked-in bad-image list uses this same form.
- Keep stage execution serial. Parallel workers and cross-stage scheduling are
  out of scope.
- Keep all judgments about whether a readable product is usable in QC. Ingest
  records nullable metadata and nonstandard dimensions without excluding them.
- Files cannot participate in a SQLite transaction literally. For pickle and
  raw-response writes, write a temporary file and atomically replace the final
  path before committing the associated data row and `pipeline_state` row.
  A database failure may leave an unreferenced file, but never a false “done”
  row; a rerun safely overwrites or reuses that file.
- Use exact bad-list membership, strict `target_name == "SATURN"`, and the four
  specified QC predicates. Do not infer extra targets or repair off-shape
  images.
- Make flat percentile ranges deterministic: retain equal `p01`/`p99` values in
  `histogram_norm`, treat them as zero mass in CoG (NULL diagnostics), and
  render them as black during export rather than dividing by zero.
- OPUS field names are the only mapping intentionally left for empirical
  verification. Confirm them against one real response, freeze that response
  as a sanitized fixture, and document the final mapping in the OPUS notebook.
- A normal test run must not require 34 GB of archive processing, network
  access, or `ffmpeg`. Those boundaries are covered with small fixtures and
  subprocess/client fakes; explicitly marked integration tests exercise live
  services.

## 1. Bootstrap the project and developer tooling

1. Create `pyproject.toml` for Python 3.12 with the package under `src/`.
   Declare runtime dependencies for NumPy, Pillow, PVL parsing, HTTP access,
   Invoke, Marimo, and the plotting/data-frame libraries used by the notebooks.
   Declare Ruff, pytest, and pytest-cov as development dependencies. Generate
   and check in `uv.lock`.
2. Add package directories and `__init__.py` files for:
   `voyager_flyby`, `voyager_flyby.io`, `voyager_flyby.stages`, and `analysis`.
3. Add Ruff and pytest configuration. Register an `integration` marker and make
   the default test selection exclude it.
4. Add `.pre-commit-config.yaml` hooks for repository sanity checks, Ruff,
   the full default pytest suite, and its coverage run.
5. Narrow the blanket `data/` ignore rule so `data/inputs/` remains
   check-in-friendly while `data/cache/`, `data/external/`, `output/`, and
   `scratch/` remain ignored.
6. Create the initial `tasks.py`; expand it alongside each later phase so every
   new user-facing capability has an Invoke task and declares its prerequisites.

Verification:

- `uv sync`
- `uv run ruff check .`
- `uv run pytest --collect-only`
- `uv run inv --list`

## 2. Implement shared configuration, database access, and stage orchestration

### Configuration

Create `src/voyager_flyby/config.py` with every constant in `build.md`.
Represent paths as `pathlib.Path` values rooted from the current project
working directory, timestamps as UTC-aware `datetime` values, and collections
as immutable values where practical. Add only genuinely shared notebook/client
settings that surface during implementation; do not scatter tunables through
stage modules.

### Database layer

Create `src/voyager_flyby/db.py` with:

- a connection factory using `sqlite3.PARSE_DECLTYPES`, row access by name,
  explicit transactions, and custom UTC-aware `datetime` adapters/converters;
- creation of the shared `pipeline_state` table;
- small helpers to read, insert, and delete completion rows without hiding the
  SQL owned by individual stages;
- `horizons_state_at(t)`, including exact-sample lookup, linear interpolation,
  empty-table behavior, and clear outside-range reasons.

Each stage remains responsible for `CREATE TABLE IF NOT EXISTS` for its own
output. There is no migration framework.

### Pipeline layer

Create `src/voyager_flyby/pipeline.py` with:

- a small synchronous `Stage` contract and registry for the six fixed stage
  names;
- the declared dependency graph and deterministic topological ordering;
- helpers for stage-scoped versus per-product completion;
- pending-set calculation that allows stage-specific integrity checks
  (notably a missing ingest pickle or OPUS JSON makes an item pending);
- `mark_dirty(stage, product_id=None, cascade=False)`.

Cascade behavior must map per-product dirtying through per-product descendants,
but dirty the singleton `('',)` state for a stage-scoped descendant such as
Horizons. Dirtying removes state rows, not output rows; reruns upsert outputs.
Reject a product argument for a directly stage-scoped stage with a useful
error.

Add unit tests for datetime round trips, interpolation, dependency ordering,
run-twice skipping, missing-file overrides, product/all-stage dirtying, and
transitive cascade behavior.

## 3. Implement and test the input parsers

### PVL

Create `src/voyager_flyby/io/pvl.py` to:

- parse a label into a JSON-serializable full metadata mapping;
- provide case-insensitive keyword access where needed;
- normalize only exact, quote/whitespace/case-insensitive matches for
  `PVL_UNKNOWN_SENTINELS` to `None`;
- parse present image times as UTC-aware datetimes and exposure durations as
  floats while retaining the complete parsed label for `pvl_json`;
- distinguish a missing/sentinel required field from a nullable field.

Cover quoted, bare, and mixed-case sentinels, absent keys, substring
non-matches such as `UNKNOWN_MOON`, multiline/list/object values, units, and
malformed labels.

### VICAR

Create `src/voyager_flyby/io/vicar.py` to:

- read `LBLSIZE`, then parse the embedded VICAR header;
- derive dimensions and byte layout from VICAR `NL`, `NS`, `RECSIZE`, and
  related header values, never from the companion PDS label;
- honor the declared sample format/endianness and validate the byte count
  against the VICAR header;
- return the decoded array cast to `float32` plus the parsed header metadata;
- raise on unreadable headers or data truncated relative to that header.

Build tiny committed fixtures, including a companion PDS label that claims
1000×1000 while its VICAR image is 800×800. Test dimensions, offsets,
endianness, casting, and truncation.

## 4. Implement ingest and QC

### Ingest

Create `src/voyager_flyby/stages/ingest.py` and its `image_metadata` schema.
For each archive in stable name order:

1. Stream a label pass over archive members under `DATA/` only.
2. Consider only `_GEOMED.LBL` products.
3. Parse labels, discard non-ISS instruments, validate the two required fields,
   and retain nullable values as `None`.
4. Stream a second pass for the matching `.IMG` members.
5. Decode using VICAR dimensions, assert the post-cast `float32` dtype, and
   record the actual shape.
6. Atomically write `data/cache/images/{product_id}.pkl` with protocol 5.
7. Upsert metadata and insert the ingest completion row transactionally.

Completed products with existing pickles are skipped. A completion row with a
missing pickle is reprocessed. Missing matching images, corrupt archives,
required-field failures, unreadable/truncated VICAR data, and internal dtype
violations stop the run; nullable values and readable odd shapes do not.

Create a compressed `tests/fixtures/mini_volume.tar.gz` with all cases listed
in `build.md`. Its arrays should be highly compressible so the fixture remains
small. Test filtering, sentinel preservation in `pvl_json`, true decoded
dimensions, pickle dtype/shape, resumability, missing-pickle repair, and hard
failures.

### QC

Create `src/voyager_flyby/stages/qc.py`. Load and validate the curated JSON list
as exact product IDs, calculate all five QC columns for pending rows, and commit
each metadata update with its QC completion row. A full dirty rerun naturally
revisits the whole metadata table; a product dirty rerun touches only that
product.

Test every predicate independently and the complete truth table, especially
full-size untimed Saturn frames and timed 800×800 Saturn frames.

Add `ingest` and `qc` Invoke tasks, with `qc` declaring `ingest` as a
prerequisite.

## 5. Implement the external-data stages

### OPUS

Create `src/voyager_flyby/stages/opus.py` with separate fetch and parse/load
functions:

- process every `image_metadata` product, not only `is_used` products;
- skip HTTP when the per-product raw JSON already exists;
- use explicit timeouts and bounded retries, validate the response, and write
  it atomically;
- verify the live API field names once, map the curated columns, and preserve
  the full response in `opus_json`;
- upsert geometry and completion together.

A done row whose raw JSON is missing becomes pending. Fixture tests cover
parsing, nullable API fields, cached fetches, HTTP failures, and load
resumption. Put the live request behind `@pytest.mark.integration`.

### Horizons

Create `src/voyager_flyby/stages/horizons.py` with separate fetch and
parse/load functions:

- calculate the padded request interval from non-NULL metadata timestamps;
- query Voyager 1 vectors relative to the Saturn barycenter at the configured
  cadence and atomically cache the untouched response;
- parse the vector table into UTC-aware rows and replace/upsert
  `horizons_state` deterministically;
- log NULL-time rows separately from timestamps outside loaded coverage,
  including the uncovered span, without failing;
- insert the single `('horizons', '')` completion row only after load succeeds.

Test request construction and response parsing from fixtures, empty/no-timed
input behavior, stage-scoped resumption, coverage reporting, and interpolation.
Mark the live fetch integration-only.

Add `opus` and `horizons` tasks, each declaring `ingest` as a prerequisite.

## 6. Implement normalization and CoG analysis

### Normalize

Create `src/voyager_flyby/stages/normalize.py` and `histogram_norm`. For pending
`is_used = 1` products, load the pickle, compute configured percentiles from
the border-cropped ROI, store only `p01`/`p99`, and commit the output with its
completion row. Depend on both ingest and QC.

Test a known distribution, border exclusion, configured percentile changes,
flat images, `is_used` filtering, and rerun behavior.

### CoG

Create `src/voyager_flyby/stages/cog.py` and `image_cog`. Independently compute
local percentile scaling, full-frame clipped weights, centroid, weighted RMS
spread, and edge distance exactly as specified. An unreadable pickle or
zero/invalid mass produces a row of NULL diagnostics and a successful
completion row so one diagnostic failure does not halt the stage.

Test a delta, uniform box, centered/off-center Gaussian, flat image, edge
distance, the spread parenthesization, `is_used` filtering, and NULL fallback.

Add `normalize` and `cog` tasks with both upstream dependencies. Add `run-all`
so Invoke resolves and executes `ingest`, `qc`, `opus`, `horizons`,
`normalize`, and `cog` serially without duplicate work.

## 7. Implement the fixed basic export

Create `src/voyager_flyby/export.py` and an `export` task that accepts only the
named `basic` recipe plus `--annotate`.

- Join used metadata to normalization thresholds.
- Apply the exact half-open camera-date window and deterministic
  `(image_time, product_id)` ordering.
- Rescale each source, produce an RGB 2000×2000 black canvas, and center the
  1000×1000 image.
- Draw the three configured annotation lines only when requested.
- Write five-digit PNG names under a UTC timestamped export directory.
- Invoke `ffmpeg` as an argument list with `check=True` and the configured
  encoding arguments. Fail clearly when there are no eligible frames, the font
  is unavailable, or `ffmpeg` fails.

The task declares `normalize` as its prerequisite; normalization already pulls
in ingest and QC. Do not depend on CoG, OPUS, or Horizons and do not use their
outputs.

Test camera selection at both boundaries, stable tie ordering, scaling
(including flat frames), placement, annotations, path naming, and the exact
mocked `ffmpeg` invocation. No test should require a system `ffmpeg` binary.

## 8. Add the six diagnostic notebooks

Create a small `src/analysis/common.py` for read-only database access,
thumbnail loading/rescaling, captions, and shared plotting helpers. Then create:

- `notebook_ingest.py`
- `notebook_qc.py`
- `notebook_opus.py`
- `notebook_horizons.py`
- `notebook_normalize.py`
- `notebook_cog.py`

Implement every table, plot, coverage view, and thumbnail grid enumerated in
`build.md`. Use deterministic random sampling. Keep cells useful when tables
are empty by showing a concise “run this stage first” result rather than
raising. For the ingest closest-approach sample, use the minimum-distance
Horizons instant when available and a documented Voyager-1/Saturn date
constant in `config.py` as the ingest-only fallback.

Add one `notebook-<stage>` task per file. Each declares its stage task as a
prerequisite and launches `uv run marimo edit <file>`. Validate all notebooks
with `uv run marimo check`.

## 9. Finish operator tasks and end-to-end tests

Complete `tasks.py` with:

- the six stage tasks and `run-all`;
- `export`;
- `mark-dirty` with product and cascade options;
- `status`, reporting done versus pending for each stage using that stage’s
  real input set and singleton handling for Horizons;
- the six notebook launchers;
- convenience `test`, `coverage`, and `lint` tasks whose dependencies/commands
  match the checked-in tooling.

Add an end-to-end test using temporary paths and the mini archive:

1. ingest;
2. QC;
3. normalize and CoG;
4. rerun everything and prove it skips;
5. dirty one ingest product with cascade and prove only its per-product
   descendants rerun while Horizons becomes globally pending;
6. export frames with `ffmpeg` mocked.

External stages use committed response fixtures in this test, never live
network calls.

## 10. Final verification and handoff

Run, in order:

1. `uv sync --locked`
2. `uv run ruff format --check .`
3. `uv run ruff check .`
4. `uv run pytest`
5. `uv run pytest --cov=voyager_flyby --cov=analysis --cov-report=term-missing`
6. `uv run marimo check` for all six notebooks
7. `uv run inv --list`
8. `pre-commit run --all-files`

Then do non-destructive source-data spot checks against the two motivating real
products: confirm the unknown timestamp parses as NULL and the anomalous image
decodes as 800×800 without running a full 22-volume ingest.

Live OPUS/Horizons integration tests and a complete source-data pipeline run
remain explicit operational checks because they require network access,
substantial time, and large ignored caches. Report their status separately;
they are not substitutes for the deterministic fixture suite.

Do not implement Hough detection, tracked centering, color stacking, confidence
scalars, manual intervention, parallelism, migrations, additional export
recipes, or non-ISS handling beyond ingest filtering. Do not commit.
