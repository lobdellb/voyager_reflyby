# Turn 2 Execution Plan

## Goal and delivery boundary

Build the first complete, inspectable Voyager Saturn pipeline from the current
repository scaffold: ingest the ISS GEOMED products, make usability decisions in
QC, acquire external geometry, compute normalization and center-of-gravity
diagnostics, and export the fixed `basic` timelapse recipe. Every tracked stage
must use the shared SQLite state model, be resumable and dirty-able, expose an
Invoke task, and have a Marimo diagnostic notebook.

This turn will not add image registration, Saturn-tracked framing, Hough-circle
detection, multi-filter/color synthesis, a derived CoG confidence score, manual
closest-approach corrections, parallel execution, schema migrations, or
configurable partial export recipes.

The repository currently has no `pyproject.toml`, `tasks.py`, `src/`, or `tests/`
implementation, so this is a ground-up build. The existing
`data/inputs/saturn_bad_images.json` remains the hand-curated QC input, and
`source_files/` remains read-only.

## Implementation order

### 1. Establish the Python project and shared configuration

- Create `pyproject.toml` for Python 3.12 with the package, runtime libraries,
  diagnostic-notebook libraries, and development/test tooling required by this
  plan. Configure Ruff, pytest, coverage, the integration marker, and the
  `src/` import layout there; generate and retain `uv.lock` for reproducibility.
- Add the initial package files under `src/voyager_flyby/`, including
  `config.py`, and put every path, identifier, threshold, camera window, canvas,
  annotation, and ffmpeg setting listed in the build specification there.
  Resolve configured relative paths from the repository working directory, and
  have code use `pathlib.Path` consistently.
- Add `.pre-commit-config.yaml` with Ruff, the full pytest suite, coverage, and
  standard file-sanity hooks. Keep the network integration tests excluded from
  the default pytest/pre-commit run.
- Create a minimal `tasks.py` immediately and extend it with each later slice,
  so all newly runnable behavior is available through `uv run inv ...` rather
  than accumulating unexposed entry points.
- Add basic configuration/import tests before proceeding.

### 2. Build the database and pipeline-state foundation

- Implement `src/voyager_flyby/db.py` with a connection factory for
  `data/cache/voyager_cache.sqlite`, SQLite datetime adapters/converters that
  round-trip aware UTC `datetime` objects through `TIMESTAMP` columns, foreign
  key/pragmas as appropriate, and creation of `pipeline_state`.
- Implement helpers to query completed product IDs, record completion in the
  caller's data-write transaction, remove completion rows, calculate status,
  and fetch/interpolate Horizons rows. Keep table creation for stage-specific
  output alongside each stage rather than in a monolithic schema or migration
  layer.
- Implement `src/voyager_flyby/pipeline.py` with the fixed stage registry and
  dependency graph. Provide deterministic topological dependency execution,
  pending-set calculation, per-product and stage-scoped state, transitive
  dependent discovery, `mark_dirty(stage, product_id=None, cascade=False)`, and
  status reporting. Dirtying removes completion markers only; reruns upsert or
  overwrite stage outputs.
- Make cascading a graph operation with explicit behavior for a product-specific
  dirty: delete that product's markers in per-product descendants and delete the
  singleton marker for any stage-scoped descendant. Reject an unknown stage and
  reject a product argument for the stage-scoped `horizons` stage with a clear
  error.
- Unit-test datetime round trips, topological order, second-run skipping,
  all-stage versus one-product dirtying, transitive cascades, singleton state,
  missing-on-disk overrides, and done/pending status counts using temporary
  SQLite databases and directories.

### 3. Implement and prove the two file-format readers

- Implement `src/voyager_flyby/io/pvl.py` as the small PVL reader needed for the
  Voyager labels. Preserve the full parsed label for `pvl_json`; expose safe
  keyword lookup; normalize absent keywords and exact, case-insensitive quoted
  or bare unknown sentinels to `None`; and parse present timestamps and numeric
  values without inventing defaults. Do not null legitimate strings that merely
  contain a sentinel substring.
- Implement `src/voyager_flyby/io/vicar.py` to parse the embedded VICAR header,
  use its `LBLSIZE`, `RECSIZE`, `NL`, `NS`, sample-format, and byte-order
  declarations to validate and decode the bytes, and return a two-dimensional
  `float32` array. The PDS label's claimed dimensions must never size the read.
- Add compact committed fixtures under `tests/fixtures/` and parser tests for
  ordinary values, all sentinel spellings/cases, absent values, misleading
  sentinel substrings, VICAR header padding/offsets, a PDS/VICAR dimension
  disagreement, unsupported/unreadable headers, and truncation relative to the
  VICAR header.

### 4. Implement ingest and QC as the data-contract boundary

- Add `src/voyager_flyby/stages/ingest.py` and its `image_metadata` schema. Walk
  the `.tar.gz` archives in deterministic order without unpacking them, restrict
  label discovery to `DATA/`, accept only `_GEOMED` products with exactly the two
  configured ISS instrument names, and fail on unparseable labels or missing
  required `PRODUCT_ID`/`INSTRUMENT_NAME` values.
- Separate label collection from image decoding as the specified two passes.
  Match IMG members by product, decode dimensions from VICAR, record nullable
  values as SQL `NULL`, retain the complete PVL structure as JSON, write pickle
  protocol 5 `float32` arrays, and record the actual decoded dimensions without
  applying the expected-shape policy.
- Make the product write restart-safe: write a pickle to a sibling temporary
  file and atomically replace the final file, then commit the metadata upsert
  and ingest completion marker together. A crash may leave an untracked pickle,
  which is safe to overwrite; a completion marker without its final pickle is
  treated as pending. Never hide structural archive/label/image failures.
- Add `src/voyager_flyby/stages/qc.py`. Load and validate the bad-image JSON list,
  recompute all five QC columns for every metadata row when QC runs, apply the
  strict Saturn target, timestamp, and exact-shape predicates, derive `is_used`
  from all four reasons, and upsert each row's QC completion marker in the same
  transaction as its update. Downstream input queries use only `is_used = 1`.
- Generate a deterministic `tests/fixtures/mini_volume.tar.gz` from small
  fixture-building test utilities (and check in the final compact fixture if it
  satisfies repository size hooks). Cover real-size 1000x1000 products, a
  `BROWSE/` decoy, a non-ISS product, an `IMAGE_TIME = "UNK"` product, and an
  800x800 product whose PDS label claims 1000x1000. Assert all ingest/QC outcomes
  in the build specification, including pickle dtype/shape, raw unknown-value
  preservation, required-field failure, VICAR-truncation failure, and the full
  QC truth table.
- Wire `inv ingest` and `inv qc`; declare `qc`'s Invoke dependency on `ingest`.

### 5. Add OPUS fetch/cache/load

- Implement `src/voyager_flyby/stages/opus.py` with separate fetch and
  parse/load functions. Fetch every ingested product to
  `data/external/opus/{product_id}.json`, skip an existing raw response, use
  bounded network timeouts and actionable HTTP/response errors, then parse and
  upsert the curated geometry columns plus the complete response and completion
  marker.
- During implementation, capture one real OPUS response and verify the current
  endpoint, query identifier, result shape, and exact field names. Centralize
  the verified mapping in the stage and make absent optional geometry values
  SQL `NULL`; do not silently accept a response that cannot be associated with
  the requested product.
- Treat a missing cached response as pending even when `pipeline_state` says the
  product is complete. Preserve cache files when dirtying so an ordinary rerun
  can reparse without refetching; removal of a raw file explicitly requests a
  new fetch.
- Add committed response fixtures and offline parse/load, mapping, cache-skip,
  failure, and resumability tests. Put the live request behind
  `@pytest.mark.integration`.
- Wire `inv opus` with its declared `ingest` dependency.

### 6. Add Horizons fetch/cache/load and interpolation

- Implement `src/voyager_flyby/stages/horizons.py`. Derive the request window
  explicitly from non-NULL metadata timestamps plus configured padding, fail
  clearly if no usable timestamps exist, request Voyager 1 state vectors
  relative to Saturn barycenter at the configured cadence, and cache the raw
  text in `data/external/horizons/state.txt`.
- Parse the delimited vector block into UTC timestamps and six numeric state
  columns, replace/upsert the loaded time series transactionally, perform the
  non-fatal coverage audit, and separately log NULL-timestamp count and
  out-of-range count/span. Record only `('horizons', '')` on successful load.
- Complete `db.horizons_state_at(t)` with exact-row behavior, linear
  interpolation between bracketing rows, consistent UTC handling, and a useful
  reason when the table is empty or the requested time is outside coverage.
- As with OPUS, verify the live service's current request/response form while
  implementing, but keep default tests offline. Add raw-response fixtures and
  tests for parsing, bounds/padding, cache idempotence, coverage logging,
  singleton resumability, exact/interpolated results, and both out-of-range
  sides; mark the actual fetch as integration-only.
- Wire `inv horizons` with its declared `ingest` dependency.

### 7. Implement normalization and center-of-gravity diagnostics

- Implement `src/voyager_flyby/stages/normalize.py`, selecting only
  `is_used = 1`, loading the guaranteed 1000x1000 pickle, calculating the two
  configured percentiles over the border-trimmed ROI, and atomically upserting
  `histogram_norm` plus completion state. Add a clear degenerate-range policy:
  retain equal percentile values as measured data, while display/export code
  handles them without divide-by-zero.
- Implement `src/voyager_flyby/stages/cog.py` independently of
  `histogram_norm`. Recalculate local percentiles, rescale the full frame,
  compute the intensity-weighted centroid, correctly parenthesized RMS spread,
  and nearest-edge distance. Store SQL NULL diagnostics and continue for an
  unreadable image, zero/invalid percentile span, zero mass, or non-finite
  result, while still marking that product processed so one unusable diagnostic
  cannot stall the stage forever.
- Add exact synthetic tests for ROI use, percentile thresholds, a delta, uniform
  box, off-center Gaussian, spread math, edge math, degenerate images, NULL
  output, output dtypes, state rows, and skip-on-second-run behavior.
- Wire `inv normalize` and `inv cog`, each declaring and running both `ingest`
  and `qc` first without introducing parallel stage execution.

### 8. Implement the fixed `basic` export recipe

- Add `src/voyager_flyby/export.py` with a named-recipe dispatcher that initially
  accepts only `basic`. Query the metadata/normalization join, apply the exact
  half-open camera date window and strict instrument filter, then sort by
  `(image_time, product_id)`.
- Create one UTC-second-stamped output directory per invocation, render each
  normalized 1000x1000 grayscale source into the center of a 2000x2000 black RGB
  canvas, optionally draw the specified three-line annotation, and save
  five-digit sequential PNGs. Normalize the annotation timestamp to an
  unambiguous UTC representation with one suffix (avoid producing `+00:00Z`).
- Handle a flat normalization range deterministically (render a black frame and
  warn), reject missing pickles or fonts with useful context, and reject an empty
  selected frame set before invoking ffmpeg. Invoke ffmpeg as an argument list,
  include the configured codec arguments, and surface a missing executable or
  nonzero exit clearly.
- Test camera boundary selection, deterministic tie ordering, pixel rescaling
  and clipping, source placement, flat frames, annotation text, output naming,
  timestamp uniqueness, ffmpeg command construction, and subprocess errors with
  the filesystem and subprocess isolated in temporary tests.
- Wire `inv export --name basic [--annotate]` with dependencies that produce the
  recipe's actual inputs (`normalize`, which itself runs `ingest` and `qc`). Do
  not make unrelated OPUS, Horizons, or CoG work a prerequisite for basic
  export.

### 9. Build all six diagnostic Marimo notebooks

- Add `src/analysis/notebook_ingest.py`, `notebook_qc.py`,
  `notebook_opus.py`, `notebook_horizons.py`, `notebook_normalize.py`, and
  `notebook_cog.py` with the exact tables, timelines, distributions, coverage
  views, thumbnail samples, and CoG overlays specified in `build.md`.
- Factor only genuinely shared, non-stage-specific display helpers into a small
  `src/analysis` helper module; keep each notebook's SQL and interpretation near
  the stage it diagnoses. Seed random thumbnail selection so observations can be
  reproduced, and make empty/missing-table states render an explanation rather
  than crash.
- Add lightweight tests that import/compile every notebook and unit-test any
  extracted query/data helpers against a temporary database. The tests need not
  snapshot interactive plots.
- Add one `notebook-<stage>` Invoke task per notebook. Each task declares and
  runs the corresponding pipeline task before launching `marimo edit`, so the
  diagnostic opens against populated stage outputs.

### 10. Complete orchestration and operator-facing commands

- Finish `tasks.py` with `run-all`, `mark-dirty`, and `status`. `run-all` must
  execute the fixed dependency graph through CoG serially and let already-done
  stages skip work; it should include the independent OPUS and Horizons branches
  in a deterministic order. Avoid duplicate work when Invoke dependency paths
  converge.
- Make `mark-dirty` print exactly which stage/product markers were removed and
  which descendants were included by cascade. Make `status` show done and
  pending counts for all stages, explain singleton Horizons state, and derive
  pending inputs using each stage's real eligibility query rather than raw table
  counts.
- Add task-level tests using Invoke's programmatic runner or isolated task bodies
  to verify declared dependency relationships, argument validation, serial
  ordering, fixed recipe selection, status output, and dirty command behavior.
- Update `README.md` with concise setup, stage graph, storage locations,
  resumability/dirty examples, default versus integration test commands,
  notebook commands, export requirements, and the distinction between deleting
  state markers and deleting raw external caches. Do not document any out-of-
  scope future feature as implemented.

## Verification sequence

Run verification through `uv`, fixing failures before moving to the next gate:

1. `uv sync --all-groups` and `uv run ruff check .`.
2. Focused tests after each slice (database/pipeline, parsers, ingest/QC,
   external parsers, calculations, export, tasks/notebooks).
3. `uv run pytest -m "not integration"`.
4. `uv run pytest --cov=voyager_flyby --cov=analysis --cov-report=term-missing -m "not integration"`
   at the coverage threshold configured in `pyproject.toml`.
5. `uv run pre-commit run --all-files`, repeating until every hook passes.
6. Run the fixture-backed task flow in a temporary configured workspace twice;
   verify the second pass does no tracked work, dirty one normalize product,
   verify only that product reruns, then cascade-dirty ingest and verify all
   applicable descendants become pending.
7. Run the two explicitly opted-in network integration tests once to validate
   current OPUS and Horizons contracts. These are not part of pre-commit and
   must not make the default suite network-dependent.
8. Perform a real-data canary against one archive in a temporary cache, inspect
   `inv status` and the ingest/QC notebooks, and explicitly include the known
   unknown-time and 800x800 regression products in a targeted archive run.
9. Only after the canary passes, run `uv run inv run-all` against all 22 source
   archives if the available time/network budget permits. Because this processes
   roughly 34 GB and performs per-product external requests, it is an operational
   validation, not a prerequisite for declaring the automated implementation
   suite green. Record any service throttling or data-specific surprise without
   weakening the offline correctness tests.
10. Generate one annotated `basic` export from populated data, verify frame
    dimensions/order and play/probe `video.mp4` with ffmpeg tooling.

## Completion criteria

- All stages and tables match the schemas, dependency graph, eligibility rules,
  and storage locations in `build.md`; no code reads from `retired/`.
- Unknown nullable metadata and unexpected readable image shapes survive ingest,
  while unreadable structures and missing required fields stop it.
- QC alone establishes the timestamp/shape/target/curation contract behind
  `is_used`, and every downstream image stage relies on that contract.
- Every tracked data write records completion transactionally, second runs skip,
  missing required disk artifacts override completion, and dirty/cascade/status
  behavior is covered by tests.
- OPUS and Horizons have durable raw caches, offline parsers, and opt-in live
  tests; Horizons interpolation and coverage reporting behave at all boundaries.
- The normalizer, CoG calculations, fixed export, six notebooks, and all Invoke
  commands are implemented and tested; no parallelism or unspecced recipe flags
  have been added.
- Ruff, the complete offline pytest suite, coverage, and all pre-commit hooks pass.
  No commits are created by the agent.

## Specification points made explicit by this plan

The build specification leaves a few edge cases implicit. The implementation
will use the conservative behaviors stated above: atomic final pickle placement
before transactional metadata/state commit; exact-product cascade propagation
through per-product descendants; singleton invalidation for a stage-scoped
descendant; NULL CoG diagnostics for degenerate images; black-with-warning export
for equal normalization thresholds; and a single well-formed UTC timestamp
suffix in annotations. If any of those policies should differ, revise this plan
before execution.
