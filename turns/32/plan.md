# Turn 32 — plan (as-built)

*Written after the build, since this turn was done conversationally rather
than planned up front (see `brief.md`). This records what was actually
implemented, in place of a forward plan.*

## 1. `src/voyager_flyby/annotate_static/app.js`

- `refreshLive()` replaces `refreshEllipse()`: fetches `/ellipse` and the
  candidate-rendered `/current.png` together, coalesced via a module-level
  `live = { inFlight, dirty }` flag pair — a key press while a request is
  outstanding marks `dirty` and returns; the in-flight call loops once more
  on completion if `dirty`, always ending on the latest edit state.
- Keydown handler: translate (arrows) and rotate (Shift+←/→) deltas
  negated to match the visual direction of the key pressed; scale
  (Shift+↑/↓) left as-is (already correct).
- `stepFactor` (default 1, clamped to `[1/64, 64]`) halves/doubles on `-`/
  `=`; multiplies `BASE_STEP_PX`/`BASE_STEP_DEG` linearly and
  `BASE_STEP_SCALE` by exponentiation (`Math.pow`), so one multiplier means
  the same thing — "how big is one nudge" — for all three fields.
- `attachDrag(canvas)` on both panels: mousedown records a start position
  and the edit state's current `canvas_drow`/`canvas_dcol`; mousemove (while
  dragging) writes a new offset scaled from CSS px to data px via
  `canvasDataScale()`, with the same sign convention as the fixed arrow
  keys; mouseup ends the drag. Reuses `refreshLive()`'s existing coalescing,
  so no separate throttling was needed for mousemove's event rate.
- `loadGroup()` filters `state.group` by `!f.has_override` when the
  `hide-annotated` checkbox is checked; the checkbox's `change` event
  reloads the group.
- The save handler: when the filter is active, splices the just-saved frame
  out of `state.group` instead of marking it saved and advancing past it,
  so the next frame slides into the same index; otherwise unchanged
  (mark saved, advance, or stop at the end without a redundant reload).

## 2. `src/voyager_flyby/annotate_static/index.html` / `style.css`

- Canvas backing resolution raised from 800 to 2000 (`config.EXPORT_CANVAS_SIZE`
  native); the CSS `max-width` that had actually been capping the on-screen
  size regardless of the backing resolution raised from 800px to 1600px.
- `grab`/`grabbing` cursor on the canvases.
- "hide annotated" checkbox added to the top bar; controls hint text
  updated for `-`/`=` and drag.

## 3. `src/voyager_flyby/export.py`

- `effective_geometry(base_row, override_row)` moved here verbatim from
  `annotate.py` (same formula, same tests pass unchanged) — placed right
  after `select_frames`, since it operates on `select_frames`-shaped rows.
  Lives here specifically so `run_export` can call it without `export`
  importing `annotate` back (a cycle), and because `export` is the actual
  rendering authority, not `annotate`.
- `run_export`: before the main frame loop, builds an `overrides` dict from
  `register_override` (keyed by `product_id`), guarded by a
  `sqlite_master` table-existence check — mirrors `select_frames`'s own
  "every optional table is conditionally joined" convention rather than
  assuming the table exists.
- Inside the loop, per frame: `render_row = {**dict(row), **effective_geometry(row, override)}`
  when an override exists *and* the row actually carries geometry columns
  (`"zoom" in row.keys()`, guarding against a frame list built without
  `saturn_centered_scaled`); otherwise `render_row = row` unchanged.
  `RECIPES[recipe](render_row)` replaces `RECIPES[recipe](row)` — the only
  call site touched; pickling, rescaling, manifest rows, and caption text
  all still read the original `row` (product_id/p01/p99/image_time are
  untouched by the override, so no behavior differs there).

## 4. `src/voyager_flyby/annotate.py`

- Local `effective_geometry` definition removed; replaced with
  `from voyager_flyby.export import effective_geometry  # noqa: F401`, so
  `annotate.effective_geometry(...)` call sites (`annotate_server.py`,
  `tests/test_annotate.py`) are unchanged.
- Module docstring updated to explain the new location and why (export is
  the rendering authority; avoids the import cycle).

## 5. Tests

- `tests/test_export.py`: `test_run_export_applies_register_override` — an
  integration-level test (per the `KI-10` lesson: test the artifact, not
  the wiring) that runs `run_export` twice (with and without a saved
  override) over a one-frame fixture with a locatable bright patch, and
  asserts the rendered pixel centroid both (a) actually moved and (b)
  landed exactly where `effective_geometry` (the same function
  `run_export` calls) predicts, via the real `rotate_relative`/placement
  math rather than an assumed sign.
- `tests/test_annotate_server.py`:
  `test_current_png_moves_with_candidate_translation` — confirms the
  candidate-rendered current image (not just the ellipse) actually shifts
  for a candidate edit state.
- No test changes needed for the `effective_geometry` relocation — its own
  unit tests (`tests/test_annotate.py`) call it as `annotate.effective_geometry`,
  which still resolves via the re-export.

## 6. `SPEC.md`

- "Jump-correction annotation tool" section rewritten where it described
  stale behavior: both panels now described as live (image + ellipse move
  together), the coalescing behavior, and the in-process image cache.
- New paragraph: `effective_geometry` now lives in `export.py`; `run_export`
  applies `register_override` by default, in its own loop rather than
  inside `select_frames`, with the reasoning for that split (register's
  chain measurement and register_jump/jump_triage must keep seeing
  un-annotated geometry).

## 7. `KNOWN_ISSUES.md`

- No changes — `KI-43`/`KI-44` are unaffected by this turn and remain open
  exactly as turn 31 left them.

## 8. Verification

- Full suite: 526 passed, 34 deselected (integration tests excluded by
  default marker), `ruff check .` clean except the two pre-existing,
  untouched `notebook_cog.py` line-length issues.
- `node --check` on `app.js` after each edit (no browser available in this
  environment — visual confirmation of direction/behavior came from the
  user's own testing, which is what surfaced the sign bugs in the first
  place).
- Launched a real full production render
  (`inv export --name saturn_stabilized --annotate`) against the live
  cache DB, confirmed progressing (frame count climbing in the output
  directory) rather than trusting the launching shell command's own return.
