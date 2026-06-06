# Temporal Centering: Phase Correlation + Dijkstra Integration

An alternative temporal stabilization approach to the ZNCC pairwise-offset method.
This approach is currently implemented in the pipeline (`inv temporal-centering`).

## Core Idea

Rather than storing raw pairwise offsets for later inspection, this approach
integrates them immediately into a refined per-frame center estimate and exports
stabilized images in one pass.

## Algorithm

### 1. Anchor selection

Choose the frame with the highest `cog_std` as the anchor. This frame is assumed
to have a correct COG estimate (residual = 0). All other residuals are expressed
relative to it.

### 2. Pairwise phase correlation

For each pair `(i, i+k)` with `k ∈ [1, TEMPORAL_WINDOW_SIZE]`:

1. Load both pickles and extract a `TEMPORAL_CROP_PX × TEMPORAL_CROP_PX` crop
   centred on each frame's `(cog_x, cog_y)`.
2. Shift the crop by its 1st-percentile pixel value (same background removal as
   the COG stage), then normalise to `[0, 1]`.
3. Apply a 2-D Hanning window to suppress edge ringing in the FFT.
4. Call `cv2.phaseCorrelate(crop_i, crop_j)` → `((dx, dy), score)`.

Accept the pair only if `score ≥ TEMPORAL_MIN_SCORE` and
`|(dx, dy)| ≤ TEMPORAL_MAX_SHIFT_PX`; discard otherwise.

**Sign convention:** `phaseCorrelate(crop_i, crop_j) = (dx, dy)` means
`crop_j`'s content is shifted `(dx, dy)` pixels relative to `crop_i`'s content,
so `residual[j] = residual[i] + (dx, dy)`.

### 3. Dijkstra integration

Treat frames as nodes and accepted pairs as weighted edges (weight = score).
Starting from the anchor, a max-score-first priority queue propagates residuals
outward in both directions:

- **Forward** `i → j`: `residual[j] = residual[i] + (dx, dy)`
- **Backward** `j → i`: `residual[i] = residual[j] − (dx, dy)`

Frames unreachable through accepted edges (gaps) have their residuals filled by
linear interpolation between the nearest resolved neighbours.

### 4. Refined center

```
temporal_center[i] = cog[i] + residual[i]
```

Adding the residual shifts the COG toward Saturn's true position.

### 5. Export

`export_temporal_centered_images()` writes to `data/cache/temporal_centered_images/`
with the same padding, percentile normalisation, and frame-number + date annotation
as the COG export. Centering priority: temporal → COG → image centre.

## Advantages over ZNCC exhaustive search

- **Speed.** Phase correlation is FFT-based — O(n log n) per pair vs. O(search_window²)
  for exhaustive ZNCC search over a large window.
- **Immediate output.** Produces stabilized images in one pass without a separate
  inspection step.

## Disadvantages / risks

- **Commits before inspecting.** Integrating before seeing the raw offsets makes
  it harder to diagnose bad pairs.
- **Error propagation.** Gaps in accepted pairs are filled by interpolation; long
  runs of rejected pairs can accumulate residual error.
- **Greedy integration.** The Dijkstra traversal is a greedy best-first approach.
  For `TEMPORAL_WINDOW_SIZE > 1`, a weighted least-squares solve over the full
  constraint graph would give a globally optimal solution (requires
  `scipy.sparse.linalg.lsqr`).

## Configuration

| Parameter | Default | Meaning |
|---|---|---|
| `TEMPORAL_CROP_PX` | 600 | Crop size centred on COG for phase correlation |
| `TEMPORAL_MIN_SCORE` | 0.05 | Minimum phase-correlation response to accept a pair |
| `TEMPORAL_MAX_SHIFT_PX` | 200 | Maximum shift magnitude (px) to accept |
| `TEMPORAL_WINDOW_SIZE` | 1 | Frames ahead each frame is correlated against |
