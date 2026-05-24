# Refactor Plan — Part 2: Close the Centering–Contrast Feedback Loop

The current pipeline has three gaps that prevent centering and contrast from reinforcing each
other:

1. **Temporal stabilization ignores the calibrated normalization params.** `preprocess_crop`
   applies its own per-crop median/robust-range normalization instead of using the
   `norm_black_point`/`norm_white_point` already computed by stage 2.8. This means phase
   correlation operates on images that look different from the final video output. When contrast
   varies frame-to-frame (e.g., due to AGC), the rolling buffer becomes a less reliable reference.

2. **Better temporal centers don't feed back into normalization.** Stage 2.8 computes
   `norm_black_point`/`norm_white_point` using the Hough-detected `revised_saturn_center_x/y`.
   Temporal stabilization then produces a better center (`temporal_center_x/y`), but that center
   is never used to recompute normalization. The export uses the better position but the
   contrast parameters computed from the worse, Hough-only center.

3. **The export combines two independently computed quantities.** For most frames this mismatch
   is small, but it is largest exactly for the hard frames — crescent views, damaged images —
   where accurate contrast matters most.

**What this plan adds:**
- New schema columns `temporal_norm_black_point`, `temporal_norm_white_point`, and
  `dirty_temporal_normalization` in `image_analysis`
- `preprocess_crop` uses the calibrated pipeline contrast when available, falls back to
  per-crop normalization otherwise
- A new `dirty_temporal_normalization` flag set by temporal stabilization to queue stage 2.9
- A new `analyze_image_normalization_temporal()` function (stage 2.9) that recomputes
  normalization using the temporal center
- Export updated to prefer the temporal normalization params when available
- A new invoke task `analyze-temporal-normalization` wired into the pipeline

Each stage is independent and can be executed separately. Run `uv run pytest tests/` after
each stage to verify nothing is broken.

---

## Stage A: Add schema columns for temporal normalization

**File:** `src/voyager_flyby/schema.py`

Find the last five entries of `IMAGE_ANALYSIS_COLUMNS` (approximately lines 98–103):

```python
    "dirty_centering": "INTEGER DEFAULT 0",
    "dirty_centering_revised": "INTEGER DEFAULT 0",
    "dirty_histograms": "INTEGER DEFAULT 0",
    "dirty_normalization": "INTEGER DEFAULT 0",
    "dirty_temporal_stabilization": "INTEGER DEFAULT 0"
}
```

Replace with:

```python
    "dirty_centering": "INTEGER DEFAULT 0",
    "dirty_centering_revised": "INTEGER DEFAULT 0",
    "dirty_histograms": "INTEGER DEFAULT 0",
    "dirty_normalization": "INTEGER DEFAULT 0",
    "dirty_temporal_stabilization": "INTEGER DEFAULT 0",
    "temporal_norm_black_point": "REAL",
    "temporal_norm_white_point": "REAL",
    "dirty_temporal_normalization": "INTEGER DEFAULT 0"
}
```

`sync_schema` is additive-only, so running `cache.init_cache()` after this change will
`ALTER TABLE` to add the three new columns to any existing database without data loss.

No other changes needed in this file.

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage B: Add `FILTER_UNPROCESSED_TEMPORAL_NORMALIZATION` to `filters.py`

**File:** `src/voyager_flyby/filters.py`

Append a new constant after `FILTER_TEMPORAL_CENTERING` (after line 47):

```python
# Temporal-center normalization: images where temporal stabilization accepted a result
# but temporal_norm_black_point has not yet been computed (or is marked dirty).
# Uses revised_saturn_radius because temporal stabilization refines position only, not radius.
FILTER_UNPROCESSED_TEMPORAL_NORMALIZATION = (
    f"{VALID_IMAGE_WITH_PICKLE_SQL}"
    f" AND a.temporal_accepted = 1"
    f" AND a.revised_saturn_radius IS NOT NULL AND a.revised_saturn_radius > 0"
    f" AND (a.temporal_norm_black_point IS NULL OR a.dirty_temporal_normalization = 1)"
)
```

No other changes needed in this file.

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage C: Add new columns to `_DEFAULT_SELECT` in `cache.py`

**File:** `src/voyager_flyby/cache.py`

Find the end of `_DEFAULT_SELECT` (approximately lines 50–55):

```python
    a.dirty_temporal_stabilization,
    a.quality_label,
    a.quality_reasons
"""
```

Replace with:

```python
    a.dirty_temporal_stabilization,
    a.temporal_norm_black_point,
    a.temporal_norm_white_point,
    a.dirty_temporal_normalization,
    a.quality_label,
    a.quality_reasons
"""
```

This makes all three new columns available to every `get_images` caller that uses the default
select — including the temporal stabilization stage and the export stage — without any
per-caller changes.

No other changes needed in this file for this stage.

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage D: Modify `preprocess_crop` to use calibrated stretch

**File:** `src/voyager_flyby/temporal_centering.py`

This stage has four steps. Complete all four before verifying.

**Step 1:** Replace the entire `preprocess_crop` function (approximately lines 68–89) with:

```python
def preprocess_crop(crop, mask, black_point=None, white_point=None):
    """
    Prepares a crop for phase correlation.
    If black_point and white_point are valid, applies the pipeline's calibrated linear stretch.
    Otherwise falls back to per-crop median/robust-range normalization.
    """
    crop_f = crop.astype(np.float32)

    use_calibrated = (
        black_point is not None and white_point is not None
        and white_point > black_point
        and black_point >= 0
    )

    if use_calibrated:
        scale = max(float(white_point) - float(black_point), 1e-6)
        crop_f = np.clip((crop_f - float(black_point)) / scale, 0.0, 1.0)
    else:
        valid_pixels = crop_f[mask > 0]
        if len(valid_pixels) > 0:
            median_val = np.median(valid_pixels)
            p5, p95 = np.percentile(valid_pixels, (5, 95))
            scale = max(p95 - p5, 1.0)
        else:
            median_val = 0.0
            scale = 1.0
        crop_f = (crop_f - median_val) / scale

    crop_f = crop_f * mask
    return crop_f
```

**Step 2:** In `run_temporal_stabilization_stage`, add two lines immediately after
`r = row['revised_saturn_radius']` (approximately line 121):

```python
        r = row['revised_saturn_radius']
        bp = row['norm_black_point']
        wp = row['norm_white_point']
```

**Step 3:** Pass `bp` and `wp` to the first `preprocess_crop` call (approximately line 139).
Find:

```python
        prep_raw_crop = preprocess_crop(raw_crop, mask)
```

Replace with:

```python
        prep_raw_crop = preprocess_crop(raw_crop, mask, black_point=bp, white_point=wp)
```

**Step 4:** Pass `bp` and `wp` to the second `preprocess_crop` call inside the
`if accepted:` block (approximately line 187). Find:

```python
            stabilized_prep = preprocess_crop(stabilized_crop, mask)
```

Replace with:

```python
            stabilized_prep = preprocess_crop(stabilized_crop, mask, black_point=bp, white_point=wp)
```

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage E: Update dirty flag cascade in `run_temporal_stabilization_stage`

**File:** `src/voyager_flyby/temporal_centering.py`

Find the `update_image_analysis_fields` call (approximately lines 181–183):

```python
        cache.update_image_analysis_fields(
            img_member, temporal_center_x=refined_cx, temporal_center_y=refined_cy, temporal_dx=applied_dx, temporal_dy=applied_dy, temporal_score=float(score), temporal_accepted=int(accepted), dirty_temporal_stabilization=0
        )
```

Replace with:

```python
        cache.update_image_analysis_fields(
            img_member,
            temporal_center_x=refined_cx,
            temporal_center_y=refined_cy,
            temporal_dx=applied_dx,
            temporal_dy=applied_dy,
            temporal_score=float(score),
            temporal_accepted=int(accepted),
            dirty_temporal_stabilization=0,
            dirty_temporal_normalization=1 if accepted else 0,
        )
```

When temporal stabilization accepts a frame, `dirty_temporal_normalization=1` queues it for
stage 2.9. Rejected frames get `0` — the center was not improved, so there is nothing to
recompute.

No other changes needed in this file.

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage F: Add `analyze_image_normalization_temporal()` to `pipeline.py`

**File:** `src/voyager_flyby/pipeline.py`

Insert a new function immediately after `analyze_image_normalization` (after line 556):

```python
def analyze_image_normalization_temporal():
    """
    Stage 2.9: Recompute normalization parameters using the temporally-stabilized center.

    Stage 2.8 computed norm_black_point/norm_white_point from the Hough-detected revised
    center. This stage re-runs the same normalization logic using temporal_center_x/y for
    frames where temporal stabilization accepted a result, storing the improved params in
    temporal_norm_black_point/temporal_norm_white_point. The export stage prefers these
    when available. The radius used is revised_saturn_radius — temporal stabilization
    refines position only, not radius.
    """
    records = cache.get_images(filters.FILTER_UNPROCESSED_TEMPORAL_NORMALIZATION)
    if not records:
        print("No images to recompute temporal normalization for.")
        return

    print(f"\n[Stage 2.9] Recomputing normalization for {len(records)} temporally-stabilized images...")

    from voyager_flyby.normalization import normalize_saturn_image

    for row in tqdm(records, desc="Temporal Normalization"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue

        cx = row['temporal_center_x']
        cy = row['temporal_center_y']
        r = row['revised_saturn_radius']

        if cx is None or cy is None or r is None or r <= 0:
            cache.update_image_analysis_fields(
                row['img_member'],
                temporal_norm_black_point=-1.0,
                temporal_norm_white_point=-1.0,
                dirty_temporal_normalization=0,
            )
            continue

        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)

        _, black_point, white_point, _, _ = normalize_saturn_image(arr, cx, cy, r)

        if black_point is None or white_point is None:
            cache.update_image_analysis_fields(
                row['img_member'],
                temporal_norm_black_point=-1.0,
                temporal_norm_white_point=-1.0,
                dirty_temporal_normalization=0,
            )
        else:
            cache.update_image_analysis_fields(
                row['img_member'],
                temporal_norm_black_point=black_point,
                temporal_norm_white_point=white_point,
                dirty_temporal_normalization=0,
            )
```

No other changes needed in this file for this stage.

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage G: Update export to prefer temporal normalization params

**File:** `src/voyager_flyby/pipeline.py`

Inside `export_centered_normalized_images_for_display`, find the block that reads
normalization parameters (approximately lines 253–255):

```python
        # Get normalization parameters
        bp = row['norm_black_point'] if 'norm_black_point' in row.keys() else None
        wp = row['norm_white_point'] if 'norm_white_point' in row.keys() else None
```

Replace with:

```python
        # Get normalization parameters — prefer temporal-center-based values when available
        bp = row['norm_black_point'] if 'norm_black_point' in row.keys() else None
        wp = row['norm_white_point'] if 'norm_white_point' in row.keys() else None

        tnbp = row['temporal_norm_black_point'] if 'temporal_norm_black_point' in row.keys() else None
        tnwp = row['temporal_norm_white_point'] if 'temporal_norm_white_point' in row.keys() else None
        if tnbp is not None and tnbp >= 0 and tnwp is not None and tnwp >= 0:
            bp = tnbp
            wp = tnwp
```

The existing `if bp is not None and wp is not None and bp >= 0 and wp >= 0:` check that
follows this block remains unchanged. No other changes in this function.

### Verification
Run `uv run pytest tests/` — all tests should pass.

---

## Stage H: Wire into `tasks.py` and `mark_stage_dirty`

This stage touches two files. Complete both changes before verifying.

### `src/voyager_flyby/tasks.py`

**Step 1:** Add a new task immediately after `analyze_temporal_stabilization` (after line 66):

```python
@task(name="analyze-temporal-normalization", pre=[analyze_temporal_stabilization])
def analyze_temporal_normalization(c):
    """Recompute normalization parameters using temporally-stabilized centers (stage 2.9)."""
    from voyager_flyby import pipeline
    pipeline.analyze_image_normalization_temporal()
```

**Step 2:** Update `analyze_all` to include the new task. Find (approximately line 68):

```python
@task(name="analyze-all", pre=[analyze_histograms, analyze_normalization, analyze_temporal_stabilization])
def analyze_all(c):
```

Replace with:

```python
@task(name="analyze-all", pre=[analyze_histograms, analyze_normalization, analyze_temporal_stabilization, analyze_temporal_normalization])
def analyze_all(c):
```

### `src/voyager_flyby/cache.py`

In `mark_stage_dirty`, find `stage_to_column` (approximately lines 249–255):

```python
    stage_to_column = {
        "analyze-centering": "dirty_centering",
        "analyze-centering-revised": "dirty_centering_revised",
        "analyze-histograms": "dirty_histograms",
        "analyze-normalization": "dirty_normalization",
        "analyze-temporal-stabilization": "dirty_temporal_stabilization",
    }
```

Replace with:

```python
    stage_to_column = {
        "analyze-centering": "dirty_centering",
        "analyze-centering-revised": "dirty_centering_revised",
        "analyze-histograms": "dirty_histograms",
        "analyze-normalization": "dirty_normalization",
        "analyze-temporal-stabilization": "dirty_temporal_stabilization",
        "analyze-temporal-normalization": "dirty_temporal_normalization",
    }
```

### Verification

1. Run `uv run pytest tests/` — all existing tests should pass.
2. Run `uv run inv --list` and confirm `analyze-temporal-normalization` appears in the output.

---

## Full verification after all stages complete

1. Run `uv run inv init-db` to apply the schema migration to any existing database (adds the
   three new columns via `ALTER TABLE`).
2. Run `uv run inv analyze-temporal-normalization` to populate `temporal_norm_black_point`/
   `temporal_norm_white_point` for all images that already have accepted temporal centers.
3. The next export will automatically use the improved normalization params. Because the export
   is resumable, delete existing frame files (or a targeted subset) before re-running if you
   want to regenerate previously-exported frames with the corrected contrast.
