# Engineering Review

This document covers bugs, design issues, and improvement opportunities identified by reading every source file.

*Status updated 2026-05-24 to reflect commits 4ea630b through d8a1e12.*

---

## Bugs

### ~~1. Analysis scripts query a table that doesn't exist~~ ✓ FIXED

`analyze_radius.py`, `evaluate_centering.py`, and `quality_analysis.py` now all use the correct
`FROM image_metadata m LEFT JOIN image_analysis a USING(img_member)` query. `evaluate_centering.py`
was also fixed to import `TARGET_FILTER_SQL` from `filters.py` rather than maintaining a private copy.

---

### ~~2. Temporal stabilization silently skips dirty images~~ ✓ FIXED

The early-exit guard (`unprocessed_count == 0`) and the `if tx is not None: continue` block that
prevented dirty re-runs have both been removed. The function now processes every image returned by
the filter unconditionally. A comment documents the partial-re-run limitation.

---

### ~~3. `SELECT *` causes silent column name collisions~~ ✓ FIXED

`cache.py` now defines `_DEFAULT_SELECT` — an explicit column list that aliases both `id` columns
(`metadata_id`, `analysis_id`) and enumerates all columns needed downstream. This is the default
for `get_images`.

---

### ~~4. Export has no resumability~~ ✓ FIXED

`export_centered_normalized_images_for_display` now computes the output path at the top of the
loop and skips frames whose file already exists.

---

### ~~5. Quality pipeline is orphaned~~ PARTIALLY ADDRESSED

The two unreachable stage functions (`stage_calibrate_quality_baseline`,
`stage_frame_quality_detection`) have been deleted from `pipeline.py`. `flaw_detection.py` still
exists and is fully implemented (and its constants now read from `config.py`), but there are still
no invoke tasks to run quality detection. The quality subsystem is available as library code but
not wired into the pipeline.

---

### ~~6. Stage 2.5 centering filter omits `TARGET_FILTER_SQL` but stage 2.6 doesn't~~ STILL OPEN

`FILTER_UNPROCESSED_CENTERING` still omits `TARGET_FILTER_SQL`. Stage 2.5 still runs Hough circles
on images that stage 2.6 won't pick up. The comment says "intentionally omits." If this is truly
intentional (e.g., stage 2.5 results feed into the radius model analysis notebook), it should be
documented more clearly. If not, the filter should be updated to match stage 2.6.

---

### ~~7. Magic number in `should_skip_ingest`~~ ✓ FIXED

The hardcoded `14000` has been moved to `config.py` as `INGESTION_MIN_DB_SIZE = 14000`. It's now
named and in one place. The underlying question — where this number comes from — is still not
documented, but at least it's visible.

---

### 8. `lbl_data` JSON column is dead storage STILL OPEN

`image_metadata.lbl_data` stores a JSON-encoded copy of the full PVL label. It is never queried.
All downstream code reads the individual flat columns (e.g., `START_TIME`, `instrument_name`). The
raw JSON blob takes space but provides no value. Removing this column would require a schema
migration (SQLite doesn't support `DROP COLUMN` without recreating the table).

---

### ~~9. Dead export functions~~ ✓ FIXED

`export_noncentered_nonnormalized_images_for_display` and `export_centered_nonnormalized_images_for_display`
have been deleted from `pipeline.py` along with the `flaw_detection` import that was only used by
the deleted quality stage functions.

---

### ~~10. `normalization.py` docstring is misplaced~~ ✓ FIXED

```python
def normalize_saturn_image(img, cx, cy, r, ...):
    saturn_inner_factor = saturn_inner_factor if saturn_inner_factor is not None else config.NORM_SATURN_INNER_FACTOR
    ...
    """
    Implement a masked robust linear contrast stretch for grayscale Voyager Saturn images.
    """
```

The docstring is placed after the parameter-default assignments, not as the first statement of the
function. Python only recognizes a string literal as a docstring when it is the first statement in
a function body. As written, `normalize_saturn_image.__doc__` is `None`. Move the docstring to
immediately after `def normalize_saturn_image(...):` (before the default assignments) to fix this.

---

### 11. `TEMPORAL_MAX_SHIFT_PX` comment says it's wrong NEW

```python
# temporal_centering.py:174
max_total_shift_px = config.TEMPORAL_MAX_SHIFT_PX # too big, but we'll bring it in eventually
```

The "too big" comment was carried over from before `config.py` was introduced. `config.py` itself
describes it neutrally: "The maximum allowed total shift in pixels before a phase correlation result
is rejected." At 1000px it accepts essentially any shift on a ~800px image — this will never reject
a bad detection. This should be tightened; 50–100px would be reasonable for inter-frame jitter.

---

## Design Issues

### ~~12. Radius model parameters hardcoded inside a function~~ ✓ FIXED

Radius model parameters are now in `config.py` under `RADIUS_MODEL_*` constants. Same for all
Hough parameters, normalization parameters, temporal stabilization thresholds, and flaw detection
constants. This was the largest design improvement in this batch of commits.

---

### 13. `get_images` still exposes raw SQL as its interface STILL OPEN

The function signature still accepts `where_clause`, `joins`, and `order_by` as raw SQL strings.
The histogram stage still overrides `joins` to add a third table. The abstraction is leaky and the
join override is a maintenance hazard. Named query functions per use case would be safer, but this
is a larger refactor.

---

### ~~14. Three copy-pasted export functions~~ ✓ FIXED

Two dead export functions deleted. One canonical export function remains.

---

### 15. `normalize_saturn_image` returns an array callers discard STILL OPEN

`analyze_image_normalization` (Stage 2.8) and `analyze_image_normalization_temporal` (Stage 2.9)
both call `normalize_saturn_image` and discard its first return value (the normalized array). The
export function then re-implements the same math inline. The normalization math now exists in two
places. The fix would be a companion `apply_normalization(arr, black_point, white_point)` function
that the export uses directly.

---

### 16. Invoke `pre=` chains prevent isolated stage runs STILL OPEN

Running `invoke analyze-centering-revised` still runs `init_db → ingest → analyze-flag-bad-images
→ analyze-centering` first. The resumability checks make these no-ops in practice, but they add
overhead and prevent running a stage truly in isolation for debugging. This has gotten slightly
worse — `analyze-all` now has four prerequisites instead of three.

---

### 17. Stage 2.5 is a bootstrap artifact with unclear lifecycle STILL OPEN

See Bug 6 above. Stage 2.5 runs Hough circles broadly, stage 2.6 uses a fitted model to constrain
the search. The model was fit from stage 2.5 results and hardcoded (now in `config.py`). Once the
model is fit and hardcoded, stage 2.5's only remaining purpose is to set dirty flags for stage 2.6,
which is wasteful. If the model will never be re-fit from scratch, stage 2.5 could be simplified
to just marking images for stage 2.6 processing. If it might be re-fit, that workflow should be
documented.

---

### 18. `should_skip_ingest` condition (c) fetches all rows for a binary question STILL OPEN

```python
if any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")):
```

`get_images` uses `fetchall()`, materializing the entire result set to check if any rows exist.
Should use `SELECT 1 ... LIMIT 1` via a dedicated cache function.

---

### ~~19. `make_video.sh` is now dead code~~ ✓ FIXED

The `make_video.sh` shell script at the project root has been superseded by the `inv make-video`
invoke task. The shell script still exists and still references the old hardcoded output filename
(`saturn_flyby_normalized_stablized_wa.mp4`). It should be deleted to avoid confusion about which
method to use.

---

## Testability Issues

### 20. Stage functions mix orchestration and computation STILL OPEN

Each analysis stage function (`analyze_target_images_centering`, etc.) mixes DB queries, file I/O,
and CV computation. The actual algorithms (Hough detection, normalization math, phase correlation
setup) can't be tested without a DB and pickle files. Extracting pure functions like
`detect_saturn_center(arr) -> (cx, cy, r) | None` would make the hard logic independently testable.

---

### 21. `cache.py` module-level globals STILL OPEN

`DB_PATH` and `FILE_CACHE_DIR` are module-level constants. Tests patch them via `monkeypatch.setattr`.
This works correctly today — all tests import `cache` after monkeypatching — but it requires
discipline to maintain. Any code that captures these at import time would get the real path.

---

### 22. CV algorithms have no unit tests STILL OPEN

No tests verify that:
- `normalize_saturn_image` produces the correct stretch for a known input
- `detect_flaws` classifies a synthetic bad image correctly
- `build_soft_mask` produces a mask of the expected shape
- The radius model formula gives the right pixel radius for a known date

These are all pure functions that could be tested with synthetic data, no DB required.

---

### ~~23. Analysis notebooks duplicated filter logic~~ ✓ FIXED

`evaluate_centering.py` now imports `TARGET_FILTER_SQL` from `filters.py` instead of maintaining
a private copy.

---

## Smaller Things

**`extract_flat_fields` imports inside a loop:** `import json` and `from voyager_flyby.cache import PVLJSONEncoder` are inside the `elif isinstance(v, (list, tuple, set))` branch. Python caches these after the first call, so there's no real performance impact, but it's nonstandard.

**`get_field_any_case` swallows all exceptions:** The broad `except Exception: pass` will hide unexpected errors from callers as a silent `None` return.

**`temporal_centering.py` diagnostic plot only captures the current batch:** If most images are already processed and only a few are re-run, the trajectory JSON and plot only represent that subset. The plot filename doesn't reflect this.

---

## Summary: What Was Fixed in This Batch

| Item | Status |
|---|---|
| Analysis scripts querying nonexistent table | ✓ Fixed |
| Temporal stabilization dirty re-run bug | ✓ Fixed |
| `SELECT *` column collision | ✓ Fixed |
| Export resumability | ✓ Fixed |
| Dead export functions | ✓ Fixed |
| Orphaned quality stage functions in pipeline.py | ✓ Fixed (deleted) |
| Magic number `14000` | ✓ Moved to config |
| Radius model / Hough / normalization / temporal params hardcoded | ✓ All moved to config.py |
| `evaluate_centering.py` duplicating filter logic | ✓ Fixed |
| Misplaced docstring in normalization.py | ✓ Fixed |
| `TEMPORAL_MAX_SHIFT_PX` too large | Still open (now in config, easier to fix) |
| `make_video.sh` now dead | ✓ Fixed (deleted) |
| `lbl_data` dead storage | Still open |
| `get_images` leaky abstraction | Still open |
| Stage 2.5 filter mismatch | Still open |
| Invoke pre= chain isolation | Still open |
| Stage functions untestable | Still open |
| CV algorithms untested | Still open |
