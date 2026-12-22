# Voyager Saturn Flyby — System Specification

**This document describes how the system works *now*.** It is present-tense and
descriptive: no history, no "this turn", no aspirations. When a turn's build
changes behaviour, schema, or stage structure, this file is updated as part of
that build.

- **What I want to accomplish next** lives in `turns/{N}/brief.md`.
- **How a given change was implemented** lives in `turns/{N}/plan.md`.
- **Repo-wide conventions** (tooling, file layout, workflow) live in `AGENTS.md`
  (`CLAUDE.md` is a symlink to it).

Bootstrapped from `turns/2/build.md`, which remains the frozen record of that
turn's intent.


## Intentions

I have downloaded a bunch of Voyager imaging files which live in `source_files/`.
They need significant processing to be meaningful or beautiful to a human. My
main interest is in making something visually beautiful which carries with it
some interesting implicit scientific and technical experiences. My vision is
that I take the images of Saturn taken by Voyager 1 as it flew toward then away
from Saturn and stitch them into a timelapse video which gives a first-person
view as if you were sitting in a chair on the spacecraft.

The raw image set has the following issues which need to be overcome:

1. They come in wide- and narrow-angle versions. We need to pick the narrow-angle
   photos when far away and the wide-angle ones when close up.
2. The images are taken with different spectral filters. For now these are all
   treated identically, though some day I may stack them into full-colour images
   or select just one type.
3. The images in the source dataset have many targets. We just want Saturn.
4. Some images are fubar and need to be eliminated. There is a hand-curated list.
5. The images have widely varying brightness distributions and many have
   artifacts which make it non-trivial to normalize brightness.
6. Voyager was 3-axis stabilized, but the narrow-angle field of view is very
   small, so frame-to-frame the location of Saturn bounces around a lot, and as
   we get closer it bounces off the frame. Making a watchable video requires
   some combination of registration and/or detecting where Saturn is.
7. Near Saturn the planet is very large in view and the camera swiveled a lot to
   photograph Titan and other objects, so image centering near closest approach
   may need special handling.

The same kit is intended to work on other planetary datasets later.


## Aesthetic decisions

This project is for **art and inspiration, not science**. Where fidelity and
beauty conflict, beauty wins — but deliberately, and recorded here so the
choices are not mistaken for bugs or silently reversed.

- **Tilt is wanted; wobble is not.** Saturn's roll about the camera axis is held
  at a constant non-vertical angle per leg (47.5° inbound, 248.5° outbound)
  rather than stood upright. The constant tilt is part of how the flyby looks;
  only the frame-to-frame variation is removed.
- **Moving black margins are wanted.** Centring makes the source frame translate
  within the canvas and de-rotation makes it spin, so the borders swing. This is
  liked, and is why the canvas is not cropped to an always-covered region.
- **The plainest version first, every time.** No cross-fades, no blending, no
  derived confidence scalars until the unadorned version has been watched and
  judged. Centring, scaling and de-rotation each shipped unsmoothed for this
  reason. The rule used to say "hard lock before smoothing" as well; the user
  set that aside for registration in turn 17, choosing smoothing from the start,
  because the two-step would have cost a render cycle to answer a question they
  already knew the answer to.
- **The frame-to-frame shake is a fault, not character.** This rule used to read
  "a little residual motion reads as real footage from a real machine; a perfect
  lock reads as CGI", and it was superseded by the user in turn 17 once the
  jitter was measured: a p90 step of 68 px on a 205 px Saturn is not the texture
  of a real machine, it is 33% of the planet's diameter. The instruction is to
  get it "very smooth, perhaps within a pixel or two". What is still wanted is
  the *slow* motion -- the drift, the swing of the borders -- which registration
  deliberately leaves with SPICE rather than removing.
- **Compression of the approach is accepted** in exchange for continuity: over
  the inbound leg Saturn's true angular size grows 6.9× but its displayed size
  only 4.6×, because the scale schedule trades that against eliminating a 7.5×
  pop at the camera transitions.
- **The most interesting frames scientifically are not the best frames
  visually.** SODIUM, CH4_U and CH4_JS — a designed methane/sodium photometry
  campaign and its companion (`turns/8/rare_filters.md`) — are excluded from the
  export. Narrow passbands and long exposures put them at a brightness the
  normalizer cannot reconcile with their neighbours, and the video is the
  deliverable.
- **All data sources stay available and documented** rather than being deleted
  when superseded. `horizons` remains despite `spice` superseding it for
  image-related work, because it is a genuinely independent trajectory solution.

## Architecture

Guiding principles:

- Every processing step is a **stage** with a fixed name, a single output table
  (or a mutation of an existing table), and declared upstream dependencies.
- Every stage is **resumable** (skip work already done) and **per-product
  dirty-able** (redo one image without redoing all).
- Every stage's output lives in a **table named after the stage** so a reader can
  trace data → source without inspection.
- **No cross-stage parallelism.** Simplicity > throughput.
- The first seven stages (`ingest` through `spice`) each have a **diagnostic
  Marimo notebook** launchable via its own `invoke` task (*Diagnostic
  notebooks*). The later stages have none.
- **Stale inputs are loud.** A stage records what it consumed (its config
  values, and for the geometry layers the upstream values on every row), dirties
  itself when that changes, and the export refuses to render on a mismatch
  (*Stale inputs* below).
- **No side doors.** A stage's table is written only by that stage's own `run`,
  invoked through its stage task (or `inv run-all`). Nothing recomputes a stage
  by `DELETE FROM <table>` plus a hand-called `run()`, no script writes a stage
  table, and nothing bypasses `db.mark_done`. Every stage keeps
  `pipeline_state` rows, so `mark-dirty` and `--cascade` reach all of them.

### Stages, tables, dependencies

| Stage       | Task            | Table(s)                                      | `depends_on`         | Expensive |
| ----------- | --------------- | --------------------------------------------- | -------------------- | --------- |
| `ingest`    | `inv ingest`    | `image_metadata` + `data/cache/images/*.pkl`  | —                    | yes (~90 min) |
| `qc`        | `inv qc`        | mutates `image_metadata` (adds QC columns)    | `ingest`             | |
| `opus`      | `inv opus`      | `opus_geometry`                               | `ingest`             | yes (network) |
| `horizons`  | `inv horizons`  | `horizons_state`                              | `ingest`             | yes (network) |
| `normalize` | `inv normalize` | `histogram_norm`                              | `ingest`, `qc`, `spice` | yes (~9 min) |
| `cog`       | `inv cog`       | `image_cog`                                   | `ingest`, `qc`       | yes (~47 min) |
| `spice`     | `inv spice`     | `spice_geometry`, `spice_kernels`             | `ingest`, `qc`       | |
| `saturn_centered_scaled` | `inv saturn-centered-scaled` | `saturn_centered_scaled` | `ingest`, `qc`, `spice` | yes (~15 min) |
| `orb_features` | `inv orb-features` | `orb_features`                       | `ingest`, `qc`, `normalize`, `saturn_centered_scaled` | yes (~15 min) |
| `orb_blemishes` | `inv orb-blemishes` | `orb_blemishes`, `orb_blemish_map`   | `orb_features`       | |
| `orb_matches` | `inv orb-matches` | `orb_matches`                          | `orb_blemishes`      | yes (~80 min) |
| `rotation_fix` | `inv rotation-fix` | `rotation_fix`, `rotation_fix_episodes` | `orb_matches`, `normalize`, `cog` | |
| `orb_links` | `inv orb-links` | `orb_links`                                | `rotation_fix`       | |
| `orb_solve` | `inv orb-solve` | `orb_solve`                                | `orb_links`, `cog`   | |
| `repair_mask` | `inv repair-mask` | `repair_mask` + `data/cache/repair_masks/{WAC,NAC}.npy` | `ingest` | |

The film is placed by the six ORB stages (*ORB alignment*). `repair_mask` serves
only the colour film (*Colour film*). The frame-to-frame `register` stage and the
`register_jump` ranking built on it were replaced by the ORB stages and retired;
their code is in `retired/turn42/`, and their tables are left in the database,
unread except by the one-off override migration (*Jump-correction annotation
tool*) and `inv filter-compare`.

Every per-image table is keyed by `product_id` (from PVL `PRODUCT_ID`, e.g.
`C1636936_GEOMED`). `product_id` is the join key across the whole database.
`horizons_state` is the one exception — it is time-indexed, not per-product.

### Resumability mechanism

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
  an edit to a data file a stage reads (`KI-47`). A config edit, a `VERSION`
  bump or a stale stamp dirties without it.

### Stale inputs: fingerprints, stamps and the expensive gate

All of this lives in `pipeline.py` and is applied by the one function that runs
stages, `pipeline.run_stages`.

**The `Stage` interface.** Beyond `name`, `depends_on` and `run(conn)`, each
stage class sets:

| attribute | meaning |
|---|---|
| `table` | its output table (`None` for `qc`, which mutates `image_metadata`) |
| `VERSION` | an integer, bumped by hand when a code change alters the output (default 1); part of the config fingerprint, so a bump dirties the stage |
| `expensive`, `cost` | gate the stage behind `--yes` when it has pending work; `cost` is the estimate the gate prints |
| `config_exclude` | `{key: one-line reason}` for derived config keys whose value cannot affect the output (*Runtime config*) |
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
no longer match `orb_blemishes` (*ORB alignment*).

**Whole-film stages** (turn 40: `orb_blemishes`, `rotation_fix`, `orb_links`,
`orb_solve`; turn 42: `repair_mask`) are `pipeline.WholeFilmStage`s. Each is computed over the whole film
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
  stage that transitively depends on it** (stage-wide, `KI-46`), and records the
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
its completion row and, by product, its dependents'. Stamps exist only on the geometry layers (`KI-55`). The hand override
carries its own authored-against stamps (*Jump-correction annotation tool*);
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
still recorded its dirt (`KI-51`). `run_with_deps(name)` runs a stage's
dependency chain through it; `run_all` runs every stage exactly once, in
dependency order, through it. Every stage task and `inv run-all` use one or the
other.

**`freshness(conn, names)`** reports the same conditions as a list of
`Stale(stage, kind, product_ids, reason)`, `kind` one of `config`, `stamp`,
`pending`. It is **read-only** — it never dirties, records or creates anything
— and is what `inv status` (on a `mode=ro` connection) and `inv export` call.

### Geometry model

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
   (translation only: a pin's rotation and scale stay its own frame's, `KI-43`).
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
| + `register` `drow,dcol` = (46.2135, −9.2386) source px | centre (545.7135, 490.2614) |
| + the tool's canvas delta (10, 10) / 4.44584 = (2.2493, 2.2493) | centre (547.9628, 492.5107) |
| → stored **pin** | `pin_center` = (547.9628, 492.5107) |
| rotation delta −2.5° | rot 17.3269° |
| scale factor 1.00802 | zoom 4.48152 |

(The values are those of a pin authored before turn 40, when the position layer
was the retired `register` stage's. That pin is no longer in `register_override`,
but the arithmetic is the one `compose` performs, and `tests/test_placement.py`
checks it to 1e-9.)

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
- override — a direct read of `register_override`'s pin columns (a table still in
  the old delta form raises, naming `inv migrate-overrides`).

Iterating it yields product ids in film order. `rows` holds per-frame metadata
with **base** geometry; `transform(pid, upto)` returns the composed `Transform`
(or `None` without a base); `row(pid, upto)` returns the metadata dict with the
geometry fields replaced by the composed values; `window(pid, before, after,
upto)` is the one standard way to get neighbouring frames, clipped at the ends;
`index(pid)` is `None` for a frame not in the sequence, and every other lookup
raises `KeyError` for one. `override_review()` lists hand overrides that need a
human look (*Jump-correction annotation tool*).

Each caller asks for the layer it was built against: the ORB stages
`upto="base"` (they produce the next layers and must never read their own output
back), the annotation tool `upto="position"` (the geometry it overlays its edit
on), and `run_export` and the colour film `upto="override"`. `FrameSequence.position_delta(pid)` and
`rotation_delta(pid)` return a frame's two delta layers. `placement` must not import `export`
and no stage imports `export` (both enforced by tests), which keeps the ORB
stages' derived config keys free of export-only keys.

`placement.snapshot(conn)` and `placement.diff(a, b, tol)` are the turn-step
check behind `inv geometry-snapshot` / `inv geometry-diff` (*Invoke tasks*).

### Storage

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
  non-derived table, `register_override`, changed shape once through a verified
  one-off migration (`inv migrate-overrides`), not a drop.
- `stage_config` holds each stage's recorded config fingerprint (*Stale
  inputs*). `data/cache/golden/geometry_<tag>.json` holds geometry snapshots.
- Timestamps: SQLite `TIMESTAMP` column affinity + `detect_types=sqlite3.PARSE_DECLTYPES`
  on the connection. Written as Python `datetime.datetime` (UTC-aware), read back
  as `datetime.datetime`.
- Pickled numpy arrays: `data/cache/images/{product_id}.pkl` (pickle protocol 5,
  `numpy.ndarray[float32]` of shape `(1000, 1000)`).
- Hand-curated inputs, checked in under `data/inputs/`. These five files hold
  every hand-made decision in the film; everything else derives from the
  archives, the external fetches and `config.py`:
  - `image_quality_labels.json` — the hand review's verdict, reason, note,
    measured triage class and dwell flag for 264 frames (159 good, 105 bad, 109
    dwell candidates). `inv excluded` renders its rejections and the dwell
    machinery reads its dwell flags.
  - `marked_bad.json` — frames marked bad with the annotation tool's "mark bad"
    button (*Jump-correction annotation tool*). `qc` flags a product bad when
    either this file or the labels file says so; there is no other quality
    input. Neither file's contents are fingerprinted (`KI-47`).
  - `register_overrides.json` — the backup of `register_override`, the hand pins
    (*Jump-correction annotation tool*, `KI-44`). The pins are read from the
    database, not this file, so a fresh database needs `inv import-overrides`.
  - `dwell_sequence.json` — the dwell section's play list: which stills made
    from the dwell candidates reach the film, in what order, and for how long.
  - `dwell_grey_tuning.json` (turn 46) — the menu of grey stills
    `inv tune-dwell` offers and how each one looks (*Grey dwell still tuning*).

  Two earlier lists were deleted once the labels file existed —
  `saturn_bad_images.json` (a bare list of ids with no reason, `KI-17`) and
  `passthrough_images.json` (`KI-13`).
- Raw external responses: `data/external/opus/{product_id}.json`,
  `data/external/horizons/state.txt`.
- NAIF SPICE kernels: `data/external/spice/*.{bc,bsp,tsc,ti,tls,tpc}` (~40 MB),
  with provenance recorded in the `spice_kernels` table.

### Runtime config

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
invisible to the scan; no stage-reachable code uses it (`KI-49`).

Derived key counts today (after exclusions): `ingest` 3, `qc` 0, `opus` 0,
`horizons` 4, `normalize` 10, `cog` 5, `spice` 13, `saturn_centered_scaled` 21,
`orb_features` 41, `orb_blemishes` 41, `orb_matches` 42, `rotation_fix` 69,
`orb_links` 43, `orb_solve` 67, `repair_mask` 7. The sets are
wider than strictly necessary (`KI-48`): every ORB stage reaches the whole `orb`
module, and `rotation_fix`/`orb_solve` the whole of `align`.

**`config_exclude`** names keys whose value cannot shape a stage's output, each
with a one-line reason; a test requires every excluded key to be in that stage's
derived set (no dead exclusions). Today they are the **file-system location
keys** — `IMAGES_DIR`, `SOURCE_FILES_DIR`, `EXTERNAL_DIR`, `SPICE_DIR`,
`IMAGE_QUALITY_LABELS_JSON`, `MARKED_BAD_JSON`, `REPAIR_MASK_DIR` — all with `pipeline.LOCATION_REASON`: a stage's
output depends on what is *at* the path, which its own completion rows track, not
on the path string, and since paths are absolute, including them would dirty (and
cascade from) the stage whenever the repo or cache moved. Plus `SPICE_NAIF_BASE`
on `spice` (the download mirror; `SPICE_KERNELS` names the files); `ORB_WORKERS`
on `orb_features`, `orb_matches` and `orb_links` (how many processes share the
work). The consequence is that the **contents** of a data file a stage reads are not
fingerprinted: after editing `image_quality_labels.json`, or marking frames bad in
the annotation tool (`marked_bad.json`), run `inv mark-dirty qc` (`KI-47`).

**`VERSION`** is the stage's hand-bumped code version, in the fingerprint as
`__VERSION__`. Bump it when a code change alters a stage's output; the geometry
diff (*Invoke tasks*) is the backstop when nobody does (`KI-50`).

### Sub-package layout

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
│   ├── orb_common.py    # turn 40: film frames, stored keypoints, digests
│   ├── orb_features.py
│   ├── orb_blemishes.py
│   ├── orb_matches.py
│   ├── rotation_fix.py
│   ├── orb_links.py
│   ├── orb_solve.py
│   └── repair_mask.py   # turn 42: the reseau/blemish repairs, per camera
├── spice_geom.py       # pure geometry maths (numpy only, kernel-free)
├── scale_schedule.py   # scale/centre/rotation maths
│                       #   (numpy only, no DB, Pillow or SPICE)
├── stretch.py          # the ROI and the two percentile thresholds, with the
│                       #   missing-data floor (numpy only); shared by the
│                       #   normalize stage and triage's `pipeline` panel
├── pointing_check.py   # is this frame's pointing contradicted by its own
│                       #   pixels (numpy only); consumed by
│                       #   saturn_centered_scaled
├── orb.py              # turn 40: the blurred view, ORB keypoints, blemishes,
│                       #   matches, the similarity fit, the shift vote;
│                       #   binary columns (numpy + OpenCV, no DB)
├── align.py            # turn 40: the least-squares position and rotation
│                       #   solves, the pinning review, the ring-axis gate
│                       #   (numpy/scipy/OpenCV, no DB)
├── register.py         # phase correlation at output scale (numpy + PIL);
│                       #   kept for the annotation tool's auto-register
├── REGISTER_METHODS.md # notes on register.py's methods and dependencies
├── export.py           # untracked export recipes and rendering
├── colour.py           # turn 42: the colour film's pixel work -- groups,
│                       #   channels, refill, tone, CLEAR fill
├── export_colour.py    # turn 42: the colour film's run, sequence and encode
├── saturn_mask.py      # Saturn + rings from the pixels alone
├── annotate.py         # annotation tool logic: register_override (pins),
│                       #   migration, backup (Flask-free)
├── annotate_server.py  # the tool's Flask app
├── annotate_static/    # its page: index.html, app.js, style.css
├── geometry.py         # pure geometric helpers (the projected limb ellipse),
│                       #   shared by the notebooks and the annotation tool
├── triage.py           # bad-image review sheets (stretches, stats, classes)
├── bands.py            # dropout-band detection and `inv band-review`
├── filter_compare.py   # the six-pane filter comparison video
│                       #   (`inv filter-compare`)
├── dwell.py            # the dwell sequence: which stills, held how long
├── dwell_runs.py       # turn 44: dwell candidates by run, and colour stills
├── tone.py             # turn 46: a grey dwell still's points and curve, and
│                       #   the tuning file
├── tune_dwell.py       # turn 46: the tuning tool's logic -- save, selection
│                       #   in the play list (Flask-free)
├── tune_dwell_server.py  # the tuning tool's Flask app
├── tune_dwell_static/  # its page: index.html, app.js, style.css
└── io/
    ├── pvl.py
    └── vicar.py
```

`src/analysis/` holds the Marimo diagnostic notebooks, one each for seven of
the stages (*Diagnostic notebooks*), and `notebook_helpers.py`, the plumbing
they share.

`studies/` (outside `src/`) holds one-off investigations kept as a record: the
turn 41 flicker study, the colour coverage chart and the colour-spot
diagnostics, each listed in `studies/README.md` with where its findings are
written up. The pipeline never imports it, it has no tests, and its data stays
in gitignored `scratch/` and `output/`.

`retired/` holds code that has been replaced and is no longer read, built,
tested, linted (`extend-exclude` in `pyproject.toml`) or kept working. Turn 42 moved there (under `retired/turn42/`, at the
original paths): the frame-to-frame `register` stage and the `register_jump`
ranking, `jump_triage`, the turn 37-39 keypoint trials (`orb_trial`,
`frame_checks`), the turn 25-29 synthetic-Saturn experiments, the centring
notebook, and the turn 41 colour prototype the colour film was ported from.
At its top level are four write-ups of approaches from an earlier build that
this one does not use: analysis by synthesis, coarse centring, spring
stabilization and temporal registration.


## Stages

### Ingest

**Depends on:** —
**Produces:** `image_metadata` rows + `data/cache/images/{product_id}.pkl`

Processes each `.tar.gz` archive under `SOURCE_FILES_DIR` in two passes.

**Pass 1 — labels.** Extract every `.LBL` file (streamed from the archive; no
full unpack). Parse each with `voyager_flyby.io.pvl`. **Skip** any label whose
`INSTRUMENT_NAME` is neither `INSTRUMENT_NA` nor `INSTRUMENT_WA` — non-ISS
products never enter the DB. Skip any product whose base name doesn't end in
`_GEOMED` — GEOMED only. For accepted labels, upsert one row into
`image_metadata`.

`image_metadata` schema — every column is populated at ingest time except the QC
columns (populated by `qc`):

| Column                 | Type       | Source                                    | Notes                             |
| ---------------------- | ---------- | ----------------------------------------- | --------------------------------- |
| `product_id`           | TEXT PK    | PVL `PRODUCT_ID`                          | join key everywhere               |
| `image_id`             | TEXT       | PVL `IMAGE_ID`                            |                                   |
| `target_name`          | TEXT       | PVL `TARGET_NAME`                         |                                   |
| `instrument_name`      | TEXT       | PVL `INSTRUMENT_NAME`                     | one of `INSTRUMENT_NA`/`_WA`      |
| `filter_name`          | TEXT       | PVL `FILTER_NAME`                         |                                   |
| `image_time`           | TIMESTAMP  | PVL `IMAGE_TIME`, parsed to UTC datetime  | equals shutter close (`STOP_TIME`)|
| `exposure_duration`    | REAL       | PVL `EXPOSURE_DURATION` (seconds)         |                                   |
| `scan_mode_id`         | TEXT       | PVL `SCAN_MODE_ID`                        |                                   |
| `gain_mode_id`         | TEXT       | PVL `GAIN_MODE_ID`                        |                                   |
| `edit_mode_id`         | TEXT       | PVL `EDIT_MODE_ID`                        |                                   |
| `pvl_json`             | TEXT       | full PVL dict serialized as JSON          | preserves everything else         |
| `source_archive`       | TEXT       | name of the `.tar.gz` the product came from | see below                       |
| `is_hand_flagged_bad`  | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_saturn_target`     | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_used`              | INTEGER    | populated by `qc` (computed)              | NULL after ingest, 0/1 after QC   |

`source_archive` is load-bearing, not merely informational: Pass 2 uses it to
decide whether an archive still has outstanding work without reopening it.
Streaming a 2.5 GB tarball to discover there is nothing to do is the cost it
avoids. It carries an index (`idx_image_metadata_source_archive`) because that
check runs once per archive on every pipeline run, and `image_metadata` rows are
fat — `pvl_json` holds the whole label — so the unindexed version scanned the
largest table in the database twenty-two times before any stage did real work.

**Pass 2 — images.** For every `product_id` already in `image_metadata`, extract
the matching `.IMG` file. Decode VICAR to a `numpy.ndarray` and cast to `float32`
via `voyager_flyby.io.vicar`. Assert shape `(EXPORT_SOURCE_SIZE, EXPORT_SOURCE_SIZE)
== (1000, 1000)` and dtype `float32`. Any deviation fails the run. Pickle to
`data/cache/images/{product_id}.pkl` (protocol 5).

**Error handling.** Any unrecoverable error — corrupt tarball, unparseable
`.LBL`, undecodable `.IMG`, unexpected image shape/dtype — **fails the whole
stage and stops the run**. No partial ingest, no `ingest_error` column. Fix the
offending file (or exclude the archive upstream) and re-run.

**Resumability.** For each ingested `product_id`, insert a
`pipeline_state('ingest', product_id, now)` row *in the same transaction* as the
`image_metadata` upsert + pickle write. On restart, skip anything already
recorded. If the pickle is missing on disk, treat that `product_id` as pending.


### QC

**Depends on:** `ingest`
**Mutates:** `image_metadata` — sets `is_hand_flagged_bad`, `is_saturn_target`,
`is_used`.

Reads `IMAGE_QUALITY_LABELS_JSON` — the hand review, keyed by `product_id` —
and `MARKED_BAD_JSON` — the frames marked bad in the annotation tool, keyed the
same way; a missing file means no marks — and, for every row in `image_metadata`,
sets:

- `is_hand_flagged_bad = 1 if labels[product_id].verdict == "bad" or product_id in marks else 0`
- `is_saturn_target   = 1 if target_name == "SATURN" else 0` — strictly. No
  rings, moons, sky.
- `is_used            = 1 if (not is_hand_flagged_bad) and is_saturn_target else 0`

Two rules about the labels are load-bearing:

- **A product absent from the file is not flagged.** Absence means "nobody has
  looked", not "it is bad". The file covers 264 products of 17,364; the other
  rule would empty the film (`KI-21`).
- **`verdict` describes the source, not renderability.** The 20 `KI-16` frames
  have pristine sources and broken pointing: they are labelled `good`, they stay
  `is_used`, and they render as blank frames. Broken geometry gets its own
  mechanism rather than borrowing this field, which is the whole lesson of the
  reasonless list this replaced.

The run prints how many labelled products matched a row in `image_metadata`, so a
mis-keyed file is visible in the log instead of silently flagging nothing.

QC runs over every `image_metadata` row each time it is marked dirty — the whole
table is cheap. Inserts one `pipeline_state('qc', product_id, now)` row per
processed row. Its config fingerprint is `__VERSION__` alone: it reads no other
config key, and the labels file's path is excluded as a location, so **an edit
to the labels file is not detected** — run `inv mark-dirty qc` after one
(`KI-47`).

Current counts: 17,364 products, of which 14,572 are Saturn-targeted and 138 are
flagged bad (105 by the labels file, 33 by `marked_bad.json`), leaving **14,434
`is_used`**. The labels file covers 264 products (159 good, 105 bad).

19 rejections are `triage_class: "archive_half_scale"` — frames
whose `_CALIB` product in the PDS archive renders the scene at half scale while
the `_RAW` image is correct (`KI-30`). They are excluded rather than recovered:
the raw data is intact, but reconstructing them means writing our own
calibration path.

Flagging a product bad leaves orphan rows in downstream stage tables. They are
never selected, so no re-run is required after a QC-only change — but queries
must assert coverage, not `rows == is_used`.

Downstream stages filter on `is_used = 1`.

There is no `is_iss_instrument` column: Pass 1 already dropped non-ISS rows.


### OPUS geometry

**Depends on:** `ingest`
**Populates:** `opus_geometry` (fetch + parse-and-load split)

**Fetch step.** For each `product_id` in `image_metadata`, query the PDS
Ring-Moon Systems Node OPUS metadata API
(`https://opus.pds-rings.seti.org/opus/api/metadata/{opus_id}.json`) and save the
raw JSON to `data/external/opus/{product_id}.json`. Idempotent: skip fetch if the
raw file already exists. The `opus_id` is derived from the label's
`INSTRUMENT_HOST_NAME` + `MISSION_PHASE_NAME` + the product's C-number, e.g.
`vg-iss-1-s-c3250013`. Connection-level failures retry with backoff; HTTP error
statuses fail the run.

**Parse-and-load step.** Read each raw JSON, flatten all sections into one
namespace, and upsert into `opus_geometry`. The curated column set is what
`notebook-opus` needs; the full response is preserved in `opus_json` so exposing
a new field never requires a re-fetch.

| Column                          | Type    | OPUS field slug                                        |
| ------------------------------- | ------- | ------------------------------------------------------ |
| `product_id`                    | TEXT PK |                                                        |
| `phase_angle_deg`               | REAL    | `SURFACEGEOsaturn_phase1`                              |
| `sub_spacecraft_latitude_deg`   | REAL    | `SURFACEGEOsaturn_subobserverplanetographiclatitude1`  |
| `sub_spacecraft_longitude_deg`  | REAL    | `SURFACEGEOsaturn_subobserverIAUlongitude1`            |
| `ring_intercept_distance_km`    | REAL    | `RINGGEOringcenterdistance1`                           |
| `opus_json`                     | TEXT    | full OPUS response as JSON                             |

`pipeline_state` row per processed `product_id`.

**Coverage.** OPUS geometry is populated for only 8,096 of 14,434 `is_used`
images (56%). It is entirely absent for December 1980 — the whole departure leg.
The mission/instrument metadata sections are present for 100%; the ring and
Saturn-surface geometry sections are the ones that are missing. See *Known
issues* for the `…1` suffix caveat.


### Horizons state

**Depends on:** `ingest`
**Populates:** `horizons_state` (fetch + parse-and-load split, stage-scoped)

**Fetch step.** Query JPL Horizons for Voyager 1 (`HORIZONS_TARGET_ID = -31`)
state vectors relative to Saturn barycenter (`HORIZONS_CENTER_ID = 6`), at
`HORIZONS_CADENCE_MINUTES = 10` cadence, over
`[min(image_time) − HORIZONS_PAD_DAYS, max(image_time) + HORIZONS_PAD_DAYS]`.
Save the raw response to `data/external/horizons/state.txt`. Idempotent by file
presence. The reference frame is **Ecliptic of J2000.0** (not equatorial), and
the trajectory solution is `Voyager_1_ST+refit2022_m`.

**Parse-and-load step.** Parse the `$$SOE..$$EOE` CSV block into `horizons_state`:

| Column       | Type         |
| ------------ | ------------ |
| `time`       | TIMESTAMP PK |
| `x_km`       | REAL         |
| `y_km`       | REAL         |
| `z_km`       | REAL         |
| `vx_km_s`    | REAL         |
| `vy_km_s`    | REAL         |
| `vz_km_s`    | REAL         |

**Coverage check.** After load, count `image_metadata.image_time` values outside
`[min(time), max(time)]` in `horizons_state`. If nonzero, log the count and the
out-of-range span. This does **not** fail the stage — the operator decides
whether to widen the fetch window.

**Interpolation helper.** `voyager_flyby.db.horizons_state_at(conn, t) -> (state | None, reason | None)`
returns `(x, y, z, vx, vy, vz)` via linear interpolation between the two
surrounding rows. If `t` is outside the fetched range, returns `(None, reason_string)`;
callers decide. No stage currently calls it.

`pipeline_state` row: `('horizons', '', now)`.


### Low-fi histogram normalizer

**Depends on:** `ingest`, `qc`, `spice`
**Populates:** `histogram_norm(product_id TEXT PK, p01 REAL, p99 REAL)`

For each `image_metadata` row where `is_used = 1`:

1. Load `data/cache/images/{product_id}.pkl` → `image` (float32, 1000×1000).
2. Define ROI = the frame minus `NORMALIZE_BORDER_MARGIN_PX = 20` pixels on each
   side: `image[20:980, 20:980]`.
3. Drop ROI pixels at or below `NORMALIZE_PEDESTAL_FLOOR_DN = -40.0`.
4. `p01, p99 = np.percentile(surviving_pixels, NORMALIZE_PERCENTILES)`.
5. Replace `p99` with the percentile taken **inside Saturn's predicted disc and
   rings**, if that is higher.
6. Upsert into `histogram_norm`.
7. `pipeline_state` row.

Only thresholds are stored. The rescale is applied on the fly wherever the image
is displayed (export, notebooks, any downstream stage). No new pickle files.

**The floor at step 3 is what keeps one absent region from relevelling the whole
frame.** Four diagnosed artifact classes — the telemetry dropout band (`KI-25`),
a playback that lost the start of the frame, many thin line losses, and vidicon
read-out editing (`KI-27`) — all reach GEOMED as a dark-current frame subtracted
from zeros, so they carry a negative pedestal 40–500 DN below sky. Being far the
darkest thing in the frame, such a region captured `p01`, and the other
4,000,000 pixels were then stretched against a threshold describing a region
that was never imaged: the sky rendered at 40–243/255 instead of 0–11/255, and
flickered, because affected and clean frames interleave.

The floor is **absolute, not relative to the frame's own level** — where Saturn
covers most of the frame, the frame's own level *is the planet*, which is the
mistake `bands.py` documents. Calibration removes the dark current, so healthy
sky sits within a few DN of zero while measured pedestals run −42 to −512;
`-40.0` sits in that gap.

Two properties are load-bearing:

- **It needs no classifier and no label.** The pedestal is excluded without being
  located, so `KI-26` (the untrustworthy band detector) is off this path
  entirely, and `KI-28` (three frames whose `EDIT_MODE_ID` is wrong) cannot bite.
- **It is one-sided.** Discarding the lowest pixels can only raise `p01`, so it
  can darken a frame and never brighten one. Measured on 400 random healthy
  frames the median change is zero on every statistic.

It falls back to the unfloored percentiles in two cases, both of which restore
exactly the previous behaviour rather than inventing a new one: when fewer than
`NORMALIZE_MIN_ROI_FRACTION = 0.05` of ROI pixels survive (the 25 whole-frame
`dc_offset` frames — whether they belong in the film is `qc`'s question), and
when the survivors are uniform so `p99 == p01` (`export.rescale` renders
degenerate thresholds as a black frame, so without this the floor could remove a
frame from the film).

**The white point at step 5 is what keeps a small subject from clipping.** A
whole-frame percentile only means something while the subject occupies enough of
the frame. At `CAMERA_SWITCH_START` the plate scale changes 7.5x between one
frame and the next, so Saturn drops from **45% of the frame to 0.8%**, `p99`
stops landing on the planet and lands on empty sky, and the entire disc clips to
flat white until Voyager closes enough for it to grow back. The same thing
happens in reverse at `CAMERA_SWITCH_END`. Twenty percent of `is_used` frames
have the predicted disc under 1% of the frame. This is `KI-12`.

So the upper threshold is taken inside a mask of the predicted subject -- the
disc out to `NORMALIZE_SUBJECT_RADII = 2.27` equatorial radii, which is the
A-ring outer edge. The level is **calibrated, not chosen**: over 78 frames where
the ring system already covers 15-85% of the frame,
`NORMALIZE_SUBJECT_PERCENTILE = 98` inside the mask reproduces the whole-frame
`p99` to a median ratio of 1.00.

Like the floor at the other end, it is **one-sided**: the result is never below
the whole-frame `p99`, so it can only darken a frame, never brighten one. That is
what makes it safe to apply to every frame without reviewing them. Measured over
the archive after the change: `p01` unchanged on 100% of frames, `p99` lowered on
**0**, and the effect concentrated exactly where it was aimed --

| predicted disc covers | frames | median `p99` change | unchanged |
|---|---|---|---|
| > 20% of the frame | 4,336 | x1.00 | 100% |
| 5-20% | 3,801 | x1.00 | 67% |
| 1-5% | 3,448 | x1.14 | 2% |
| **0.1-1%** | **2,816** | **x41.2** | 1% |
| < 0.1% (mask too small; falls back) | 67 | x1.00 | 97% |

It falls back to the whole-frame `p99` where there is no geometry, or where too
little of the predicted subject lands inside the frame to take a percentile over.

The maths lives in `voyager_flyby.stretch` (numpy only, no DB, Pillow or SPICE),
shared with `triage.stretch_pipeline` so the stage and the panel claiming to
show what the stage does cannot drift.

Config values (percentiles, border margin, floor, minimum fraction) live in
`config.py`. Editing one dirties this stage automatically, and the cascade
reaches the ORB stages, which declare `normalize` because the film's frame list
refuses unnormalized frames — so a threshold edit also queues an ORB re-run,
although only `orb_features` reads the thresholds' stretch (`KI-46`). The export reads the new thresholds once they are recomputed, and
refuses while `normalize` has pending work.


### Center of gravity

**Depends on:** `ingest`, `qc`
**Populates:** `image_cog`

Algorithm — local-rescale, then intensity-weighted centroid. Independent of the
normalizer stage so this stage stays correct even if the normalizer's ROI changes.

For each `image_metadata` row where `is_used = 1`:

1. Load `image` (float32, 1000×1000).
2. Compute local `p01, p99` over the same border ROI used by the normalizer
   (`image[20:980, 20:980]`).
3. Build `v = np.clip((image - p01) / (p99 - p01), 0.0, 1.0)` over the **full
   frame** (border pixels included in the centroid math — only the percentile
   computation was ROI-masked).
4. `M = v.sum()`. If `M == 0` or the image failed to load, insert NULLs for all
   diagnostic columns and continue.
5. Centroid (row=0 at top, col=0 at left):
    - `r_c = (v * row_indices).sum() / M`
    - `c_c = (v * col_indices).sum() / M`
6. Spread (weighted RMS radius):
   `spread_px = sqrt( Σᵢ vᵢ · ((rᵢ − r_c)² + (cᵢ − c_c)²) / M )`.
   Concretely `np.sqrt((((r - r_c)**2 + (c - c_c)**2) * v).sum() / M)` where `r`,
   `c` are meshgrids of pixel indices. Note the outer parenthesization: `v`
   multiplies the *sum* of squared distances, not just the col term.
7. Edge distance: `edge_dist_px = min(r_c, c_c, 999 - r_c, 999 - c_c)`.
8. Upsert into `image_cog`. `pipeline_state` row.

| Column              | Type    |
| ------------------- | ------- |
| `product_id`        | TEXT PK |
| `cog_row`           | REAL    |
| `cog_col`           | REAL    |
| `cog_spread_px`     | REAL    |
| `cog_edge_dist_px`  | REAL    |

**Limitations — read before trusting these numbers.** Both diagnostics are
stored raw; no single `cog_confidence` scalar is derived.

- `cog_edge_dist_px` is not a "trust me less" signal. Many good close-approach
  frames have Saturn *legitimately* partially off-frame; a small edge distance
  there is expected, not a red flag. A truly diagnostic off-frame test needs to
  compare `cog_edge_dist_px` against Saturn's predicted apparent size.
- `cog_spread_px` is not comparable across the dataset without Saturn's predicted
  size. Far away, small spread = tight bright dot (good). Near closest approach,
  Saturn fills the frame, so large spread is normal, not diffuse.

Keeping the raw diagnostics in the DB means a later derivation is a single
`UPDATE`, no image re-scan.


### SPICE geometry

**Depends on:** `ingest`, `qc`
**Populates:** `spice_geometry` (per image), `spice_kernels` (provenance)

Answers *where is Saturn in this frame, and how is it oriented* — the question
nothing else in the pipeline can answer, because neither the PDS archives nor
Horizons carry the camera's pointing. Voyager's scan platform swivelled
independently of the spacecraft's motion, so trajectory alone is not enough.

**Kernel capture.** ~40 MB of NAIF kernels are downloaded once to
`data/external/spice/` (list in `config.SPICE_KERNELS`). Idempotent by file
presence. Each kernel gets a `spice_kernels` row — filename, URL, bytes, sha256,
fetched_at — so a result is traceable to its inputs. Kernels are versioned files
that NAIF can supersede; if one changes on disk the stage warns and points at
`inv mark-dirty spice`, but does not auto-dirty: a file's contents are not
fingerprinted (`KI-47`). Editing the `SPICE_KERNELS` list itself is a config
change and does auto-dirty.

The two that do the real work are the **C-kernels** `vg1_sat_qmw_na.bc` and
`vg1_sat_qmw_wa.bc`: reconstructed camera pointing, one record per shutter
event, covering 1980-08-23 → 1980-12-15 (narrow angle) and 1980-10-25 →
1980-12-15 (wide angle).

**Computation.** For each `is_used` image, evaluated at **shutter close**
(`image_time`, which is PVL `STOP_TIME` and matches how the C-kernel was
sampled):

1. `utc2et` → `sce2c` → spacecraft clock.
2. `ckgp` on the camera's C-kernel id (`-31001` NA / `-31002` WA) → the 3×3
   **C-matrix**, which rotates J2000 sky coordinates into camera coordinates
   where +Z is the boresight. This is the only source of camera *twist*.
3. `spkezr` → Saturn's position and velocity relative to the spacecraft, body
   centre 699, aberration `LT+S` (what the camera actually recorded).
4. Project: `col = 499.5 + degrees(atan2(x, z))/plate_scale`, likewise `row`
   with `y`. Plate scale comes from PVL `IMAGE.HORIZONTAL_PIXEL_FOV`.

Pixel positions are **unbounded** — near closest approach Saturn's centre
legitimately lands thousands of pixels outside the frame with a radius of tens
of thousands. That is correct output, not an error.

`spice_geometry` columns: `has_pointing`, `pointing_dt_s`, `saturn_col/row`,
`saturn_eq_radius_px`, `saturn_polar_radius_px`, `distance_km`, `speed_km_s`,
`phase_angle_deg`, `sub_sc_lat_deg`, `sub_sc_lon_deg`, `ring_opening_deg`,
`solar_ring_opening_deg`, `ring_pos_angle_deg`, `pole_pos_angle_deg`,
`sun_pos_angle_deg`, `velocity_col/row`, `boresight_ra_deg`,
`boresight_dec_deg`, `plate_scale_deg_px`, plus the raw `cmatrix_json` and
`state_json`. Storing the raw C-matrix and state vectors means a new derived
field is a query, never a re-run against kernels.

**Conventions, all of which are load-bearing:**

- Position angles are counter-clockwise from image-right, with the row axis
  flipped so 90° is visually up: `degrees(atan2(-(Δrow), Δcol)) mod 360`. They
  are measured with a short arm that scales with range, so the value does not
  depend on how large Saturn appears.
- `ring_opening_deg` is **positive when the northern ring face is visible**. It
  equals `sub_sc_lat_deg` exactly, since the rings lie in Saturn's equatorial
  plane.
- Saturn is stored with **two radii**. It is ~10% oblate (60268 × 60268 × 54364
  km, read from the PCK), plainly visible in the frames. With both radii plus
  `sub_sc_lat_deg` and `pole_pos_angle_deg`, the exact projected limb ellipse is
  recoverable: semi-major = equatorial radius, semi-minor =
  `sqrt(polar²cos²B + equatorial²sin²B)`, oriented along the projected pole.

**No derived flags.** There is deliberately no `saturn_in_frame` or
"pointing is good" boolean. Both are one comparison away from stored columns,
and a threshold chosen now would be wrong later — the same reasoning that keeps
`cog` from baking in a confidence scalar.

**Pointing freshness.** `SPICE_CK_TOLERANCE_SEC = 800` is deliberately wide, so
essentially every image gets geometry; `pointing_dt_s` records the signed offset
to the record actually used (negative = the record precedes the image). About
97% of images have a record at their own shutter close (`inv status` reports
the current split); the rest borrow one
from a neighbouring observation, which is roughly 6× less accurate but still
usable (`KI-7`). Filter on `ABS(pointing_dt_s)` rather than re-running with a
tighter tolerance.

**Accuracy.** The pointing is a ballpark, not truth, and not even a tight
ballpark: ~38 px absolute error, and frame to frame a median of 9.6 px but a p90
of 40.6 and a max of 80.9 — one pair in five off by more than 20 px. All of it
inherited from the un-navigated SEDR (`KI-5`). Centring on it reduces
frame-to-frame movement about 6× versus not centring at all, which is why it is
still what seeds the film's placement; the residual is what the ORB stages exist
to remove. **Quoting the median alone is what led two turns astray** —
`KI-5` records the correction.

**Untested assumption:** the GEOMED optical axis is taken to be at pixel
(499.5, 499.5). GEOMED is a resampled product and nothing guarantees the optical
axis landed exactly at grid centre; any offset is buried inside the SEDR error,
which is also why it cannot currently be measured.


### Scale continuity

**Depends on:** `ingest`, `qc`, `spice`
**Populates:** `saturn_centered_scaled` (one row per `is_used` image)

The two ISS cameras' plate scales differ by `R = s_WA / s_NA = 7.4956`, so a
hard camera switch pops Saturn's apparent size by that factor — measured at 7.5×
and 7.1× at the two boundaries. This stage computes a rescaling that removes it.

**Schedule the output scale, not the zoom.** The scheduled quantity is `σ`,
degrees per *canvas* pixel. Saturn's displayed diameter is then

```
D = θ / σ
```

which contains **no camera term**, so continuity of `σ` makes a pop at a camera
change structurally impossible rather than something the schedule arranges. Each
frame derives its own magnification `z = plate_scale / σ`; the familiar no-pop
condition `z_WA = R · z_NA` falls out automatically.

Three anchors, all derived from the single dial `SCALE_Z_NA_CUT = 0.66`:
`σ_start = s_NA` (narrow-angle native), `σ_cut = s_NA / 0.66` (both cutovers),
`σ_closest = s_WA` (wide-angle native at closest approach). Four regimes:

| regime | camera | `σ` | `z` |
|---|---|---|---|
| A approach | NA | `s_NA` → `σ_cut` | 1.00 → 0.66 |
| B closing | WA | `σ_cut` → `s_WA` | 4.95 → 1.00 |
| C receding | WA | `s_WA` → `σ_cut` | 1.00 → 4.95 |
| D departure | NA | `σ_cut` → `s_NA` | 0.66 → 1.00 |

**Interpolation is geometric in `log θ`, not in time.** This is load-bearing:
`d(log D)/d(log θ) = 1 − d(log σ)/d(log θ)`, so displayed size is monotonic
exactly when Saturn grows faster than `σ` coarsens. Interpolating on time lets
Saturn shrink while the spacecraft is closing.

Measured in August 2026 over the 14,468 rows then scheduled and the 9,168 of
them the export then rendered: `σ` continuous at every boundary to machine precision — evaluated
on both branches at the same `θ`, Δσ = 0.00e+00 at both cuts and 4.34e-19 at
closest approach — and displayed diameter monotonic on 5,419/5,419 approach steps
and 3,765/3,765 departure steps, spanning 143 → 3,903 px. The scheduled peak of
~11,345 px at closest approach is never rendered, because the frames around it
fall inside the dwell window and are cut from the video; what plays there is a
held still, placed by identity (`KI-13`).

The second cutover is `CAMERA_SWITCH_END = 1980-12-01 21:00`, where Saturn is
0.273° across against the narrow-angle field of 0.4496°. In the greyscale film
it lands at output frame 7,633 — video 12:43 at 10 fps.

**Costs, stated so they are choices.** The approach is compressed — `θ` grows
6.9× but displayed size only 4.6×. The wide-angle period is soft, bottoming at
20% of native resolution at cut 1. Both are unavoidable: matching scale across a
7.5× plate-scale gap means enlarging the wide-angle frame. `SCALE_Z_NA_CUT`
trades one against the other (0.50 → 27% resolution but 2.0× compression).

**Degraded-pointing windows.** The C-kernel has a three-day hole over
1980-10-29..31 where 87% of narrow-angle and 97% of wide-angle frames get
pointing borrowed from an unrelated observation, up to 12.8 minutes away — the
prediction is not degraded but *unrelated* (`KI-7`). Inside a window listed in
`DEGRADED_POINTING_WINDOWS` the stage records `centering = 'source'` and puts the
**frame centre**, not Saturn's predicted position, at the canvas centre. The
export independently selects the wide-angle camera there.

Neither choice is a fallback. The scan platform *was* aimed at Saturn, so the
frame centre is the better estimator: measured over all 122 wide-angle frames in
the gap, Saturn sits a median 49 px from the frame centre and is inside the
visible window on **100%** of them. And wide angle helps not because its error is
smaller — canvas error is `e / σ`, identical for both cameras, since the zoom
exactly cancels the plate-scale advantage — but because its field covers 253% of
the canvas against narrow angle's 34%, so Saturn stays whole instead of being
truncated by the frame edge while it drifts.

Swapping cameras mid-regime introduces no size pop, because displayed diameter is
`θ / σ` and σ has no camera term. That property was not designed for this, but it
is what makes the swap safe.

**De-rotation.** Saturn's roll about the camera→Saturn axis sweeps 341° across
the encounter, with steps up to 15° between adjacent rendered frames — visible as
the scene spinning. Unlike position, the roll is **accurate**: it comes from the
C-matrix's twist component, and predicted ring ellipses align with the real rings
across the full range of orientations. So it needs no detection, only applying.

The stage stores `rotation_deg = tilt_target(t) − pole_pos_angle_deg`, which
holds Saturn's pole at a **constant angle per leg** of the flyby:

| leg | span | target pole angle | tilt from vertical |
|---|---|---|---|
| inbound | start → closest approach | 47.5° | +42.5° |
| outbound | closest approach → end | 248.5° | −158.5° |

The distinction that matters is **tilt versus wobble**. A constant tilt is
wanted — it is part of how the flyby looks — while the frame-to-frame variation
is not. Targeting a fixed non-vertical angle keeps the first and cancels the
second; an earlier version targeted 90° (pole vertical), which removed the wobble
but flattened the tilt along with it.

The two targets are ~201° apart because Saturn is close to inverted on the way
out: the spacecraft flew past and is looking back. Both are taken from the
opening frames of their leg, where the pole angle is stable to better than a
quarter of a degree, and both are config dials.

Verified from the stored geometry: the pole lands on its target to machine
precision, and inbound frame-to-frame rotation change falls from a p99 of 10.5°
to 0.00°.

`rotation_for` itself still computes exactly **0.0 whenever the pointing is
refused** — inside a degraded-pointing window and on a contradicted frame
alike: if the pointing is untrusted enough to stop centring on it, it is
untrusted enough not to rotate by it, and rotating by a broken record would
turn a slow drift into noise. The test is `centering != "saturn"`, so this
holds for any future reason to distrust the prediction without the rule being
edited.

**But the stage no longer stores that zero** (turn 23, `KI-36`,
`config.SCALE_ROTATION_CARRY_FORWARD`, on by default). Applying it directly
made refused frames visibly *snap* from the held target angle down to 0° and
back — reported as "tilted", and as a continuous "wobble" across the
three-day degraded window. The stage now carries the **last trusted
rotation forward** across refused frames instead of resetting it, the same
"don't reset what was already trusted" pattern — computed over *every* `is_used` image in time order
(both cameras, whether or not the export selects them), since Saturn's true
tilt does not depend on which camera happened to observe it. `rotation_for`
is unchanged and still returns 0.0 for these rows; the override lives in the
stage's own loop, seeded from the database on a resumed run so it never
starts blind.

This fully resolves the short `KI-16` contradicted clusters — no visible tilt
left. It only partially resolves the three-day degraded window itself: the
held level is now roughly right instead of snapping to 0°, but real residual
wobble remains, because position is *also* badly wrong there (the position
layer corrects it by 300–430 canvas px inside this window) and the raw predicted twist is itself off by ~9° from the trusted
boundary values — there is no trustworthy rotation record to track, held or
applied. See `KI-36`.

**Pointing the pixels contradict.** Some C-kernel records are *fresh* — a record
at the image's own shutter close, so `KI-7`'s staleness measure does not catch
them — and still wrong by thousands of pixels (`KI-16`). Centring on one puts
the crop window off the source entirely and the frame renders as a blank canvas.

The stage refuses such a solution, on a test of the disagreement itself rather
than of its symptom. A frame is **contradicted** when all three hold:

1. the predicted Saturn disc does not intersect the frame at all, so SPICE
   claims no part of Saturn is visible;
2. the frame nonetheless holds a bright subject covering at least
   `POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION` of the ROI, measured against a
   robust median/MAD baseline so a dropout band cannot move it;
3. that subject's centroid lies at least `POINTING_CONTRADICTION_MIN_RADII` = 5
   predicted radii from the predicted centre.

Threshold 5 is ring geometry, not tuning: Saturn's A-ring outer edge is 2.27
equatorial radii, so nothing beyond ~3 radii can be the planet or its main
rings. Measured over the 36 `saturn`-centred frames whose disc misses the frame,
the broken ones sit at **9.3–66.2** radii and the sound ones at **1.2–2.9** — a
3.2× gap, with 5 in the middle of it.

Gate 1 is what makes this cheap and safe. It is arithmetic on stored columns, so
it rules frames out before a pixel is read (all but 65 of 14,468 when measured
in August 2026), and it confines the
test to the case it can prove: where the prediction says the disc *is* in frame,
a disagreement is a matter of degree (`KI-5`) and the stage declines to have an
opinion. A predicted centre thousands of pixels off-frame is **normal** near
closest approach, which is why "did the crop come back empty" is not the test.

The verdict's two measurements are stored per row —
`pointing_bright_fraction`, `pointing_offset_radii`, NULL unless gate 1 fired —
so *why was this frame not centred on Saturn?* is a query. Same reasoning as
storing `pointing_dt_s` rather than a `pointing_is_fresh` boolean.

The maths is in `voyager_flyby.pointing_check` (numpy only). It fires on 25
frames: the 20 `KI-16` products found by watching a render, plus a fourth clump
of five on 1980-09-17 that the sweep found and nobody had noticed, because they
render badly centred rather than blank.

**Every `is_used` frame is on the schedule.** There is no exemption mechanism:
`centering` takes three values — `saturn` (13,940 rows), `source` (521, inside
degraded-pointing windows, decided by *time*) and `contradicted` (25, decided by
*this frame's pixels*). The two refusals are kept distinct because they rest on
different evidence. Everything that consumes the decision tests `!= "saturn"`
rather than naming a mode, so both the centre point and the rotation follow from
the single fact that the prediction is not being used — and a future reason to
distrust it inherits the behaviour. Inside a degraded window the window wins,
since the pointing there is already refused for a reason covering the whole span.

The camera rule is untouched: `placement.select_camera` (re-exported as
`export.select_camera`) keys on the time window and
never reads `centering`, which is exactly the separation `KI-16` asked for —
reusing `DEGRADED_POINTING_WINDOWS` would have forced wide angle on
narrow-angle frames with no wide-angle counterpart and dropped them rather than
fixed them.

A hand-curated passthrough list — identity placement
for frames whose raw content was in question — lived here until the dwell section
replaced it; all of its entries fell inside the dwell window, where the video is
cut entirely (`KI-13`).

**What lands at the canvas centre** is stored explicitly as `center_row` /
`center_col` — Saturn's predicted position normally, the frame centre whenever
the prediction is refused (inside a degraded window, or on a contradicted
frame). Everything downstream (paste offset, crop window, the export's resample)
reads that one point and needs no centring-mode branch. That is why adding the
third centring value required no change to the export at all.

Rows are written for **every** `is_used` image, including those the export's
camera selection will not use — `σ` has no camera term, so `z` is well
defined for either camera at any instant, and the counterfactual makes "what if
we switched on a different date" answerable from a query. No derived flags are
stored; export selection stays a query.

| column | meaning |
|---|---|
| `regime` | `A`–`D`, by time (the table above) |
| `theta_deg` | Saturn's apparent equatorial diameter, `θ` (degrees) |
| `output_scale_deg_px` | the scheduled output scale, `σ` (degrees per canvas px) |
| `zoom` | `z = plate_scale / σ` |
| `displayed_diameter_px` | `θ / σ` |
| `scaled_saturn_col`, `scaled_saturn_row` | Saturn's predicted position × `zoom` |
| `centering` | `saturn`, `source` or `contradicted` |
| `rotation_deg` | the scheduled rotation (*De-rotation*, with the carry-forward) |
| `center_row`, `center_col` | the source point that lands at the canvas centre |
| `paste_row`, `paste_col` | the canvas position source pixel (0, 0) lands on after scaling |
| `crop_window_px` | the longer side of the source window that needs resampling |
| `pointing_bright_fraction`, `pointing_offset_radii` | the contradiction check's measurements; NULL unless gate 1 fired |

A frame with no Saturn prediction gets a fallback row instead: regime `A`,
`zoom` 1, `centering = 'source'`, rotation 0, centred on the frame, and NULL
scale columns.

The pure maths lives in `voyager_flyby.scale_schedule` (numpy only, no DB,
Pillow or SPICE), so it unit-tests without fixtures.


### ORB alignment (turn 40)

Six stages that place the film: keypoints, a blemish map, matches between
neighbouring frames, a correction to the scheduled rotation, one shift per pair,
and one least-squares fit over every frame with the hand pins inside it. They
replaced the retired frame-to-frame `register` stage as the film's position
(*Geometry model*). Every setting is the one the turn 37-39 trials were judged on
(`turns/37`-`turns/39`; the trials' code is in `retired/turn42/`), with the blurred preparation of
`KI-63`. The maths is in `orb.py` and `align.py` (no DB); the stages are in
`stages/orb_*.py` and `stages/rotation_fix.py`. All of it is stored in the
pipeline database; arrays are **binary columns**: an array's raw little-endian
bytes in the column's fixed type (`orb.to_blob`/`from_blob`), never pickles.

**Run order and placement order differ.** The stages run features → blemishes →
matches → rotation fix → links → solve, but the rotation correction is applied
directly on the scheduled rotation, before the position (*Geometry model*). It has
to be measured after matching, because it is measured from the matches; nothing
before `orb_links` uses a rotation. ORB describes each keypoint relative to its own
orientation, so a few degrees between frames do not stop a match, and keypoints
are found on the frame's own unrotated view.

**`orb_features`** (per film frame; expensive, ~15 min with `ORB_WORKERS` = 2).
Each frame is prepared (`orb.build_view`): padding is only exact zeros joined
(4-connected) to the border, so the scattered exact-zero pixels of a clear-filter
sky stay scene; dropouts are only runs of at least `ORB_DROPOUT_MIN_RUN_PX` (9)
sub-floor pixels along a row; the image is clamped to `NORMALIZE_PEDESTAL_FLOOR_DN`
and blurred by a Gaussian of `ORB_BLUR_SIGMA_SOURCE_PX` (1 source px), then
square-root stretched between the 1st and 99.8th percentiles of its own scene
pixels, resampled by the frame's zoom without rotation, reaching
`ORB_VIEW_REACH_PX` (1100) canvas px from the base centre. Keypoints are not taken
within `ORB_EDGE_ERODE_SOURCE_PX` (15) source px of padding or a dropout. ORB:
`ORB_MAX_FEATURES` (4000) strongest, `ORB_FAST_THRESHOLD` 3, OpenCV's 8 levels at
1.2. Workers read only the image pickles; the main process writes each row with
its completion row.

| column | meaning |
|---|---|
| `n_keypoints`, `mask_fraction` | how many; the share of the view they were allowed in |
| `source_rc` | float32 (row, col) pairs, source px |
| `response`, `octave` | float32, int16 |
| `descriptors` | 32 uint8 per keypoint |
| `features_digest` | a hash of the keypoints, which `orb_blemishes` digests |
| `in_base_zoom`, `in_base_center_row`, `in_base_center_col` | stamps against `saturn_centered_scaled` |

A view position is not stored: `v = (source − c0) · zoom` (`orb.view_positions`).

**`orb_blemishes`** (whole film). Per camera, the number of frames with a keypoint
in each 4-source-px bin; a bin is a blemish when it is in at least 1% of frames and
at least 3× its 15-bin neighbourhood's median (relative, because Saturn sits in
much the same place all mission). `orb_blemish_map` holds, per camera,
`n_frames`, `n_bins` (the grid is `n_bins` × `n_bins`), `counts` (int32) and
`flagged` (uint8); `orb_blemishes` holds per frame its `camera`, `kept` (one
packed bit per keypoint, `numpy.packbits`), `n_kept`, `n_removed` and
`kept_digest` (the features digest and the kept bits).

**`orb_matches`** (per film frame, a frame owning the pairs that start at it;
expensive, ~80 min). Every frame against the frames `ORB_MATCH_OFFSETS` (1-8, 10,
13, 16) later in the film list, over surviving keypoints: Hamming brute force,
Lowe's ratio 0.8, the `ORB_MAX_MATCHES` (800) closest. Each pair row is keyed
by `product_id` (frame a) and `product_id_b` (the frame `offset` later), and
stores `n_matches`, the matches as `ia`, `ib` (uint16 keypoint indices into `orb_features`) and `dist`
(uint16), the stamps `kept_digest_a/b`, and a RANSAC rotation + scale + shift fit
(`fit_inliers`, `fit_rot_deg` as θ in `v_b = s R(θ) v_a + t`, `fit_scale`,
`fit_spread_px`), which assumes no rotation. The workers never touch the
database: the main process hands each block of 200 frames its keypoints and
writes the results.

**`rotation_fix`** (whole film). Each believed fit (≥15 inliers spread ≥60 px, scale
within 3% of 1) measures `delta_a − delta_b = θ − (rot_a − rot_b)`. Two robust
solves (`align.solve_rotation`, on the position solver with one axis): a strong
pull toward the schedule (0.1) detects episodes, a weak one (0.001) measures their
size. Both are median-smoothed over 5 frames **within each filter**, since the
roll differs between the filters of a colour sequence. An episode is a run of
supported frames with a smoothed error ≥0.75°, merged across gaps of 15, of at
least 5 frames. **The ring-axis gate** (decided 2026-11-08): each frame of the
episode, centred on its CoG, is rendered at film brightness at its scheduled and
its corrected rotation, and the long axis of its bright pixels is measured from
second moments (frames touching the pane edge or less elongated than 1.5 are not
used); the episode is applied only if the scatter of that axis inside it, about
the median corrected axis of the episode and 40 frames either side, falls by at
least `ROTFIX_AXIS_MIN_CUT` (25%). Hand pin rotations are not used.

`rotation_fix`, one row per film frame:

| column | meaning |
|---|---|
| `frame_index` | position in the film's frame list |
| `raw_delta_deg` | the weak-pull solve, unsmoothed |
| `n_measurements` | believed fits that survived the robust weights |
| `supported` | whether the frame has any |
| `detect_delta_deg` | the strong-pull solve, smoothed per filter |
| `smoothed_delta_deg` | the weak-pull solve, smoothed per filter |
| `episode_first_index` | the detected episode the frame is in, if any |
| `applied_delta_deg` | the rotation layer: added to the scheduled rotation in the film (0 outside accepted episodes) |
| `pin_delta_deg` | a hand pin's rotation delta, for comparison only |

`rotation_fix_episodes`, one row per detected episode: `first_index`,
`last_index`, `first_product_id`, `last_product_id`, `n_frames`,
`peak_delta_deg`, `axis_frames` (the frames usable for the ring-axis gate),
`axis_before_deg` and `axis_after_deg` (the long-axis scatter at the scheduled
and the corrected rotation) and `accepted`.

**`orb_links`** (whole film). For the pairs `ALIGN_LINK_OFFSETS` (1, 2, 3, 5, 8)
apart, each match becomes a candidate shift `R_b v_b − R_a v_a` at each frame's
effective rotation, and the largest group within a tolerance of
`max(3, 1.5 · zoom)` canvas px wins (`orb.vote`, deterministic), tightened once
about its mean; the largest group well away from it is the runner-up. A row whose
kept digests, rotations and zooms are unchanged is carried over, so a pin that
changes one frame's rotation re-votes only that frame's pairs.

| column | meaning |
|---|---|
| `product_id`, `product_id_b`, `offset` | the pair: frame a, and frame b `offset` film frames later (the key) |
| `n_matches`, `n_inliers`, `n_runner_up` | matches voted; the winning group; the runner-up group |
| `d_row`, `d_col` | the shift `y_b − y_a`, rotated canvas px (NULL with no winner) |
| `tol_px` | the vote's tolerance for this pair |
| `kept_digest_a`, `kept_digest_b`, `rot_a_deg`, `rot_b_deg`, `zoom_a`, `zoom_b` | what the vote used, so an unchanged pair is carried over |

**`orb_solve`** (whole film, under two seconds). A link is usable with ≥8 inliers
and at least 1.5× its runner-up; its weight is `min(inliers, 50)/50`. The solve
(`align.solve`) has one unknown per frame in rotated canvas px: links, pins at
weight 10⁴ (each pin's centre as a `y` at its frame's effective rotation), a pull
of 10⁻³ toward the CoG target, a ridge of 10⁻⁸, Cauchy reweighting tightening from
200 to 6 px. The row stores the solution and **the pinning review**
(`align.review`):

| column | meaning |
|---|---|
| `frame_index` | position in the film's frame list |
| `y_row`, `y_col` | the solved position, rotated canvas px |
| `canvas_drow`, `canvas_dcol` | the position layer, `R⁻¹ y`: canvas px at base zoom, unrotated |
| `drow`, `dcol` | the same in source px |
| `rotation_deg` | the effective rotation the frame was solved, and is rendered, at |
| `pinned` | whether a hand pin anchors the frame |
| `n_links`, `good_links` | usable links touching the frame; of those, final robust weight > 0.5 |
| `component`, `component_size`, `component_pinned` | the group joined by good links |
| `pin_link_px` | a pinned frame: the median final residual of its usable links |
| `review_kind`, `review_note` | first that applies: `pin_conflict` (a pinned frame where the film breaks: at least two of its usable links, and at least half, are off by >25 px in the final solve -- the pin wins the fit, so either it or the frames around it are wrong), `no_links`, `loose_group` (the middle frame of a group of ≥2 not joined to the largest and holding no pin), `few_links` (1-2 good links) |

### Repair mask (`repair_mask`, turn 42)

Where the archive painted over each camera's reseau marks and fixed blemishes,
in GEOMED pixels, for the colour film (`KI-18`). The archive's CLEANED step
repaints ~9 RAW px around each of a camera's reseau marks and ~5x5 RAW px over a
dozen fixed blemishes; GEOMED carries those smooth patches, and in a colour
composite each shows as a spot coloured by the one channel it falls in.

For each camera the stage reads two products (`REPAIR_MASK_PRODUCTS`: wide angle
`C3465900`, `C3478653`; narrow angle `C3432745`, `C3561825`), streaming each
archive and reading in memory only the exactly-named `_RAW.IMG`, `_CLEANED.IMG`,
`_RESLOC.TAB` and `_GEOMA.TAB` members under `DATA/` (archive contents are
untrusted):

- **Reseau marks.** GEOMA's tie points carry each RESLOC mark (RAW line, sample)
  to a fixed nominal GEOMED position, the same in every frame of a camera.
  Despite the label, GEOMA's output positions are already in the 1000 px
  GEOMED's units (the centre mark maps to 500, 500). A disc of
  `REPAIR_RESEAU_RADIUS_PX` (7) is drawn at each: 201 per camera.
- **Blemishes.** Connected regions where RAW and CLEANED differ, of at least
  `REPAIR_BLEMISH_MIN_AREA_RAW_PX` (9) and further than
  `REPAIR_BLEMISH_MIN_MARK_DIST_RAW_PX` (8) from every mark, found in both
  products within `REPAIR_BLEMISH_MATCH_RAW_PX` (3): a repair seen in both is the
  camera's. Each is carried to GEOMED by linear interpolation of the tie points,
  and gets a disc of `REPAIR_BLEMISH_RADIUS_PX` (6): 11 on the wide angle, 12 on
  the narrow angle.

It writes `REPAIR_MASK_DIR/{WAC,NAC}.npy` (bool, 1000x1000; 31,168 and 31,305
px) and the discs to `repair_mask` (`camera`, `kind` reseau|blemish, `row`,
`col` 0-based GEOMED px, `radius`). It is a whole-film stage whose input digest
is the four products and their archive names; a missing mask file also makes it
pending. A full run takes about 2 minutes, so it is not gated.


### Export & compilation

**`inv export [--name RECIPE] [--no-annotate] [--triage] [--compare] [--limit N]
[--since D] [--until D] [--resume DIR] [--allow-stale] [--db PATH] [--no-overlay]`**

Not tracked in the DB. Overwrite-safe by output-path timestamping. Runs no stage
and dirties nothing; `--db PATH` reads another database (e.g. a scratch copy).

**Placement comes from the geometry model.** `run_export` loads
`FrameSequence.load(conn, limit, since, until)` once and renders each frame from
`seq.row(pid, upto="override")` — base, rotation fix, ORB position and the hand
override composed by `placement.compose` (*Geometry model*). There is no SQL fold
and no separate override merge in the export.

**Stale or incomplete inputs stop the render before anything is written** —
before the run directory exists, so a refused export leaves nothing behind.
`export.input_problems(conn, seq, recipes)` calls `pipeline.freshness`
(read-only) for the stages the chosen recipes consume, `export.RECIPE_STAGES`:

| recipe | stages checked |
|---|---|
| `basic` | `normalize` |
| `saturn_centered` | `normalize`, `spice` |
| `saturn_centered_scaled` | `normalize`, `saturn_centered_scaled`, and the six ORB stages (`export.ALIGN_STAGES`) |
| `saturn_stabilized` | the same |

A config change is reported whole; stale stamps and pending work are counted only
over **this render's frames**, so `--limit`/`--since` judge only what they show.
For the two geometry recipes every frame must also have a base, a `rotation_fix`
and an `orb_solve` row. A pin saved since `orb_solve` last ran makes it pending,
so the export refuses until `inv orb-solve`. Any problem raises `StaleInputs`; `inv export` prints the list and exits 1.
**`--allow-stale`** renders anyway: it writes the list to `<run_dir>/stale.txt`,
prints it, and burns `STALE INPUTS: see stale.txt` into every frame's caption,
forcing annotation on (as `--triage` does).

**Every run writes `<run_dir>/override_review.txt`** — `product_id<TAB>reason`
per entry of `FrameSequence.override_review()`, empty when there are none — and
prints how many frames in this render carry a hand-corrected pin.

**`--resume DIR`** re-enters an existing run directory and renders only the
frames whose PNGs are missing, then encodes. It is a *restart, not a
checkpoint*: the frame list is recomputed and every `frames.csv` row rewritten,
so a resumed run and an uninterrupted one produce the same directory. If the
database has moved in between, delete the directory rather than resuming into it
— frame numbering is positional, so a changed `is_used` set would silently
mis-map old frames to new products.

It exists because a full render is ~35 minutes of wall clock and the machine this
was built on cannot reliably hold a process open that long; without it every
interruption restarts from zero, so a long render can never finish. The rest of
the export stays deliberately unresumable — this skips work, it does not track
it.

Recipes differ in **one thing only** — where the source frame is pasted on the
canvas. Frame selection, ordering, the camera-by-date filter, brightness
rescale, annotation and encoding are shared, which is what makes comparing two
recipes meaningful.

| Recipe | Placement | `Transform` fields used |
|---|---|---|
| `basic` | source-centered; every frame lands at the same canvas coordinates | none |
| `saturn_centered` | pasted so the SPICE-predicted Saturn centre lands at the canvas centre: offset `(canvas/2 − saturn_row, canvas/2 − saturn_col)`, rounded to int | none (reads `spice_geometry` directly) |
| `saturn_centered_scaled` | the composed centre at the canvas centre, **and** resampled by the composed `zoom` so apparent size is continuous across the camera transitions. Inside a degraded-pointing window it selects wide angle and places source-centred | `zoom`, `center_row/col`; ignores `rotation_deg` |
| `saturn_stabilized` | as above, **and** rotated by the composed `rotation_deg`, which holds Saturn's pole at its leg's constant target angle (47.5° inbound, 248.5° outbound) so the tilt is fixed and the wobble is gone | all four |

`saturn_centered` **clips at the canvas edges**. Large shifts near closest
approach push the source partly or wholly off-canvas (~3.9% of frames); the
overlap is pasted and the rest discarded. Under the scaled and stabilized
recipes clipping is the normal case rather than the exception — an August 2026
stabilized render reported 2,817 of 9,186 (31%) — because a magnified source is
larger than the canvas by construction; that is the zoom working, not a fault.
A source entirely off-canvas yields a black frame rather than an error, so frame
numbering stays gapless for ffmpeg — nothing is ever silently dropped. A frame
with no `spice_geometry` row, or with `has_pointing = 0`, falls back to
source-centered placement and is counted in the run summary.

Centring relocates the jitter from Saturn to the frame borders: the source
slides within the canvas, so the black edges move. That is intended, not a
defect.

**Frames carry a burned-in `frame/time/pid` caption by default** — annotation is
ON unless `--no-annotate` is passed. This is an opt-out rather than an opt-in as
of turn 21: every frame anyone reviews needs to be identifiable (by frame
number, timestamp, and product id) without a second lookup against `frames.csv`,
and losing that has cost investigation time more than once. **Frames are
written grayscale** (`mode="L"`) only with `--no-annotate`, which roughly halves
both runtime and disk against RGB and matches the source data; annotating (the
default) or `--triage` promotes to RGB, because the overlay colours are not
grey.

**`--triage` is a second, purpose-built annotation style** for scrubbing a
rendered video to find problem frames rather than reading a paused one: bigger
text (`TRIAGE_ANNOTATE_FONT_SIZE` vs `ANNOTATE_FONT_SIZE`) on a solid background
box (`TRIAGE_ANNOTATE_BG_COLOR`), so it stays legible against whatever the frame
holds. It implies annotation even with `--no-annotate`, and always wins if both
are given. It draws the same three lines as the default annotation
(frame/time/product_id), then (turn 40, when `orb_solve` exists) `links N` — the
frame's good ORB links — with `pinned` on a pinned frame, and a red `REVIEW:
<kind>` line when the pinning review lists it, plus a red (`TRIAGE_FLAG_COLOR`) `FALLBACK` line when
that recipe's placement fell back to source-centred and/or a `CLIPPED` line
when the source ran past the canvas edge — the two failure modes the render
loop already computes per frame, surfaced on the frame itself. The intended
loop: watch the video, note a problem frame's number and `product_id`, then
resolve what happened via that run's `frames.csv` and the annotation tool.

**Scaling is applied after centring.** Because Saturn sits at the canvas centre
it is the fixed point of the scaling, so scaling the centred canvas and scaling
the source then pasting at a corrected offset are algebraically identical. The
renderer does the latter, and crops to the visible window first — only
`canvas / zoom` source pixels can ever appear, which is ~150× fewer pixels at
maximum zoom. The crop carries a filter margin that is deliberately *not*
trimmed: pasted at the returned offset it falls outside the canvas, keeping the
resampling artifacts off-screen.

Placement is **two resampling steps, deliberately**: a Lanczos `resize` for the
scale, then an affine rotation at 1:1. A single affine would be nicer, but PIL's
`transform` offers only NEAREST/BILINEAR/BICUBIC and samples pointwise — using it
to *reduce* (regime A runs at zoom 0.66) would alias, because unlike `resize` it
does not widen the filter support. Rotating at 1:1 cannot alias. When
`rotation_deg == 0` the second step is skipped, so the unrotated recipes are
byte-identical.

Resampling is **Lanczos on float32, before the percentile rescale** — it models
a linear-radiance process, while the rescale clips, so clipping before averaging
would be wrong. One quantization, at the end. `SCALE_RESAMPLE_FILTER` falls back
to `BICUBIC` if limb ringing is objectionable.

**The canvas the source does not cover is filled with `p01`, not zero.** On the
zoomed and rotated paths the canvas is still float32 and un-rescaled when the
source is pasted into it, so the fill has to be the value that *rescales* to
black. Zero does not: `p01` is negative on 89% of the frames, so a zero fill
renders as a grey whose level varies frame to frame — a flicker across ~85% of
every approach and departure frame, which shipped in a whole render (`KI-22`).
The unzoomed path pastes an already-`uint8` frame, where the canvas's own zero
is black, and passes no fill. That two-path split is the underlying fault; the
fill is the correction, not the cure.

`--compare` renders `basic` and `saturn_centered` over one identical frame list,
loading each source pickle once (~40% faster than two runs, and structurally
unable to desynchronize the two videos). `--limit N` truncates the frame list
for a quick look, as do `--since` / `--until` (`YYYY-MM-DD`). Neither reshapes a
pipeline, so both are consistent with the intent of the *named recipes only*
rule below: a new export **shape** still means a new named recipe.

They do, however, change whether the dwell section belongs in the render at all.
The section is spliced only into a frame list that **straddles** the dwell
window — at least one frame at or before its start and one at or after its end.
A narrowed list that falls entirely on one side gets no dwell section, and the
run says so. Before this rule, `--limit 300` silently omitted the section (while
still announcing it) and `--since 1980-11-20` spliced the closest-approach
stills onto the front of a departure-only clip (`KI-23`).

There is no per-filter render flag. One video per filter was built and judged
not much use — each is too sparse in time to read as motion, and none of them is
a step toward colour.

A different, separate tool exists for a different purpose: `inv filter-compare`
(turn 24, `voyager_flyby.filter_compare`, not part of `export` and not a
pipeline stage) renders a six-pane grid video — BLUE/VIOLET/GREEN/CLEAR/
ORANGE/UV fixed to the same position every frame — at a coarse, whole-mission
spread of instants, each pane the nearest `is_used` frame of that filter, no
staleness cutoff. It exists to look at cross-filter brightness behaviour (in
support of future-work item 6, "Reconcile the spectral filters", and the
analysis-by-synthesis renderer discussed there and in *Not built* below), not
to watch motion, so it doesn't inherit turn 10's problem. See `KI-37` for a
real limitation of the tool as built: it stretches every pane by its own
frame's `histogram_norm` percentiles, the same as every other render in this
project, which can mask some of the absolute brightness difference it exists
to reveal.

The analysis-by-synthesis tools of turns 25-29 (a synthetic Saturn renderer,
a pose sweep, and a translation-recovery test of `register`'s matching core) are
retired (`retired/turn42/`; their findings are `KI-38` to `KI-41`).

The current frame list is **8,774 sources** which, with the dwell section's 720
held frames spliced in (18 stills of 4 s at 10 fps), becomes **9,494 output
frames — 15:49 at 10 fps**.

Measured cost depends on the recipe, because rotation is a second resampling
pass over the whole canvas. Last measured in August 2026, `saturn_stabilized` ran at
**3.9 source/s — 39 min for the 9,636 PNGs** of that render plus the encode, giving 4.90 GB of
frames and a 395 MB video. (An earlier run of the same recipe measured 1.2
source/s and ~2 hours; the figure is evidently machine- and cache-dependent, so
treat it as an order of magnitude rather than a constant.) The run prints a rate
and ETA every 200 frames and a summary of elapsed time, fallbacks, clipped
frames and output size; that August render reported 0 fallbacks —
every frame had geometry — and 2,817 frames clipped at the canvas edge.

ffmpeg is resolved from `PATH`, falling back to a pip-provided static build
(`imageio_ffmpeg`) when present. If neither exists the render still completes
and the PNGs are kept — only the encode step fails.

```
output/export_{recipe}_{yyyyMMdd_hhmmss}/
├── images/
│   ├── image_00000.png
│   └── ...
├── overlay/              # unless --no-overlay
│   ├── overlay_00001.jpg # numbered like the image it goes with
│   └── ...
├── frames.csv
├── override_review.txt   # every run; empty when nothing needs review
├── stale.txt             # only with --allow-stale and a problem to report
└── video.mp4

output/export_compare_{yyyyMMdd_hhmmss}/       # --compare
├── images_basic/
├── images_saturn_centered/
├── overlay_basic/
├── overlay_saturn_centered/
├── frames.csv
├── video_basic.mp4
└── video_saturn_centered.mp4
```

**`frames.csv` is the run's own index**, one row per *output* frame:

```
frame,product_id,image_time,instrument,filter_name,kind,centering,stretch,hold_index
```

`kind` is `video` or `dwell`; `stretch` is `pipeline` for video frames and, for
a held grey still, its tuning's slug (`tone.slug`: `default` when untuned, else
`<curve>-<8 hex>`, a hash of the settings) — `colour` for a colour still in the
colour film; `hold_index` counts output frames within a hold, so each of the
40 identical PNGs of one dwell still (4 s at 10 fps) resolves on its own. A
colour still's rows name its reference channel as `product_id`.
It exists because a frame number stops resolving the moment the database moves
on — `is_used` changes and the mapping from index to `product_id` is void — so a
render has to carry its own index rather than have one reconstructed later. One
file per run, not per recipe: numbering is identical across the recipes in a
`--compare` run, which is what makes comparing them honest. Rows are flushed as
frames are written, so a run that dies part-way still leaves a usable record.

`{yyyyMMdd_hhmmss}` is the wall-clock UTC instant `inv export` was invoked.
Frame numbers are zero-padded to 5 digits, starting at `00000`.

**Shared by every recipe** (steps 1–4 are `placement.select_rows`, the frame list
`FrameSequence` is built from):

1. Query `image_metadata LEFT JOIN histogram_norm USING (product_id)` where
   `is_used = 1`. Every join is a LEFT join, so a missing row never silently
   drops a frame. A frame that survives every selection rule below but has no
   `histogram_norm` row **fails the run**, naming the count and the first few
   product ids — an inner join there meant an interrupted `inv normalize` would
   quietly shorten the film instead (`KI-24`). The check runs after the
   selection rules, so an unnormalized frame the camera or filter rule drops
   anyway cannot block the export.
2. Filter camera-by-date:
    - If `CAMERA_SWITCH_START <= image_time < CAMERA_SWITCH_END`: keep rows where
      `instrument_name = INSTRUMENT_WA`.
    - Otherwise: keep rows where `instrument_name = INSTRUMENT_NA`.
    - Any row whose `instrument_name` is neither: log a warning and skip.
3. Filter by spectral filter: drop any row whose `filter_name` is in
   `EXPORT_EXCLUDED_FILTERS = ("SODIUM", "CH4_U", "CH4_JS")`. A NULL
   `filter_name` is **kept** — unknown must not mean excluded.
4. Order by `(image_time ASC, product_id ASC)`.
5. Every surviving `filter_name` passes through untouched and they are
   interleaved in time, so expect visible brightness/colour flicker: 1,641 BLUE,
   1,607 VIOLET, 1,587 GREEN, 1,548 CLEAR, 1,253 ORANGE, 1,138 UV.
6. For each surviving row (index `i` starting at 0):
    - Load pickle → `image` (float32, 1000×1000). Loaded **once**, then reused by
      every recipe in the run.
    - Rescale: `v = np.clip((image - p01) / (p99 - p01), 0, 1) * 255` → `uint8`.
    - Create a black uint8 canvas of shape `(EXPORT_CANVAS_SIZE, EXPORT_CANVAS_SIZE)
      = (2000, 2000)`. Paste `v` at the recipe's offset, clipping at the edges.
    - Unless `--no-annotate` (and not `--triage`): draw at `ANNOTATE_POS_XY` in
      `ANNOTATE_COLOR` using `ANNOTATE_FONT_NAME` at `ANNOTATE_FONT_SIZE`, three
      lines: `frame {i:05d}`, `time  {image_time.isoformat()}Z`,
      `pid   {product_id}`.
    - If `--triage`: draw the same three lines at `TRIAGE_ANNOTATE_FONT_SIZE` on
      a `TRIAGE_ANNOTATE_BG_COLOR` box, plus a `TRIAGE_FLAG_COLOR` line per
      `FALLBACK`/`CLIPPED` condition that fired for this frame and recipe.
    - Unless `--no-overlay`, and for every film frame but the first: save
      `overlay/overlay_{i:05d}.jpg` (`export.overlay_image`; JPEG quality 90, no
      chroma subsampling, about 0.4 GB per thousand frames): the film frame before
      this one in the red channel and this one in green, both the caption-free
      canvas exactly as placed for the video, so agreement is yellow and a
      misplacement shows as red and green fringes. A white-on-black caption gives
      the output frame number and both product ids. The frame after the dwell
      section is paired with the last film frame before it; the dwell stills get
      none. `--resume` re-places the frame before when it was not rendered this
      time.
    - Save `images/image_{i:05d}.png` (Pillow, mode `L`; promoted to RGB unless
      `--no-annotate`, or by `--triage` regardless).
7. Stitch: `ffmpeg -y -framerate {EXPORT_FRAMERATE} -i images/image_%05d.png
   {EXPORT_FFMPEG_ARGS} video.mp4`.

**The dwell section.** Between `DWELL_WINDOW_START` (1980-11-12 09:55:46) and
`DWELL_WINDOW_END` (1980-11-15 08:19:47) the timelapse stops: frame selection
(`placement.select_rows`) drops everything strictly inside the window, and the stills listed in
`data/inputs/dwell_sequence.json` are played instead, each held for its own
`hold_seconds` (defaulting to `config.DWELL_HOLD_SECONDS`, 4.0 s). The section
has no fixed duration — it is the sum of the enabled stills' holds.
Both endpoint frames remain as video. The cuts are hard.

Near closest approach the cadence collapses and the scan platform swings, so
those frames never read as motion; holding a few of them long enough to look at
is the point. The stills play in **the order the file lists them** (turn 45;
before that they were sorted by capture time), so arranging the section is
editing the file.

**The sequence file** (`dwell.load_sequence`) is the play list and nothing more:
one entry per still, one per line, in play order. An entry is one of two kinds:

```json
{"colour": ["C3492832_GEOMED", "C3492836_GEOMED", "C3492840_GEOMED"], "hold_seconds": 10, "note": "..."}
{"product_id": "C3492756_GEOMED", "hold_seconds": 10, "note": "..."}
```

- A **grey still**, `product_id`: one frame, with an optional `zoom`. How it
  looks is not in the play list: it is that frame's entry in
  `data/inputs/dwell_grey_tuning.json`, set with `inv tune-dwell` (*Grey dwell
  still tuning*). A frame with no tuning is drawn linear between the film's own
  1%/99% points. A `stretch` key is refused on loading, naming the tuning file.
- A **colour still**, `colour`: a colour set's frames, composed by the colour
  film as `inv dwell-runs` composes it (see *Colour film* below). It takes no
  `stretch` or `zoom`; loading refuses either. Its **reference channel** — GREEN,
  else ORANGE (`dwell.REFERENCE_FILTERS`), the channel the others are placed
  on — dates and captions it. The grey film cannot composite colour, so it
  shows the reference channel instead, drawn with that frame's tuning if it has
  one, else linear 1%/99% (`KI-78`).
  Both films therefore have the same section: same stills, order and length.

`hold_seconds`, `note` and `enabled` (`false` benches an entry without deleting
it) are optional on either kind. An entry with both or neither of `product_id`
and `colour` fails to load, naming its position.

A grey dwell still is placed by identity — source-centred, unrotated, scaled by
its own `zoom` — and drawn by `tone.render` with its tuning: a black point, a
white point and one global curve. `zoom` defaults to `canvas / source = 2.0`, which scales
the 1000 px source to the 2000 px canvas exactly. **A dwell still is never
rotated and its scale ignores the schedule** on either side of the cut: it is a
picture being looked at, not a moment in a flyby, so it simply fills the screen.

It reads neither `histogram_norm` nor `spice_geometry` — only the pickle — so a
still is renderable whatever `qc` decided about it. All 109 current candidates
happen to be `verdict: good` and therefore have rows in both tables, but the
dwell path does not depend on that and would render an excluded frame just as
well. That per-still tuning is the hand-tuning the dwell section is allowed, and
it is confined to it.

A still is rendered once and its PNG copied for the remainder of its hold, so
ffmpeg still sees one gapless numbered sequence at a fixed frame rate. The same
`repeat` mechanism is what temporal re-spacing will need later.

Both exports check the sequence before rendering starts (`dwell.check`), rather
than discovering a problem part-way through a run: every frame an entry names
must be flagged `dwell_candidate` in `image_quality_labels.json`; a colour set
must use colour filters only (ORANGE, GREEN, BLUE, VIOLET), none twice, with
GREEN or ORANGE and BLUE or VIOLET; the same still may not be listed twice
(a frame may appear both in a colour still and as a grey still of its own); and
every pickle the grey film reads must exist. `check` also fills in each colour
entry's reference channel, and gives every grey still (and every colour entry's
grey stand-in) its tuning from `dwell_grey_tuning.json` — loading that file
refuses an unknown curve, a parameter outside its range, a fractional or
unordered black/white point, or a frame listed twice.

**Being a candidate is what keeps a frame in the film.** The window has already
removed these frames from the video, so a frame that is kept but left out of the
dwell sequence appears nowhere. All 93 frames inside the window are candidates
for that reason; the pool is 109 in all. The sequence currently holds 18
stills in capture order, colour and grey interleaved, each held for the default
4 s (72 s in all): three colour stills picked by hand from `inv dwell-runs` — run
09 (1980-11-12 11:22–11:29, violet green orange), run 11 (11-12 18:02–18:07,
violet green) and run 22 (11-14 00:11–00:22, blue violet orange) — and the 15 grey
stills Bryce tuned and selected in `inv tune-dwell`, 14 with `hist_blend` and one
`linear`. Two frames play twice, back to back: `C3492832` as a grey still just
before the run 09 colour still that uses it, and `C3493701` just after run 11.
Sixteen of the 109 were captured outside the window the section plays in, so
listing one makes the film jump in time (`KI-19`). One of the current 18 is: the
section opens with `C3483201`, from 1980-11-09; four more of the 38 grey stills
on the tuning menu are outside it too (their notes say so).

**Named recipes only.** No `--through-stage` flag; adding a new export shape means
adding a new named recipe. `--no-annotate`, `--triage`, `--compare`, `--limit`,
`--resume`, `--allow-stale` and `--db` are not export shapes — they turn off /
restyle the default annotation, run two existing recipes, truncate, finish an
interrupted run, override the stale-input refusal, and read another database
respectively.


### Colour film (`inv export-colour`, turn 42)

The film's colour version: colour composites from the ORANGE, GREEN, BLUE and
VIOLET frames nearest in time, grey CLEAR frames in the gaps where no colour was
taken, in time order, and the dwell stills spliced in where the timelapse stops,
at `EXPORT_FRAMERATE` on a `COLOUR_CANVAS_PX` canvas (1000 px). The pixel work is `colour.py`; the run is
`export_colour.run_colour_export`. Like `inv export` it is untracked, runs no
stage, writes a fresh `output/export_colour_<stamp>/`, re-enters one with
`--resume`, narrows the frame list with `--limit`/`--since`/`--until`, and
refuses stale inputs: `input_problems` for the `colour` recipe, which is
`saturn_stabilized`'s stages plus `repair_mask`. `--allow-stale` renders anyway,
writing `stale.txt` and appending `STALE INPUTS: see stale.txt` to every caption.

**Groups.** Every GREEN film frame anchors a group, and so does every ORANGE
frame with no GREEN within `COLOUR_MAX_DT_S` (20 min; the late-Oct/early-Nov
wide-angle BLUE-VIOLET-ORANGE cycle). A group takes, per filter, up to three
frames of the same camera within `COLOUR_MAX_DT_S`, nearest first, and needs a
BLUE or a VIOLET. Channels:

| Channel | Normally | Fallback |
|---|---|---|
| R | ORANGE | G + 0.29 (G − B) (`COLOUR_R_FROM_G_MINUS_B`) |
| G | GREEN | 0.775 O + 0.225 B (`COLOUR_G_FROM_O_AND_B`) |
| B | BLUE | 1.45 × VIOLET (`COLOUR_B_PER_V`, Saturn's measured ratio) |

The fallbacks are linear in wavelength (ORANGE 591, GREEN 566, BLUE 480 nm) and
the caption names them (`R=synth`, `B=1.45V`). GEOMED DN are calibrated
reflectance with the same `REFLECTANCE_SCALING_FACTOR` for every colour filter,
so the channels need no white balance.

**Each frame of a group** is placed exactly as the film places it
(`FrameSequence.row(upto="override")` through `export._place_saturn_stabilized`,
the zoom scaled from `EXPORT_CANVAS_SIZE` to `COLOUR_CANVAS_PX`). Missing data —
exact-zero runs reaching in from the frame edge, and the untransmitted columns of
partial-readout frames (`COLOUR_TRANSMITTED_COLS`, `KI-27`) — is filled with the
frame's median before resampling and tracked in a separately resampled validity
mask. A frame whose sky is not flat (`KI-25`: the spread of 20 px sky-block
medians as a fraction of Saturn's median, over `COLOUR_SKY_SPREAD_FACTOR` × the
group's median and at least `COLOUR_SKY_SPREAD_MIN`) is replaced by the
next-nearest frame of its filter, or dropped. Saturn and the sky come from
`saturn_mask` on the reference channel (GREEN, else ORANGE).

**Alignment.** Each other channel is shifted onto the reference by phase
correlation over the area all channels share (soft-edged), unless the shift
exceeds `COLOUR_MAX_SHIFT_PX` or the peak is under `COLOUR_MIN_SHIFT_RESPONSE`.

**Spot repair** (`colour.refill`). Each channel's repair-mask discs
(`repair_mask`, placed and shifted exactly like that channel) are rebuilt from
the other channels: from each other channel g, the channel is predicted as mean
+ slope × (g − mean), fitted by Gaussian-weighted least squares (σ = the placed
reseau radius, at least 3 px) over the pixels where neither is patched; the
predictions are averaged, weighted towards channels that are clean there, and
blended in under a softened disc. Each filter frame is pointed differently, so
another channel usually holds real data under a given patch; where every
channel's patches overlap, the archive's own repaint is kept, and the spot is
then uncoloured. Nothing outside the discs is changed. The CLEAR frames are not
repaired (there is only one channel).

**Tone.** Black is each channel's own median sky (some frames sit 100–200 DN
below zero); white is shared by the three channels, at the
`COLOUR_WHITE_PERCENTILE` (99.7th) of the brightest channel, with 1% taken off
the bottom; one gamma, `COLOUR_GAMMA` (0.6), for all three keeps the hue. Then
each pixel's colour is pushed `COLOUR_SATURATION` (1.75) times further from its
own grey level — halfway between natural (1.0) and turn 42's "enhanced" (2.5).
The white point is set per group, so every colour frame's brightest pixels
render at full scale (255) wherever Saturn is (`KI-72`). A group is skipped when
its frames share less than `COLOUR_MIN_OVERLAP` of the canvas once eroded for
the shifts.

**CLEAR fill** (`colour.plan_clear_fill`). A gap is two consecutive colour
frames further apart than `CLEAR_FILL_GAP_FACTOR` (2.5) × the usual spacing
there (the median of `CLEAR_FILL_NEIGHBOURS` (21) steps) and more than
`CLEAR_FILL_MIN_GAP_MIN` (60). Its CLEAR film frames shorter than
`CLEAR_FILL_MAX_EXPOSURE_S` (10 s; longer ones blow the rings out) are thinned to
the usual spacing, so the fill runs at the colour pace. CLEAR's scale factor is
10× smaller than the colour filters', so CLEAR DN are converted into the
neighbouring colour frame's DN first; black is the frame's own sky, and white
interpolates between the two neighbouring colour frames' whites, so rings and
night side come out as bright as next to them. A frame whose sky spread exceeds
`CLEAR_FILL_MAX_SKY_SPREAD` is skipped. The vidicon clips the lit crescent in
most CLEAR frames, leaving a plateau (at least 3% of Saturn within 3% of its
99.7th percentile, the clip level c); there the range from `CLEAR_FILL_KNEE` ×
c to c is lifted smoothly (smoothstep) so the plateau lands at `CLEAR_FILL_TOP`
(`0.8`, a light grey rather than near-white) rather than full white. A lower
`CLEAR_FILL_KNEE` (`0.35`) widens that lifted range downward, which is also what
raises the rings' brightness and contrast. An unclipped CLEAR frame is drawn to its own
top.

**Dwell stills (turn 45).** The enabled entries of
`data/inputs/dwell_sequence.json` are rendered **first**, before the colour pass,
so that a still that cannot be made stops the run in seconds rather than after
35 minutes (`export_colour.dwell_still`):

- a **colour still** is composed from its frames by `dwell_runs.compose_still`,
  exactly as `inv dwell-runs` composes it (aim shift, ECC alignment, reseau
  refill, `colour.to_rgb` at `COLOUR_SATURATION`; see *Dwell runs and colour
  stills*). The film shows exactly the channels the entry names: if the composer
  skips the set, drops a channel for an uneven sky, or cannot align one, the run
  stops and names the entry, and the entry is edited — the film never quietly
  shows a different picture from the one that was picked. Every frame must have
  `spice_geometry` pointing;
- a **grey still** is drawn as the greyscale export draws it
  (`export.render_dwell_canvas`, its own tuning) and resized to
  `COLOUR_CANVAS_PX`.

Either is captioned `dwell still` with its (reference) frame's time, speed and
distance, and written to `frames/` under a name that carries everything that
decides its pixels (`export_colour.dwell_png_name`):
`dwell_colour_<id>_<id>[_<id>…].png`, or `dwell_<id>_<slug>[_zoom<z>].png`
where `<slug>` is the tuning's `tone.slug` (ids without `_GEOMED`). A resumed
run therefore never reuses a still whose entry or tuning has changed; the hold is not in the name, since it changes only how long
a still shows. `dwell.csv` records one row per rendered still: file, kind,
frames, reference, stretch, the channels used, and each channel's ECC
correction. In the sequence pass the stills are spliced in, in the file's
order, before the first frame at or after `DWELL_WINDOW_END` (only when the
frame list has frames on both sides of the window), each held for its
`hold_seconds`.

**Departure decimation (turn 43).** `export_colour.decimate_range`, applied in
the sequence pass, drops every other colour/CLEAR frame (by position, not by
a fixed stride through all frames) whose own time falls in
`[COLOUR_DECIMATE_START, COLOUR_DECIMATE_END)` — 1980-11-26 16:35:47 to
1980-12-15 13:26:59, the late-departure leg judged too slow and uneventful at
full cadence. Frames outside the window are untouched. This drops real frames
from the final sequence; passes 1–3 still compose and write every frame (so
render time is unaffected), and the drop happens only when the sequence is
assembled.

**Output.** `frames/colour_<tag>.png`, `frames/clear_<tag>.png` and the dwell
stills' `frames/dwell_*.png`, where `<tag>` is `YYYYmmdd_HHMMSS_<product_id>`
of the frame's time (a colour frame's is its reference channel's) and the
sequence's sort key; `groups.csv` (one row per group: its channels' product ids,
the fallbacks, the frames rejected, each channel's shift and response, or why it
was skipped), `clear_frames.csv` and `dwell.csv`; `images/image_NNNNN.png` and `frames.csv`
(the `FrameManifest`, kinds `colour`, `clear` and `dwell`), rebuilt on every run;
`video.mp4`. Two groups can produce the same frame: when a group's reference
channel fails the sky test and its replacement is another group's anchor, both
write that anchor's file, the later write stands, and the frame counts once
(both groups keep a row in `groups.csv`). Every frame carries a caption,
built by `colour.caption_text` and drawn by `colour.caption` bottom left in
`COLOUR_CAPTION_RGB` (cornflower blue), e.g.
`09/01/1980 12:03 AM   span  3 min   15.225 km/s    96,578 thousand km`:
the UTC date and 12-hour time (no timezone label); a middle field — a colour
frame's `span` (the spread of its channels' capture times, in minutes),
`dwell still`, or blank on a CLEAR frame; the spacecraft's speed relative to
Saturn (`spice_geometry.speed_km_s`, 5 significant figures) and its distance
from Saturn in thousands of km (`distance_km`). Filter names are not shown.
Every field is padded to a fixed number of characters and each character is
drawn centred in its own fixed-width cell (`px(12)`), because the Hershey font
is proportional: drawn as one string, a field changing width would shift
everything after it. So no part of the caption moves from frame to frame. The
thousands separator is drawn as a stroke descending below the baseline rather
than as the font's comma, which at this size is a dot indistinguishable from a
decimal point. The 2026-12-19 render was 2,494 output frames — 1,524 colour,
250 CLEAR and 720 dwell (18 stills of 4 s) — or 4:09 at 10 fps, after the
departure decimation. The colour pass itself (every frame composed and
written, decimated or not) takes about 35 minutes.

Pixel-sized constants in `colour.py` (kernel sizes, the shift limit, the caption)
are written for a 1000 px canvas and scaled by `COLOUR_CANVAS_PX / 1000`.

### Dwell runs and colour stills (`inv dwell-runs`, turn 44)

A review output for choosing dwell stills, not a stage: nothing reads it and it
has no table. It depends on `ingest` and `repair_mask`, reads `spice_geometry`,
and takes about a minute. Running it changes nothing in the film. A colour still
chosen from it reaches the film by listing its frames (the `product_ids` column
of `index.csv`) as a `colour` entry in `data/inputs/dwell_sequence.json`; the
colour film then composes it with the same function, so the film shows the same
picture, captioned. Frames used by an entry of the sequence, including every
channel of a colour still, are labelled "selected" on their sheets.

**Runs.** The dwell candidates (`dwell_candidate` in the labels file, 109) in
time order, split wherever the camera changes or the gap to the previous
candidate exceeds `DWELL_RUN_MAX_GAP_S` (15 min; the measured gaps are either
≤ 12.8 min or ≥ 16 min). There are 27 runs, from single frames to 18.

**Colour sets.** Within a run, a set grows while the next colour-filter frame is
within `COLOUR_MAX_DT_S` of the set's first frame, aimed within
`DWELL_COLOUR_MAX_AIM_PX` (250 source px) of it, and not a repeat of a filter
already in the set. The aim is the shift in Saturn's predicted position
(`spice_geometry.saturn_row/col`). CLEAR and CH4 frames neither join nor break a
set. A set makes a still when it has GREEN or ORANGE and BLUE or VIOLET, as a
film colour group must.

**A still** (`dwell_runs.compose_still`) uses the colour film's pixel work, with
one difference: these frames are not in the ORB solve, so each channel is placed
by its aim shift relative to the reference channel (GREEN, else ORANGE)
(`colour.place_source`, `colour.place_mask`), then aligned by ECC. ECC fits a
translation by correlation coefficient, coarse to fine at 8×, 4×, 2× and 1×, so
a filter's different brightness does not matter. The pointing alone leaves
channels 2–56 px apart, more than the film's ±25 px phase correlation accepts
and too smooth a scene for its response test. A channel is left out when its
fit's correlation is below `DWELL_COLOUR_MIN_ECC` (0.94) or the correction
exceeds `DWELL_COLOUR_MAX_CORRECTION_PX` (60). A channel with an uneven sky is
also left out, by the film's `sky_spread` rule. If no blue channel or fewer than
two channels survive, the set is skipped. Otherwise, the channels are repaired
under their reseau discs (`colour.refill`) and toned by `colour.to_rgb` at
`COLOUR_SATURATION`, with the film's synthetic green or red where one is
missing. Stills are written at `COLOUR_CANVAS_PX` with no caption. Current
result: 11 stills from 17 sets (`KI-77`).

**Output**, `output/dwell-runs/` (the task removes only the `run_*`
directories and `index.csv` it wrote before):

```
run_NN_<date>_<HHMM[-HHMM]>_<WA|NA>_<n>frames/
  NN_HHMM_<FILTER>_<id>.png             the dwell-options five-stretch sheet
  colour_K_HHMM-HHMM_<filters>.png      a colour still (filters as V/B/G/O)
index.csv                               one row per file or skipped set: times,
                                        filters, products, each channel's ECC
                                        correction, and what was left out and why
```

Every name sorts chronologically: runs by number, frames by number within a
run, and colour stills after the frames.


## Diagnostic notebooks

Seven stages have a Marimo notebook under `src/analysis/notebook_<stage>.py`,
launched via `inv notebook-<stage>`; `notebook_helpers.py` holds what they share.
`saturn_centered_scaled`, the six ORB stages and `repair_mask` have none.

- **`notebook-ingest`** — image count by `target_name`, by `filter_name`, by
  `instrument_name`; images per day; thumbnail grid of 16 random images;
  thumbnail grid of 16 images near closest approach.
- **`notebook-qc`** — counts by exclusion reason; stacked bar of `is_used` per
  day; thumbnail grid of N excluded images with reasons.
- **`notebook-opus`** — one example `opus_geometry` row as a table; distributions
  of `phase_angle_deg`, `sub_spacecraft_latitude_deg`, `ring_intercept_distance_km`;
  coverage check of rows with vs without a matching `opus_geometry` row.
- **`notebook-horizons`** — 3-D trajectory in Saturn-centered coordinates;
  distance to Saturn (log y); relative speed magnitude; image timestamps
  rug-plotted over the Horizons range, red for out-of-range.
- **`notebook-normalize`** — `p99` vs `image_time`; `p99 − p01` vs `image_time`;
  raw vs rescaled thumbnails with `(p01, p99)` captioned.
- **`notebook-cog`** — `cog_row` vs `cog_col` coloured by `image_time`; timelines
  of `cog_row`/`cog_col`; timelines of `cog_spread_px`/`cog_edge_dist_px`;
  thumbnail grid with CoG dot overlay.
- **`notebook-spice`** — pointing-freshness histogram; **predicted limb ellipse
  and ring circles overlaid on real frames across the encounter** (the real
  acceptance test — numbers can agree while a sign convention is flipped, a ring
  ellipse landing on the actual rings cannot); Saturn centre and radius vs time;
  ring opening angle vs time (crosses zero at the Nov 12/13 ring-plane
  crossing); phase angle vs time; agreement with `opus_geometry` on the overlap;
  frame-to-frame jitter with and without centring.

### Bad-image triage

**`inv bad-image-triage [--out DIR]`** renders every frame worth a second look
as one review sheet each, into
`output/bad_image_triage/{class}/{product_id}.png`. The candidate set is the
union of four things: every product already in `image_quality_labels.json` (so a
verdict can be re-examined when the thing that caused it changes),
`triage.KNOWN_BAD_POINTING` (`KI-16`), `triage.EXTRA_CANDIDATES`, and every
`is_used` frame inside the dwell window — 264 products in all. The window is
included explicitly rather than left to the fact that its frames are already
labelled, so that moving the endpoints moves the sheets with them. Untracked, not
a stage, and it writes nothing back to the database or the labels file: the
hand-labelling stays hand-labelling.

Each sheet carries the same frame under five stretches chosen to fail
differently from one another, plus its row- and column-mean profiles and the
measured statistics:

| panel | what it is for |
|---|---|
| `pipeline p1/p99` | what the export does today — the baseline to judge against. Calls `stretch.percentile_thresholds`, the same function the `normalize` stage stores from, rather than reimplementing it: a baseline panel is worthless the moment it drifts from the thing it claims to show |
| `wide p0.5/p99.9` | a subject smaller than 1% of the frame, where p99 lands on empty sky (`KI-12`) |
| `asinh` | faint structure beside a bright Saturn, which no linear pair of thresholds shows at once |
| `flat-fielded` | background subtracted: gradients, DC pedestals and broad bands removed |
| `equalized` | maximally unfaithful and maximally revealing — is there anything here at all |

The point of the set is comparison, not fidelity. A frame that is unreadable
under `pipeline` but readable under `flat` has good data and a broken brightness
model; a frame that is empty under all five is empty.

Sheets are grouped into one directory per diagnosed class — `banded`,
`looks_ok`, `blank`, `pointing`, `saturated`, `low_signal`, `dc_offset` — and an
`index.csv` lists every product with its statistics and a blank `verdict` column
to fill in. The classes are a **grouping to make review efficient, not a
verdict**; thresholds are calibrated against a 180-frame control sample of
`is_used` frames, and `banded` in particular still fires on about 15% of healthy
frames.


### Jump-correction annotation tool

**`inv annotate-jumps [--port N] [--allow-stale]`** serves a local browser page, at
`http://127.0.0.1:5057/` by default (`REGISTER_ANNOTATE_PORT`), for
hand-pinning the frames the ORB solve's pinning review lists. Ensures `orb_solve` is current first,
through the pipeline — so while an expensive ORB stage is pending it exits at the
gate. `--allow-stale` skips that step (no stage runs, nothing is dirtied) and
serves the tool over whatever `orb_solve` holds, with a warning. The loop is: pin
a frame, `inv orb-solve`, export the stretch, look; the tool does not re-solve by
itself, and one pin moves every frame linked to it, so pin one frame of a bad
stretch and re-solve before pinning its neighbours. It writes nothing else to the database
until a frame is explicitly saved. It has no `--db` (`KI-53`). The page's text is 26 px, and
the two panels are the largest squares that fit side by side between the top bar and the
controls; they follow the window's size.

**Selection.** The page's top bar picks a review kind — all, stale pins, no links, few
links, loose groups, pins that fight their links; choosing one loads it, and "reload"
re-reads it (after `inv orb-solve`) — and `annotate.review_group`
lists those film frames in film order, each with its good links and note
(`GET /api/group?kind=`; an unknown kind is a 400). Stale pins are computed on each request
(below); the other kinds are the ones `orb_solve` gave, as current as its last run. Under
"all" a frame on both lists is listed once, as a stale pin. "hide
annotated" drops frames marked bad, and frames pinned since `orb_solve` last ran (a pin's
`updated_at` after the stage's `completed_at`). A pin the solve already took into account does
not count: the frame is still listed despite it, and every `pin_conflict` frame has one. A
stale pin never counts as annotated: saving it again takes it off the list. Navigation
(prev/next) moves within that group only. After a save or a mark the page re-reads the list and
moves to the first listed frame after this one in film order, so a pass over stale pins runs
front to back. The frame readout shows the frame number, good links and the review note.

**Stale pins.** A pin is absolute, and it was lined up by eye against the frame before it as
the tool showed it then (that frame's film placement, pin included: `prior_final`). Each save
records that placement (`authored_prior_*`). `annotate.stale_pins` lists a pin as stale when
the frame before it is now a different frame (one was added or removed), or has moved more than
`ANNOTATE_STALE_PIN_PX` (2) canvas px since: `annotate.placement_shift_px` takes the largest of
the centre's move, a rotation's sweep, and a zoom change's stretch, at half a canvas from the
centre. Re-pinning a frame therefore puts the next frame on the list at once if it was pinned
against the old placement, and a re-solve that moves an unpinned frame does the same for a
pinned frame after it. Pins saved before the record existed are stale when the frame before
them was re-pinned after them, or when they predate the ORB solve (no `authored_position_*`
stamp: lined up against `register`); an older pin whose unpinned frame-before moved in a
re-solve is not caught (`KI-69`).

**Two panels**, both built from the current frame and its predecessor:

- **left — overlay**: the predecessor (`prior.png`, red channel) at its own
  **saved-effective** position (its stored pin applied through
  `effective_geometry`'s pin path if it has one, else the film's own
  placement — brief §E: always the most current
  known position, so fixing a run in order does not compound the very
  discontinuity being removed, and this panel does **not** change while the
  current frame's edit state is adjusted) and the current frame
  (`current.png`, green channel) at its **candidate** position, composited
  by the browser (canvas `globalCompositeOperation: "lighter"`, reproducing
  the same red+green sum the export's overlay images use).
- **right — predicted limb**: the same candidate `current.png`, with a blue
  outline of the predicted oblate limb (`geometry.limb_ellipse_points`, the
  same function `notebook-spice`'s overlay uses, kept in `geometry.py` rather
  than `analysis.notebook_helpers` so there is one implementation, not two)
  drawn on top, placed exactly as `export.place_on_canvas` would
  place real pixels (`export.rotate_relative`, extracted from
  `place_on_canvas`'s own rotation math for this reason, proven to agree
  with it by `test_rotate_relative_agrees_with_a_real_placement`).

**Both the green image and the blue ellipse move together, live, as the
edit state changes** — arrow keys translate, Shift+←/→ rotates,
Shift+↑/↓ scales. Every settled edit re-fetches both from the backend:
`GET /api/frame/<id>/ellipse?canvas_drow=...` (pure arithmetic —
`annotate.effective_geometry` + `annotate.ellipse_canvas_points` evaluated
at the in-progress, not-yet-saved edit state, no image I/O) and
`GET /api/frame/<id>/current.png?canvas_drow=...`, which re-renders the
real image through `annotate.effective_geometry` and the same
`annotate_server.canvas_u8` renderer (the export's placement and rescale) — not a client-side
approximation of the effect of a correction, so there is no risk of a
hand-derived canvas rotation ending up backwards with no way to catch it
(`KI-33`). The frontend coalesces rapid edits (a held-down arrow key
repeats far faster than a round trip) into at most one in-flight request
pair at a time — a key press while a request is outstanding marks the
latest edit state dirty rather than firing another request, so the backend
never accumulates a backlog of stale, already-superseded renders. Source
images are cached in-process by product_id (`annotate_server._load_image_cached`)
since a session re-requests the same handful of frames' pixels repeatedly.

**Auto-register** sends the in-progress translation to
`POST /api/frame/<id>/auto-register`, which refines it against the
predecessor's content within `REGISTER_ANNOTATE_SEARCH_RADIUS_PX` (8 canvas
px) of that seed — `register.constrained_shift`, a single-peak,
radius-bounded search using the same primitives (`correlation_surface`,
`agreement`, `_subpixel`) as `select_shift`, but with no multi-candidate
shortlist, since a window this small has one basin and the human has
already placed it roughly right. Rotation/scale are not auto-refined.

**Mark bad.** "mark bad & next" (key `b`) records the frame in
`data/inputs/marked_bad.json` (`MARKED_BAD_JSON`; `POST /api/frame/<id>/bad` with
`{"bad": true|false}`) and moves on; on a frame already marked it clears the mark instead. A
mark holds the frame number, image time, camera, filter, review kind and when it was made. The
file is checked in, rewritten whole and swapped in by rename, and is not a table, so a database
reset cannot lose it. `qc` reads the file and flags every marked frame bad, so after
`inv mark-dirty qc` the frame leaves the film and `orb_matches` re-matches the frames whose pairs
now span the gap, and every frame whose kept keypoints change when `orb_blemishes` rebuilds its
map over the new frame list (in practice most of the film, about 70 min). A mark takes effect only
then: until QC re-runs, a marked frame stays in the film and in the review, hidden by "hide
annotated". Once a frame has left the film the tool cannot open it, so it cannot clear the mark
(`KI-68`). A mark's frame number is the one it had when marked. A frame can be both pinned and
marked.

**`register_override` stores a pin** (*Geometry model*):

| column | meaning |
|---|---|
| `pin_center_row`/`pin_center_col` | REAL NOT NULL. **Absolute** centre, source px: the source pixel placed at the canvas centre, whatever the base and position layers say beneath it |
| `rotation_delta_deg` | REAL NOT NULL. **Added to** the base `rotation_deg` |
| `scale_factor` | REAL NOT NULL. **Multiplies** the base `zoom` |
| `auto_refined` | whether auto-register ran before this save |
| `e_at_flag`/`delta_e_at_flag`/`attribution_at_flag` | the retired `register_jump`'s numbers at save time (`KI-17`); NULL on pins saved since turn 42 |
| `authored_base_zoom`, `authored_base_rotation_deg`, `authored_base_center_row`, `authored_base_center_col` | stamps: the `saturn_centered_scaled` row it was authored against |
| `authored_register_drow`, `authored_register_dcol` | stamps: the retired `register` stage's `drow/dcol` (source px) it was authored against; NULL on pins saved since turn 42, except those the migration writes |
| `updated_at` | ISO timestamp |
| `authored_rotation_fix_deg`, `authored_position_drow`, `authored_position_dcol` | turn 40 stamps: the rotation correction and `orb_solve` `drow/dcol` (source px) it was authored against. Appended in place (`db.ensure_columns`), so NULL on pins saved before |
| `authored_prior_product_id` (TEXT), `authored_prior_zoom`, `authored_prior_rotation_deg`, `authored_prior_center_row`, `authored_prior_center_col` | the frame before it as the tool showed it at save time: its product id and film placement (pin included), for the stale-pin check. Appended in place; NULL on pins saved before, and on the first frame. A backup file without them imports as NULL |

The stamps are read **raw** from `saturn_centered_scaled`, `rotation_fix` and
`orb_solve` (`annotate.authored_stamps`, NULLs included). They are an audit trail, and they
drive the review list.

**The tool still edits in deltas** — a canvas translation at the displayed zoom
plus rotation and scale deltas — on top of the frame composed `upto="position"`
(`annotate.frame_context`: base, rotation fix and ORB position, so the rotation
shown carries the correction), and converts at the edges:

- **Save** (`POST /api/frame/<id>/save`) receives the delta, as it always has;
  `annotate.save_from_delta` turns it into a pin against the geometry the tool is
  displaying (`placement.pin_from_delta` of `export.preview_transform(current)`:
  `pin = centre + canvas_d / zoom`, NULL zoom read as 1) and upserts the full row
  with the stamps. The stored rotation delta is relative to the base: the
  frame's rotation correction plus the edit, so a save with no rotation edit keeps
  exactly the rotation shown (a total within `PIN_ROTATION_TOL_DEG` of 0 on a
  corrected frame reads as "not set" and keeps the correction: `KI-64`). A save always replaces the row rather than composing with it
  (the frontend tracks the total correction). The response is the stored row
  plus the `edit_state` it converts back to (the frontend does not read it). A
  frame not in the film's frame list gets a 404.
- **Edit state** (`annotate_server._edit_state(override, ctx)`) turns a
  stored pin back into the delta the frontend edits, against the same displayed
  geometry (`placement.delta_from_pin`: `canvas_d = (pin − centre) * zoom`; a
  set rotation less the correction, else 0) — the exact inverse of the save. If
  the ORB position has moved under a pinned frame since the save, the delta shown
  is whatever now places the frame at its pin.
- **Readers of a stored row's placement** — `prior.png` and auto-register's prior
  frame — take the film's own composed geometry, `frame_context(...)["prior_final"]`
  (`FrameSequence.row(upto="override")`).

`export.effective_geometry(base_row, override_row)` is a thin wrapper over
`placement.compose`: given a pin-form row it reads the pin with
`placement.pin_from_row` (the same read `FrameSequence` does); given the tool's
candidate delta it builds a `Pin` with `placement.pin_from_delta`; either way the
pin is applied by `compose`, so the tool's preview and the film share one formula
(`KI-33`). It treats `base_row` as the base, which is the film's rule only for a
frame with no rotation correction, so the tool uses it for the candidate delta
(whose rotation is relative to what is shown) and not for stored pins. It lives in
`export.py` so the export never imports `annotate`, and `annotate.py` re-exports
it.

**`run_export` and the colour film apply the pins** through `FrameSequence`
(`upto="override"`). `orb_solve` sees them too: they are anchors of its fit. **`FrameSequence.override_review()`** lists, in film order,
`(product_id, reason)` for an override whose rotation delta is non-zero and
whose `authored_base_rotation_deg` differs from the current base rotation by
more than 1e-9, or whose scale factor is not 1 and whose `authored_base_zoom`
differs from the current base zoom by more than 1e-9 (a NULL stamp against a
recorded base counts as changed); and an override on a film frame with **no
base**, which the composer cannot apply. A pure translation pin never needs
review: it is absolute. The pin still applies either way — this is a list for a
human, not a refusal. It is written to every export's `override_review.txt` and
counted by `inv status`.

**The old delta-form table is refused everywhere.** Before pins, the table stored
`canvas_drow/dcol` on top of base + `register`. `placement.override_shape` tells
the two forms apart by their defining column, and every reader
(`FrameSequence.load`, `annotate.ensure_schema` and so every tool path,
`export-overrides`) raises with a message naming `inv migrate-overrides` rather
than read a delta as a pin. `annotate.migrate_overrides_to_pins` is that one-off
conversion: in one `BEGIN IMMEDIATE` transaction it computes each pin as the
frame's composed final centre from the legacy adapter (`base.center + register +
canvas_d / base.zoom`, reading the retired stage's table, which is left in the
database for this), takes the stamps from the frame's current base and
`register` rows, writes `register_override_new`, verifies — same row count,
every pin and delta to 1e-9, every film frame's final transform unchanged —
**before** dropping the old table, renames, checks the exact schema, re-verifies
the film through the real reader, and commits; any failure rolls back. It refuses
outright if any override sits on a frame with no base, and is idempotent (a table
already in pin form, or absent, is reported and left alone).

`register_override` is **not** derived/recomputable and is deliberately
absent from `reset-derived`'s table list — dropping it would destroy hand
correction effort. Its checked-in backup is `data/inputs/register_overrides.json`
(`KI-44`): `inv export-overrides` writes **format 2** — each row's pin,
rotation/scale deltas and authored-against stamps, plus the `units`, the pipeline
config, the git head and, per frame, a read-only `context` snapshot (base
geometry, SPICE, CoG, frame number and predecessor) that is not read back. `inv import-overrides` upserts all or nothing: format 2
directly, and **format 1** (the old delta form) by converting each delta to a pin
with that file's own `context`, by the same steps the migration takes.

The frontend is a single static page (`annotate_static/index.html` +
`app.js`, vanilla JS, no build step, no framework) talking to a local Flask
app (`annotate_server.py`; it and `tune_dwell_server.py` are the only modules
in this project that import Flask, so `annotate.py` stays Flask-free and
`pytest` can exercise the logic without a web layer).


### Grey dwell still tuning (`inv tune-dwell`, turn 46)

A grey dwell still is looked at for seconds, so it is worth setting its look by
hand. `inv tune-dwell [--port N]` serves a local page at `http://127.0.0.1:5058/`
(`TUNE_DWELL_PORT`) for doing that, one still at a time, from a fixed menu. It
runs `ingest` first (it reads only the pickles and `image_metadata`) and opens
the database read-only.

**The look** (`tone.py`) is a black point, a white point and one **global**
curve. Every pixel goes through the same curve, so what was brighter in the
frame stays brighter everywhere on screen. There are no local edits and no
reseau refill (the archive's own reseau repair is kept as it is):

```
x = clip((DN − black) / (white − black), 0, 1)      y = curve(x)      out = rint(255·y)
```

Every curve rises from (0, 0) to (1, 1), so its slope averages 1: a curve's slope
is where its contrast goes, and spending contrast on one part of the range takes
it from the rest. Each curve is exactly linear at its neutral values:

| curve | parameters (neutral, range) | shape |
|---|---|---|
| `linear` | — | `y = x` |
| `power` | `g` (1, 0.2–5) | `y = x^g`; `g < 1` lifts the shadows |
| `s_curve` | `centre` (0.5, 0–1), `strength` (0, 0–20) | a logistic of `strength·(x − centre)`, rescaled to run 0→1; steepest at `centre` |
| `bump` | `centre` (0.5, 0–1), `width` (0.12, 0.02–0.5), `amount` (0, −0.9–10) | slope `1 + amount·exp(−(x−centre)²/2width²)`, integrated (erf) and rescaled: extra contrast at `centre` (or less, for a negative amount), never a flat or falling stretch |
| `hist_blend` | `amount` (0, 0–1) | `(1 − amount)·x + amount·F(x)`, `F` the counted pixels' cumulative fraction strictly between the points (mid-rank, anchored at 0 and 1): global histogram equalisation, blended back toward linear |

**Counted pixels.** The histograms and `F` use the frame minus the 20 px border
the 1%/99% points also ignore, without missing data (at or below the −40 DN
pedestal floor) or saturation (`TONE_SATURATED_DN`, 32767), neither of which is
scene brightness. Rendering clips missing data to black and saturation to
white. Equal DN always map to one output level.

**Points** are whole DN; untuned, a still uses the film's own 1%/99%
(`stretch.percentile_thresholds`, which may be fractional) with the `linear`
curve — the same picture the page shows as the original.

**The tuning file**, `data/inputs/dwell_grey_tuning.json`
(`DWELL_GREY_TUNING_JSON`), is checked in and
holds the look and nothing else. Its `stills` list is the **menu** — the 38 grey
stills picked by hand from the dwell candidates, in capture order — one line
each: `product_id`, an optional `note`, and, once tuned, `curve`, `black`,
`white` and `params`. An untuned still has only its id (and note). It holds no
selection: whether a still plays is the play list's business alone. Loading
refuses an unknown curve or key, a missing or out-of-range parameter, a
fractional or unordered point, or a still listed twice. `tone.slug` names a
look in file names and `frames.csv`: `default` when untuned, else
`<curve>-<first 8 hex of the settings' SHA-1>`, independent of key order.

**The page** shows the still twice, side by side: on the left the original
(linear 1%/99%, fixed), on the right the tuned version, which starts equal to
it. Under them are the controls (curve, its parameters as sliders with their values,
black and white), a hover readout of row, column and DN, and two histograms:
*before*, in DN, with the black and white points and the curve drawn over it,
and *after*, the 256 output levels. Keys: A/Z and S/X move the black and white
point by one output grey level, `(white − black) / 255` DN rounded to a whole DN
and at least 1 (Shift ×10); Space blinks the right pane between tuned and
original; 1 toggles 1:1 pixels with the panes scrolled together; L toggles log
counts; ←/→ go to the previous/next still (asking first if there are unsaved
changes); Ctrl+S saves. "1%/99%" puts the points back; "untuned" returns to the
untuned look. The menu marks each still ✓ tuned and ● selected.

The bar at the top shows `image <n> / <count>` (turn 47). Ticking **show only
selected** narrows the menu, ←/→ and the count to the stills selected as saved
(not the unsaved state of the "selected" box); the still on screen stays in the
menu even if it is not one of them, and its count reads `–`, so deselecting it
does not pull it out from under you. The box refuses to tick while nothing is
selected.

**Save** (`tune_dwell.save`) stores the still's look in the tuning file and its
**selection** in `dwell_sequence.json`, re-reading both files first so a hand
edit made while the tool is open survives. Selecting inserts a plain
`{"product_id": ...}` entry before the first entry captured later (a colour
still dated by its reference channel), or re-enables the still's benched entry
if it has one; deselecting removes the still's grey entries. Colour stills and
every other entry are left as they are. The new play list is checked as the
exports check it (`dwell.validate`, every frame a candidate) before either file
is written; a problem is a 400 and nothing changes on disk. Both files are
written whole and swapped in by rename. The play list is written back in its
one-entry-per-line layout, which reproduces the checked-in file byte for byte; a
play list with a top-level key other than `description` and `sequence` is
refused rather than written back without it (`KI-81`).

**The server does all the pixel work** through `tone.py`, so the page cannot
drift from the films: `/api/still/<id>/render.png` (the tuned still, PNG, at
source size), `/stats` (`tone.histograms`), `/dn.bin` (the raw frame as
little-endian float32, for the hover readout), all taking the look as query
parameters (`curve`, `black`, `white`, `p_<param>`; none means untuned), and
`POST /api/still/<id>/save` with `{"tone": {...} | null, "selected": bool}`. A
still not on the menu is a 404. Each still's frame and sorted counted pixels
are cached in memory, so a change re-renders in well under 0.1 s. The page
(`tune_dwell_static/`) only draws; `tune_dwell.py` holds the save logic
Flask-free.


### Dropout-band review

**`inv band-review [--out DIR]`** measures every `is_used` frame for telemetry
dropout bands (`KI-25`) and renders both classes into
`output/horizontal_band/{has_band,no_band}/`, one panel per frame under the
export's own `p1/p99` stretch, with the detected rows outlined and the band
geometry captioned in both GEOMED rows and raw image lines. Filenames lead with
height and depth, so the directory sorts worst-first. Untracked, not a stage,
and it writes nothing back to the database or the labels file.

`no_band/` is capped (default 600) and holds the **near-misses** first — frames
carrying a band under the thresholds — then a seeded random sample of clean
frames. Reviewing the full negative class would be 14,000 frames and would find
nothing; the near-misses are where a false negative would be. `--all-frames`
renders everything.

Detection lives in `voyager_flyby.bands`. It works on the row-median profile
over the middle half of the columns, inside the frame footprint, against an
**absolute** threshold — a calibrated sky sits within a few DN of zero, and a
dropout is the only thing that can sit far below it. Taking the threshold
relative to the frame's own median instead is wrong, and wrong in a way that is
easy to reintroduce: on a frame where Saturn covers more than half the width the
median *is the planet*, so the healthy sky gets flagged.

**This is a candidate generator, not a classifier** (`KI-26`). It misclassifies
in both directions, the current sort is being done by hand, and its 3.0%
prevalence figure is provisional. `turns/12/artifact_catalog.md` is the working
record.


## Testing

`pytest` under `uv`. The full suite runs on every commit via `pre-commit`.

- **Parsers.** `tests/test_pvl.py` and `tests/test_vicar.py` unit-test
  `io/pvl.py` and `io/vicar.py` against tiny fixture files under
  `tests/fixtures/`. Fixtures are byte-exact captured artifacts —
  `real_vicar_header.bin` must be exactly 2000 bytes to match its own
  `LBLSIZE=2000`, and the Horizons response is fixed-width. `tests/fixtures/` is
  therefore excluded from the `end-of-file-fixer` and `trailing-whitespace`
  pre-commit hooks, which rewrite files in place.
- **Ingest.** `tests/test_ingest.py`: smoke test with
  `tests/fixtures/mini_volume.tar.gz` containing 2–3 GEOMED products plus one
  non-ISS product; assert the non-ISS row is dropped, GEOMED rows are populated,
  and pickles land with shape `(1000, 1000)` and dtype `float32`. Also that a
  second run skips the archive and a missing pickle overrides "done".
- **QC.** `tests/test_qc.py`, synthetic `image_metadata` rows: only a `bad`
  verdict flags, an unreviewed product is kept, the `is_used` truth table; a
  frame in `marked_bad.json` is flagged, unmarking it brings it back, and no
  marks file flags nothing extra; the checked-in labels file loads and is the
  one QC and the triage tools read.
- **Normalize / stretch.** `tests/test_normalize.py`: unit tests against
  synthetic images with known p01/p99. `tests/test_stretch.py` covers the missing-data floor on each
  artifact shape it exists for — a full-width dropout band, a centred read
  window at the measured `3:5` geometry, many thin line losses — plus both
  fallbacks and the one-sidedness property. Separately,
  `tests/test_export.py::test_a_pedestal_region_does_not_relevel_the_rendered_frame`
  asserts on the **rendered PNG** that the sky comes out near black and the
  absent region exactly black. That split is deliberate: `KI-10` and `KI-22`
  both shipped because the stored values were verified and the rendered artifact
  was not.
- **CoG.** `tests/test_cog.py`: unit tests against synthetic images with
  analytically-known centroids (single delta, uniform box, off-center Gaussian).
- **OPUS / Horizons parse-and-load.** `tests/test_opus.py` and
  `tests/test_horizons.py`: unit tests against committed raw-response fixtures. Fetch is exercised only by a `@pytest.mark.integration` test that
  hits the network; excluded from the pre-commit default.
- **Pipeline / resumability.** `tests/test_pipeline.py`, using an in-memory
  SQLite DB: run a stage twice, assert the second run does no work; mark dirty
  (with and without `--cascade`), assert the third run redoes exactly the
  affected rows; the real stage registry has the stages, order and
  dependencies of the stage table above (written out in the test, not read
  from this file).
  `tests/test_db.py`: timestamps round-trip as UTC-aware (a naive one is
  refused), the `pipeline_state` helpers, and the Horizons interpolation helper.
- **Stale inputs.** `tests/test_freshness.py`: bootstrap records a baseline and
  dirties nothing; a config change dirties with cascade, names the key, and
  records the new fingerprint so a second call dirties nothing more; a `VERSION`
  bump dirties; the expensive gate (including through `run_all`); stamps within
  and beyond tolerance, NULL and not-yet-added columns; `freshness` and `inv
  status` never write. Two tests **replay `KI-45`** on a fixture: a
  schedule-anchor edit dirties `saturn_centered_scaled` and gates the ORB
  stages; a base rewritten behind the
  pipeline's back is reported by stamp and refused by `run_export`, and
  `--allow-stale` writes `stale.txt`. `tests/test_configscan.py`: every import
  form is followed, `config`/`db`/`pipeline` are not, `orb_features`' set reaches
  frame selection but no export-only key, every exclusion is a derived key.
- **Geometry model.** `tests/test_placement.py`: the worked example to 1e-9;
  each `upto` level; a pin replaces the centre whatever the position layer says;
  `compose` agrees with the pre-refactor formula over a random grid;
  `FrameSequence` matches the old query's frame list and metadata; the
  `orb_solve` adapter reads the canvas columns; the legacy override table is refused; `placement` and no stage
  import `export`; `diff` reports planted changes, one-sided frames and
  reordering. `tests/test_annotate.py` covers the migration (pins equal the
  pre-migration composed final, a second run is a no-op, a planted failure rolls
  back), the save path, `override_review`,
  and the format-2 and format-1 backup round trips; `tests/test_annotate_server.py`
  covers the edit state inverting the save and the save's 404 outside the film.
- **Triage.** `tests/test_triage.py`. The stretches, the statistics and the
  classifier are pure numpy and unit-test against synthetic frames with known answers — a subject below 1%
  of the frame, a full-width band versus a limb, a gradient, a constant frame.
  Two of those tests exist because they caught the metric being wrong: an
  earlier `rowstep` divided by a spread the defect itself inflated, so a worse
  band scored lower.
- **Grey dwell still tuning.** `tests/test_tone.py`: untuned is linear between
  the film's 1%/99%; every curve is linear at its neutral values and rises 0→1
  across its whole parameter grid; the bump's steepest point is its centre;
  `hist_blend` at 1 flattens a smooth histogram and maps equal DN to one level;
  missing data and saturation change neither the blend nor the histograms; each
  refusal; slugs; the tuning file's round trip and the checked-in menu.
  `tests/test_tune_dwell.py`: chronological insertion among grey and colour
  stills, re-enabling a benched entry, deselection, the checked-in play list's
  byte-for-byte round trip, and saves refused with nothing written.
  `tests/test_tune_dwell_server.py` drives every route, and checks the path: the
  PNG the page shows, put through the film's placement, is the film's canvas.
- **Phase correlation** (`register.py`, kept for the annotation tool's
  auto-register). `tests/test_register.py`, synthetic frames. The tests that
  carry the weight reproduce measured failures rather than assert the happy
  path: a stationary high-contrast border must not capture the answer, two
  unrelated frames must be refused, and the sign convention is pinned (a sign
  error there would double the jitter while still looking like a plausible
  number).

  Three of them exist because the thing they test was wrong in a way that still
  produced plausible numbers. **The selector must prefer a true match at a weaker
  peak** — its fixture puts the subject in the low frequencies and a stationary
  feature in the high ones, so phase correlation peaks at zero while the
  correlation coefficient prefers the truth; without it the selector could
  silently degrade to "take the global maximum". **The true peak must not be
  blanked by a nearby spurious one**, which pins `REGISTER_PEAK_SEPARATION_PX`
  small. **Agreement must be evaluated at the shift it was given** (`KI-31`),
  using a 40 px shift, because a small one scores nearly the same either way and
  is what hid the bug for a whole turn.
- **Colour film.** `tests/test_colour.py`, synthetic data: `refill` rebuilds a
  patched channel from a clean one and leaves everything outside the patch
  untouched, and keeps the archive's repaint where every channel is patched; the
  grouping rules (GREEN anchors, ORANGE only with no GREEN near, same camera,
  nearest first); the CLEAR-gap rule and its thinning; the clipped-crescent lift;
  saturation (grey stays grey, 1.0 is the plain curve); edge zeros; where the
  dwell stills go. `tests/test_repair_mask.py` builds synthetic archives: the
  member parser (a decoy outside `DATA/` is ignored), the mask builder (shared
  blemishes kept, one-offs and repairs near a mark dropped), and the stage end to
  end. Whether the whole film reproduces the turn 41 prototype is checked against
  its frames when the film is rendered (`turns/42/results.md`).
- **Pointing check.** `tests/test_pointing_check.py`, synthetic frames. The
  cases that carry the weight are the ones where the guard must **not** fire: a
  disc overlapping the frame edge, the near-closest-approach centre thousands of
  pixels off-frame, and `KI-12`'s faint ring frame at its real geometry — which
  passes gate 1 and is saved only by the offset gate, so it proves that gate is
  load-bearing rather than decorative. Also that a `KI-25` dropout band does not
  move the robust baseline.
- **SPICE.** Split by what it needs. The pure geometry maths lives in
  `voyager_flyby.spice_geom`, imports only numpy, and is unit-tested with
  hand-written C-matrices in `tests/test_spice_geom.py` — no kernels, so it runs
  in `pre-commit`. Everything needing the ~40 MB kernel set or the populated
  cache DB (`tests/test_spice_stage.py`) is `@pytest.mark.integration` and
  excluded from the default run, matching the OPUS/Horizons convention. Kernels
  are far too large to commit as fixtures. `tests/test_geometry.py` covers the
  limb ellipse: its axes at pole angles 0° and 90°, its centre, and a circle's
  invariance under rotation.
- **Scale schedule.** `tests/test_scale_schedule.py` covers the pure maths: the
  plate-scale ratio, the `σ` anchors derived from the one dial, the plate-scale
  lookup. `tests/test_saturn_centered_scaled.py` runs the stage on fixtures:
  every used image has a row, all four regimes are populated, `σ` is continuous
  at every boundary and `zoom` matches the dial at the cutovers, displayed
  diameter is monotonic on approach and departure, the selected camera matches
  the regime, counterfactual rows exist for the other camera, the stored paste
  offset puts Saturn on the canvas centre, and the render honours the stored
  centring mode. `tests/test_saturn_centered_scaled_stage.py` covers the
  rotation carry-forward: on by default, off zeroes the degraded window, on
  holds the last trusted rotation, and it seeds from the database when
  resuming.
- **ORB alignment.** `tests/test_orb_align.py`, synthetic frames: blob round
  trips; border padding, dropouts and blur in the preparation; view pixels map
  back to source pixels and rotated coordinates match the real renderer; the
  shift recovers a known shift with the sign placement needs; the similarity
  fit recovers a rotation the schedule missed; unrelated images make no usable
  link; the blemish map flags a recurring spot but not a broad hump; the robust
  solve recovers the truth and isolates a bad link; a pin holds and carries
  along the links; the review kinds; the rotation solve finds a planted
  episode, and the ring-axis gate accepts only a steadying correction. Then
  the six stages end to end: they recover known shifts with one pin, redo
  matches only for frames whose keypoints changed, carry links over unless
  something they used changed, share one pin-rotation rule with the film, and
  recompute nothing on a second run. `tests/orb_fresh.py` (a helper, not a
  test) runs the six stages on a test database, for any test that renders.
- **Dwell section.** `tests/test_dwell.py`: the play list loads in file order
  with its defaults, disabled entries are left out, holds convert to whole
  frames, `validate` catches typos, duplicates, bad holds and the colour rules,
  the reference channel is green else orange, the checked-in sequence is valid,
  and the stills are drawn as the film draws them (a colour still is what the
  composer made, a grey still is drawn with its tone at the colour canvas, and
  one that cannot be made as listed stops the render). `tests/test_dwell_runs.py`:
  runs split on a long gap and on a camera change, a colour set breaks on a
  repeated filter, a moved aim or too long a span, a frame without pointing
  never joins one, and a still aligns channels whose pointing is off and leaves
  out one it cannot align.
- **Dropout bands.** `tests/test_bands.py`: a dropout band is found, including
  beside a frame-filling planet and at the top of the footprint; a clean frame,
  a frame-wide negative pedestal, GEOMED padding and Saturn's limb are not
  bands; two bands are reported separately; depth is measured against a
  calibrated sky, not the frame.
- **Filter comparison.** `tests/test_filter_compare.py`: the nearest frame per
  filter (closer of two, ties toward the earlier, clamped at the ends, no
  staleness cutoff), placement with and without scale-stage geometry, a pane
  matches `saturn_stabilized` pixel for pixel, and a missing frame is labelled
  rather than hidden.


## Invoke tasks (`tasks.py`)

Each task declares and runs its dependencies — through `pipeline.run_stages`, so
a task that needs a stage gets the config auto-dirty, the stamp dirtying and the
expensive gate. The exceptions are the tasks that only read or repair the
database without running a stage: `status`, `geometry-snapshot`,
`geometry-diff`, `export` and `export-colour` (which refuse rather than run),
`mark-dirty`, `reset-derived`, `export-overrides`, `import-overrides`,
`migrate-overrides`, `lint`, `test`, and the notebook launchers.

- `inv ingest`, `inv qc`, `inv opus`, `inv horizons`, `inv normalize`, `inv cog`,
  `inv spice`, `inv saturn-centered-scaled`, `inv orb-features`,
  `inv orb-blemishes`, `inv orb-matches`, `inv rotation-fix`, `inv orb-links`,
  `inv orb-solve`, `inv repair-mask` — each `[--yes] [--db PATH]`. Without `--yes`, a chain containing an expensive
  stage with pending work starts nothing, names every such stage with why and
  its cost, and exits 1. `--db PATH` runs against another database (e.g. a
  scratch copy).
- `inv run-all [--yes] [--db PATH]` — every stage exactly once in dependency
  order, `ingest` through `repair-mask`, through the same gate.
- `inv orb-review [--kind K] [--out P] [--db PATH]` — the pinning review from the
  last `inv orb-solve`: a count per kind, and the list in film order (frame,
  product id, time, good links, kind, pinned, note) written to
  `scratch/orb_review.txt` by default. Read-only.
- `inv vacuum-db [--yes]` — SQLite `VACUUM`: gives the file back the space dropped
  tables leave (dropping `orb_features` frees about 1.6 GB inside the file, not on
  disk). Needs as much free disk again while it runs; prints sizes only without
  `--yes`.
- `inv reset-derived [--yes]` — drop every table derived from QC's verdicts
  (`histogram_norm`, `image_cog`, `spice_geometry`, `saturn_centered_scaled`,
  and the six ORB stages' main tables; their second
  tables, `orb_blemish_map` and `rotation_fix_episodes`, are rewritten when the
  stage re-runs) and
  clear their `pipeline_state` rows, so the next `run-all` rebuilds them from
  nothing. Without `--yes` it prints what it would drop and exits. It leaves
  `ingest` alone (expensive, and independent of the labels) along with
  `opus_geometry`, `horizons_state` and `spice_kernels`, which are functions of
  cached external responses rather than of `is_used`. Use it rather than
  `mark-dirty --cascade` when the *input set* changes: dirtying re-runs the
  stages but leaves orphan rows for products that are no longer `is_used`.
- `inv export [--name RECIPE] [--no-annotate] [--triage] [--compare] [--limit N]
  [--since D] [--until D] [--resume DIR] [--allow-stale] [--db PATH] [--no-overlay]` — run the
  untracked export, with a red/green overlay image per frame unless `--no-overlay`. `--triage` is the problem-frame-hunting overlay; it refuses
  stale or incomplete inputs unless `--allow-stale` (§ Export & compilation).
- `inv export-colour [--limit N] [--since D] [--until D] [--resume DIR]
  [--allow-stale] [--db PATH]` — render the colour film (§ Colour film); refuses
  stale inputs like `inv export`, `repair_mask` included.
- `inv mark-dirty <stage> [--product <pid>] [--cascade]` — manual dirty control,
  for what the automatic checks cannot see.
- `inv status [--db PATH]` — per-stage done/pending counts (and which stages are
  expensive), the SPICE pointing coverage breakdown once `spice_geometry` exists,
  and a **freshness** section: one line per `pipeline.freshness` problem (config
  change, stale stamps, pending work), the stages with no config baseline yet,
  and the hand-override review count. Strictly read-only: the database is opened
  with SQLite `mode=ro`, so it can never dirty, record or create anything.
- `inv geometry-snapshot --tag T [--db PATH] [--force]` — write every film
  frame's per-layer geometry (`placement.snapshot`: `frame, product_id,
  image_time, centering, base, after_position, override, final`) to
  `data/cache/golden/geometry_<T>.json`. Opens the database read-only and,
  deliberately unlike every other task that reads stage output, **runs no
  dependencies** — a snapshot records what is there and must never start a
  stage. Refuses to overwrite an existing file without `--force`.
- `inv geometry-diff A B [--tol X] [--expect-none]` — compare two snapshots
  (tags or `.json` paths) by `product_id`: frames only in one, frames whose
  relative order changed, and for `base`/`after_position`/`final` ×
  `zoom`/`rotation_deg`/`center_row`/`center_col` the count beyond `--tol`
  (default 1e-6) with the ten largest changes. `--expect-none` exits 1 on any
  difference, reordering included. Together with `geometry-snapshot` this is the
  turn-step check of a plan's stated expected geometry diff.
- `inv migrate-overrides [--db PATH]` — the one-off, verified conversion of
  `register_override` from the old delta form to pins (§ Jump-correction
  annotation tool). Idempotent; runs no stage.
- `inv bad-image-triage [--out DIR]` — render the hand-flagged frames for review.
- `inv annotate-jumps [--port N] [--allow-stale]` — serve the browser-based
  pin annotation tool at `http://127.0.0.1:5057/`, over the ORB solve's pinning
  review, with a "mark bad" button that writes `data/inputs/marked_bad.json`
  (`qc` reads it; `inv mark-dirty qc` applies new marks).
  `--allow-stale` skips bringing `orb_solve` up to date. No `--db` (`KI-53`).
- `inv export-overrides [--path P] [--db PATH]` / `inv import-overrides [--path P]
  [--db PATH]` — dump `register_override` to / restore it from
  `data/inputs/register_overrides.json` (format 2; import also accepts format 1)
  (`KI-44`).
- `inv tune-dwell [--port N]` — serve the grey dwell still tuning page at
  `http://127.0.0.1:5058/`: set each menu still's black/white points and curve,
  and select it for the dwell section (§ Grey dwell still tuning). Runs `ingest`.
- `inv dwell-options [--out DIR]` — render every dwell-flagged frame, selected or not.
- `inv dwell-runs [--out DIR]` — the dwell-flagged frames grouped by run of
  consecutive shots, with a colour still for every colour set (see *Dwell runs
  and colour stills*).
- `inv excluded [--out DIR]` — render every frame the hand review rejected.
- `inv dwell-window-review [--out DIR]` — render the frames the dwell section cuts out.
- `inv band-review [--out DIR] [--product PID] [--no-band-limit N] [--all-frames]`
  — classify every `is_used` frame for telemetry dropout bands and render both
  classes for a hand sort.
- `inv filter-compare [--step-hours H] [--pane-px N] [--limit N] [--out DIR]`
  — six-pane, time-aligned video comparing filter brightness (turn 24).
- `inv notebook-ingest`, `inv notebook-qc`, `inv notebook-opus`,
  `inv notebook-horizons`, `inv notebook-normalize`, `inv notebook-cog`,
  `inv notebook-spice`

## Deliberately not implemented

Called out so we don't drift back into them by accident. Two entries have been
reversed on purpose rather than eroded — per-frame retouching and image-based
registration, both now shipped; see *Scope reversals* at the end of *Future work*
for the terms they were reversed on.

- Hough circle detection for Saturn's disc.
- Direct limb/ellipse fitting for Saturn's centre — predict the disc+ring
  ellipse from `spice_geometry`, detect edge points in an annulus around it,
  and robustly fit for centre (turn 22). Tried twice, on two separate
  occasions, and rejected both times: on real frames the candidate edge
  points are dominated by rings, the terminator, and noise rather than the
  disc limb, especially on the truncated near-closest-approach frames the
  fit was meant to help most — median fit residual around 22 px on those
  frames, against a limb that should be sharp to ~1 px. The implementation
  (`stages/limb_fit.py` and friends) never merged to this branch; it lives on
  the `build2_claude_dumb_limb_idea` branch only.
  `KNOWN_ISSUES.md` (`KI-7`, `KI-36`) still narrates it as a pending
  direction for pointing/rotation recovery in degraded windows — read that
  as historical, not a live plan. The direction judged more promising
  instead was analysis-by-synthesis (turns 25-29), itself parked and since
  retired; the ORB stages replaced both directions.
- Per-filter renders. One video per filter was built, judged not much use, and
  removed (turn 10).
- A derived `cog_confidence` scalar (raw diagnostics only).
- Per-frame *retouching* **in the automatic path**. A frame's pixels are never
  adjusted by hand: it is either excluded by hand (the hand review or a
  `marked_bad.json` mark) or rendered by the pipeline. Its placement can be
  corrected by hand, with a pin (*Geometry model*), but that moves the frame;
  it does not retouch it. The single exception is the dwell section, where a still is
  looked at for seconds and carries its own tuning (black/white points and a
  global curve, `dwell_grey_tuning.json`) and `zoom` — and that
  permission stops at the cut.
- Local contrast and reseau refill in grey dwell stills (turn 46). CLAHE,
  high-pass detail gain, background flattening and local tone mapping were
  tried on the picks (Nov 24) and dropped: one global curve is more faithful and more convincing, and the
  archive's own reseau repair is kept as it is, since refilling it made blobs.
- Cross-stage or intra-stage parallelism.
- Ad-hoc export flags (`--through-stage` etc.); each named recipe is a fixed
  pipeline.
- Schema migrations. When schemas need to change we drop tables and re-run. The
  two exceptions are appending a nullable stamp column in place
  (`db.ensure_columns`) and the one-off, verified conversion of the
  non-derived `register_override` to pins (`inv migrate-overrides`).
- Any handling of non-ISS instruments — filtered at ingest Pass 1.


## Known issues

Catalogued separately in **`KNOWN_ISSUES.md`** (repo root), with stable `KI-N`
IDs that turn briefs cite when they fix something. Kept out of this file so that
`SPEC.md` stays purely a description of current behaviour, and so issue status
has one home rather than two.

Retired in turn 42: the issues that concerned only the retired `register`
stage, `register_jump`, jump triage and the turn 37-39 trials.

Closed in turn 36: `KI-45` (`register` and `register_jump` had been computed
against a superseded scale schedule; both were re-run against the current one).

Closed in turn 19: `KI-31` (registration's confidence measure was evaluated at
the negated shift, so it scored every pair at twice the wrong offset — invisible
on small steps, and silently rejecting every pair with large real motion).

Closed in turn 12: `KI-22` (the uncovered canvas rendered as a flickering grey
rather than black, across ~85% of every approach and departure frame), `KI-23`
(the narrowing flags dropped or misplaced the dwell section) and `KI-24` (an
unnormalized frame was silently dropped from the film).

Half-closed in turn 13, and the half that is closed is the one that showed on
screen: the **relevelling** caused by `KI-25` (telemetry dropout bands) and
`KI-27` (vidicon read-out editing). The regions themselves are still there and
still visible where they cross Saturn; only their grip on the black point is
gone. `KI-26` (the untrustworthy band detector) and `KI-28` (three frames with a
wrong `EDIT_MODE_ID`) were both designed around rather than fixed — the floor
consults neither a classifier nor a label.

Currently open and relevant to anyone reading this spec: `KI-2`
(`horizons_state.time` is TDB stored as UTC), `KI-3` (Horizons is barycenter-
not body-centre-relative), `KI-5` (reconstructed pointing carries ~40 px of SEDR
error), `KI-6` (CoG diagnostics not comparable across the dataset), `KI-11`
(second-moment ring-angle measurement is unreliable), `KI-12` (`C3494104` is a
valid faint ring frame the normalizer destroys), `KI-14` (the second camera cut
trades resolution for framing over 785 frames), `KI-15` (excluding the rare
filters thins the wide-angle cadence), `KI-16` (some C-kernel records are fresh
but wrong, so twenty good frames render blank), `KI-19` (the dwell section may
play stills captured outside the window it occupies), `KI-21` (the hand review
covers 264 products of 17,364; everything else is unreviewed), `KI-78` (the grey
film shows a colour dwell still as one grey channel).

One factual constraint worth stating here rather than as an issue: **the PDS
archives contain no camera pointing.** `INDEX.TAB` / `CUMINDEX.TAB` carry only
identification and instrument-state columns. Pointing must come from OPUS or
from NAIF SPICE kernels.


## Future work

In the order they will be done. Each item states the intent first, then why it
sits where it does. Registration (item 4) came ahead of the brightness work
because frame-to-frame jitter was then the worst defect in the video. It has
shipped, and by the 2026-12-19 render the alignment was judged good enough:
slow drift of Saturn across the frame is accepted, sudden jumps are not.

**Item numbers are stable and are never reused.** The list starts at 3 because
items 1 (the dwell section) and 2 (identifying the frames that look like nothing)
have shipped, and their numbers stay retired so that the citations in
`KNOWN_ISSUES.md` and in frozen turn briefs keep resolving. What they built is
described above, under *QC*, *Scale continuity* and *Export & compilation*.

One structural note carried forward from item 1, because item 7 depends on it:
the export frame list is **not** yet a general timeline. It is still a query
ordered by `image_time`, with the dwell window cut out of it and a block of held
stills spliced in at the cut. What does exist is the primitive item 7 needs — a
still is rendered once and its PNG copied for the rest of its hold, so a source
frame can occupy any number of output frames while ffmpeg still sees one gapless
sequence at a fixed rate. Generalizing that into an ordered list of segments is
work item 7 has to do; it has not been done in advance.

### 3. Catalogue the visual artifacts

A bunch of the photos have some visual artifact which looks like it has a story,
eg., cut off, or bar missing, or bar with weird image brightness, or noise, or
incomplete or other things which are probaly interesting issues. I want to
identify those types, figure out why they look fubar, and that may feed into how
to deal with them. Another such visual artifact are little smeary spots on the
image, usually multiple in each image. What are they?

**Why here.** It is the same investigation as the shipped item 2 seen from the
other end — that one started from frames that look wrong and worked back to a
cause; this one starts from a repeated artifact and works forward to how many
frames carry it — so it costs much less run straight afterwards. It has to
precede item 5, because
"artifacts in the image mess up the color scaling" is item 5's own diagnosis and
it cannot be acted on until the artifacts are named and counted. It precedes
item 4 for the same reason item 2 did: a bright bar or a dropout band is a
strong false feature for a correlator to lock onto.

The metadata to test a hypothesis against is already ingested — `edit_mode_id`,
`scan_mode_id`, `gain_mode_id` and `exposure_duration` sit in `image_metadata`,
and `pvl_json` preserves the rest of the label — so a class of artifact can be
correlated with instrument state without touching the archives again.

**The working record is `turns/12/artifact_catalog.md` and its continuation
`turns/15/artifact_catalog.md`** (numbered §7 onwards), which are the files to
read before resuming.

**Every category named in this item is now diagnosed.** "Bright bars" and
"noise" turn out to be one thing — `KI-29`, telemetry that arrived as random
bytes rather than being lost, the exact mirror of the dropout band. "Cut off"
and "incomplete" are both telemetry line loss. What remains is not
identification but treatment, and it belongs to items 5 and 6.

**One finding did not come from the spacecraft at all:** `KI-30`, where the
archive's own `_CALIB` product renders 19 frames at half scale while the `_RAW`
image is correct. Those frames are now excluded. It is the only defect in either
catalogue that is neither 1980 downlink physics nor something this pipeline
does.

**The single most useful result so far is that these artifacts share one harm
and one fix.** Every class found — the dropout band, the read-out editing, the
line loss at both extremes — damages the film the same way: a region built from
absent data carries a large negative pedestal, `p1` lands inside it, and the
whole frame is relevelled. Computing the percentiles only over pixels above an
absolute floor corrects all of them, with **no detector, no classification and
no label**. Measured: the sky goes from 44–243/255 to 0.7–11/255 across five
classes, while on 400 healthy frames the median change is zero on every
statistic and the correction never makes a frame brighter. That is item 5's
work, and it is what unblocks `KI-25`.

**Read-out editing is settled: the spacecraft only read part of the vidicon**
(`KI-27`). Saturn boxed in by a dark bar against each side is not damage and
not data lost in transit — to fit an image into a real-time downlink the Flight
Data Subsystem read out a centred window of each vidicon line. `EDIT_MODE_ID`
declares it, so this is the one artifact that needs no detector at all: `1:2`
reads raw samples 200–599, `3:5` reads 160–639, measured in `_RAW` and matching
the label's ratio exactly. 1,108 frames (7.65%); 592 of the rendered video
sources (6.4%), in 28 stretches, the longest 6.9 s of screen time. The archive
documents both the keyword and the flight modes, and the boxes are **not**
placed to avoid Saturn — the window is always frame-centred and the camera was
pointed at the planet.

**Telemetry line loss is settled, across its full size range** (`KI-25`). Runs
of image lines that never arrived: the dark bar we see is not the gap itself but
the dark-current frame subtracted from its zeros. The archive's `VGRFILLIN` pass
would have interpolated it and is documented as a no-op on Saturn images, which
is why it survives to `_GEOMED`. Confirmed directly in `_RAW`, where the lost
lines are exactly zero.

This one artifact accounts for three of the shapes it takes on screen: the
mid-size band, a **"big swatch" over half the frame** (`C3273347` loses raw
lines 0–473 in one unbroken run, and Saturn is in the surviving part), and
**many thin dark lines** (`C3442004` loses 132 lines in 25 runs of 1–7).

**What drives it is the downlink path.** `EARTH_RECEIVED_TIME − IMAGE_TIME`
separates the archive into real-time frames (~1.4 h — one-way light time) and
tape playbacks (3 h to weeks, 17.1% of `is_used`). Interior line loss appears on
**21.6% of playbacks against 6.9% of real-time frames**, and the association is
concentrated in the large losses: **85% of the "big swatch" frames are
playbacks** against a 17.1% base rate. The fine-grained flavour is not — at 16%
it sits at the base rate, so many small losses are a marginal real-time link
rather than a tape problem. Two mechanisms, not one. The archive's own mode
table is why the families are related at all: the Flight Data Subsystem *edits*
an image to fit a real-time link (`KI-27`) and *records it whole* otherwise — so
the two biggest artifact families are the same 1980 bandwidth constraint
answered two different ways.

Prevalence, measured over the frame interior (the top-edge run is universal and
counting it flags everything): **1,365 frames, 9.4%** carry some interior line
loss, of which **480 (3.3%) lose 60 rows or more** — an independent measurement
that corroborates `KI-25`'s 3.0%. With read-out editing, **16.5%** of `is_used`
frames carry one artifact or the other.

Three corrections to what this section previously said. The quoted "sets of
horizontal lines that contain nothing but zeros" passage is in the **Jupiter**
volumes' `DOCUMENT/PROCESSING.TXT` (`VGISS_5102`), not in the Saturn volumes we
ingest, whose copy is worded differently. The archive distinguishes *incomplete
lines* (partial-line loss, what `VGRFILLIN` addresses) from whole missing lines
(what our frames carry). And two claims made from four sample frames do **not**
generalise, per `artifact_catalog.md` §4.2: losses are not always a multiple of
16 lines, and the line-prefix samples-per-line decode did not reproduce on four
other products — use the zero-data test in `_RAW`, which is direct and has
worked on every product tried.

Counting the frames that carry it is **not** finished. `inv band-review` renders
candidates for a hand sort; its detector misclassifies in both directions and
its 3.0% figure is provisional (`KI-26`). It is no longer on the critical path
for the brightness fix, though — see the floor above.

**The smeary spots are settled: they are the residue of reseau removal, not
reseau marks.** `PROCESSING.TXT` documents the chain — RAW → CLEANED → CALIB →
GEOMED — in which `RESSAR77` "hides the reseau markings ... by replacing them
with the average of the nearest pixels", and `GEOMA` then reprojects so the
markings fall at their nominal positions. GEOMED is downstream of both, so the
marks are gone and their *patches* are not. Measured: a fixed grid at ~100 px
pitch (roughly 10 × 10 across the frame), amplitude 2–5% of the local signal,
which survives a median stack of seven frames from different times and filters —
so it is fixed in detector coordinates, as a faceplate feature must be. An
unremoved opaque mark would obscure ~100% of the signal, not 2%.

Where they become *visible* rather than merely measurable is also documented:
"artifacts can arise when a reseau marking lands atop a sharp brightness
transition, such as a limb or ring boundary. The reseau marking remains visible
as a blurry spot atop the sharp edge." On smooth terrain the interpolation is
invisible; on a limb or a ring edge it smears. That is the artifact, and it is a
property of the archive rather than of this pipeline (`KI-18`).

### 4. Frame-to-frame registration — **shipped, then replaced and retired**

Turns 17-19 built a frame-to-frame `register` stage (each frame aligned to its
predecessor by phase correlation, with a slow pull toward the centre of
brightness). Turn 40 replaced it with the ORB stages (*ORB alignment*), and turn
42 retired it (`retired/turn42/`); only its correlator survives, in
`register.py`, for the annotation tool's auto-register. The ~38 px **absolute**
SEDR error (`KI-5`) is still not corrected: where the film sits overall is set by
the ORB solve's weak pull toward the centre of brightness, a biased estimator.

### 5. A better brightness map

The brightness map is not great. We may want a non-linear brightness map to
expose both background stars and moons, and also contrast on Saturn and the rings.
A lot of times artifacts in the image mess up the color scaling so it is too
bright or dark, or stars are invisible or Saturn is washed-out or the whole image
looks hazy. We need to possibly cateogorize the different flavors of fail and come
up with a strategy to fix their brightness. Also, we want the brightness
profile/histogram to be similar from one framee-to-the-next so things aren't
blinky and distracting.  This might involve having a gradually changing target
image brightness histogram or something like that.

**Why here.** It follows the items that reduce what it has to cope with: the
dwell section (item 1) took the compositionally odd close-approach frames out of
the automatic path entirely, the hand review (item 2) removed or explained the
degenerate ones, and item 3 names the artifacts that break it. It precedes item 6
because a per-frame match to a slowly-varying target histogram may erase much of
the per-filter difference as a side effect, which changes how much work item 5
turns out to be.

The current normalizer is the two-number linear stretch described under
*Low-fi histogram normalizer* — per-image black and white points (`p01` with
its missing-data floor, and `p99` with its subject mask), with no coupling
between neighbouring frames. Replacing it means the stage stops being
per-image-independent, which is a genuine change of shape, not a retune.
`KI-12` is a worked example of the failure: `C3494104` is a valid faint ring
frame the current normalizer destroys.

**Three concrete instances were diagnosed** from watching the turn-13 render
(`turns/15/artifact_catalog.md`). The first has since been fixed; the other two
wait for this item:

- **The camera cuts overexposed Saturn** (§8). At `CAMERA_SWITCH_START` the
  plate scale changes 7.5×, so Saturn drops from 45% of the source frame to
  **0.8%**, `p99` landed on empty sky, and the whole disc clipped to pure white.
  Normalize now takes the upper threshold inside a mask of the predicted
  subject (`NORMALIZE_SUBJECT_*`, step 5 of *Low-fi histogram normalizer*),
  which fixes this case. `KI-12` stays open for `C3494104`, the faint ring
  frame it is named for.
- **Exposure is invisible to the pipeline** (§9.2). `exposure_duration` sits in
  `image_metadata`, used by nothing, while frames 90 minutes apart differ by
  **64×** in exposure (0.24 s BLUE to 15.36 s CLEAR). A per-frame linear rescale
  cannot put those on the same footing.
- **Bright noise bands** (`KI-29`) push `p99` up exactly as dropouts pushed
  `p01` down. The symmetric treatment is to exclude them from the percentiles,
  but a census needs a `_RAW` sweep because `GEOMA` destroys the signature.

**One category of "artifacts mess up the color scaling" is already handled and
should not be re-solved here.** Turn 13 added the missing-data floor to `p01`,
which stops a dropout band or an unread vidicon region from setting the black
point and relevelling the frame — the largest measured instance of this item's
own diagnosis, and worth 40–243/255 of spurious sky brightness on 16.5% of
frames. The white point's subject mask (normalize step 5) handles the other
end. What is left for item 5 is the rest: the haze and washout cases, and the
frame-to-frame coupling, which neither fix touches because both are per-image.

### 6. Reconcile the spectral filters

There are several color filters. Some of them stand-out from the others due to
different types of reflection from Saturn and the rings and it makes the video
seem blinky, ie., one of the filters has a color profile different from the
others.  I want to prevent this, possibly by throwing-out some of the filters, or
transforming them.

**Do not start this until the film has been re-watched without `KI-22` and the
turn-13 pedestal floor.** Every render judged so far carried two flicker sources
larger than any passband difference, neither of them spectral: a full-screen
border that stepped by up to 175 grey levels between adjacent frames (`KI-22`),
and the sky level jumping to 40–243/255 on the 16.5% of frames carrying a
missing-data region (`KI-25`, `KI-27`). Both are now fixed. How much of the
blinkiness is actually spectral remains unknown, and is now measurable for the
first time.

**Why here.** It is judged empirically, after item 5 ships and the video has been
watched: whatever per-filter difference survives a slowly-varying target histogram
is the real problem, and it may be much smaller than it looks now. Designing the
transform before then risks correcting something item 5 already handled. Note that
`EXPORT_EXCLUDED_FILTERS` already throws out three filters on brightness grounds,
and `KI-15` records what that cost — dropping more filters thins the cadence
further, so exclusion is not free.

**Status (turn 42).** The colour film combines the filters into colour instead of
reconciling them (*Colour film*); the greyscale film still interleaves them.

### 7. Warp the time scale to the experience of the flyby

The time scale is arbitrary. I want to find out what it means in terms of the
experience of time as Saturn approaches. If feasible, I want make it so a person
gets the impression of how much more quickly comes up due to the fact that voyager
1 is approaching Saturn at ~16 km/sec and picks up speed to ~25 km/sec at closest
approach. There will likely be an artistic compromise here to work with the photos
we have. Maybe slow down the frame rate too. Maybe duplicate some frames and
delete others to warp the time scale so it looks good.

**Why here.** It should not be tuned until the visual is otherwise settled,
because pacing is judged by watching. The mechanism is half-built: holding a
frame for many output frames already works (the dwell section does it by
rendering once and copying the PNG), but the general timeline — an ordered list
of segments, each with a source frame set and a duration — does not exist yet,
and building it is part of this item rather than a prerequisite met elsewhere.
The inputs are already stored: `spice_geometry` carries `distance_km` and
`speed_km_s` per image.

### 8. Telemetry on screen

I might put some of telemetry on screen, eg., the speed, date, and distance to
Saturn.

**Largely done in the colour film**, whose every frame is captioned with the
date, the spacecraft's speed and its distance from Saturn (*Colour film*). The
greyscale export's caption (on by default, `--no-annotate` to drop it) is a
diagnostic one — frame number, time and `product_id` — and carries no
telemetry. What remains is presentation, if anything.

### Scope reversals these items imply

Two entries under *Deliberately not implemented* are reversed by the list above,
and are called out here so the reversal is a decision rather than an erosion:

- **Per-frame retouching** (item 1, shipped). Hand-tuning is permitted **only
  inside the dwell segment**, where a still is looked at for seconds and earns
  individual attention in a way a 1/10 s frame does not. Overrides live in
  `data/inputs/dwell_sequence.json` (a `zoom` per entry) and
  `data/inputs/dwell_grey_tuning.json` (each grey still's points and curve) —
  never applied ad hoc at render time. Outside the dwell section no frame's
  pixels are adjusted by hand. Its placement can be: a hand pin
  (`register_override`, backed up to `data/inputs/register_overrides.json`)
  anchors a frame in the ORB solve (*Geometry model*).
- **Image-based registration** (item 4, shipped). Measurement off the pixels is
  permitted for frame-to-frame alignment. The original terms said *"SPICE
  geometry stays the absolute reference — registration corrects the
  frame-to-frame component, it does not replace the prediction"*, and **that half
  did not survive contact with the measurement.** SPICE's frame-to-frame
  disagreement has a p90 of 40 px and a max of 81, so there is no accurate prior
  to correct *around*; the built stage chains frames onto each other and takes
  its absolute placement from the brightness centre of gravity instead. SPICE
  still owns scale, rotation, camera selection and the contradicted-pointing
  guard, but it no longer places the frame. That is a larger reversal than the
  one originally agreed, and it is recorded here rather than left implicit.
