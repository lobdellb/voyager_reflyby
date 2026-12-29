# Turn 35 — plan

*Implements `turns/35/brief.md`. Read the brief first: it holds the reasons, and
this file holds the steps. Built in five phases by subagents, each phase checked
by a reviewer (the planning context) before the next starts (§1).*

## 0. Ground rules for every phase

- **Never commit.** **Never run `register`** (the 46-minute stage). Its re-run is
  the next turn. **Never drop or rebuild a table in the real cache DB**
  (`data/cache/voyager_cache.sqlite`) unless the phase says so explicitly; reading
  it is fine. Destructive steps run first on a copy (§1.2).
- Run everything through `uv` (`uv run pytest`, `uv run inv …`). Edit with the
  editor tool, never by scripted string replacement (`CLAUDE.md`: silent
  no-ops have shipped). After `ruff format`, revert any file you did not mean
  to touch (`git checkout <file>`). `ruff format` has reformatted untouched files
  in this repo before.
- Write tests as you go. The full suite (`uv run pytest`) must pass at the end of
  every phase. Baseline before turn 35: 529 passed, 34 deselected.
- Match the surrounding code's idiom: module docstrings that explain *why*,
  `sqlite3.Row`-style access, `config.*` for every tunable, `KI-N` references.
- **Report at the end of each phase:** files changed; tests added; the phase's
  check results verbatim (geometry diff output, test counts); and anything you
  deviated from in this plan, with the reason. A deviation you don't report is a
  defect.

## 1. Execution protocol

### 1.1 Roles

- **Builder:** one subagent per phase, given this plan, the brief and the phase
  number. It builds only that phase.
- **Reviewer:** the planning context. After each phase it reads the diff, re-runs
  the phase's checks itself (it does not trust the report), runs the full suite,
  and checks the work against the brief. It either sends the builder fixes or
  passes the phase. It also performs the steps marked **[reviewer]**.

### 1.2 Safety copies [reviewer, before phase 1]

1. `cp data/cache/voyager_cache.sqlite data/cache/voyager_cache_pre_turn35.sqlite`.
   This is a full backup and is never written to.
2. `uv run inv export-overrides`, so the checked-in v1 JSON is current.
3. Confirm that `data/cache/golden/geometry_pre_refactor.json` exists (8,808 frames).
   If it is missing, regenerate it with `scratch/geometry_snapshot.py pre_refactor`
   **before** any code changes.
4. Render the reference sample with today's code (for phase 2's comparison):
   `uv run inv export --name saturn_stabilized --since 1980-10-31 --until 1980-11-01
   --no-annotate` (covers frame 4223: pinned, rotation and scale deltas,
   source-centred), plus one seeded frame's day and one ordinary approach day,
   chosen from the golden snapshot (`register.status == "seeded"`). Record the run
   directories in `scratch/turn35_reference_renders.txt`.

A scratch DB for destructive trials is made per phase as
`cp data/cache/voyager_cache_pre_turn35.sqlite data/cache/scratch_turn35.sqlite`
and opened with `db.connect(path)`. Every function that touches the DB already
takes a `conn`; tasks take `--db PATH` where this plan adds one.

### 1.3 Expected geometry diff, per phase

| after phase | expected `inv geometry-diff pre_refactor <tag>` |
|---|---|
| 1 | none (new code computes the snapshot; nothing else switched) |
| 2 | none |
| 3 | none (migrated pins reproduce `final`) |
| 4 | none (goal B changes no value; it only adds checks) |
| 5 | none |

"None" means no frame's `base`, `after_register` or `final` centre, rotation or
zoom differs by more than 1e-6. Any other result stops the turn until the
reviewer understands it.

## 2. Phase 1 — `placement.py`: the composer, the frame sequence, the snapshot tools

**No caller is switched in this phase.** The new module is built alongside the
old code and proven against the golden snapshot.

### 2.1 New module `src/voyager_flyby/placement.py`

The module docstring states §2 of the brief: the three layer kinds, the fixed
order, the units, the pivot, and why rotation and scale are applied once and last.

```python
LAYER_ORDER = ("base", "register", "override")   # the one place the order is defined

class Transform(NamedTuple):           # what a renderer consumes
    zoom: float
    rotation_deg: float
    center_row: float                  # source px placed at the canvas centre
    center_col: float

class Pin(NamedTuple):                 # the hand override (brief §2.3)
    center_row: float                  # absolute, source px
    center_col: float
    rotation_delta_deg: float
    scale_factor: float

def compose(base: Transform,
            register_delta: tuple[float, float] | None,   # canvas px at base zoom
            pin: Pin | None,
            upto: str = "override") -> Transform:
    """The single formula. Pure; no DB."""
```

`compose` semantics, which are exactly today's `select_frames` fold plus
`effective_geometry`:

1. Start from `base`.
2. If `upto` reaches `"register"` and there is a delta:
   `center += delta / base.zoom` (guarding `max(zoom, 1e-6)`, as today).
3. If `upto` reaches `"override"` and there is a pin: the centre becomes
   `pin.center_*`, `rotation_deg += pin.rotation_delta_deg`, and
   `zoom *= pin.scale_factor`.

`upto` is validated against `LAYER_ORDER` (raise on unknown).

### 2.2 Layer adapters (same module)

Each adapter loads its table once into `{product_id: value}`.

- **Base:** `saturn_centered_scaled` → `Transform(zoom, rotation_deg, center_row,
  center_col)`. `zoom` NULL → no base, and `FrameSequence.transform` returns `None`
  (the renderer falls back as today).
- **Register:** `register` → a canvas delta. **This turn the delta is
  `(drow * base.zoom, dcol * base.zoom)`**, *not* `canvas_drow/dcol`. Reason: the
  `KI-45` rows' `canvas_*` were scaled at the old zoom, and reproducing the film
  requires the source-px columns. The adapter's docstring says so and cites `KI-45`.
  After the re-run turn, `canvas_drow == drow * zoom_used == drow * base.zoom`, and
  the adapter can switch to `canvas_*` with an expected diff of none.
- **Override:** phase 1 reads today's delta-form `register_override` and converts
  each row to a `Pin` using that frame's base and register values
  (`pin = base.center + drow + canvas_d / base.zoom`). Phase 3 replaces this with a
  direct read of the pin columns. Missing table → no pins.

### 2.3 `FrameSequence` (same module)

```python
class FrameSequence:
    @classmethod
    def load(cls, conn, *, limit=None, since=None, until=None) -> "FrameSequence"
    rows: list[dict]          # film order; per-frame metadata (below), base geometry only
    def index(self, pid) -> int | None
    def transform(self, pid, upto="override") -> Transform | None
    def row(self, pid, upto="override") -> dict      # metadata + zoom/rotation_deg/center_* from transform()
    def window(self, pid, before=0, after=0, upto="override") -> list[dict]   # clipped at sequence ends
```

- **Frame selection moves here from `export.select_frames`, unchanged in
  behaviour.** That covers `is_used`, the instrument check, `EXPORT_EXCLUDED_FILTERS`,
  `since`/`until`, the dwell-window cut, `select_camera`, the unnormalized-frame
  error, the "nothing to export" error, and `limit`. `select_camera` moves to
  `placement.py`, and `export` re-exports it (`from voyager_flyby.placement import
  select_camera`) so its tests and callers keep working.
- **Metadata columns** are exactly those `select_frames` returns today:
  `product_id, image_time, instrument_name, filter_name, p01, p99`; the
  `spice_geometry` fields (`saturn_col, saturn_row, has_pointing,
  saturn_eq_radius_px, saturn_polar_radius_px, pole_pos_angle_deg`); and the
  `saturn_centered_scaled` fields (`zoom, paste_row, paste_col, center_row,
  center_col, centering, rotation_deg`). In `rows`, `zoom/center_*/rotation_deg`
  are **base** values. `row(pid, upto)` overwrites them with the composed values.
  Every join stays a LEFT join and optional tables stay optional, as today.
- `placement.py` **must not import `export`.** `export` imports `placement`.
  This is what breaks the `register` ↔ `export` cycle.

### 2.4 `export.select_frames` becomes a compatibility wrapper

`select_frames(conn, limit, since, until)` returns
`[seq.row(pid, upto="register") for pid in seq]`, which is today's semantics
exactly (register folded, override not applied). It returns dicts, not
`sqlite3.Row`s; check every caller's use (`r["x"]`, `row.keys()`, `"x" in
row.keys()`), since both support those. The docstring says it is kept for the parked callers
(`experiments/synth_render.py`, `src/analysis/notebook_centering.py`) and that
new code uses `FrameSequence`.

### 2.5 Snapshot and diff tasks

- `placement.snapshot(conn) -> list[dict]`. Same record shape as
  `scratch/geometry_snapshot.py`: `frame, product_id, image_time, centering, base,
  register, after_register, override, final`, so it can be diffed against the
  existing golden file. `after_register` = `transform(upto="register")`; `final`
  = `transform(upto="override")`; `override` is the pin (or null).
- `placement.diff(a, b, tol=1e-6) -> report`. Matches records by `product_id`.
  Reports frames only in `a` / only in `b`, and for each of `base`,
  `after_register`, `final` × {`zoom`, `rotation_deg`, `center_row`, `center_col`}
  the count beyond `tol` and the 10 largest changes.
- `inv geometry-snapshot --tag T [--db PATH]` writes
  `data/cache/golden/geometry_<T>.json`. `inv geometry-diff A B [--tol] [--expect-none]`
  prints the report; `--expect-none` exits non-zero on any difference.

### 2.6 Tests (`tests/test_placement.py`)

- `compose`: the worked example from brief §2 (frame 4223's numbers) to 1e-9;
  each `upto` level; pin replaces centre whatever the register delta; rotation
  and scale deltas apply about the pinned centre; unknown `upto` raises.
- `compose` agrees with today's `export.effective_geometry` over a grid of random
  bases, deltas and overrides (this is the "one formula" proof while both exist).
- `FrameSequence` vs `export.select_frames`: same ids, same order, same metadata,
  on the existing `test_export.py` fixtures (reuse their builders).
- `window` clipping at both ends; `index` of unknown id is `None`.
- `diff` reports a planted change and an only-in-one-file frame.

### 2.7 Phase 1 check

`inv geometry-snapshot --tag phase1` (real DB, read-only), then
`inv geometry-diff pre_refactor phase1 --expect-none` passes; the full suite passes.

## 3. Phase 2 — switch the core callers to `FrameSequence` and `compose`

| caller | change |
|---|---|
| `stages/register.py` `RegisterStage.frames` | builds from `FrameSequence.load(conn)` with `upto="base"` geometry. Remove the `export` import and the "re-read the raw centre" workaround (its comment explains a cycle that no longer exists; delete it). `cog_row/col` joined as today. |
| `stages/register_jump.py` | unchanged in logic; keeps calling `RegisterStage().frames(conn)`. |
| `export.run_export` | `seq = FrameSequence.load(conn, limit, since, until)`; per frame, `render_row = seq.row(pid, upto="override")`. Delete the inline `register_override` load and the `effective_geometry` merge; the composer now does both. Recipes are unchanged: `saturn_centered_scaled` uses zoom and centre and ignores rotation, `saturn_stabilized` adds rotation. Add one line to each recipe's docstring saying which `Transform` fields it consumes. |
| `export.effective_geometry` | becomes a thin wrapper: it builds a `Pin` from a delta-form override (or candidate) relative to `base_row` (a row composed `upto="register"`) and calls `placement.compose`. The annotation tool still calls it for previews. One formula, not two. |
| `annotate.frame_context` | uses `FrameSequence`; `current`/`prior` are `seq.row(pid, upto="register")` (what the tool overlays its candidate delta on, as today). |
| `jump_triage.run` / `render_pair` | uses `FrameSequence` rows at `upto="register"` (today's semantics: diagnostics see un-overridden geometry). |

Parked callers (`synth_render`, `notebook_centering`, `filter_compare`'s docstring)
stay on the `select_frames` wrapper. Don't edit them.

### 3.1 Phase 2 check

- `inv geometry-diff pre_refactor phase2 --expect-none`.
- Re-render the §1.2 reference sample with the new code. Compare it with the
  reference PNGs: report how many frames are byte-identical and, for any that are
  not, the max absolute pixel difference. Pixel identity is **not** required
  (brief Q2); a non-identical frame is explained or fixed, not waved through.
- `grep -n "from voyager_flyby import.*export\|import export" src/voyager_flyby/stages/`
  is empty.

## 4. Phase 3 — the hand override becomes a pin

### 4.1 New `register_override` schema

```sql
CREATE TABLE IF NOT EXISTS register_override (
  product_id            TEXT PRIMARY KEY,
  pin_center_row        REAL NOT NULL,   -- absolute, source px (brief §2.3)
  pin_center_col        REAL NOT NULL,
  rotation_delta_deg    REAL NOT NULL,   -- delta on base rotation
  scale_factor          REAL NOT NULL,   -- multiplier on base zoom
  auto_refined          INTEGER,
  e_at_flag             REAL,
  delta_e_at_flag       REAL,
  attribution_at_flag   TEXT,
  authored_base_zoom          REAL,      -- stamps: the geometry this was authored against
  authored_base_rotation_deg  REAL,
  authored_base_center_row    REAL,
  authored_base_center_col    REAL,
  authored_register_drow      REAL,
  authored_register_dcol      REAL,
  updated_at            TEXT
)
```

The override adapter (§2.2) now reads the pins directly.
`FrameSequence.override_review()` returns `[(pid, reason)]` for overrides with a
rotation or scale delta (`rotation_delta_deg != 0` or `scale_factor != 1`) whose
`authored_base_zoom`/`authored_base_rotation_deg` differ from the current base by
more than 1e-9. Pure translation pins never need review: they are absolute.

### 4.2 Migration (one-off; `annotate.migrate_overrides_to_pins(conn)`, task `inv migrate-overrides [--db PATH]`)

In one transaction:
1. Refuse if the table is already in the new shape (idempotent: report and
   return).
2. For each old row: the pin is that frame's composed `final` centre (base +
   `register` drow/dcol + `canvas_d / base.zoom`), computed with phase 1's
   adapter. The stamps are that frame's current base and `register` values.
3. Create `register_override_new`, insert, then verify: same row count; every
   pin equals `FrameSequence(...).transform(pid)` from **before** the migration
   to 1e-9.
4. `DROP TABLE register_override; ALTER TABLE register_override_new RENAME TO
   register_override;` and commit. On any failure, roll back and leave the old
   table untouched.

**[reviewer]** Run it on `data/cache/scratch_turn35.sqlite` first and diff.
Then confirm the backup from §1.2 exists, run it on the real DB, and run
`inv export-overrides` (v2).

### 4.3 Annotation tool: save path and edit state only

- `save_route` receives a delta (as today). It converts to a pin using
  `frame_context(...)["current"]` (the row composed `upto="register"`):
  `pin = current.center + canvas_d / current.zoom`. It writes the stamps from the
  same row and the current `register` row.
- `_edit_state(override)` converts a stored pin back to the tool's delta:
  `canvas_d = (pin - current.center) * current.zoom`. It needs `current`, so its
  signature gains the frame row.
- `prior.png` uses the stored pin through `placement.compose` (via
  `effective_geometry`'s pin path).
- `save_override`/`get_override` take and return the new columns.
  `ranked_group`'s `has_override` is unchanged.
- No frontend (`annotate_static/`) change. If one turns out to be needed, stop
  and report.

### 4.4 Backup format v2

`export_overrides` writes `format: 2` with the new columns (and keeps the
`context` block). `import_overrides` accepts v2 directly and **v1** by converting
with that file's own `context` (`pin = base_center + register_d + canvas_d /
base_zoom`, stamps from `context`). The `units` block is rewritten for pins.

### 4.5 Tests

- Migration on a fixture: pins equal the pre-migration composed `final`; running
  it twice is a no-op; a planted failure rolls back and leaves the old table intact.
- Save → get round trip in pin form; `_edit_state` inverts `save_route`'s
  conversion to 1e-9.
- **A pin holds when `register` changes:** change a fixture frame's `register.drow`
  and assert that `transform(pid)` is unchanged for the pinned frame and changed
  for an unpinned one.
- `override_review` flags a rotation-delta override after its base rotation
  changes, and does not flag a translation-only pin.
- Export/import round trip in v2; v1 import of a fixture file gives the same pins.
- Update the existing `tests/test_annotate.py` / `test_annotate_server.py` cases
  to the new schema.

### 4.6 Phase 3 check

`inv geometry-diff pre_refactor phase3 --expect-none` against the **migrated** real
DB; the suite passes; `data/inputs/register_overrides.json` is v2 with 109 entries.

## 5. Phase 4 — goal B: stale inputs are loud

### 5.1 `Stage` interface additions (`pipeline.py`)

```python
class Stage:
    name: str; depends_on: tuple[str, ...]
    table: str | None                         # its output table (None for qc / stage-scoped)
    VERSION: int = 1                          # bump by hand when logic changes output (Q13)
    expensive: bool = False                   # Q10
    config_exclude: dict[str, str] = {}       # key -> one-line reason it cannot affect output
    stamps: dict[str, tuple[str, str]] = {}   # own column -> (upstream table, column)
    def pending(self, conn) -> set[str]       # product_ids still to do; default: is_used minus done
```

- **`expensive = True`:** `ingest` (90 min), `cog` (47 min), `normalize` (9 min),
  `saturn_centered_scaled` (15 min measured on a full run), `register` (46 min),
  `opus` and `horizons` (network). Everything else is cheap.
- `pending` overrides: `register` = film frames (`FrameSequence`) without a
  `pipeline_state` row; `horizons` = `{''}` if not done; `register_jump` = film
  frames without a row.

### 5.2 Config fingerprints (`stage_config` table)

```sql
CREATE TABLE IF NOT EXISTS stage_config (
  stage TEXT NOT NULL, key TEXT NOT NULL, value_repr TEXT NOT NULL,
  recorded_at TIMESTAMP NOT NULL, PRIMARY KEY (stage, key))
```

- **The key set is derived at runtime, not declared.** `configscan.config_keys(module)`
  is an AST walk over the stage's module and, transitively, every `voyager_flyby`
  module it imports, including imports inside functions. It collects `config.NAME`
  attribute reads. It does **not** follow `config`, `db` or `pipeline` (`pipeline`
  imports every stage through `registry()`, which would merge all key sets).
  Fingerprint = derived keys − `config_exclude`, plus `__VERSION__`. `value_repr =
  repr(getattr(config, key))`.
- A derived key set means a code edit that starts reading a new key changes the
  fingerprint and dirties the stage. That is correct: a new dependency can change
  the output.
- **Bootstrap (Q11):** a stage with no `stage_config` rows records its current
  fingerprint the first time `run_with_deps` sees it, and is not dirtied.

### 5.3 Stamps

- **Adding a nullable column is allowed without a drop**, the same exception SPEC
  already makes for indexes, because it changes no stored value. New helper
  `db.ensure_columns(conn, table, {col: "REAL"})` appends missing columns. Each
  stage's `COLUMNS` string gets the new columns **at the end** (ALTER appends), so
  `assert_schema` stays exact.
- `register`: `stamps = {"zoom_used": ("saturn_centered_scaled", "zoom"),
  "in_base_center_row": ("saturn_centered_scaled", "center_row"),
  "in_base_center_col": ("saturn_centered_scaled", "center_col")}`.
  The two `in_*` columns are new. `RegisterStage.run` writes them from the raw
  base centre it already uses.
- `register_jump`: `stamps = {"in_register_canvas_drow": ("register", "canvas_drow"),
  "in_register_canvas_dcol": ("register", "canvas_dcol"),
  "in_base_zoom": ("saturn_centered_scaled", "zoom")}`. All new; written at run.
- **A NULL stamp counts as stale.** Existing rows therefore read as stale until
  re-run. That is true of `register` anyway (`KI-45`), and `register_jump`
  depends on it.
- Generic check, per stage with stamps: `SELECT t.product_id FROM <table> t JOIN
  <up> u USING (product_id) WHERE t.<col> IS NULL OR ABS(t.<col> - u.<ucol>) > 1e-9`.

### 5.4 `pipeline.freshness(conn, stages) -> list[Stale]`

`Stale(stage, kind, product_ids, reason)`, where `kind ∈ {"config", "stamp",
"pending"}`. Reasons are human-readable: `SCALE_REGIME_B_START changed
1980-11-01 00:00:00+00:00 → 1980-10-25 21:29:22+00:00`; `zoom_used ≠
saturn_centered_scaled.zoom on 4983 frames`; `4983 frames have no stamp`.

### 5.5 `run_with_deps(conn, name, stages=None, yes=False)`

1. Compute `freshness` for the dependency chain.
2. For each **config** mismatch: mark the stage dirty with `--cascade` **and record
   the new fingerprint in the same transaction**, so an interrupted re-run does not
   re-dirty already-redone rows. Print one line per stage naming the keys, and the
   cascade.
3. For each **stamp** mismatch: mark those product_ids dirty (cascading by product).
   For `register`, dirty from the **earliest** stale frame in film order to the end,
   because the chain carries state forward. Print it.
4. Run stages in order. Before running an `expensive` stage with non-empty
   `pending`: if `not yes`, print `"<stage>: N items pending (<reasons>). This is
   an expensive stage (~M min). Re-run with --yes to start it."` and raise
   `NeedsConfirmation`, which the task layer turns into a non-zero exit with no
   traceback.

Every stage task in `tasks.py` gains `--yes` (through `_run_stage(name, yes)`).
**`inv run-all` goes through the same gate.** It loops over stages calling
`run_with_deps` semantics (freshness, then the expensive check) rather than calling
`stage.run` directly; no side doors (brief 5.1).

### 5.6 `register` joins `pipeline_state`

- `RegisterStage.run` resumes from the first film frame without a `pipeline_state`
  row (not from `status IS NOT NULL`), writes `db.mark_done` per frame in the same
  transaction as its row, and reconstructs chain state from the previous frame's
  row as today. Dirtying frame k means every later frame is pending (5.5 step 3
  guarantees this).
- **One-off backfill [reviewer, real DB]:** `inv backfill-register-state` inserts
  `pipeline_state` rows for every `register` row with `status IS NOT NULL`. It is
  honest bookkeeping ("these rows were computed"); staleness is the stamps' job.
  Run it on the scratch DB first. Run `inv status` afterwards and see `register`
  reported stale by stamp (expected).
- Delete the `limb_fit` rows from `pipeline_state` in the same one-off task (Q8).

### 5.7 Export and the annotation tool

- `run_export(..., allow_stale=False)` calls `freshness` (read-only; it never
  dirties) for every stage it reads (`normalize, spice, saturn_centered_scaled,
  register`) and checks that every film frame has a base and register row. On any
  problem without `allow_stale`, raise `StaleInputs` listing them; `inv export`
  prints them and exits non-zero. With `--allow-stale`: write the list to
  `<run_dir>/stale.txt` and add a line `STALE INPUTS: see stale.txt` to every
  frame's annotation (forcing annotation on, as `--triage` does).
- Every export writes `<run_dir>/override_review.txt` (possibly empty) from
  `FrameSequence.override_review()`.
- `inv annotate-jumps --allow-stale` skips the `register_jump` gate and prints a
  warning. Without it the task goes through `run_with_deps` as today, and so is
  blocked until the re-run turn. That is expected, and goes in SPEC.

### 5.8 `inv status`

Adds a "freshness" section: `freshness()` for all stages, read-only, one line per
`Stale`, plus the override review count. It never dirties anything.

### 5.9 Tests

- `configscan`: finds `config.X` in a module, through `from voyager_flyby import m`,
  `from voyager_flyby.m import f`, and a function-local import; does not follow
  `pipeline`/`db`/`config`. For the real stages: `saturn_centered_scaled`'s set
  contains `SCALE_REGIME_B_START`, `register`'s set contains
  `EXPORT_EXCLUDED_FILTERS` (through `placement`) and contains **no** key used only
  by `export` (e.g. `ANNOTATE_FONT_SIZE`). Every `config_exclude` key is in that
  stage's derived set (no dead exclusions).
- **`KI-45` replay (fixture DB):**
  1. Run base and `register` fixtures; change `config.CAMERA_SWITCH_START` and
     `SCALE_REGIME_B_START` together (monkeypatch both, as the alias does), then
     call `run_with_deps("register_jump")`. Assert that `saturn_centered_scaled` is
     dirtied with a message naming the key, that `register` is pending, and that
     `NeedsConfirmation` is raised for `register` without `yes`.
  2. Rewrite `saturn_centered_scaled.zoom` behind the pipeline's back (direct
     `UPDATE`, as turn 23 effectively did), then call `freshness`. Assert that a
     `register` stamp mismatch is reported; `run_export` raises `StaleInputs`;
     `run_export(allow_stale=True)` writes `stale.txt`.
- Bootstrap records a baseline and dirties nothing. A config change records the new
  fingerprint at dirty time, so the second call dirties nothing more.
- `VERSION` bump dirties the stage.
- `register` resume from `pipeline_state`, after dirtying a middle frame,
  recomputes from there to the end and not before.
- `run-all` hits the expensive gate.

### 5.10 Phase 4 check [reviewer, real DB, after the backfill]

- `inv status` reports `register` stale by stamp: the zoom mismatch on 4,983 film
  frames, plus NULL centre stamps on all of them. `register_jump` is stale too. If
  `register` is *not* flagged, the check is broken (brief §6) and the phase fails.
- `inv export --name saturn_stabilized --limit 5` refuses with that list.
  `--allow-stale --limit 5` renders, with `stale.txt` and the banner.
- `inv register` (no `--yes`) exits non-zero with the confirmation message, **and
  does not start**.
- `inv geometry-diff pre_refactor phase4 --expect-none` passes.

## 6. Phase 5 — documentation and close-out

- **`SPEC.md`:**
  - Architecture: the `Stage` interface additions, `stage_config`, stamps,
    `freshness`, the expensive gate, and "no side doors".
  - Rewrite **Runtime config**: config edits auto-dirty, the key set is derived,
    plus `config_exclude` and `VERSION`.
  - Storage: the `ensure_columns` exception for nullable stamp columns.
  - Sub-package layout: `placement.py`, `configscan.py`.
  - Frame-to-frame registration: `pipeline_state`, stamps, and the adapter's
    `drow * base.zoom` note.
  - Export: `FrameSequence`, `compose`, the layer order, `--allow-stale`,
    `stale.txt`, `override_review.txt`.
  - Annotation tool: pins, the save-path conversion, migration, and backup v2.
  - Invoke tasks: `geometry-snapshot`, `geometry-diff`, `migrate-overrides`,
    `backfill-register-state`, `--yes`, `--allow-stale`, `--db`.
  - A short "Geometry model" subsection holding brief §2 (convention plus worked
    example).
- **`KNOWN_ISSUES.md`:**
  - `KI-45`: prevention shipped; the repair is the next turn; until then export
    needs `--allow-stale` and `annotate-jumps` needs `--allow-stale`.
  - `KI-44`: v2 format.
  - New entries for compromises made in this turn. At least:
    - the static key scan cannot see dynamic access (`getattr(config, …)`);
      none exists in stage code today;
    - `VERSION` relies on remembering to bump it;
    - `select_frames` survives as a wrapper for parked code;
    - `register_jump` and the tool are blocked until the re-run;
    - anything else a phase reported as a deviation.
- `tasks.py` docstrings for every new and changed task.
- Final: `uv run inv lint`, the full suite, and
  `inv geometry-diff pre_refactor final --expect-none`.
- **Proposed `CLAUDE.md` workflow addition** (the user decides; the builder does
  not edit `CLAUDE.md`): "`plan.md` states the expected geometry diff; the build
  snapshots before and after and checks it (`inv geometry-diff`)."

## 7. Risks the reviewer watches for

- **A frame-list difference** between `FrameSequence` and the old `select_frames`
  (phase 1). It would show up as "only in A/B" frames in the diff; any non-zero
  count fails the phase.
- **The register adapter reading `canvas_*`** instead of `drow * base.zoom`. That
  would show as an `after_register` diff on exactly the 4,983 `KI-45` frames.
- **A pin conversion sign or zoom error** (phase 3). It would show as a `final`
  diff on override frames only.
- **The expensive gate starting `register` anyway**, for example via `run-all` or a
  task that calls `stage.run` directly. Phase 4's check runs `inv register`
  without `--yes` and confirms nothing started.
- **Over-wide config key sets.** The reviewer reads every stage's derived set in
  phase 4 and questions anything surprising, before a baseline is recorded on the
  real DB.
