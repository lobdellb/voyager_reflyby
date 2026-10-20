# Turn 31 — plan

Implements `turns/31/brief.md` §3/§4: a local Flask backend + single static
HTML/JS page for hand-correcting jump frames, selected by `register_jump`
(turn 30), saving to a new `register_override` table. `register.py`'s own
behavior is unchanged (brief §B).

## 0. New dependency

`uv add flask`. Nothing else in this repo runs a live server; Flask is the
smallest thing that gives real routing + JSON + static-file serving without
hand-rolling them on `http.server`.

## 1. `voyager_flyby/register.py` — one new function

`constrained_shift(a, b, seed_drow, seed_dcol, radius) -> PairShift`, next to
`select_shift`. Unlike `select_shift` (searches the whole correlation surface,
then lets `agreement` choose among up to `REGISTER_CANDIDATE_PEAKS` peaks),
this is for a **human-seeded, radius-bounded** search: it computes
`correlation_surface(a, b)` exactly as `select_shift` does, but restricts the
argmax to the square window `[seed_drow ± radius, seed_dcol ± radius]`
(clipped to the surface), subpixel-refines with the existing `_subpixel`, and
reports `agreement` at that shift — same primitives, no reimplemented FFT
logic, no multi-candidate shortlist (a window this small has one basin). Pure
function, unit-testable without a chain or a database: given a synthetic `a`
and a `b` shifted by a known `(dr, dc)` within the window, recovers it; given
a shift outside the window, finds the best point *in* the window, not the
true one — asserted explicitly so the radius's tradeoff is visible in tests,
not just in behavior.

## 2. `voyager_flyby/annotate.py` — core logic, no Flask import

Kept Flask-free so `pytest` can exercise all of it without the web layer,
and so a future headless re-run (e.g. a batch "apply all overrides" step)
can import it directly.

### Schema

```sql
CREATE TABLE IF NOT EXISTS register_override (
  product_id         TEXT PRIMARY KEY,
  canvas_drow         REAL,
  canvas_dcol         REAL,
  rotation_delta_deg  REAL,
  scale_factor        REAL,
  auto_refined        INTEGER,
  e_at_flag           REAL,
  delta_e_at_flag     REAL,
  attribution_at_flag TEXT,
  updated_at          TEXT
)
```

`canvas_drow`/`canvas_dcol`/`rotation_delta_deg`/`scale_factor` are **deltas
on top of** `register`'s already-corrected `center_row`/`center_col` and
`saturn_centered_scaled`'s `rotation_deg`/`zoom` — not absolute replacements.
This keeps the same one-way-dependency idiom `export.select_frames` already
uses for `register` itself (`center_row + COALESCE(register.drow, 0.0)`):
a frame's effective geometry is always "upstream value plus an optional
correction," composable with a plain `COALESCE`, and nothing upstream has to
know this table exists. `scale_factor` defaults to `1.0` (multiplicative),
the others to `0.0` (additive) when no override row exists.

`db.assert_schema(conn, "register_override", COLUMNS)` at every entry point,
per the project's stale-schema convention; `ensure_schema(conn)` runs the
`CREATE TABLE IF NOT EXISTS` and commits (called once at server startup, not
per-request).

### Functions

- `effective_geometry(base_row, override_row) -> dict` — takes a row shaped
  like one of `export.select_frames`'s results (`center_row`, `center_col`,
  `zoom`, `rotation_deg`, ...) and an optional `register_override` row;
  returns a plain dict with `center_row`/`center_col`/`zoom`/`rotation_deg`
  adjusted by the override's deltas (or unchanged if `override_row is None`).
  This is the one place the delta arithmetic happens — both the server's
  rendering and its save/auto-register math go through it, so there is one
  formula, not two that can drift (the `KI-33` lesson).
- `get_override(conn, product_id) -> sqlite3.Row | None`.
- `save_override(conn, product_id, *, canvas_drow, canvas_dcol,
  rotation_delta_deg, scale_factor, auto_refined, e_at_flag, delta_e_at_flag,
  attribution_at_flag) -> None` — `INSERT ... ON CONFLICT (product_id) DO
  UPDATE`, stamping `updated_at` with `datetime.now(UTC).isoformat()`.
- `ranked_group(conn, lower_pct, upper_pct) -> list[dict]` — reuses
  `jump_triage.candidates(conn)` (already the right join/order: `register_jump`
  joined to `register`, ordered by `delta_e` descending, chain seeds excluded
  since their `delta_e IS NULL`) and slices by **position** in that ordered
  list converted to percentile (`rank0 / n * 100`), consistent with
  `jump_triage.band_for_rank`'s count-based convention rather than a
  `delta_e`-value cutoff. `lower_pct`/`upper_pct` are `[0, 100]`, lower bound
  inclusive, upper exclusive, matching `band_for_rank`'s own boundary
  convention so the two stay comparable if ever shown side by side.
- `frame_context(conn, product_id) -> dict | None` — looks up `product_id`
  in `export.select_frames(conn)` (built once per request; see §3 on why this
  is cheap enough to not cache) and returns `{current, prior}` rows (`None`
  prior if `product_id` is the first frame — should not happen for anything
  `ranked_group` returns, since chain seeds have no `delta_e`, but guarded
  rather than assumed, consistent with `jump_triage.run`'s own guard on the
  same lookup).
- `auto_register(conn, images_dir, product_id, manual_canvas_drow,
  manual_canvas_dcol) -> register.PairShift` — loads the prior and current
  pickles, builds working patches with `register.working_patch`/
  `prepare_working`/`work_size` exactly as `measure_chain_step` does, converts
  the manual placement to work-px via `REGISTER_CANVAS_PER_WORK_PX`, calls
  `register.constrained_shift` with `REGISTER_ANNOTATE_SEARCH_RADIUS_PX`
  (itself converted to work px), and converts the result back to canvas px.
  Does not touch the database — the server decides whether to save it.

## 3. `voyager_flyby/annotate_server.py` — Flask app

A fresh `export.select_frames(conn)` call per request, not cached: turn 30's
`register_jump` stage already established that this archive's frame list is
cheap to recompute (no image I/O, sub-second for 8,808 rows) and a tool that
is used for hours in one sitting should never show a stale frame list because
of a cache invalidation bug. Two routes return PNGs (so the browser just sets
`<img src=...>`/`fetch` + `createImageBitmap`, no base64 inline); the rest
return JSON.

- `GET /api/group?lower=<float>&upper=<float>` → `{"frames": [{"product_id",
  "frame_number", "e", "delta_e", "attribution", "has_override"}, ...]}`,
  ordered worst-first, via `annotate.ranked_group`.
- `GET /api/frame/<product_id>` → metadata for one frame: `prior_product_id`,
  `register_jump` metrics, the override row if any, and the ellipse
  parameters **already converted to canvas scale** — `spice_geometry`'s
  `saturn_eq_radius_px`/`saturn_polar_radius_px` × this frame's `zoom`
  (`saturn_centered_scaled`), `pole_pos_angle_deg` unchanged (an angle, not a
  length), and the ellipse center = the frame's current effective
  `center_row`/`center_col` (`annotate.effective_geometry`) mapped into
  canvas coordinates the same way `export.place_on_canvas` places the image
  (canvas center + `(predicted_row - center_row, predicted_col -
  center_col) * zoom`, i.e. the same transform `register.drag_target` already
  names — reused, not reinvented). The frontend draws/drags the ellipse in
  canvas space from these numbers; it never recomputes geometry itself.
- `GET /api/frame/<product_id>/overlay.png` → the left panel: prior frame
  (red) + current frame (green), via `jump_triage.canvas_u8`/the same
  stacking `jump_triage.render_pair` does, using each frame's
  *effective* geometry (override-if-present) rather than `export.select_frames`'s
  raw row — this is where brief §E actually gets applied.
- `GET /api/frame/<product_id>/current.png` → the right panel's base image:
  the current frame alone, green channel only (`np.stack([zeros, g, zeros])`),
  same effective-geometry placement. The blue ellipse is drawn by the
  frontend on a separate `<canvas>` layer on top, from `/api/frame`'s
  numbers plus the in-progress (unsaved) manual adjustment — redrawing a
  vector overlay on arrow-key input is instant and keeps every keystroke off
  the network, which matters once a long correction session is keyboard-paced.
- `POST /api/frame/<product_id>/auto-register` — body `{"canvas_drow",
  "canvas_dcol"}` (the manual placement in progress), calls
  `annotate.auto_register`, returns the refined `{"canvas_drow",
  "canvas_dcol", "agreement"}`. Does not save.
- `POST /api/frame/<product_id>/save` — body `{"canvas_drow", "canvas_dcol",
  "rotation_delta_deg", "scale_factor", "auto_refined"}`; looks up the
  current `register_jump` row for `e`/`delta_e`/`attribution` to stamp
  `*_at_flag`, calls `annotate.save_override`, returns the saved row.
- `GET /` and static assets served from a sibling `annotate_static/`
  directory (`index.html`, `app.js`, `style.css`) via Flask's
  `static_folder`/`static_url_path`.

Flask app factory `create_app(conn_factory) -> Flask`, so tests can inject
an in-memory/tmp-file connection instead of the real cache DB (every other
test in this project builds its own tmp sqlite file — same pattern here, not
a new one).

## 4. Frontend — `annotate_static/index.html` + `app.js` (no build step)

Plain HTML + vanilla JS, two `<canvas>` elements side by side, no framework
(brief §J):

- Top bar: lower/upper percentile number inputs (default 0/10, brief §4),
  a "frame X of N" readout, prev/next buttons.
- Left `<canvas>`: draws the `overlay.png` fetched for the current frame.
- Right: two stacked `<canvas>` elements — the `current.png` fetched image
  on the bottom layer, the draggable ellipse drawn on a transparent layer on
  top (`ctx.beginPath()` + the polyline from `/api/frame`'s ellipse points,
  translated/rotated/scaled by the in-progress edit state, stroked in blue).
- Keyboard handling: arrow keys translate; a documented modifier
  (`Shift+←/→` rotates, `Shift+↑/↓` scales) adjusts rotation/scale (brief
  §D) — exact step sizes are a UI-feel constant in `app.js`, not a pipeline
  config value, tunable without a backend change.
- "Auto-register" button → `POST .../auto-register` with the current
  in-progress translation, then updates the ellipse position client-side
  from the response (so a bad/surprising jump is immediately visible,
  brief §1) without forcing a save.
- "Save" button → `POST .../save` with the full current edit state, then
  advances to the next frame in the group (walking forward through a run,
  brief §B's "does it auto-advance" — yes, since (a) was chosen specifically
  because bad frames cluster into runs).
- No "done" state (brief §I) — `has_override` from `/api/group` is shown as
  a visual marker (e.g. a checkmark) so re-opening the tool shows at a
  glance what's already been touched, but nothing gates navigation on it.

## 5. `voyager_flyby/config.py`

```python
# Jump-correction annotation tool (turn 31)
REGISTER_ANNOTATE_SEARCH_RADIUS_PX = 8.0  # canvas px; auto-register's search window
REGISTER_ANNOTATE_DEFAULT_LOWER_PCT = 0.0
REGISTER_ANNOTATE_DEFAULT_UPPER_PCT = 10.0  # matches turn 30's worst_10pct
REGISTER_ANNOTATE_PORT = 5057
```

## 6. `tasks.py`

```python
@task(name="annotate-jumps")
def annotate_jumps(c, port=None):
    """Launch the browser-based jump-correction annotation tool.

    Ensures register_jump is current (cheap, no image I/O), then serves the
    tool at http://127.0.0.1:<port>/ until Ctrl-C. Open a browser to it by
    hand; this task does not launch one.
    """
    _run_stage("register_jump")
    from voyager_flyby import config
    from voyager_flyby.annotate_server import create_app

    app = create_app(_connect)
    app.run(port=port or config.REGISTER_ANNOTATE_PORT, debug=False)
```

Added to the same `_run_stage`/`_connect` helpers turn 30's tasks use; no
entry in `DERIVED`/`reset-derived` since `register_override` is
hand-authored state, not a derived/recomputable table — dropping it would
destroy hours of manual work, exactly the thing brief §C flags for a future
checked-in backup.

## 7. Tests

- `tests/test_register_annotate_helpers.py` (or appended to
  `tests/test_register.py`): `constrained_shift` — recovers a known in-window
  shift; finds the best in-window point (not the true one) for an
  out-of-window shift, asserted explicitly.
- `tests/test_annotate.py`: `effective_geometry` with/without an override row
  (deltas applied correctly, defaults when `None`); `ranked_group`'s
  percentile slicing against a small synthetic `register`/`register_jump`
  pair (boundary-exact, consistent with `band_for_rank`'s convention);
  `save_override`/`get_override` round trip, including the
  `ON CONFLICT ... DO UPDATE` overwrite path; stale-schema failure.
- `tests/test_annotate_server.py`: Flask test client (`create_app`'s
  `conn_factory` pointed at a tmp DB built the same way
  `tests/test_register_jump.py`'s `_build_db` does) — `/api/group` bounds,
  `/api/frame/<pid>` returns ellipse params at canvas scale (pixel-exact
  against a hand-computed expectation, not just "no error" — the `KI-10`
  lesson applies to an API response exactly as much as to a rendered PNG),
  `/api/frame/<pid>/overlay.png` and `/current.png` return valid PNGs of the
  expected size, `/save` persists the exact row, `/auto-register` against a
  synthetic known shift recovers it within the configured radius.
- No automated test drives the JS/keyboard/drag interaction — out of reach
  for this project's test stack. Manual verification step: load the tool,
  walk through a handful of real worst-10% frames, confirm the ellipse
  starts near Saturn, translate/rotate/scale it, auto-register, save, reload
  the tool and confirm the saved state reappears.

## 8. `SPEC.md`

New section "### Jump-correction annotation tool" near "Registration-jump
triage", describing: what it's for, `inv annotate-jumps`, the
`register_override` schema and its delta-on-top-of-upstream semantics, the
two-panel UI, auto-register's constrained search, and that it reads
`register_jump` for selection but makes no change to `register`'s own
output — a future stage/export would need to additionally prefer
`register_override`, not built yet.

## 9. `KNOWN_ISSUES.md`

- **KI-43** — rotation/scale corrections in `register_override` are
  independent per frame (not propagated down the chain the way translation
  is); whether bad-rotation/scale frames cluster into runs the way bad-
  position frames do (`KI-32`) is unknown until the tool is used on real
  data. Limitation, Open (by design, turn 31).
- **KI-44** — `register_override` lives only in the gitignored cache DB;
  there is no checked-in backup of hand-annotation work yet. A future turn
  needs an export/import round-trip to a file under `data/inputs/` before
  any annotation session represents unrecoverable effort. Compromise, Open
  (by design, turn 31; flagged in brief §C).

## 10. Order of work

1. `config.py` constants.
2. `register.constrained_shift` + its tests.
3. `annotate.py` (schema, `effective_geometry`, `get_override`/
   `save_override`, `ranked_group`, `frame_context`, `auto_register`) + its
   tests.
4. `annotate_server.py` + its tests (Flask test client, no real server
   process needed for tests).
5. `annotate_static/` (`index.html`, `app.js`, `style.css`).
6. `tasks.py` entry.
7. `SPEC.md` / `KNOWN_ISSUES.md`.
8. `uv add flask`; `inv lint`; `inv test`.
9. Manual smoke test: `inv annotate-jumps`, open a browser, walk a few real
   worst-10% frames end to end (navigate, translate/rotate/scale, auto-
   register, save, reload and confirm persistence).
