# How the code is structured

Where things are, and the machinery every stage shares: completion tracking,
stale-input detection, the geometry model that places a frame, storage and
configuration. What each stage computes is in `docs/reference/stages.md`; the
idea behind the whole pipeline is in `docs/how-it-works.md`.

## Repository layout

```
├── source_files/        # PDS archive volumes, read-only input (gitignored; often a symlink)
├── data/
│   ├── inputs/          # hand-curated decisions, checked in (docs/operating.md)
│   ├── cache/           # derived artifacts and resumable state (gitignored)
│   │   ├── voyager_cache.sqlite   # the pipeline database: one table per stage
│   │   ├── images/                # one pickled NumPy array per ingested image
│   │   ├── repair_masks/          # the repair_mask stage's per-camera masks
│   │   └── golden/                # geometry snapshots (inv geometry-snapshot); not derived
│   └── external/        # downloaded OPUS, Horizons and SPICE data (gitignored)
├── output/              # renders and review sheets, one timestamped folder per run (gitignored)
├── src/
│   ├── voyager_flyby/   # the pipeline package
│   └── analysis/        # Marimo diagnostic notebooks
├── tests/               # pytest suite and small fixtures
├── studies/             # one-off investigations kept as a record; never imported
├── scratch/             # scratch space for experiments (gitignored)
├── turns/               # the brief and plan of each development iteration (frozen)
├── docs/                # how it works, setup, operation, reference
├── tasks.py             # invoke tasks: every way to run anything
└── pyproject.toml
```

Each distinct kind of heavy file gets its own subdirectory of `data/cache/`.
`data/cache/golden/` is the exception to "derived": its snapshots record the
geometry at a past moment and cannot be regenerated, so never delete it with the
rest of the cache.

## The package: `src/voyager_flyby/`

```
src/voyager_flyby/
├── config.py           # all runtime tunables
├── db.py               # connection, CREATE TABLE IF NOT EXISTS,
│                       #   timestamp adapters, pipeline_state helpers,
│                       #   Horizons interpolation helper
├── pipeline.py         # Stage base class, dependency graph, dirty-tracking,
│                       #   config fingerprints, stamps, freshness, the gate
├── configscan.py       # derives a stage's config key set by AST walk
├── placement.py        # the geometry model: Transform, Pin, compose,
│                       #   FrameSequence (film frame list + layers),
│                       #   snapshot/diff; must not import export
├── stages/
│   ├── ingest.py
│   ├── qc.py
│   ├── opus.py
│   ├── horizons.py
│   ├── normalize.py
│   ├── cog.py
│   ├── spice.py
│   ├── saturn_centered_scaled.py
│   ├── orb_common.py    # film frames, stored keypoints, digests
│   ├── orb_features.py
│   ├── orb_blemishes.py
│   ├── orb_matches.py
│   ├── rotation_fix.py
│   ├── orb_links.py
│   ├── orb_solve.py
│   └── repair_mask.py   # the reseau/blemish repairs, per camera
├── spice_geom.py       # pure geometry maths (numpy only, kernel-free)
├── scale_schedule.py   # scale/centre/rotation maths
│                       #   (numpy only, no DB, Pillow or SPICE)
├── stretch.py          # the ROI and the two percentile thresholds, with the
│                       #   missing-data floor (numpy only); shared by the
│                       #   normalize stage and triage's `pipeline` panel
├── pointing_check.py   # is this frame's pointing contradicted by its own
│                       #   pixels (numpy only); consumed by
│                       #   saturn_centered_scaled
├── orb.py              # the blurred view, ORB keypoints, blemishes,
│                       #   matches, the similarity fit, the shift vote;
│                       #   binary columns (numpy + OpenCV, no DB)
├── align.py            # the least-squares position and rotation
│                       #   solves, the pinning review, the ring-axis gate
│                       #   (numpy/scipy/OpenCV, no DB)
├── register.py         # phase correlation at output scale (numpy + PIL);
│                       #   kept for the annotation tool's auto-register
├── export.py           # untracked export recipes and rendering
├── colour.py           # the colour film's pixel work -- groups,
│                       #   channels, refill, tone, CLEAR fill
├── export_colour.py    # the colour film's run, sequence and encode
├── saturn_mask.py      # Saturn + rings from the pixels alone
├── annotate.py         # annotation tool logic: register_override (pins),
│                       #   backup (Flask-free)
├── annotate_server.py  # the tool's Flask app
├── annotate_static/    # its page: index.html, app.js, style.css
├── geometry.py         # pure geometric helpers (the projected limb ellipse),
│                       #   shared by the notebooks and the annotation tool
├── triage.py           # bad-image review sheets (stretches, stats, classes)
├── bands.py            # dropout-band detection and `inv band-review`
├── filter_compare.py   # the six-pane filter comparison video
│                       #   (`inv filter-compare`)
├── dwell.py            # the dwell sequence: which stills, held how long
├── dwell_runs.py       # dwell candidates by run, and colour stills
├── tone.py             # a grey dwell still's points and curve, and
│                       #   the tuning file
├── tune_dwell.py       # the tuning tool's logic -- save, selection
│                       #   in the play list (Flask-free)
├── tune_dwell_server.py  # the tuning tool's Flask app
├── tune_dwell_static/  # its page: index.html, app.js, style.css
└── io/
    ├── pvl.py
    └── vicar.py
```

`src/analysis/` holds the Marimo diagnostic notebooks, one each for seven of
the stages (`docs/reference/tools.md`), and `notebook_helpers.py`, the plumbing
they share.

`studies/` (outside `src/`) holds one-off investigations kept as a record: the
flicker study, the colour coverage chart and the colour-spot diagnostics, each
listed in `studies/README.md` with where its findings are written up. The pipeline never imports it, it has no tests, and its data stays
in gitignored `scratch/` and `output/`.


## Resumability

A single `pipeline_state` table tracks completion:

```sql
CREATE TABLE IF NOT EXISTS pipeline_state (
  stage        TEXT NOT NULL,
  product_id   TEXT NOT NULL,   -- '' (empty string) for stage-scoped state
  completed_at TIMESTAMP NOT NULL,
  PRIMARY KEY (stage, product_id)
);
```

Rules:

- Presence of `(stage, product_id)` means "done". Absence means "pending". No
  third state.
- A stage's runner:
    1. Computes its input set (typically: `image_metadata` rows with
       `is_used = 1`, plus stage-specific filters).
    2. Subtracts any `product_id` already in `pipeline_state` for its stage.
    3. Processes the difference.
    4. On success, inserts one `pipeline_state` row per processed `product_id`
       in the same transaction as its data write.
- `inv mark-dirty <stage> [--product <pid>] [--cascade]` deletes rows from
  `pipeline_state`.
    - No `--product`: delete all rows for that stage.
    - `--cascade`: also delete rows for every stage that transitively depends on
      `<stage>` (walking the `depends_on` graph).
- `horizons` is stage-scoped (single fetch): its `pipeline_state` row uses
  `product_id = ''`.
- QC mutates `image_metadata` in place. Its `pipeline_state` rows record which
  `product_id`s have been QC'd; on dirty they are deleted and QC re-runs.
- Absent data on disk overrides "done": if `pipeline_state` says ingest is done
  for a `product_id` but the pickle is missing, that `product_id` is treated as
  pending. Same principle for OPUS raw JSON files.
- `inv mark-dirty` is for what the automatic checks below cannot see — chiefly
  an edit to a data file a stage reads. A config edit, a `VERSION`
  bump or a stale stamp dirties without it.


## Stale inputs: fingerprints, stamps and the expensive gate

All of this lives in `pipeline.py` and is applied by the one function that runs
stages, `pipeline.run_stages`.

**The `Stage` interface.** Beyond `name`, `depends_on` and `run(conn)`, each
stage class sets:

| attribute | meaning |
|---|---|
| `table` | its output table (`None` for `qc`, which mutates `image_metadata`) |
| `VERSION` | an integer, bumped by hand when a code change alters the output (default 1); part of the config fingerprint, so a bump dirties the stage |
| `expensive`, `cost` | gate the stage behind `--yes` when it has pending work; `cost` is the estimate the gate prints |
| `config_exclude` | `{key: one-line reason}` for derived config keys whose value cannot affect the output (*Runtime config*, below) |
| `stamps` | `{own column: (upstream table, column)}` — per-row consumed inputs |
| `pending(conn)` | product ids still to do; default `is_used` minus done. `{""}` means "the stage as a whole" (never run, or its input does not exist yet) |
| `scope(conn)` | product ids whose stamps matter; default every row |

`pending` is overridden where the default is wrong: `ingest` and `opus` count
every discovered product without both a completion row and its file on disk;
`qc` counts every `image_metadata` row not yet done (it is what sets
`is_used`); `horizons` is `{""}` unless its stage-scoped row exists and the raw
file is on disk; `orb_features` counts **film frames**
(`placement.FrameSequence`'s list) without a completion row, and `{""}` while
that list cannot be built. Its `scope` is also the film's frames, so an
orphan row for a frame since dropped from the film is never checked.
`orb_matches` does the same, and also counts a frame whose stored pairs are not
the ones the film's list now calls for, or whose pairs' stamped `kept_digest`s
no longer match `orb_blemishes` (`docs/reference/stages.md`, *ORB alignment*).

**Whole-film stages** (`orb_blemishes`, `rotation_fix`, `orb_links`,
`orb_solve` and `repair_mask`) are `pipeline.WholeFilmStage`s. Each is computed over the whole film
at once and keeps one completion row (`product_id = ''`). Its inputs are other
stages' rows and the hand pins, which a per-frame dirty or a stamp cannot reach,
so when it runs it records a digest of exactly what it consumed, in the same
transaction as its data and its completion row:

```sql
CREATE TABLE IF NOT EXISTS stage_inputs (
  stage        TEXT PRIMARY KEY,
  digest       TEXT NOT NULL,
  recorded_at  TIMESTAMP NOT NULL
);
```

Its `pending` is `{""}` when there is no completion row or when the current
digest (`inputs_digest(conn)`, read-only) differs — reported as "its inputs have
changed since it ran". Saving a pin changes `orb_solve`'s digest, so `inv export`
refuses until `inv orb-solve` has re-run. Its `run` returns at once when it is not
pending, since `run_stages` calls every stage in the order.

**Config fingerprints.** A stage's fingerprint is `repr(value)` of every config
key its code can read (derived, not declared — *Runtime config*), minus
`config_exclude`, plus `__VERSION__`. It is recorded in:

```sql
CREATE TABLE IF NOT EXISTS stage_config (
  stage        TEXT NOT NULL,
  key          TEXT NOT NULL,
  value_repr   TEXT NOT NULL,
  recorded_at  TIMESTAMP NOT NULL,
  PRIMARY KEY (stage, key)
);
```

The table is created lazily, by `db.record_config` the first time a fingerprint
is written; reading it (`db.recorded_config`) never creates it, so a read-only
connection works on a database that has none.

- **Bootstrap.** A stage with nothing recorded records its current fingerprint
  the first time a stage task sees it and is **not** dirtied. Rows that were
  already stale at that point are the stamps' job.
- **Auto-dirty.** Any difference — a changed value, a key newly read, a key no
  longer read — deletes every `pipeline_state` row of the stage **and of every
  stage that transitively depends on it** (stage-wide, even where a dependent
  cannot be affected by the key), and records the
  new fingerprint **in the same transaction**, so an interrupted re-run is not
  dirtied again. It prints the keys with old and new values and the cascade, e.g.
  `[pipeline] saturn_centered_scaled: dirtied because SCALE_REGIME_B_START changed
  … → … (cascade: orb_features, orb_blemishes, …)`.

**Consumed-input stamps.** A stage that consumes another layer's geometry
stores, per row, the upstream values it used:

| stage | stamp column | compared with |
|---|---|---|
| `orb_features` | `in_base_zoom` | `saturn_centered_scaled.zoom` |
| `orb_features` | `in_base_center_row`, `in_base_center_col` | `saturn_centered_scaled.center_row`, `center_col` |

A row is stale when a stamp is NULL — including when the stamp column has not
been added to an existing table yet — or differs from the current upstream value
by more than `pipeline.STAMP_TOL = 1e-9`. Only rows that have an upstream row,
and that are in the stage's `scope`, are compared. Dirtying a stale row deletes
its completion row and, by product, its dependents'. Stamps exist only on `orb_features` (the one table above that has them); the
other stages are protected by config fingerprints, input digests and the
`--cascade` graph. The hand override carries its own authored-against stamps
(`docs/reference/tools.md`, *Pin annotation tool*);
those put a frame on a review list rather than dirtying anything.

**`run_stages(order, yes)`**, the only way a stage runs:

1. Reconcile config for every stage in `order` (bootstrap or auto-dirty).
2. Dirty every stale-stamped row.
3. **The expensive gate, up front.** Without `yes`, every expensive stage in
   `order` that has pending work is collected, and if there are any,
   `NeedsConfirmation` is raised naming **all** of them, with why each is pending
   and its cost, before anything runs. The task layer prints it and exits 1
   without a traceback (`inv <stage> --yes` passes it). A cheap stage with
   pending work just runs.
4. Run each stage in order, re-checking its stamps and the gate just before it,
   since an upstream stage that just ran may have changed what it consumes.

Steps 1 and 2 write before the gate, so a gated call that starts nothing has
still recorded its dirt. `run_with_deps(name)` runs a stage's
dependency chain through it; `run_all` runs every stage exactly once, in
dependency order, through it. Every stage task and `inv run-all` use one or the
other.

**`freshness(conn, names)`** reports the same conditions as a list of
`Stale(stage, kind, product_ids, reason)`, `kind` one of `config`, `stamp`,
`pending`. It is **read-only** — it never dirties, records or creates anything
— and is what `inv status` (on a `mode=ro` connection) and `inv export` call.


## Geometry model

A frame's placement is a `placement.Transform` — `(zoom, rotation_deg,
center_row, center_col)`. The source pixel at `center_*` lands at the canvas
centre; `zoom` magnifies and `rotation_deg` rotates about that centre. It is
built from four kinds of layer, applied in one fixed order written down once,
in `placement.LAYER_ORDER = ("base", "rotation", "position", "override")`:

1. **base** (absolute) — `saturn_centered_scaled`: the SPICE prediction plus
   the scale schedule, giving `zoom0`, `rot0` and `center0`. Scaling is part of
   the base, immediately following SPICE.
2. **rotation** (rotation delta) — `rotation_fix.applied_delta_deg`, added to
   the scheduled rotation: `rot = rot0 + delta`. Zero outside the episodes the
   stage found and accepted. It is its own layer, not written into the base,
   because `orb_features` depends on the base and the correction is measured from
   its matches.
3. **position** (translation delta) — a delta in **canvas px at base zoom**,
   converted once, inside the composer, by `center += delta / max(zoom0, 1e-6)`.
   Row positive = down, col positive = right, unrotated, so the rotation pivot is
   the corrected Saturn centre, not a fixed canvas point. For the film it is
   `orb_solve.canvas_drow/dcol`: one least-squares fit over every frame, with the
   hand pins inside it, so a pin at frame N moves every frame linked to it
   (translation only: a pin's rotation and scale stay its own frame's).
4. **override** (a `placement.Pin`) — the hand correction. What a human approves
   in the annotation tool is "this source pixel sits at the canvas centre", so
   the translation is an **absolute** pin in source px (`pin_center_row/col`).
   Where a pin exists it *is* the centre, whatever the layers beneath it say, so
   a re-run cannot move a frame the user has placed. Scale stays a **delta on
   the base** (`zoom = zoom0 * scale_factor`) and rotation is relative to the base
   too: a pin whose `rotation_delta_deg` is at least `PIN_ROTATION_TOL_DEG`
   (0.01°) from 0 **sets** the rotation, `rot = rot0 + rotation_delta_deg`,
   replacing the rotation layer; a pin without one keeps the rotation layer's
   value (`placement.pin_sets_rotation`). Adding the two would count the same
   rotation twice wherever a pin and the correction both fix it. No current pin
   sets a rotation. Both apply once, last, about the centre: an absolute zoom would freeze
   the frame's size so that a later schedule change made it pop against its
   neighbours. A NULL base rotation counts as 0 when a rotation applies and
   passes through untouched otherwise. `placement.effective_rotation(rot0, fix,
   pin)` is the rotation rule alone, which the ORB stages vote and solve under.

Worked example (frame 4223, `C3455607_GEOMED`):

| step | value |
|---|---|
| base | zoom 4.44584, rot 19.8269°, centre (499.5, 499.5) |
| + position layer `drow,dcol` = (46.2135, −9.2386) source px | centre (545.7135, 490.2614) |
| + the tool's canvas delta (10, 10) / 4.44584 = (2.2493, 2.2493) | centre (547.9628, 492.5107) |
| → stored **pin** | `pin_center` = (547.9628, 492.5107) |
| rotation delta −2.5° | rot 17.3269° |
| scale factor 1.00802 | zoom 4.48152 |

(The values are illustrative, taken from an older pin; the arithmetic is the
one `compose` performs, and `tests/test_placement.py` checks it to 1e-9.)

**`placement.compose(base, position_delta, pin, upto="override",
rotation_delta=None)`** is the one formula — pure, no DB. `upto` names the last
layer applied; an unknown layer raises.

**`placement.FrameSequence.load(conn, *, limit, since, until)`** builds the
film's frame list once (`placement.select_rows`; the selection rules are under
*Export & compilation*) and loads each layer once into `{product_id: value}`:

- base — `saturn_centered_scaled` (a row with a NULL zoom or centre gives no
  base, and the frame's transform is `None`);
- rotation — `rotation_fix.applied_delta_deg`;
- position — `orb_solve.canvas_drow/dcol`, the canvas px the solve works in (a
  NULL is no position). An `orb_features` row whose base stamps differ from the
  current base is stale, and `inv export` refuses it;
- override — a direct read of `register_override`'s pin columns.

Iterating it yields product ids in film order. `rows` holds per-frame metadata
with **base** geometry; `transform(pid, upto)` returns the composed `Transform`
(or `None` without a base); `row(pid, upto)` returns the metadata dict with the
geometry fields replaced by the composed values; `window(pid, before, after,
upto)` is the one standard way to get neighbouring frames, clipped at the ends;
`index(pid)` is `None` for a frame not in the sequence, and every other lookup
raises `KeyError` for one. `override_review()` lists hand overrides that need a
human look (`docs/reference/tools.md`, *Pin annotation tool*).

Each caller asks for the layer it was built against: the ORB stages
`upto="base"` (they produce the next layers and must never read their own output
back), the annotation tool `upto="position"` (the geometry it overlays its edit
on), and `run_export` and the colour film `upto="override"`. `FrameSequence.position_delta(pid)` and
`rotation_delta(pid)` return a frame's two delta layers. `placement` must not import `export`
and no stage imports `export` (both enforced by tests), which keeps the ORB
stages' derived config keys free of export-only keys.

`placement.snapshot(conn)` and `placement.diff(a, b, tol)` are the turn-step
check behind `inv geometry-snapshot` / `inv geometry-diff` (`CONTRIBUTING.md`).


## Storage

- Single SQLite file: `data/cache/voyager_cache.sqlite`. All tables live there.
- Schema: hand-written `CREATE TABLE IF NOT EXISTS` in each stage's setup. When
  a schema needs to change, drop the tables and re-run — no migration tool.
  Indexes are `CREATE INDEX IF NOT EXISTS` alongside them; adding one changes no
  stored value, so it needs neither a drop nor a dirty. **Appending a nullable
  column is the same kind of exception**: `db.ensure_columns(conn, table, {col:
  type})` adds any missing column in place (`ALTER TABLE … ADD COLUMN`). It is
  used for the consumed-input stamp columns; the stage's `COLUMNS` string lists
  them **at the end**, where `ALTER` appends them, so `db.assert_schema` stays an
  exact match. A stage calls it from its own `run`, so until the stage next runs
  the column is absent, and its rows read as having no stamp (stale). The one
  non-derived table, `register_override`, is never dropped: a change to its
  shape needs a verified one-off migration.
- `stage_config` holds each stage's recorded config fingerprint (*Stale
  inputs*, above). `data/cache/golden/geometry_<tag>.json` holds geometry snapshots.
- Timestamps: SQLite `TIMESTAMP` column affinity + `detect_types=sqlite3.PARSE_DECLTYPES`
  on the connection. Written as Python `datetime.datetime` (UTC-aware), read back
  as `datetime.datetime`.
- Pickled numpy arrays: `data/cache/images/{product_id}.pkl` (pickle protocol 5,
  `numpy.ndarray[float32]` of shape `(1000, 1000)`).
- Hand-curated inputs, checked in under `data/inputs/`: the five files listed
  in `docs/operating.md`, *The hand-made decisions*. Everything else derives
  from the archives, the external fetches and `config.py`.
- Raw external responses: `data/external/opus/{product_id}.json`,
  `data/external/horizons/state.txt`.
- NAIF SPICE kernels: `data/external/spice/*.{bc,bsp,tsc,ti,tls,tpc}` (~40 MB),
  with provenance recorded in the `spice_kernels` table.


## Runtime config

All tunables live in `src/voyager_flyby/config.py` (a Python module, not
TOML/YAML). Rule: if it's tunable, it belongs there, not scattered across
modules. Paths are absolute, resolved from `REPO_ROOT`.

**Changing a config value auto-dirties every stage whose output can depend on
it**, with cascade, the next time a stage task or `inv run-all` runs (*Stale
inputs*). `inv status` reports the change and `inv export` refuses on it; neither
dirties.

**The key set is derived from the code, not declared.**
`configscan.config_keys(module)` walks the AST of the stage's module and,
transitively, every `voyager_flyby` module it imports — including imports inside
functions — and collects every attribute load `config.NAME` on a name bound to
the config module (`from voyager_flyby import config [as x]`, `import
voyager_flyby.config as x`) and every name imported by `from voyager_flyby.config
import NAME`. Three modules are not followed: `config` itself (it defines the
keys), `db` (connection plumbing; reads only `DB_PATH`), and `pipeline` (its
`registry()` imports every stage, which would merge every stage's set into every
other's). A code edit that starts reading a new key therefore changes the
fingerprint and dirties the stage, which is intended: a new dependency can change
the output. Values, not names, are compared, so an alias such as
`SCALE_REGIME_B_START = CAMERA_SWITCH_START` is harmless. A derived key that
`config` does not define is skipped. Dynamic access (`getattr(config, name)`) is
invisible to the scan, so stage-reachable code must not use it.

Derived key counts as of December 2026 (after exclusions): `ingest` 3, `qc` 0, `opus` 0,
`horizons` 4, `normalize` 10, `cog` 5, `spice` 13, `saturn_centered_scaled` 21,
`orb_features` 41, `orb_blemishes` 41, `orb_matches` 42, `rotation_fix` 69,
`orb_links` 43, `orb_solve` 67, `repair_mask` 7. The sets are
wider than strictly necessary: every ORB stage reaches the whole `orb`
module, and `rotation_fix`/`orb_solve` the whole of `align`.

**`config_exclude`** names keys whose value cannot shape a stage's output, each
with a one-line reason; a test requires every excluded key to be in that stage's
derived set (no dead exclusions). They are the **file-system location
keys** — `IMAGES_DIR`, `SOURCE_FILES_DIR`, `EXTERNAL_DIR`, `SPICE_DIR`,
`IMAGE_QUALITY_LABELS_JSON`, `MARKED_BAD_JSON`, `REPAIR_MASK_DIR` — all with `pipeline.LOCATION_REASON`: a stage's
output depends on what is *at* the path, which its own completion rows track, not
on the path string, and since paths are absolute, including them would dirty (and
cascade from) the stage whenever the repo or cache moved. Plus `SPICE_NAIF_BASE`
on `spice` (the download mirror; `SPICE_KERNELS` names the files); `ORB_WORKERS`
on `orb_features`, `orb_matches` and `orb_links` (how many processes share the
work). The consequence is that the **contents** of a data file a stage reads are not
fingerprinted: after editing `image_quality_labels.json`, or marking frames bad in
the annotation tool (`marked_bad.json`), run `inv mark-dirty qc`.

**`VERSION`** is the stage's hand-bumped code version, in the fingerprint as
`__VERSION__`. Bump it when a code change alters a stage's output; the geometry
diff (`CONTRIBUTING.md`) is the backstop when nobody does.


## Tests

`tests/` holds one `test_<module>.py` per module under test, run by
`uv run inv test` (the same suite pre-commit runs).

- `tests/fixtures/` holds small captured artifacts: a mini PDS volume
  (`mini_volume.tar.gz`, built by `make_fixtures.py`), real labels, a real VICAR
  header, and raw OPUS and Horizons responses. They are byte-exact: the VICAR
  header must stay exactly 2000 bytes to match its own `LBLSIZE`, and the
  Horizons response is fixed-width. So the pre-commit hooks that rewrite files
  in place (`end-of-file-fixer`, `trailing-whitespace`) exclude this folder.
- Tests that need the network, the SPICE kernels or a populated cache database
  are marked `@pytest.mark.integration` and are left out of the default run;
  `uv run inv test --integration` includes them.
- `tests/conftest.py` provides an in-memory database (`conn`), a source folder
  holding only the mini volume, an images folder, and `run_alignment`, which
  runs the six ORB stages for real on a test database for any test that renders.
- Pure maths lives in modules with no database access (`spice_geom`,
  `scale_schedule`, `stretch` and `pointing_check` import only numpy; `orb` and
  `align` add OpenCV and scipy), so it is unit-tested with synthetic inputs and
  no fixtures.
