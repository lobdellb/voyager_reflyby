# Turn 2 execution plan

Source of truth: `turns/2/build.md`.

## Restatement

Greenfield rebuild of the Voyager 1 Saturn flyby pipeline as a list of resumable stages (ingest → qc → opus / horizons → normalize / cog → untracked export), with:

- One SQLite DB (`data/cache/voyager_cache.sqlite`), one table per stage (or mutation of `image_metadata` for QC).
- `pipeline_state(stage, product_id)` as the only completion signal; dirty is row deletion.
- No cross-stage parallelism; no schema migrations; no CoG-centering or color stacking this turn.
- Diagnostic Marimo notebooks and invoke tasks for every stage.
- Tests first-class; pre-commit runs the full suite.

**Starting state:** empty project skeleton. Present today:

- `AGENTS.md` / `CLAUDE.md`, `.gitignore`, `.python-version` (3.12)
- `data/inputs/saturn_bad_images.json` (119 ids)
- `source_files/` → symlink to 22 `VGISS_*.tar.gz` volumes
- No `pyproject.toml`, `src/`, `tests/`, `tasks.py`, or pre-commit config

This turn implements everything in `build.md` end-to-end (code + tests + notebooks + tasks). Full multi-volume ingest / real export video is an operator run after the suite is green, not a gate on “code complete.”


## Decisions locked by this plan (resolve small build.md ambiguities)

These are implementation choices that keep us unblocked. Flag if any should change before build.

| Topic | Decision |
| ----- | -------- |
| `product_id` form | Use PVL `PRODUCT_ID` **verbatim**. Real labels are e.g. `C2783018_GEOMED.IMG` (with `.IMG`). The bad-image list uses the same form. Build.md’s bare `C1636936_GEOMED` example is shorthand only. |
| Bad-list matching | Load JSON as a set of strings; match exactly against `product_id`. No strip/rewrite unless a mismatch appears in tests. |
| `.gitignore` | Today ignores all of `data/`. Change to ignore `data/cache/`, `data/external/`, and keep `data/inputs/` tracked (already has `saturn_bad_images.json`). Also ignore `output/`, `scratch/`. |
| Horizons client | Use the public Horizons HTTP API via `urllib`/`requests` (no heavy SDK). Parse the standard vector table text. Exact query params tuned against a live or fixture response. |
| OPUS client | HTTP GET against the PDS RMS OPUS API; field map verified against one real response and recorded in `notebook-opus` / a short comment in `stages/opus.py`. |
| Font for `--annotate` | Resolve `ANNOTATE_FONT_NAME` via common system paths (`/usr/share/fonts/...`); if missing, fall back to Pillow default and log a warning (export still succeeds). |
| Export vs stages | Export is **not** a pipeline stage. It requires `normalize` data via JOIN; the `inv export` task will run `normalize` (and its deps) first so the join is non-empty, but does not write `pipeline_state`. |
| `run-all` | Stages through `cog` only (per build.md): ingest → qc → opus, horizons (after ingest) → normalize, cog (after qc). Order: topological by `depends_on`. |
| Integration tests | `@pytest.mark.integration` for live OPUS/Horizons fetch; default pytest (and pre-commit) exclude them via `addopts` or a marker filter. |
| Fixture policy | Tiny synthetic labels/images under `tests/fixtures/`; mini tarball built by a test helper or committed as a small crafted archive (prefer **generated in a conftest/factory** so we don’t check in multi‑MB binaries). Real-archive smoke is optional/manual. |


## Non-goals (do not implement)

As in build.md: Hough, registration/CoG-centering, color stacking, `cog_confidence`, near-CA hand work, any parallelism, ad-hoc export flags, schema migrations, non-ISS instruments past Pass 1 filter.


## Target layout (after build)

```
pyproject.toml
tasks.py
.pre-commit-config.yaml
src/voyager_flyby/
  config.py
  db.py
  pipeline.py
  export.py
  stages/{ingest,qc,opus,horizons,normalize,cog}.py
  io/{pvl,vicar}.py
src/analysis/notebook_{ingest,qc,opus,horizons,normalize,cog}.py
tests/
  conftest.py
  fixtures/          # tiny PVL/VICAR snippets + factory for mini_volume
  test_pvl.py
  test_vicar.py
  test_ingest.py
  test_qc.py
  test_normalize.py
  test_cog.py
  test_opus.py
  test_horizons.py
  test_pipeline.py
  test_export.py     # unit-level recipe logic where cheap
  test_db.py
data/inputs/saturn_bad_images.json
```


## Implementation phases

Work bottom-up so each phase is testable before the next. Within a phase, write tests alongside code and keep `uv run pytest` green before moving on.

### Phase 0 — Project scaffolding

1. Create `pyproject.toml` (package `voyager-flyby` / import `voyager_flyby`, Python 3.12, src layout).
   - Runtime deps: `numpy`, `pillow`, `requests` (or stdlib only for HTTP if preferred), `invoke`, `marimo`, `matplotlib` (notebooks), maybe `plotly` only if a notebook needs 3-D and matplotlib is awkward.
   - Dev deps: `pytest`, `pytest-cov`, `ruff`, `pre-commit`.
2. `uv sync` / lockfile as project convention requires.
3. Fix `.gitignore` for `data/cache`, `data/external`, `output`, `scratch` (keep `data/inputs`).
4. Add `.pre-commit-config.yaml`: ruff, pytest (+ cov if already configured), standard hooks (no big files, yaml/json, etc.) matching CLAUDE.md intent.
5. Stub empty package dirs + `tasks.py` shell (tasks filled as stages land).
6. Smoke: `uv run python -c "import voyager_flyby"`.

**Done when:** package installs; pre-commit config present; no production code yet.

---

### Phase 1 — Foundation: `config`, `db`, `pipeline`

1. **`config.py`** — all tunables from build.md (paths, instruments, PVL sentinels, shape, normalize, Horizons, export/annotate). Use `datetime`/`UTC` for camera switch window.
2. **`db.py`**
   - Connection helper with `detect_types=sqlite3.PARSE_DECLTYPES|PARSE_COLNAMES`, UTC datetime adapters/converters.
   - `ensure_schema()` or per-table creators called by stages: `pipeline_state`, `image_metadata`, `opus_geometry`, `horizons_state`, `histogram_norm`, `image_cog` (CREATE IF NOT EXISTS matching schemas).
   - Helpers: `mark_completed(conn, stage, product_id)`, `is_completed`, `list_pending`, `clear_stage` / cascade support data.
   - `horizons_state_at(conn, t) -> (state|None, reason|None)` linear interpolation (unit-tested; unused by stages this turn).
3. **`pipeline.py`**
   - Stage registry: name, `depends_on`, runner callable, table notes.
   - `run_stage(name)`: resolve deps (assert upstream not required to auto-run unless invoke does it), compute pending set, call runner, leave transactions to stages.
   - Dirty graph: cascade walks reverse `depends_on`.
   - Dependency graph for `run-all` topological order.
4. **Tests:** in-memory SQLite for pipeline_state insert/skip/dirty/cascade; horizons interpolation edge cases (exact hit, between rows, outside range, empty table).

**Done when:** foundation tests pass; no I/O stages yet.

---

### Phase 2 — I/O parsers

1. **`io/pvl.py`**
   - Parse PDS3-style keyword = value labels (quoted strings, bare tokens, units like `15.360 <SECOND>`, simple multi-line notes as needed for fields we care about).
   - Normalize `PVL_UNKNOWN_SENTINELS` (case-insensitive, strip quotes/whitespace) → `None`.
   - Absent keyword → `None`.
   - Do **not** null values that merely contain a sentinel substring (`UNKNOWN_MOON`).
   - Return a plain `dict` suitable for JSON dump into `pvl_json`.
2. **`io/vicar.py`**
   - Read VICAR header from bytes/file; size from `NL`/`NS`; data offset from `LBLSIZE`/`RECSIZE` (header-driven, never PDS LINES/LINE_SAMPLES).
   - Decode pixel data → `float32` ndarray of shape `(NL, NS)`.
   - Fail hard if truncated relative to **its own** header.
3. **Fixtures + tests** as specified in build.md Testing section (sentinels, disagreeing label vs VICAR shape, truncation raises).

**Done when:** parser unit tests pass.

---

### Phase 3 — Ingest

1. **`stages/ingest.py`**
   - Pass 1: stream each `SOURCE_FILES_DIR/*.tar.gz`; only `*/DATA/*_GEOMED.LBL`; skip non-ISS instruments and missing required fields (required missing → **fail stage**); upsert `image_metadata` (QC columns left NULL).
   - Pass 2: extract matching `.IMG`, decode via vicar, write `image_lines`/`image_line_samples`, pickle protocol 5, dtype assert float32 only.
   - Same transaction: metadata + pipeline_state row; pickle on disk before commit (or commit then verify; missing pickle ⇒ pending on restart).
   - Error policy: fail whole stage on unreadable structure; never fail on nullable unknown or off-shape.
2. **Mini-volume factory** for tests: 2–3 full 1000×1000 GEOMED products, one non-ISS, one BROWSE label, one `IMAGE_TIME="UNK"`, one 800×800 with lying label — assert completion and column/pickle outcomes per build.md.
3. Separate tests: missing required field raises; truncated IMG raises.

**Done when:** ingest tests pass on synthetic mini volume.

---

### Phase 4 — QC

1. **`stages/qc.py`**
   - Load bad list; for every `image_metadata` row set the five columns and `is_used` exactly as specified.
   - `pipeline_state('qc', product_id)` per row.
2. **Tests:** truth table including Saturn + full shape + timed but hand-flagged; Saturn + untimed; Saturn + 800×800; `target_name IS NULL` → not Saturn.

**Done when:** QC tests pass; downstream stages can filter `is_used = 1`.

---

### Phase 5 — Normalize + CoG

1. **`stages/normalize.py`**: ROI percentiles → `histogram_norm`; only `is_used = 1`.
2. **`stages/cog.py`**: Option B local-rescale centroid + spread + edge_dist; NULL diagnostics if `M == 0` or load failure (continue, still mark state? Prefer: write NULL row + mark completed so we don’t infinite-retry bad loads; document in code).
3. **Tests:** known p01/p99 image; CoG delta / box / Gaussian analytics.

**Done when:** both stages unit-tested.

---

### Phase 6 — OPUS + Horizons

1. **`stages/opus.py`**
   - Fetch: skip if `data/external/opus/{product_id}.json` exists; else HTTP fetch; fail stage on hard HTTP/parse structural failure (or retry policy: fail after clear error).
   - Parse-and-load into `opus_geometry`; map fields (adjust names after first real sample).
   - Pending set: all `image_metadata` product_ids (or only those without state); independent of `is_used` per build.md (“for each product_id in image_metadata”).
2. **`stages/horizons.py`**
   - Window from min/max non-null `image_time` ± pad; stage-scoped state `product_id=''`.
   - Fetch idempotent on `data/external/horizons/state.txt`.
   - Parse vectors; coverage log (out-of-range count + null image_time count) without failing.
3. **Fixtures:** committed sample OPUS JSON + Horizons text; unit tests for parse-and-load.
4. **Integration tests** (opt-in marker): one OPUS product fetch; one short Horizons span.

**Done when:** parse tests pass; integration tests skip by default.

---

### Phase 7 — Export

1. **`export.py`** — recipe `basic` only:
   - Join used images + histogram_norm; camera-by-date filter; order; canvas paste; optional annotate; PNG sequence; ffmpeg stitch.
   - Output dir `output/export_basic_{yyyyMMdd_hhmmss}/`.
2. **Tests:** pure functions where possible (camera filter, ordering, rescale math) on synthetic rows/arrays; mock ffmpeg or skip video step under unit test (e.g. `write_video=False` test hook or only assert PNG writing).

**Done when:** unit tests cover selection/rescale/paste; manual ffmpeg path documented via `inv export`.

---

### Phase 8 — Invoke tasks + status + dirty

Wire `tasks.py` (each task runs dependencies first):

| Task | Behavior |
| ---- | -------- |
| `inv ingest` | run ingest |
| `inv qc` | ensure ingest, run qc |
| `inv opus` | ensure ingest, run opus |
| `inv horizons` | ensure ingest, run horizons |
| `inv normalize` | ensure ingest+qc, run normalize |
| `inv cog` | ensure ingest+qc, run cog |
| `inv run-all` | topo through cog |
| `inv export --name basic [--annotate]` | ensure normalize (+deps), run export |
| `inv mark-dirty <stage> [--product] [--cascade]` | delete pipeline_state rows |
| `inv status` | per-stage done vs pending counts |
| `inv notebook-*` | `marimo edit` / `marimo run` each notebook |

**Tests:** pipeline dirty/cascade already in Phase 1; optional CLI smoke with tmp paths via env or monkeypatched config.

**Done when:** `inv status` works on empty DB; task graph matches build.md.

---

### Phase 9 — Diagnostic notebooks

Implement six Marimo notebooks under `src/analysis/` with the plots/tables listed in build.md. Notebooks read the live DB/paths from `config`; they are diagnostic-only (no writes). Keep them resilient to empty tables (show empty state rather than crash).

**Done when:** each `inv notebook-*` launches; no hard dependency on full ingest for importability.

---

### Phase 10 — Hardening pass

1. Full `uv run pytest` + ruff clean.
2. Pre-commit install/run on the tree.
3. Optional operator dry-run: `inv ingest` on one small volume if feasible, then qc → normalize → export basic on a filtered subset — **not required** for plan completion if runtime is multi-hour; note in plan outcome.
4. Fix any schema/doc drift discovered (especially OPUS field names) back into code comments / notebook text only (no turns/* edits unless asked).


## Dependency / build order (summary)

```
Phase 0 scaffolding
    → 1 config/db/pipeline
        → 2 pvl/vicar
            → 3 ingest
                → 4 qc
                    → 5 normalize + cog
                    → 7 export (after normalize)
                → 6 opus + horizons (parallelizable in human time; sequential in code)
        → 8 tasks (incrementally as stages land; finalize here)
        → 9 notebooks
    → 10 hardening
```

Suggested coding order for a single agent: **0 → 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → 10**, filling each stage’s invoke task when that stage lands (don’t wait until Phase 8 for stubs).


## Testing checklist (acceptance)

Mirror build.md Testing section:

- [ ] PVL sentinels / absence / non-substring nulling
- [ ] VICAR header wins over lying PDS dimensions; truncation fails
- [ ] Ingest mini-volume: non-ISS/BROWSE dropped; UNK time → NULL; 800×800 recorded; float32 pickles; required-field and truncate raise
- [ ] QC truth table (esp. Saturn+untimed, Saturn+wrong shape)
- [ ] Normalize known percentiles
- [ ] CoG analytic cases
- [ ] OPUS/Horizons parse fixtures; integration marked
- [ ] Pipeline resumability + dirty + cascade
- [ ] Export camera window + ordering + rescale (unit)
- [ ] Pre-commit suite green


## Operator commands (after implementation)

```bash
uv run inv run-all          # through cog; long (network + full ingest)
uv run inv status
uv run inv export --name basic --annotate
uv run inv mark-dirty normalize --cascade
uv run inv notebook-qc
```


## Open risks / watch items

1. **PVL parser scope** — real labels have multi-line `NOTE`/`DESCRIPTION` and occasional oddities. Parser only needs reliable extraction of the columns we store + full-dict JSON; prefer a small robust parser over a full PDS library unless a dep is clearly better.
2. **Ingest runtime / fail-loud** — one corrupt archive fails the whole stage by design; operator must exclude or fix upstream.
3. **OPUS field names** — verify on first successful fetch; keep full `opus_json` so remapping is cheap.
4. **Bad-list vs PRODUCT_ID** — currently both use `*_GEOMED.IMG`; if any row fails to match, fix load-time normalization once with a test.
5. **`.gitignore` vs tracked inputs** — must be fixed early or `data/inputs` stays untracked by accident.
6. **ffmpeg** — system dependency for video; document; unit tests should not require it for non-video assertions.
7. **Never commit** — agent does not `git commit`; user commits.


## Out of plan (explicit)

- Reading `turns/1/`, `turns/starting_state/`, or `retired/` for implementation ideas.
- Running full 22-volume ingest as a CI gate.
- Schema migration tooling.
- Any later-turn features (registration, color, temporal re-spacing, music).


## Success criteria for “plan executed”

1. All phases above implemented.
2. `uv run pytest` (default, no integration network) green.
3. `ruff` clean under project config.
4. Invoke tasks listed in build.md exist and declare dependencies.
5. Six notebooks present and launchable.
6. Spec behaviors for UNK times and 800×800 frames are covered by tests without requiring the full archive set.
