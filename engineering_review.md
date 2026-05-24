# Engineering Review

This document covers bugs, design issues, and improvement opportunities identified by reading every source file.

---

## Bugs

### 1. Analysis scripts query a table that doesn't exist

`analyze_radius.py`, `evaluate_centering.py`, and `quality_analysis.py` all query `FROM processed_images`:

```python
# analyze_radius.py:26
query = """
    SELECT start_time, saturn_radius 
    FROM processed_images 
    ...
"""

# quality_analysis.py:26
df = pd.read_sql("SELECT * FROM processed_images", conn)
```

There is no `processed_images` table. The schema defines `image_metadata` and `image_analysis`. These scripts will all throw a SQLite error when run. They were presumably written against an older schema. The correct query would be a JOIN of `image_metadata` and `image_analysis`.

Additionally, `evaluate_centering.py` defines its own local copy of `TARGET_FILTER_SQL` instead of importing from `filters.py`, so it will diverge silently when the filter logic changes.

---

### 2. Temporal stabilization silently skips dirty images

`run_temporal_stabilization_stage()` in `temporal_centering.py` has a guard that fires before the dirty flag path:

```python
# temporal_centering.py:108–112
unprocessed_count = sum(1 for r in records if r['temporal_center_x'] is None)
if unprocessed_count == 0:
    print("All images already temporally stabilized. Skipping.")
    return
```

`records` is fetched by `FILTER_TEMPORAL_CENTERING`, which includes `dirty_temporal_stabilization = 1`. So if all images already have `temporal_center_x` set but some are dirty, `unprocessed_count` will be 0 and the function returns early — dirty re-runs never happen.

Separately, later in the loop:

```python
# temporal_centering.py:137
if tx is not None:
    ...
    continue  # SKIP REPROCESSING
```

Even if the early-return bug is fixed, any image with a pre-existing `tx` value gets skipped unconditionally. Dirty images with existing results are never re-processed. The dirty flag for this stage is effectively non-functional.

---

### 3. `SELECT *` causes silent column name collisions

`cache.get_images` defaults to `select="m.*, a.*"`. Both `image_metadata` and `image_analysis` have columns named `id` and `img_member`. SQLite's `Row` factory resolves name collisions by returning the last value seen. Callers using `row['id']` will silently get `image_analysis.id` instead of `image_metadata.id`. This isn't causing a visible bug today because `id` isn't used downstream, but it's a latent footgun that will be confusing when it surfaces.

---

### 4. Export has no resumability

`export_centered_normalized_images_for_display()` iterates all records and overwrites every frame unconditionally. There's no check for whether a frame was already exported. If it crashes at frame 4000 of 5000, the next run restarts from frame 0. The ingest and analysis stages all have resumability; the export doesn't.

---

### 5. Quality pipeline is orphaned

`stage_calibrate_quality_baseline()` and `stage_frame_quality_detection()` exist in `pipeline.py` with real implementation, but there are no invoke tasks for them. `flaw_detection.py` is imported and tested in `test_flaw_detection.py` (presumably), but the pipeline functions that call it are unreachable from `tasks.py`. The quality subsystem is dead code from an operator perspective.

Additionally, `stage_calibrate_quality_baseline()` hardcodes `Path("/home/lobdellb/garbage/saturn_goods")` — an absolute path that doesn't exist on any other machine.

---

### 6. Stage 2.5 centering filter omits `TARGET_FILTER_SQL` but stage 2.6 doesn't

`FILTER_UNPROCESSED_CENTERING` (stage 2.5) is:
```python
f"{IS_TARGET_SQL} AND {HAS_PICKLE_SQL} AND (a.saturn_center_x IS NULL OR a.dirty_centering = 1) AND {NOT_FLAGGED_BAD_SQL}"
```

It does not include `TARGET_FILTER_SQL` (the Wide Angle / Narrow Angle time window filter). Stage 2.6 uses `VALID_IMAGE_WITH_PICKLE_SQL` which does include it. So stage 2.5 runs Hough circles on images that stage 2.6 will never pick up — those results are computed and stored, then permanently ignored. The comment in `filters.py` says "intentionally omits" but doesn't explain why. If it really is intentional, it should be documented. If not, stage 2.5's filter should match stage 2.6's.

---

### 7. Magic number in `should_skip_ingest`

```python
if total_count <= 14000:
    return False
```

14,000 is unexplained. It's presumably "about how many rows we expect after full ingestion." But if the dataset changes — a new volume is added, or this is adapted for a different flyby — this threshold becomes wrong silently, without any error. It also can't be tested against a real expectation.

---

### 8. `lbl_data` JSON column is dead storage

In `cache.record_metadata`, the full PVL structure is JSON-encoded and stored in `image_metadata.lbl_data`:

```python
json.dumps(lbl_data, cls=PVLJSONEncoder) if lbl_data else None
```

This is never queried anywhere. Every downstream query reads the individual flat fields (e.g., `START_TIME`, `instrument_name`). The JSON blob takes space but provides no value. If the intent was "store the raw data in case we need it," that intent should be made explicit — or the column should be removed.

---

## Design Issues

### 9. `get_images` exposes raw SQL as its interface

The signature:
```python
def get_images(where_clause: str, params: tuple = (), joins: str = "...", order_by: str = "", select: str = "m.*, a.*")
```

Callers pass raw SQL fragments for `joins`, `where_clause`, and `order_by`. The histogram stage has to override the default join to add a third table:

```python
cache.get_images(
    filters.FILTER_UNPROCESSED_HISTOGRAMS,
    joins="LEFT JOIN image_analysis a USING(img_member) LEFT JOIN image_histograms h ON m.img_member = h.img_member"
)
```

This creates an abstraction that's too leaky to be safe and not powerful enough to be flexible. The `filters.py` module is correctly centralized, but the join override requirement means the abstraction breaks for any multi-table query. The two realistic options:

- **Named query functions** per use case (`get_images_for_histogram_stage()`, `get_ordered_target_images()`, etc.). More verbose but readable and safe.
- **A proper query builder** — though this is likely overkill for the size of this codebase.

The current design gives you the worst of both worlds: it looks like an abstraction but isn't one.

---

### 10. `pipeline.py` is doing too many things

At 780 lines, `pipeline.py` handles: PVL parsing, archive streaming, image extraction, Hough circle detection (twice), histogram computation, normalization, quality detection, bad image flagging, and three different export functions. These are different concerns at different levels of abstraction. The fact that `normalize_saturn_image` was extracted to its own module (`normalization.py`) and `temporal_centering` got its own module shows this has already been recognized — it just hasn't been applied consistently.

A natural split:

| Module | Responsibility |
|---|---|
| `ingest.py` | Archive scanning, pass_1, pass_2, skip-check |
| `centering.py` | Hough circle stages 2.5 and 2.6 |
| `export.py` | Frame export (the one function that's actually used) |
| `pipeline.py` | Orchestration only — calls into the above |

---

### 11. Three export functions — two are dead code

`pipeline.py` contains three export functions:
1. `export_noncentered_nonnormalized_images_for_display`
2. `export_centered_nonnormalized_images_for_display`
3. `export_centered_normalized_images_for_display`

Only #3 is called from `tasks.py`. #1 and #2 are exploratory stages that evolved into #3 via copy-paste and were never removed. They occupy ~160 lines, are tested (#1 is tested in `test_pipeline_stages.py`), and serve as a maintenance trap — any refactor of the export logic would need to touch all three.

They also reveal the copy-paste: #3 contains the canvas expansion logic from #2 plus the normalization logic from #1, just combined. The combined version is correct; the component versions are dead weight.

---

### 12. Radius model parameters are hardcoded in the middle of a function

```python
# pipeline.py:510–513
A = 6032.80
t0_days = 81.48
B = 24.86
C = -6.59
baseline_date = datetime(1980, 8, 23, tzinfo=timezone.utc)
```

These constants were derived by running `analyze_radius.py` — a separate script that fits a curve to the data. But there's no connection between the script that fits the model and the function that uses it. If you re-fit the model with more data, you have to manually copy the new parameters into the function. Meanwhile, the quality baseline (a similar set of learned parameters) is persisted to the DB automatically. The radius model should be treated the same way — stored in the DB after fitting, read at runtime.

---

### 13. `normalize_saturn_image` returns an array that callers discard

`analyze_image_normalization` calls:
```python
_, black_point, white_point, n_saturn, n_bg = normalize_saturn_image(arr, cx, cy, r)
```

The normalized array is discarded. That's correct — we only want to store the parameters, not the pixel data. But then the export function re-implements the normalization inline rather than calling this function:

```python
# pipeline.py:366–368
scale_span = max(float(wp) - float(bp), 1e-6)
arr_adj = np.clip((arr.astype(float) - float(bp)) / scale_span, 0.0, 1.0) * 255.0
```

The normalization math is now in two places. Either `normalize_saturn_image` should have a companion `apply_normalization(arr, black_point, white_point)` function, or the export should call `normalize_saturn_image` and use the array it returns. Right now a change to the stretch math requires updating both.

---

### 14. Invoke `pre=` chains make isolated stage runs expensive

```python
@task(name="analyze-centering-revised", pre=[analyze_centering])
```

Running `invoke analyze-centering-revised` runs `init_db → ingest → analyze-flag-bad-images → analyze-centering` first. The resumability checks make most of these no-ops in practice, but they still add overhead and obscure what's actually happening. More importantly, if someone's debugging stage 2.6 and wants to test it against modified code, they can't just run `invoke analyze-centering-revised` in isolation — they get the whole chain. This is one place where a more explicit status check at the start of each stage is preferable to implicit chaining.

---

### 15. Stage 2.5 is a bootstrap artifact with no path to removal

The relationship between stage 2.5 and 2.6 is:
- Stage 2.5: unconstrained Hough → raw `saturn_center_x/y/radius`
- Stage 2.6: radius-model-constrained Hough → `revised_saturn_center_x/y/radius`
- The radius model parameters were fit using stage 2.5's results (via `analyze_radius.py`)
- But those parameters are now hardcoded, so stage 2.5 never needs to run again for the model

Stage 2.5 still runs because stage 2.6's filter (`FILTER_UNPROCESSED_REVISED_CENTERING`) checks `a.revised_saturn_center_x IS NULL`, which is set by stage 2.6 — but stage 2.6 is triggered by `dirty_centering_revised = 1`, which is set by stage 2.5. So: stage 2.5 runs → sets dirty flag → stage 2.6 re-runs for those images.

If stage 2.5 is the bootstrap (run once to fit the model, parameters hardcoded, model never re-fit), then stage 2.6's trigger should be independent of stage 2.5. Stage 2.6 should run on any image that has a pickle and no revised center. The current design forces stage 2.5 to run first, doing redundant Hough computation just to set a flag. This is worth clarifying in code with a comment, or eliminating.

---

### 16. The `should_skip_ingest` count check is O(n) for a binary question

```python
if any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")):
```

This fetches all rows matching the filter to check if any exist. `get_images` uses `fetchall()`, which materializes the entire result set. This should be:

```sql
SELECT 1 FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) 
WHERE ... LIMIT 1
```

Not a correctness problem, just unnecessary work when the DB has 14k+ rows.

---

## Testability Issues

### 17. Stage functions conflate orchestration and computation — neither is testable cleanly

`analyze_target_images_centering()` does: query DB → loop → load pickle → OpenCV math → write DB. To test "does the Hough circle detection work," you have to: mock `cache.get_images`, create a real pickle file, run the stage, and capture `cache.update_image_analysis_fields`. That's what `test_pipeline_stages.py` does, but it tests that the orchestration wires up correctly — it doesn't test whether the CV algorithm finds circles correctly.

The CV computation should be a pure function:

```python
def detect_saturn_center(arr: np.ndarray) -> tuple[float, float, float] | None:
    """Returns (cx, cy, r) or None."""
    ...
```

Then `analyze_target_images_centering()` becomes thin orchestration, and the actual algorithm can be tested against synthetic images with known circles.

The same applies to `analyze_target_images_centering_revised()` — the radius model prediction is also embedded inline and can't be independently tested.

---

### 18. `cache.DB_PATH` and `FILE_CACHE_DIR` are module globals

```python
# cache.py:5–6
DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")
```

`conftest.py` patches these with `monkeypatch.setattr`. This works but is fragile: any code that captures these paths at import time (e.g., `from voyager_flyby.cache import DB_PATH`) will get the un-patched value. Any module that does `import cache` and then uses `cache.DB_PATH` is fine. It's currently consistent, but this pattern requires discipline to maintain.

A better pattern is dependency injection — a `CacheConfig(db_path, file_cache_dir)` object passed to functions that need it. The tests would instantiate one pointing to a temp dir. The prod code would instantiate one pointing to the real paths.

---

### 19. The CV algorithms have no unit tests

There are no tests that verify:
- `normalize_saturn_image` produces a correctly stretched output for a known input
- `detect_flaws` correctly classifies a synthetic "bad" image (e.g., all-zeros flat frame)
- `build_soft_mask` produces a mask of the expected shape
- The radius model formula gives the right value for known dates

These would all be straightforward pure-function tests if the computation were separated from the orchestration.

---

### 20. Analysis notebooks have no tests and duplicate filter logic

`evaluate_centering.py` defines its own local `TARGET_FILTER_SQL` string instead of importing from `filters.py`. When the real filter in `filters.py` changes, the notebook's analysis becomes invalid without any warning. Since the notebooks are tools for understanding pipeline quality, they should use the same filter the pipeline uses — otherwise they're evaluating a different population than what was actually processed.

---

## Smaller Things Worth Fixing

**`extract_flat_fields` imports inside a loop:**
```python
# pipeline.py:40–41
import json
from voyager_flyby.cache import PVLJSONEncoder
```
These are inside the `elif isinstance(v, (list, tuple, set))` branch, which runs per-item on every PVL label. The imports are cached by Python after the first call, so it's not a real performance problem, but it's nonstandard and confusing.

**`pass_2_images` checks `len(wanted_images)` after the set is already built:**
`wanted_images` is a set comprehension over a list, and the break condition is `found_count >= len(wanted_images)`. For large archives with many wanted images, this is fine. But `wanted_images` uses `m.pickle_path IS NULL` as its filter, so the only images in this set are ones missing a pickle. The "resume" path inside the loop — where a pkl file exists but the DB wasn't updated — handles a crash recovery case. The code comment calling it an "optimization" is wrong.

**`get_field_any_case` uses a try/except for control flow:**
```python
try:
    ...
except Exception:
    pass
return None
```
This swallows all exceptions. If something unexpected fails inside this function, the caller gets `None` silently instead of a helpful error.

**Temporal stabilization writes `results_for_json` and a trajectory plot even when nothing was re-processed:**
If the function skips most images (already processed), the JSON and plot only represent the small subset that ran. The plot filename doesn't indicate this, so a stale plot from a previous run could be confusing.

---

## What's Actually Good

To balance the above:

- **`filters.py`** is the right architectural call. Centralizing all SQL WHERE clauses is exactly correct, and the named constants are readable.
- **`sync_schema`** is a pragmatic, non-destructive migration approach. For a project of this size with a single developer, this is better than Alembic.
- **`normalization.py` and `temporal_centering.py`** are well-factored — pure logic with clean signatures, no hidden dependencies. More of the pipeline should look like this.
- **The dirty flag cascade** is a good cache invalidation pattern. The concept is sound; the implementation just needs the bugs fixed.
- **`conftest.py` with `monkeypatch.setattr`** is the correct testing approach for the module-global paths. The test isolation is real even if the mechanism is fragile.
- **2-pass streaming design** is the right call. Holding 19 archives open simultaneously would be impractical; streaming one at a time is the only option.

---

## Suggested Priority Order

If I were ranking what to fix:

1. **Fix the broken analysis scripts** — `processed_images` table doesn't exist; these scripts are currently broken and misleading.
2. **Fix the temporal stabilization skip bug** — dirty re-runs silently don't happen.
3. **Delete the two dead export functions** — reduces maintenance surface immediately.
4. **Wire the quality pipeline into tasks.py** or delete it — right now it's code that looks maintained but isn't.
5. **Extract pure CV functions** from the stage orchestration — makes the hardest logic testable.
6. **Store the radius model in the DB** instead of hardcoding parameters in a function.
7. **Add export resumability** — check if a frame file already exists before re-generating it.
8. **Replace the magic number `14000`** with a derived check (e.g., all required archives present + all target images extracted).
9. **Eliminate `SELECT *`** in `get_images` — enumerate the columns explicitly to avoid silent collisions.
10. **Replace `get_images` with named query functions** — the generic interface is doing more harm than good.
