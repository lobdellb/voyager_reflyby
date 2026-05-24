# Refactor Plan

This document contains instructions for fixing the most urgent problems in the Voyager Flyby pipeline.
Each stage is independent and can be executed separately. Run `uv run pytest tests/` after each stage
to verify nothing is broken.

---

# Stage 1: Fix Broken Analysis Scripts

Three analysis scripts crash at runtime because they query a table called `processed_images` that does
not exist. The actual data lives in two tables: `image_metadata` and `image_analysis`, which must be
joined. Additionally, `evaluate_centering.py` maintains a private copy of `TARGET_FILTER_SQL` that
has diverged from the authoritative copy in `filters.py`.

## Files to change

### `src/analysis/analyze_radius.py`

Find the query starting at line 26:

```python
query = """
    SELECT start_time, saturn_radius 
    FROM processed_images 
    WHERE is_target = 1 
      AND instrument_name NOT LIKE '%WIDE ANGLE%' 
      AND saturn_radius IS NOT NULL
    ORDER BY start_time ASC
"""
```

Replace it with:

```python
query = """
    SELECT m.start_time, a.saturn_radius 
    FROM image_metadata m
    LEFT JOIN image_analysis a USING(img_member)
    WHERE m.is_target = 1 
      AND m.instrument_name NOT LIKE '%WIDE ANGLE%' 
      AND a.saturn_radius IS NOT NULL
    ORDER BY m.start_time ASC
"""
```

No other changes needed in this file.

---

### `src/analysis/evaluate_centering.py`

This file has two problems: it queries `processed_images`, and it defines its own local
`TARGET_FILTER_SQL` that does not have the `m.` table qualifier prefix that the filter needs
once a JOIN is in place.

**Step 1:** At the top of the file's second `@app.cell` function (the one that imports from sqlite3
and datetime), add an import of `TARGET_FILTER_SQL` from filters:

```python
from voyager_flyby.filters import TARGET_FILTER_SQL
```

**Step 2:** Delete the local definition of `TARGET_FILTER_SQL` in that same cell. It looks like:

```python
TARGET_FILTER_SQL = "( (START_TIME >= '1980-10-20' AND START_TIME < '1980-12-01' AND instrument_name LIKE '%WIDE ANGLE%') OR ((START_TIME < '1980-10-20' OR START_TIME >= '1980-12-01') AND instrument_name NOT LIKE '%WIDE ANGLE%') )"
```

Remove that entire line.

**Step 3:** Find the query:

```python
query = f"""
    SELECT 
        START_TIME, 
        saturn_radius,
        saturn_center_x,
        saturn_center_y,
        revised_saturn_radius,
        revised_saturn_center_x,
        revised_saturn_center_y,
        temporal_center_x,
        temporal_center_y
    FROM processed_images 
    WHERE is_target = 1 
      AND {TARGET_FILTER_SQL}
    ORDER BY start_time ASC
"""
```

Replace it with:

```python
query = f"""
    SELECT 
        m.START_TIME, 
        a.saturn_radius,
        a.saturn_center_x,
        a.saturn_center_y,
        a.revised_saturn_radius,
        a.revised_saturn_center_x,
        a.revised_saturn_center_y,
        a.temporal_center_x,
        a.temporal_center_y
    FROM image_metadata m
    LEFT JOIN image_analysis a USING(img_member)
    WHERE m.is_target = 1 
      AND {TARGET_FILTER_SQL}
    ORDER BY m.start_time ASC
"""
```

---

### `src/analysis/quality_analysis.py`

Find the line (inside the second `@app.cell`):

```python
df = pd.read_sql("SELECT * FROM processed_images", conn)
```

Replace it with:

```python
df = pd.read_sql(
    "SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member)",
    conn
)
```

No other changes needed in this file.

---

## Verification

After making these changes:
1. Run `uv run pytest tests/` — all existing tests should still pass.
2. Optionally run `uv run python src/analysis/analyze_radius.py` to confirm it no longer crashes.

---

# Stage 2: Delete Dead Code

Two export functions in `pipeline.py` are never called from `tasks.py` and represent maintenance
traps. Two quality pipeline functions in `pipeline.py` are also unreachable from `tasks.py` and
contain hardcoded absolute paths that only work on one machine. All four should be deleted.
This stage also removes the now-unused `flaw_detection` import.

## Functions to delete from `src/voyager_flyby/pipeline.py`

Delete the following four complete function definitions, including their docstrings and all their
body code:

1. `export_noncentered_nonnormalized_images_for_display` — approximately lines 217–265
2. `export_centered_nonnormalized_images_for_display` — approximately lines 267–337
3. `stage_calibrate_quality_baseline` — approximately lines 675–721
4. `stage_frame_quality_detection` — approximately lines 723–763

After deleting those functions, also remove the import at the top of `pipeline.py` that is no
longer needed:

```python
from voyager_flyby import flaw_detection
```

Verify that `flaw_detection` is not referenced anywhere else in `pipeline.py` after the deletion
before removing the import. If it is still referenced, leave the import in place.

## Update `tests/test_pipeline_stages.py`

The test file imports and tests `export_noncentered_nonnormalized_images_for_display`, which will
no longer exist. Remove the following:

1. The import at the top:
   ```python
   from voyager_flyby.pipeline import (
       ...
       export_noncentered_nonnormalized_images_for_display,
       ...
   )
   ```
   Remove only `export_noncentered_nonnormalized_images_for_display` from the import list.

2. The entire test function `test_export_noncentered_nonnormalized_images_for_display` and
   all its contents.

## Verification

Run `uv run pytest tests/` — all tests should pass. The deleted functions had no callers in
`tasks.py` or `tests/`, so no further changes are needed.

---

# Stage 3: Fix Temporal Stabilization Bugs

`run_temporal_stabilization_stage()` in `src/voyager_flyby/temporal_centering.py` has two bugs
that together prevent dirty-flag re-runs from working:

**Bug 1 (early exit):** The function counts images where `temporal_center_x IS NULL` and exits
early if the count is zero. But the filter already includes `dirty_temporal_stabilization = 1`,
so dirty images with an existing `temporal_center_x` will be in the query results but will cause
this count to be zero, triggering a premature return.

**Bug 2 (skip on existing result):** Inside the loop, any image that already has `temporal_center_x`
set is silently skipped via `continue`, even if it has `dirty_temporal_stabilization = 1`. Dirty
images are never actually re-processed.

**Design constraint:** Partial re-runs (only some images marked dirty) are not supported. If you
need to re-run temporal stabilization, all images must be marked dirty first:
```bash
uv run inv mark-dirty --stage analyze-temporal-stabilization
```
This constraint must be documented in the code.

## Changes to `src/voyager_flyby/temporal_centering.py`

### Change 1: Remove the bad early-exit check

Find and delete these lines (approximately lines 108–112):

```python
unprocessed_count = sum(1 for r in records if r['temporal_center_x'] is None)
if unprocessed_count == 0:
    print("All images already temporally stabilized. Skipping.")
    return
```

Replace them with nothing. The function should continue to the loop after printing the count of
records it intends to process.

### Change 2: Remove the block that skips images with existing results

Find this block (approximately lines 120–146):

```python
tx = row['temporal_center_x'] if 'temporal_center_x' in row.keys() else None

...

if tx is not None:
    accepted = bool(row['temporal_accepted'])
    if accepted:
        ty = row['temporal_center_y']
        stabilized_crop = extract_crop(arr, tx, ty, crop_width)
        prep_crop = preprocess_crop(stabilized_crop, mask)
        rolling_buffer.append(prep_crop)
        if len(rolling_buffer) > K:
            rolling_buffer.pop(0)
    continue
```

Delete the entire `if tx is not None: ... continue` block, including the `tx = row[...]` line
that initializes `tx`. Every image that appears in `records` should be processed unconditionally.

### Change 3: Add a docstring note to the function

Add the following note to the docstring (or as a comment at the top of the function body, after
the `os.makedirs` call):

```
# NOTE: Partial re-runs are not supported. This function processes only images returned by
# FILTER_TEMPORAL_CENTERING (unprocessed or dirty). Non-dirty images do not contribute to
# the rolling buffer, so a partial re-run will produce different results than a full one.
# Always mark the entire stage dirty before re-running:
#   uv run inv mark-dirty --stage analyze-temporal-stabilization
```

### Summary of what the loop should look like after the fix

After your changes, the loop body should:
1. Get `img_member`, `pkl_path`, `cx`, `cy`, `r` from the row — same as before.
2. Skip the row if `pkl_path` is missing or the file doesn't exist — same as before.
3. Load the array from the pickle — same as before.
4. Skip the row if `cx`, `cy`, or `r` are invalid — same as before.
5. Compute `crop_width` and `mask` — same as before.
6. Then immediately fall through to the phase correlation logic (first frame gets `shift=0, score=1.0, accepted=True`; subsequent frames compute the shift against the buffer). This part is unchanged.
7. Write results to DB and update the rolling buffer — same as before.

## Verification

1. Run `uv run pytest tests/` — all existing tests should pass.
2. There are no existing tests that specifically test `run_temporal_stabilization_stage`. If time
   permits, add a test that:
   - Sets up DB records where some images have `temporal_center_x` set and `dirty_temporal_stabilization = 1`
   - Calls `run_temporal_stabilization_stage()`
   - Asserts that `cache.update_image_analysis_fields` was called for those dirty images (not skipped)

---

# Stage 4: Add Export Resumability

`export_centered_normalized_images_for_display()` in `src/voyager_flyby/pipeline.py` re-generates
every frame from scratch on every run. If the process is interrupted, it restarts from frame 0.
Adding a file-existence check makes it resumable.

## Change to `src/voyager_flyby/pipeline.py`

Inside `export_centered_normalized_images_for_display`, find the loop body. Near the end of the
loop, just before the final `new_img.save(export_path, format="JPEG")` call, the `export_path`
variable is already computed. The fix is to move the `export_path` computation to earlier in the
loop body and add a skip check immediately after it.

Locate the section where `export_path` is assigned:

```python
        if filename_format == "original":
            base_name = os.path.basename(str(row['img_member']))
            stem = base_name.rsplit('.', 1)[0]
            filename = f"{stem}.jpg"
        else:
            filename = f"frame_{index:05d}.jpg"
            
        export_path = display_dir / filename
        new_img.save(export_path, format="JPEG")
```

Move the `filename` and `export_path` assignment to the very beginning of the loop body, right
after `pkl_path = row['pickle_path']`, and add the skip check:

```python
        pkl_path = row['pickle_path']
        
        # Compute output path early so we can skip already-exported frames
        if filename_format == "original":
            base_name = os.path.basename(str(row['img_member']))
            stem = base_name.rsplit('.', 1)[0]
            filename = f"{stem}.jpg"
        else:
            filename = f"frame_{index:05d}.jpg"
        export_path = display_dir / filename
        
        if export_path.exists():
            continue
        
        if not pkl_path or not os.path.exists(pkl_path):
            continue
```

Then at the end of the loop body, the `export_path` variable is already defined so the
`new_img.save(export_path, format="JPEG")` line stays as-is. Remove the original
`filename` / `export_path` assignment block from the end of the loop (it's now at the top).

## Verification

1. Run `uv run pytest tests/` — all existing tests should pass.
2. Manual check: run the export stage once, interrupt it partway through, run it again, and
   confirm that it resumes from where it left off rather than restarting from frame 0.

---

# Stage 5: Fix Silent Column Collision in `get_images`

`cache.get_images` defaults to `SELECT m.*, a.*`. Both `image_metadata` and `image_analysis` have
columns named `id` and `img_member`. SQLite's `Row` factory silently returns the last value when
there are duplicate column names, so `row['id']` returns `image_analysis.id` instead of
`image_metadata.id`. This is a latent bug — no caller currently uses `row['id']` in a way that
causes a visible failure, but it will be confusing when it eventually does.

## Change to `src/voyager_flyby/cache.py`

Define a module-level constant for the standard column list, then use it as the default for
`get_images`. Add this constant near the top of `cache.py`, after the path constants:

```python
# Explicit column list to avoid silent name collisions between image_metadata and image_analysis
# (both have 'id' and 'img_member'). All callers that rely on the default select get this list.
_DEFAULT_SELECT = """
    m.id AS metadata_id,
    m.img_member,
    m.archive,
    m.lbl_member,
    m.pickle_path,
    m.is_target,
    m.target_name,
    m.instrument_name,
    m.START_TIME,
    m.stop_time,
    m.image_id,
    m.image_number,
    m.filter_name,
    m.filter_number,
    m.exposure_duration,
    m.scan_mode_id,
    m.gain_mode_id,
    m.image_lines,
    m.image_line_samples,
    a.id AS analysis_id,
    a.saturn_center_x,
    a.saturn_center_y,
    a.saturn_radius,
    a.revised_saturn_center_x,
    a.revised_saturn_center_y,
    a.revised_saturn_radius,
    a.norm_black_point,
    a.norm_white_point,
    a.norm_n_saturn,
    a.norm_n_bg,
    a.temporal_center_x,
    a.temporal_center_y,
    a.temporal_dx,
    a.temporal_dy,
    a.temporal_score,
    a.temporal_accepted,
    a.flagged_bad,
    a.dirty_centering,
    a.dirty_centering_revised,
    a.dirty_histograms,
    a.dirty_normalization,
    a.dirty_temporal_stabilization,
    a.quality_label,
    a.quality_reasons
"""
```

Then change the function signature of `get_images` to use this constant:

```python
def get_images(where_clause: str, params: tuple = (), joins: str = "LEFT JOIN image_analysis a USING(img_member)", order_by: str = "", select: str = _DEFAULT_SELECT):
```

No other changes are needed — callers that pass an explicit `select` override (e.g., `select="1"`
or `select="m.img_member"`) are unaffected.

## Verification

1. Run `uv run pytest tests/` — all tests should pass. The tests access columns by name
   (e.g., `row['img_member']`, `row['saturn_center_x']`), which continue to work correctly
   with the explicit column list.
2. If any test fails because it accesses `row['id']` and the column is now `metadata_id` or
   `analysis_id`, update that test to use the new name.
