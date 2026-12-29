# Turn 2 Plan: Building the Staged Pipeline

Implementation plan for `turns/2/build.md`. The repo is currently a clean slate:
no `pyproject.toml`, no `tasks.py`, no pre-commit config, empty `src/voyager_flyby/`,
`src/analysis/`, and `tests/`. Everything below gets built this turn.

## 0. Ground truth from the source data

Before planning, I inspected `source_files/` (22 archives, ~33 GB) and streamed a real
label and image header out of `VGISS_6101.tar.gz`. Findings that shape the implementation:

1. **Archive layout.** Each volume unpacks to `VGISS_NNNN/` with `DATA/CnnnnnXX/*.{IMG,LBL}`
   plus a `BROWSE/` tree that *also* contains `*_GEOMED.LBL` files (describing JPEGs).
   Ingest Pass 1 must only consider members under `*/DATA/`.
2. **`PRODUCT_ID` includes the extension.** Real labels say
   `PRODUCT_ID = "C2783018_GEOMED.IMG"`, while build.md's join key is exemplified as
   `C1636936_GEOMED`. The hand-curated `data/inputs/saturn_bad_images.json` also uses the
   `.IMG`-suffixed form. **Decision:** normalize `product_id` by stripping the trailing
   `.IMG` (matching build.md's example), and normalize bad-list entries the same way when
   QC loads the JSON.
3. **`IMAGE_TIME` can be `"UNK"`** (dark-current calibration frames, `TARGET_NAME = "DARK"`).
   **Decision:** parse `"UNK"` → NULL `image_time`. These rows are excluded by QC anyway
   (not Saturn), so downstream stages never see them. Export asserts that no *selected*
   row has NULL `image_time`; if that ever trips we'll decide whether QC should also
   require a timestamp.
4. **Units in PVL values.** `EXPOSURE_DURATION = 15.360 <SECOND>` — the PVL layer must
   strip `<UNIT>` annotations and return floats.
5. **VICAR format is simple and uniform.** `.IMG` header: `LBLSIZE=2000 FORMAT='HALF'
   INTFMT='LOW' NL=1000 NS=1000 ORG='BSQ' NLB=0 NBB=0` — i.e. one 2000-byte ASCII label
   record, then 1000 records × 1000 little-endian int16 samples. `io/vicar.py` parses
   `LBLSIZE`/`FORMAT`/`INTFMT`/`NL`/`NS`/`NLB`/`NBB` from the header and refuses anything
   it doesn't recognize (per the fail-hard rule).
6. **`VGISS_5102` is a Voyager 1 *Jupiter* volume.** Per spec, ingest takes everything
   ISS + GEOMED under `source_files/`, so its images will be ingested and pickled, then
   excluded wholesale by QC's `target_name == "SATURN"` filter. That's consistent with
   "same kit, other datasets later" — flagging it so the cost is a known choice, not a
   surprise. (If you'd rather not spend the disk, move the file out of `source_files/`.)
7. **Disk budget.** Pickles are float32 1000×1000 ≈ 4 MB each. On the order of 15–20k
   GEOMED products across 22 volumes → roughly 60–80 GB under `data/cache/images/`.

## 1. Decisions taken (small spec gaps, resolved here)

- **Ingest transaction boundary.** Build.md says the `pipeline_state('ingest', pid)` row is
  written "in the same transaction as the `image_metadata` upsert + pickle write", but
  Pass 1 (labels) and Pass 2 (images) are separate passes. Resolution: Pass 1 upserts
  `image_metadata` with **no** `pipeline_state` row; Pass 2 writes the pickle and inserts
  the `pipeline_state` row in one transaction. A product is "done" only after Pass 2, and
  the missing-pickle-overrides-done rule provides the safety net either way.
- **Two passes = two decompressions.** Each archive is streamed twice (tar members come
  `.IMG` before `.LBL`, so a single pass can't do labels-first without buffering images).
  ~33 GB decompressed twice is tens of minutes of extra CPU, paid once ever thanks to
  resumability. Simplicity wins, per the spec's own priorities.
- **Fast no-op resume for ingest.** gzip has no random access, so even a "check what's
  inside" pass decompresses the whole archive — a fully-complete `inv ingest` would
  otherwise re-stream ~33 GB every time any downstream task runs its dependencies,
  violating "skip work already done" in spirit. Fix: `image_metadata` gains one column
  beyond the build.md schema, `source_archive TEXT` (the originating tar.gz basename).
  An archive is skipped without being opened when it already has metadata rows and none
  of its products are pending. `mark-dirty ingest --product <pid>` therefore reprocesses
  exactly the one archive that contains that product. Worst case (an archive that yields
  zero accepted products, or a partial pass-1 crash) degrades to a redundant re-scan,
  never to skipped work.
- **PVL parsing uses the `pvl` PyPI library**, wrapped by `voyager_flyby/io/pvl.py` so the
  rest of the code sees a plain `dict` (quotes stripped, datetimes as UTC-aware
  `datetime`, `Quantity` values collapsed to floats, `"UNK"` → `None`). The wrapper owns
  JSON serialization of the full dict for `pvl_json`. If the library chokes on these
  labels in practice, the fallback is a small hand-rolled parser behind the same
  interface — the wrapper module is the abstraction boundary either way.
- **Horizons via plain `requests`** against `https://ssd.jpl.nasa.gov/api/horizons.api`
  (`EPHEM_TYPE=VECTORS`, `COMMAND='-31'`, `CENTER='@6'`, 10-minute step), raw text saved
  verbatim, `$$SOE`/`$$EOE` block parsed. No astroquery dependency.
- **OPUS lookup key.** OPUS identifies these products by opusid (form
  `vg-iss-1-s-cNNNNNNN`), not by PDS `PRODUCT_ID`. The fetch step derives the opusid from
  the product id; the exact derivation and the geometry field names get verified against
  one live response during implementation and recorded in `stages/opus.py` + the
  diagnostic notebook (build.md §4.3a already anticipates this).
- **`ffmpeg`** is invoked as a system binary; export fails with a clear message if it's
  not on PATH.

## 2. Bootstrap (phase 0)

- `pyproject.toml`: project `voyager-flyby`, Python 3.12, src layout
  (`packages = ["src/voyager_flyby"]` via hatchling or setuptools).
  - Runtime deps: `numpy`, `pillow`, `pvl`, `requests`, `invoke`, `marimo`, `pandas`,
    `plotly` (notebooks: 3-D trajectory + timelines).
  - Dev deps: `pytest`, `pytest-cov`, `ruff`.
  - Pytest config: `markers = ["integration: hits the network"]`,
    `addopts = "-m 'not integration'"` so the pre-commit/default run stays offline.
  - Ruff config: defaults + line length; keep it minimal.
- `.pre-commit-config.yaml`: ruff (lint + format), local hook `uv run pytest --cov`
  (full suite, integration excluded by the pytest default), `check-added-large-files`,
  `check-json`, `check-yaml`, `end-of-file-fixer`, `trailing-whitespace`.
- Verify `.gitignore` covers `data/cache/`, `data/external/`, `output/`, `scratch/`.
- `uv sync`, `pre-commit install`, and a hello-world test to prove the harness runs.

## 3. Foundations (phase 1)

### `src/voyager_flyby/config.py`
Exactly the tunables from build.md's "Runtime config" block (paths, instrument names,
normalizer, Horizons, export/annotate constants). Paths as `pathlib.Path` relative to
the repo root (resolved from the module location so `inv` works from anywhere).

### `src/voyager_flyby/db.py`
- `connect()` → sqlite3 connection with `detect_types=sqlite3.PARSE_DECLTYPES`,
  explicitly registered adapter/converter for UTC-aware `datetime` (Python 3.12
  deprecates the implicit ones), foreign keys off (single-writer, keep it simple).
- `CREATE TABLE IF NOT EXISTS pipeline_state (...)` per build.md.
- `pipeline_state` helpers: `done_ids(conn, stage)`, `mark_done(conn, stage, pid)`
  (caller controls the transaction), `clear(conn, stage, product_id=None)`.
- `horizons_state_at(conn, t) -> (state | None, reason | None)` — linear interpolation
  between surrounding rows, `(None, reason)` outside range. Unused this turn, tested.

### `src/voyager_flyby/pipeline.py`
- `Stage` base: `name`, `depends_on: tuple[str, ...]`, `run(conn)`. Each concrete stage
  owns its table DDL (`ensure_schema(conn)`) and its resumability arithmetic (input set
  − `done_ids` → pending), using the db.py helpers.
- `STAGES` registry (ordered dict), `run_with_deps(name)` (topological, runs upstream
  stages first — they no-op when complete), and
  `mark_dirty(stage, product_id=None, cascade=False)` walking the reverse `depends_on`
  graph transitively for `--cascade`.

**Tests:** in-memory SQLite; fake two-stage pipeline; run twice → second run does zero
work; `mark_dirty` with/without `--cascade` redoes exactly the affected rows;
`horizons_state_at` interpolation and out-of-range reasons; timestamp round-trip
(UTC-aware in → UTC-aware out).

## 4. IO parsers (phase 2)

### `src/voyager_flyby/io/pvl.py`
`parse_label(bytes) -> dict` (normalized as in §1) and `to_json(dict) -> str`.

### `src/voyager_flyby/io/vicar.py`
`decode_image(fileobj_or_bytes) -> np.ndarray` — parse the ASCII VICAR label
(`LBLSIZE` first, then the full label from `LBLSIZE` bytes), require
`FORMAT='HALF'`, `INTFMT='LOW'`, `NLB=0`, `NBB=0`, read `NL×NS` int16 LE, return
`float32` array. Any unexpected field value → exception (fail the run).

**Fixtures:** `tests/fixtures/` gets a real-format `.LBL` snippet (copied text from
`VGISS_6101`, it's tiny) and a synthetic VICAR `.IMG` built by
`tests/fixtures/make_fixtures.py` (checked in, regenerates fixtures deterministically):
1000×1000 int16 with a known pattern, gzip-friendly. Tests assert parsed keys, unit
stripping, `"UNK"` handling, decoded array values/shape/dtype, and that malformed
headers raise.

## 5. Stages (phases 3–8, one per stage, in dependency order)

Each phase = stage module + its table DDL + unit tests + its `tasks.py` entry +
its Marimo notebook. Order: `ingest` → `qc` → `opus` → `horizons` → `normalize` → `cog`.

### `stages/ingest.py` (phase 3)
Per build.md §4.1, with the §0/§1 clarifications:
- Iterate `sorted(SOURCE_FILES_DIR.glob("*.tar.gz"))`. Per archive: Pass 1 streams
  `*/DATA/**/*.LBL`, parses, **skips** non-ISS `INSTRUMENT_NAME` and non-`_GEOMED`
  base names, upserts `image_metadata` (schema exactly as build.md's table; QC columns
  NULL). Pass 2 streams `*/DATA/**/*.IMG`, and for each product that is in
  `image_metadata` but not yet done: decode VICAR → assert `(1000, 1000)` float32 →
  pickle protocol 5 to `data/cache/images/{product_id}.pkl` → same-transaction
  `pipeline_state` row.
- Skip set = `done_ids('ingest')` **minus** products whose pickle is missing on disk.
- Any error anywhere: let the exception propagate — whole stage fails, per spec.
- Progress logging per archive (counts kept/skipped) so long runs are observable.

**Tests:** `make_fixtures.py` also builds `tests/fixtures/mini_volume.tar.gz`
(3 GEOMED products — 2 NA + 1 WA — plus one non-ISS label and one BROWSE decoy);
assert: non-ISS and BROWSE rows absent, metadata columns populated (incl. `"UNK"` →
NULL time on one product), pickles correct, rerun is a no-op, deleted pickle →
re-ingested.

### `stages/qc.py` (phase 4)
Per build.md §4.2. Loads `SATURN_BAD_IMAGES_JSON`, strips `.IMG` suffixes, sets the
three columns over the whole table each run, one `pipeline_state` row per row processed.
**Tests:** synthetic rows covering the `is_used` truth table and bad-list membership
(with and without the `.IMG` suffix in the JSON).

### `stages/opus.py` (phase 5)
Fetch (skip when `data/external/opus/{pid}.json` exists) + parse-and-load into
`opus_geometry` per build.md §4.3a. The absent-data-overrides-done rule applies here
exactly as for pickles: a `product_id` marked done whose raw JSON file is missing from
`data/external/opus/` is treated as pending (re-fetched and re-loaded). Field-name mapping kept as one dict at the top of
the module. **Tests:** parse-and-load against a committed real response fixture;
one `@pytest.mark.integration` test does a single live fetch and asserts the mapped
fields exist. During implementation I'll run the integration test once to lock down
the opusid derivation and field names, then commit the response as the fixture.

### `stages/horizons.py` (phase 6)
Fetch window `[min(image_time) − 1d, max(image_time) + 1d]` (NULL times ignored),
10-min cadence, raw text to `data/external/horizons/state.txt` (skip if present),
parse `$$SOE/$$EOE` into `horizons_state`, coverage check logs (never fails),
stage-scoped `pipeline_state` row `('horizons', '')`. **Tests:** parser against a
committed raw response fixture; coverage-check logic against synthetic times;
integration-marked live fetch.

### `stages/normalize.py` (phase 7)
Per build.md §4.4: ROI `image[20:980, 20:980]`, `np.percentile`, upsert
`histogram_norm(product_id, p01, p99)`. **Tests:** synthetic image with analytically
known percentiles; ROI actually excludes the border (plant a hot border pixel).

### `stages/cog.py` (phase 8)
Per build.md §4.5, exactly the given math (ROI-masked percentiles, full-frame clip and
centroid, spread with the outer parenthesization as specified, edge distance,
NULL row on `M == 0` **or on a failed image load**, per spec). **Tests:** single delta, uniform box, off-center Gaussian
(analytic centroid/spread within tolerance), all-zero image → NULLs, and a
symmetric-image case where spread matches the closed form.

## 6. Export (phase 9)

`export.py` per build.md §4.6: query + camera-by-date filter (warn-and-skip on unknown
instrument, though ingest should make that impossible), order `(image_time, product_id)`,
assert no NULL `image_time` (see §0.3), rescale via stored `p01/p99`, paste onto the
2000×2000 canvas at `[500:1500, 500:1500]`, optional 3-line annotation
(Pillow, `DejaVuSansMono.ttf` via a font-lookup helper with a clear error if absent),
PNG per frame, then `ffmpeg` exactly as configured. Output dir
`output/export_basic_{yyyyMMdd_hhmmss}/`. Untracked, not resumable.

**Tests:** frame-rendering unit test (given a synthetic image + thresholds, assert
canvas placement and uint8 values); camera-switch date-window selection logic as a
pure function with synthetic rows. ffmpeg invocation itself is exercised in the final
runbook, not in unit tests.

## 7. Notebooks (phase 10)

Six Marimo notebooks, `src/analysis/notebook_<stage>.py`, contents per build.md's
"Diagnostic notebooks" section, each reading only from SQLite/pickles via a small
shared helper (`src/analysis/` local import of `voyager_flyby.db`). Plotly for charts,
matplotlib-free. Each gets `inv notebook-<stage>` (runs `uv run marimo edit <path>`).
Notebooks are eyeball-verified in the runbook (no unit tests).

## 8. `tasks.py` (grows through phases 3–10)

`inv ingest | qc | opus | horizons | normalize | cog` (each runs its declared upstream
stages first via `run_with_deps`), `inv run-all`, `inv export --name basic [--annotate]`
(rejects unknown names), `inv mark-dirty <stage> [--product] [--cascade]`, `inv status`
(per stage: done vs pending counts; horizons shown as done/pending single row), and the
six `notebook-*` tasks. All Python entry points invoked through `uv run`.

## 9. Order of work & verification

| # | Phase | Proof it works |
|---|-------|----------------|
| 0 | Bootstrap | `uv run pytest` green on a trivial test; `pre-commit run -a` green |
| 1 | config/db/pipeline | resumability + dirty-cascade unit tests |
| 2 | io/pvl + io/vicar | parser unit tests vs fixtures |
| 3 | ingest | mini-volume tests; then **real run of `inv ingest`** (hours; resumable) |
| 4 | qc | truth-table tests; real `inv qc`; sanity-query counts |
| 5 | opus | fixture tests; one live integration fetch; real `inv opus` (long, resumable) |
| 6 | horizons | fixture tests; real `inv horizons`; coverage check output |
| 7 | normalize | unit tests; real `inv normalize` |
| 8 | cog | analytic unit tests; real `inv cog` |
| 9 | export | unit tests; real `inv export --name basic --annotate`; watch `video.mp4` |
| 10 | notebooks | launch each `inv notebook-*`, eyeball every panel |

Full-suite `uv run pytest` and `pre-commit run --all-files` must be green at the end of
every phase. The real-data runs in phases 3–9 are the acceptance test; the DB and
`inv status` tell us exactly how far the pipeline got at any point.

## 9b. Implementation notes (what reality changed during the build)

Recorded as encountered, per the working agreement:

- **The `pvl` PyPI library handled every real label** (units, `"UNK"`, multi-line
  strings, nested OBJECT blocks); no hand-rolled fallback was needed. Datetimes come
  back already UTC-aware.
- **OPUS serializes numbers as JSON strings** (`"14.812"`, `"1.077e+08"`) and uses
  JSON null for n/a; `parse_response` coerces accordingly. Verified slugs:
  `SURFACEGEOsaturn_phase1`, `SURFACEGEOsaturn_subobserverplanetographiclatitude1`,
  `SURFACEGEOsaturn_subobserverIAUlongitude1`, `RINGGEOringcenterdistance1`. The opusid
  is derived as `vg-iss-{craft}-{phase}-{cnnnnnnn}` from the label's
  INSTRUMENT_HOST_NAME + MISSION_PHASE_NAME (verified live: 200 for both a Saturn image
  and a dark frame).
- **sqlite3 decltype gotcha:** `PARSE_DECLTYPES` does not convert expressions like
  `MIN(image_time)` (no declared type), which silently returns strings. Caught by the
  live Horizons integration test. Fix: connection also enables `PARSE_COLNAMES`, and
  aggregate selects annotate columns (`AS "lo [TIMESTAMP]"`).
- **Horizons vector epochs are TDB;** stored as UTC without correcting the ~52 s (1980)
  offset — negligible at 10-minute cadence. Documented in stages/horizons.py.
- **CoG on a flat frame:** `p99 <= p01` makes the rescale undefined; treated the same
  as zero total mass (NULL diagnostics). This case sits between build.md's "M == 0" and
  "failed to load" clauses.
- **Notebook tasks do not force their stage to run first** — launching a diagnostic
  must not trigger an hours-long pipeline run; the notebook shows whatever data exists.
  Stage tasks do run their dependencies (via `pipeline.run_with_deps`). This is the one
  deliberate reading of CLAUDE.md's "tasks run their dependencies" rule.
- **Marimo idiom vs ruff:** cells end in a bare expression to display it; `B018` is
  ignored for `src/analysis/*` only.
- **Horizons caps a response at ~90k lines.** With the Jupiter volume in the DB the
  image-time span is ~23 months → ~100k rows at 10-minute cadence, so the fetch is
  chunked (≤40k rows per request) and the raw responses concatenated into `state.txt`;
  the parser already handles multiple `$$SOE` blocks and the loader dedupes boundary
  rows. Full run loaded 100,760 vectors with complete coverage.
- **OPUS fetch retries transient connection failures** (5 attempts, exponential
  backoff) after a real network blip killed the first ~17k-request run at 6,050. HTTP
  error statuses still fail hard; only connection-level errors retry.
- **Some real GEOMED products are 800×800, and their labels lie.** The first full
  ingest failed (by design) on `VGISS_6113/DATA/C34976XX/C3497646_GEOMED.IMG`: the PDS
  label declares `LINES = 1000`, but the VICAR data is 800×800 (`EDIT_MODE_ID "1:2"`,
  reduced readout; target IAPETUS). Since the label can't be trusted, this can't be
  filtered in Pass 1 — and failing forever would make ingest impossible to complete.
  Resolution (deviation from build.md's "any deviation fails the run"): a decoded
  GEOMED whose shape isn't 1000×1000 is a known product variant, not corruption; Pass 2
  rejects it with a logged warning and deletes its Pass 1 metadata row, so such
  products never enter the DB (same treatment as non-ISS). Wrong *dtype* still fails
  the run. Covered by a fixture product whose label claims 1000×1000 over 800×800 data.

## 10. Flagged for your attention (no blocking questions)

- §0.2: `product_id` normalized without `.IMG` — confirm you're happy with the bare form
  as the join key everywhere (bad-list JSON stays as-is; QC normalizes on load).
- §0.6: the Jupiter volume `VGISS_5102` will be ingested and pickled (~2–4 GB) then
  fully excluded by QC. Move it out of `source_files/` if you'd rather skip it.
- §0.7: expect roughly 60–80 GB under `data/cache/images/` for the full ingest.
- §0.3: dark/`UNK`-time frames get NULL `image_time`; export hard-asserts none are
  selected. If a real Saturn frame ever has an unknown time we'll revisit QC.
