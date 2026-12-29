# Turn 7 Plan: De-rotation

Implementation plan for `turns/7/build.md`.

One new stored column, one replaced rendering primitive, one new recipe. The
substance is the affine transform — everything else is wiring.


## 0. Pre-check, before writing any code

**Does the 1.5° roll accuracy hold outside the subset it was measured on?**
(`build.md` §8.1.) The whole turn rests on it, and the measurement so far covers
194 frames chosen for measurability.

Widen it: wide-angle as well as narrow, the full range of Saturn sizes, both
fresh and stale pointing, and ring openings outside 6–30°. Report accuracy
bucketed by camera, by Saturn size and by pointing freshness — the expectation is
that stale-pointing frames are bad (which the degraded-window rule already
handles) and that the rest hold.

**If it does not hold**, stop and reconsider — de-rotating by a wrong angle is
worse than not de-rotating, because it converts a slow drift into noise.


## 1. Decisions taken (gaps resolved here)

- **`place_on_canvas(image, zoom, rotation, center, canvas)` replaces
  `crop_resize`.** A single `Image.transform(AFFINE)` doing crop, scale and
  rotate in one resampling pass. The current two-step becomes one, so the
  unrotated case gets slightly *better* quality, not worse.
- **The affine is specified by its inverse**, as PIL requires: for each output
  pixel it names the source pixel to sample. Deriving it forwards and inverting
  by hand is where sign errors live, so it is built from an explicit 2×2 rotation
  matrix and verified by marked-pixel tests rather than by reading the algebra.
- **Crop reach grows by √2** — a rotated output square covers a larger source
  region. Cheap; the crop is only an optimisation.
- **`rotation_deg` is stored, not derived at render time.** It is trivially
  derivable *today* (`90 − pole_pos_angle_deg`), but smoothing is a time-series
  computation over neighbouring frames, and storing the column now means that
  becomes a stage change rather than a renderer change.
- **Rotation is zero where `centering = 'source'`.** One rule, already computed:
  untrusted pointing gets neither centring nor rotation.


## 2. `config.py`

```python
SCALE_ROTATE = True                 # de-rotation on/off, for A/B
SCALE_POLE_TARGET_PA_DEG = 90.0     # pole points up; rings therefore level
```

No new resample filter setting — the affine uses `SCALE_RESAMPLE_FILTER`.


## 3. `scale_schedule.py`

```python
def rotation_for(pole_pos_angle_deg, centering) -> float
    """90 - pole_pos_angle, or 0.0 when centring is 'source' / angle is None."""
```

Pure, no DB. Tested with no fixtures like the rest of the module.


## 4. Stage `saturn_centered_scaled`

Schema gains one column:

```sql
rotation_deg REAL     -- applied about the centre point; 0 = none
```

`compute_row` fills it via `rotation_for(...)`. Schema change means dropping the
table and re-running (~40 s), per the no-migrations rule. Summary gains the
rotation range and a count of zero-rotation rows.


## 5. `export.py`

Replace `crop_resize` with:

```python
def place_on_canvas(image, zoom, rotation_deg, center_row, center_col,
                    canvas=None, filter_name=None) -> np.ndarray
```

Returns the finished canvas directly — no separate paste — because the affine
already maps source to canvas coordinates.

Construction, kept explicit so it can be reasoned about:

```
forward:  canvas = C + z·R·(source − center)      R = rotation by θ, row axis flipped
inverse:  source = center + (1/z)·R⁻¹·(canvas − C)
```

PIL's AFFINE wants the inverse as `(a, b, c, d, e, f)` with
`src_x = a·X + b·Y + c`, `src_y = d·X + e·Y + f`.

`paste_on_canvas` stays for the `zoom == 1, rotation == 0` fast path used by
`basic` and `saturn_centered`, which must remain byte-identical.

New recipe `_place_saturn_stabilized` returns `(zoom, centre, rotation)`; the
placement contract widens from `(zoom, offset)` to carry rotation. `basic` and
`saturn_centered` return rotation 0.


## 6. Tests

**`tests/test_scale_schedule.py`** — no fixtures:
- `rotation_for` returns `90 − pa`, wrapped to (−180, 180].
- Returns 0 for `centering='source'` and for a missing angle.

**`tests/test_export.py`** — no kernels, no DB:
- **The centre point lands on the canvas centre** for rotations
  {0, 30, 90, 180, 270} × zooms {0.66, 1, 5}. This is the bug that would break
  centring, and it is the same class that bit in turn 6.
- **A marked pixel directly "north" of the centre in the source lands directly
  north on the canvas** after de-rotation — catches sign and row-flip errors,
  which reading the algebra will not.
- **`rotation = 0` reproduces the old crop-then-resize output** to within
  interpolation tolerance, so `saturn_centered_scaled` is provably unchanged.
- A 180° rotation is the 180° rotation of the 0° output.
- Off-frame centre still yields a black canvas rather than an exception.

**`tests/test_saturn_centered_scaled.py`** — integration:
- `rotation_deg` present for all rows; exactly zero where `centering='source'`.
- `rotation_deg + pole_pos_angle_deg == 90` (mod 360) elsewhere.

**End-to-end check, the one that actually matters:** render a handful of frames
through `saturn_stabilized`, measure the ring angle in the *output* pixels, and
assert it is level. That tests the whole chain rather than the arithmetic —
precisely the verification that was missing in turn 6.


## 7. Order of work

1. **Pre-check §0.** Stop if the roll accuracy does not hold.
2. `config`, `rotation_for`, unit tests.
3. Stage column; drop, re-run, check the summary.
4. `place_on_canvas` + its tests, especially the marked-pixel ones. Confirm
   `basic` / `saturn_centered` are byte-identical and
   `saturn_centered_scaled` matches to interpolation tolerance.
5. Recipe wiring.
6. **Slice render** over a period with lots of roll, then measure ring angle in
   the output. Look at it.
7. Full render.
8. `SPEC.md`, `KNOWN_ISSUES.md`, `inv test`, `inv lint`.


## 8. Risks

- **Sign / row-flip error in the affine** — the highest risk, and it would look
  plausible (a stabilised-but-wrong orientation). Covered by the marked-pixel
  test and by measuring the ring angle in rendered output, not just asserting
  the arithmetic.
- **Breaking centring at non-zero rotation.** Directly tested across the zoom
  and rotation grid.
- **Silent regression of the unrotated recipes** when `crop_resize` is replaced.
  Covered by the byte-identity check.
- **Render cost.** One affine should be no worse than the current crop+resize,
  but the √2 crop growth means more source pixels. Measured on the slice.
- **Stale-pointing frames** get rotation 0 while their neighbours get de-rotated,
  so the degraded-window edges now step in rotation as well as centring. Expected;
  judged on the slice.
