# Temporal Offset Estimation

## Problem

After COG centering, most frames have Saturn near the center of the padded output image. A minority of frames have unreliable COG estimates — the intensity-weighted centroid drifts away from Saturn because the total signal is weak or noise-dominated (small or faint Saturn, dark frames, image artifacts). In the output video these appear as sudden jumps.

## Key Physical Observations

- **Saturn is always the brightest object.** `cog_std` (the weighted RMS spread of pixel intensity around the centroid) is a reliable confidence proxy: high `cog_std` → clearly-localized Saturn; low `cog_std` → diffuse or absent signal.
- **Saturn's appearance changes slowly.** Consecutive frames look similar enough for cross-correlation to give a reliable shift estimate between them.
- **Camera pointing can jump by any amount between frames.** The COG trajectory is not smooth. We can only use cross-correlation to measure *relative* offsets between adjacent frames, not fit an absolute trajectory model.

## Algorithm

### Stage input
All valid (not flagged-bad) frames with a non-sentinel COG estimate (`cog_x IS NOT NULL`).

### Step 1 — For each consecutive pair (N, N+k), k ∈ [1, TEMPORAL_WINDOW_SIZE]:

1. Load frame N's pickle; subtract `arr.min()` to make all values non-negative.
2. Extract a template ROI of size `(2×HALF_HEIGHT) × (2×HALF_WIDTH)` pixels centred on frame N's `(cog_x, cog_y)`.
3. Load frame N+k's pickle; same min-subtraction.
4. Extract a search image centred on frame N+k's `(cog_x, cog_y)`, padded by `SEARCH_RADIUS_X` and `SEARCH_RADIUS_Y` pixels beyond the template footprint on each side.
5. Run `cv2.matchTemplate(search_img, template, cv2.TM_CCOEFF_NORMED)`.
6. Find the best match location `(rx_best, ry_best)` via `cv2.minMaxLoc`.
7. Compute the shift:
   ```
   dx = actual_search_radius_x - rx_best
   dy = actual_search_radius_y - ry_best
   ```
   where `actual_search_radius_*` accounts for any edge-clamping of the search window.  A positive `dx` means Saturn in frame N+k is to the left of where its COG says it should be.

8. Find the second-best score by masking a 5-pixel neighbourhood around the best match and re-running `minMaxLoc`.
9. Record whether the best match landed on the boundary of the result map (`is_best_on_boundary`).

### Step 2 — Store measurements

Each pair's results are written to the `temporal_offsets` table:

| Column | Meaning |
|---|---|
| `pair_id` | `"<frame_n_id>::<frame_n1_id>"` — uniquely identifies the pair |
| `frame_n_id` | `img_member` of frame N |
| `frame_n1_id` | `img_member` of frame N+k |
| `dx`, `dy` | Measured shift (pixels) |
| `zncc_score` | Best ZNCC response (TM_CCOEFF_NORMED peak) |
| `second_best_score` | Best response after masking the primary peak |
| `score_gap` | `zncc_score − second_best_score` (discrimination quality) |
| `is_best_on_boundary` | 1 if match is at result-map edge (suspect) |
| `search_radius_x/y` | Parameters used, for reproducibility |
| `roi_x_min/max`, `roi_y_min/max` | Template crop bounds in frame N |

**This stage is measurement-only.** No integration, no output images. The raw offsets are inspected in a diagnostic notebook before any downstream use.

## Configuration (`config.py`)

| Parameter | Default | Meaning |
|---|---|---|
| `TEMPORAL_MATCH_ROI_HALF_WIDTH` | 400 | Half-width of the template ROI centred on frame N's COG |
| `TEMPORAL_MATCH_ROI_HALF_HEIGHT` | 400 | Half-height of the template ROI |
| `TEMPORAL_MATCH_SEARCH_RADIUS_X` | 50 | Search extension beyond template in X |
| `TEMPORAL_MATCH_SEARCH_RADIUS_Y` | 50 | Search extension beyond template in Y |
| `TEMPORAL_ZNCC_EPSILON` | 1e-8 | Denominator guard (available for manual ZNCC if needed) |
| `TEMPORAL_WINDOW_SIZE` | 1 | Frames ahead each frame is correlated against |

## Database Table (`temporal_offsets`)

Created automatically by `sync_schema`. Supports resumable runs — pairs already in the table are skipped.

## Invoke Commands

```bash
inv temporal-centering    # run ZNCC measurement pass (resumable)
inv mark-dirty --stage cog-centering   # re-run COG if needed first
```

## Limitations

- Pairs where both frames are low-confidence may produce spurious matches; `score_gap` and `is_best_on_boundary` flags help identify these in the diagnostic notebook.
- The template must fit within the image bounds; edge frames may have smaller effective ROIs.
- This stage stores raw measurements only — integration into corrected centers is a separate, later step once the offset distribution has been inspected.

## Qualitative Evaluation of Objective Functions

Based on the temporal stabilization visual outputs and diagnostic evaluations, the objective functions are classified as follows:

### Good / Recommended
* **`zscore_intensity`** — 🥇 **[Best]** Produces the smoothest and most stable visual alignment sequence.
* **`signed_gradient`** — Strong performance, highly distinct correlation peaks for edge alignment.
* **`gradient_magnitude`** — Good edge alignment characteristics.
* **`soft_threshold_mask`** — Stable performance.

### Bad
* **`softmax_objectness`** — ❌ Sucked pretty bad; produces highly unstable offsets and jumpy video transitions.

