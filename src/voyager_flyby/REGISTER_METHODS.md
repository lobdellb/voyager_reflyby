# `register.py` — Methods and Dependencies

Frame-to-frame correlation measurement: pure numpy/PIL, no DB, no SPICE. Computes how far one frame's content sits from the previous frame's, in canvas pixels.

## Public Functions (called from stage or tests)

### `work_size(zoom_a, zoom_b) -> int`
Chooses the correlation array size for a frame pair based on the larger of their two zooms.
- **Returns**: `REGISTER_WORK_PX_LOW` (1024) if both ≤1.0, else `REGISTER_WORK_PX_HIGH` (2048).
- **Depends on**: `config.REGISTER_WORK_PX_LOW`, `config.REGISTER_WORK_PX_HIGH`
- **Called by**: `measure_chain_step()`, stages/register.py

### `measure_chain_step(prev_image, image, prev_zoom, zoom, prev_center, center, anchor=None) -> PairShift`
The main entry point: measures how far frame `image`'s content has shifted from `prev_image`, in canvas pixels.
- **Parameters**:
  - `prev_image`, `image`: NumPy arrays
  - `prev_zoom`, `zoom`: Zoom factors
  - `prev_center`, `center`: (row, col) tuples in source pixels, *corrected* not predicted
  - `anchor`: Optional (drow, dcol) in canvas px to nudge the selection toward CoG target
- **Returns**: `PairShift` namedtuple with `(drow, dcol, agreement, ok, reason, rank)`
- **Depends on**: `work_size()`, `working_patch()`, `prepare_working()`, `select_shift()`, `config.REGISTER_CANVAS_PER_WORK_PX`
- **Called by**: stages/register.py

### `drag_alpha(halflife_seconds, framerate) -> float`
Computes per-frame pull-toward-CoG strength from a half-life in seconds.
- **Returns**: A float in (0, 1) representing the fractional pull each frame.
- **Depends on**: No other functions
- **Called by**: stages/register.py (to compute drift control)

---

## Patch Preparation Pipeline

These functions extract, normalize, and prepare image patches for correlation.

### `working_patch(image, zoom, row, col, work) -> tuple[np.ndarray, np.ndarray]`
Extracts a patch at output scale (all frames resampled to common scale).
- **Returns**: (patch, soft_validity_mask) both work×work arrays
- **Details**:
  - Handles sub-pixel positioning via PIL's float `box` parameter
  - Marks exact zeros invalid (GEOMA barrel padding)
  - Adds soft edge taper to the validity mask
- **Depends on**: `_crop_at()`, `config.REGISTER_CANVAS_PER_WORK_PX`, PIL Image
- **Called by**: `measure_chain_step()`

### `_crop_at(image, r0, c0, size) -> tuple[np.ndarray, np.ndarray]`
Helper: extracts a size×size crop with top-left at (r0, c0), padding with invalid.
- **Returns**: (patch, validity_mask) marking out-of-bounds regions as False
- **Depends on**: NumPy only
- **Called by**: `working_patch()`

### `prepare_working(patch, valid) -> np.ndarray`
Normalizes and apodizes a working-scale patch for correlation.
- **Algorithm**:
  1. Subtracts median brightness
  2. Divides by robust scale (MAD × 1.4826)
  3. Rejects dropouts (pixel values below -`REGISTER_DROPOUT_SIGMA` deviations)
  4. Feathers the validity mask to taper the boundary
- **Returns**: Normalized patch (zeros where invalid)
- **Depends on**: `_feather()`, `config.REGISTER_MIN_VALID_FRACTION`, `config.REGISTER_DROPOUT_SIGMA`
- **Called by**: `measure_chain_step()`

### `_feather(mask) -> np.ndarray`
Helper: smoothly tapers a binary validity mask via downsampling and resampling.
- **Returns**: Soft mask (0..1) with smooth edges
- **Depends on**: `_boxblur()`, PIL Image
- **Called by**: `prepare_working()`

### `_boxblur(a, k) -> np.ndarray`
Helper: box blur with kernel width k.
- **Depends on**: NumPy only
- **Called by**: `_feather()`

---

## Correlation and Peak Detection

### `correlation_surface(a, b, gamma=None) -> np.ndarray`
Computes the phase-correlation surface of two prepared patches, origin at centre.
- **Algorithm**: FFT-based with configurable whitening:
  - `R = A * conj(B)` (cross-power spectrum)
  - Raised to power `(gamma - 1)` to interpolate between phase-only (0.0) and amplitude-weighted (1.0)
- **Returns**: 2D array of correlation values
- **Depends on**: `config.REGISTER_WHITENING_GAMMA`
- **Called by**: `candidate_peaks()`

### `candidate_peaks(surface, count, separation) -> list[tuple[float, float]]`
Finds the `count` strongest separated peaks in a correlation surface, sub-pixel refined.
- **Algorithm**:
  1. Find global maximum
  2. Sub-pixel refine it with parabolic fit
  3. Blank a separation-wide box around it to suppress shoulders
  4. Repeat for `count` peaks
- **Returns**: List of (drow, dcol) shifts in work pixels
- **Depends on**: `_subpixel()`, NumPy
- **Called by**: `select_shift()`

### `_subpixel(surface, r, c) -> tuple[float, float]`
Helper: parabolic refinement about an integer peak to sub-pixel accuracy.
- **Returns**: (dr, dc) fractional offsets, clipped to ±1
- **Depends on**: NumPy only
- **Called by**: `candidate_peaks()`

---

## Agreement and Selection

### `agreement(a, b, drow, dcol) -> float`
Correlation coefficient between patches after shifting b onto a.
- **Algorithm**:
  1. Roll b by (drow, dcol)
  2. Compute Pearson correlation on inner region (excluding border artifacts)
  3. Return value in (-1, 1); invalid shifts return 0.0
- **Key detail**: **Roll is by +drow, not -drow** — corrects sign error from prior turns
- **Returns**: Correlation coefficient (confidence metric)
- **Depends on**: NumPy only
- **Called by**: `select_shift()` (twice: downsampled then full-res)

### `select_shift(a, b, anchor=None) -> PairShift`
Searches the whole correlation surface, scores all candidate peaks, returns the best.
- **Algorithm**:
  1. Compute correlation surface
  2. Extract candidate peaks
  3. Score each on downsampled copies (fast)
  4. Apply anchor prior if given (soft bonus for peaks near the CoG target)
  5. Re-score winner at full resolution for the record
- **Returns**: `PairShift(drow, dcol, agreement, ok, reason, rank)`
  - `ok = agreement >= REGISTER_MIN_AGREEMENT`
  - `rank` = which candidate peak won (0 = global max)
- **Depends on**: `correlation_surface()`, `candidate_peaks()`, `agreement()`, `_downsample()`, `config.REGISTER_CANDIDATE_PEAKS`, `config.REGISTER_PEAK_SEPARATION_PX`, `config.REGISTER_AGREEMENT_DOWNSAMPLE`, `config.REGISTER_ANCHOR_PRIOR_WEIGHT`, `config.REGISTER_ANCHOR_PRIOR_SIGMA`, `config.REGISTER_MIN_AGREEMENT`
- **Called by**: `measure_chain_step()`

### `_downsample(a, k) -> np.ndarray`
Helper: downsamples array by factor k (integer stride + reshape).
- **Depends on**: NumPy only
- **Called by**: `select_shift()`

---

## Data Structure

### `PairShift` (NamedTuple)
```python
PairShift(drow, dcol, agreement, ok, reason, rank)
```
- `drow, dcol`: Measured shift in canvas pixels
- `agreement`: Correlation coefficient at that shift (confidence)
- `ok`: Boolean; True if `agreement >= REGISTER_MIN_AGREEMENT`
- `reason`: String explaining failure (or empty if ok)
- `rank`: Which candidate peak won (0 = global maximum)

---

## Call Hierarchy

```
measure_chain_step()
├── work_size()
├── working_patch()  [×2: prev and current frame]
│   └── _crop_at()
├── prepare_working()  [×2]
│   └── _feather()
│       └── _boxblur()
└── select_shift()
    ├── correlation_surface()
    ├── candidate_peaks()
    │   └── _subpixel()
    ├── _downsample()  [×2]
    ├── agreement()  [×N candidates on downsampled, ×1 on full-res]
    └── (returns PairShift)
```

Stages/register.py calls:
- `measure_chain_step()` for each frame pair
- `work_size()` to pick array dimensions
- `drag_alpha()` to compute CoG-pull strength
