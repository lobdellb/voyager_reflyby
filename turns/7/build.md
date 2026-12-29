# Turn 7 — De-rotation

<!--
Delta for this turn. System description lives in /SPEC.md; issue catalog in
/KNOWN_ISSUES.md. Options and measurements in turns/7/options.md.
-->

## 1. Goal

Cancel the frame-to-frame rotation of Saturn about the camera→Saturn axis, using
the roll already stored in the database, so the scene stops spinning.

Done means: a new recipe `saturn_stabilized` renders the flyby with Saturn's pole
held upright — hence the rings level — and the per-frame rotation is recorded
alongside the existing zoom and centre.

This turn applies a rotation we already know. It does **not** detect anything.


## 2. Why now

Watching the turn-6 video, rotation is a visible distraction. Measured on the
rendered frame sequence:

| | |
|---|---|
| p95 / p99 roll change between adjacent frames | **2.8° / 7.0°** |
| transitions > 5° | **198** — about one every 1.6 s of video |
| transitions > 10° | 69 |
| largest single step before Nov 10 | 15.7° |
| largest single step overall | 171.8° |

Turn 6 showed that correcting *translation* made almost no perceptible
difference, which is indirect evidence that rotation is the larger term. This
turn settles that by removing it.

Critically, **no detection is needed**: `spice_geometry.pole_pos_angle_deg` is
derived from the C-matrix, which carries camera twist, and matches the ring angle
measured in the pixels to a **median of 1.5°** (p90 ~2–3°). Position is the
inaccurate quantity (~38 px); roll is not.


## 3. What gets applied

Saturn's pole position angle is measured counter-clockwise from image-right with
the row axis flipped, so 90° is visually up. To stand the pole upright:

```
rotation_deg = 90 − pole_pos_angle_deg
```

applied about the frame's **centre point** — the same point the placement already
puts at the canvas centre. Because the rings lie perpendicular to the pole, pole-up
and rings-level are the same operation; there is no separate baseline choice.


## 4. Scope

1. **Store `rotation_deg`** in `saturn_centered_scaled`. That stage already owns
   "how is this frame placed" (zoom, centre point); rotation is the third
   component of the same answer. Storing it also makes a future smoothing pass a
   stage re-run rather than a render change.

2. **Apply placement as a single affine transform.** Today the renderer crops,
   then resizes. Adding a separate rotate would mean a *second* resampling pass on
   imagery already softened up to 5×. Instead, compose translation, scale and
   rotation into one `Image.transform(..., AFFINE, ...)` — one interpolation, and
   strictly better quality than the current two-step for the unrotated case too.

3. **Enlarge the crop window** by √2, since a rotated output square covers a
   larger source region than an axis-aligned one.

4. **New recipe `saturn_stabilized`**: centred, scaled and de-rotated.
   `saturn_centered_scaled` stays as-is, so the A/B is one variable.

5. **`SPEC.md` / `KNOWN_ISSUES.md`** updated.


## 5. Decisions already made

- **Fully locked, not smoothed.** The plainest version first, as with centring
  and scaling — see the effect before deciding how much of the real 341° sweep to
  keep. Smoothing is a stage-level change afterwards, not a rewrite.
- **Pole up.** Equivalent to rings level; not a separate choice.
- **One affine transform**, not rotate-after-resize. Quality, and it removes a
  resampling pass rather than adding one.
- **No rotation inside degraded-pointing windows.** If the pointing is untrusted
  enough to stop centring on it (turn 6), it is untrusted enough not to rotate by
  it. `rotation_deg = 0` there.
- **`saturn_centered_scaled` is unchanged** and remains renderable.


## 6. Known issues addressed

| ID | Disposition | Notes |
|----|-------------|-------|
| KI-5 | Partially mitigated | The pointing error has a roll component as well as a translation one; this cancels the roll part. The ~38 px translation error is untouched |
| KI-7 | Consistent | Degraded windows get no rotation, matching their no-centring treatment |
| — | New | Expect a `KI-11` for whatever the rotation turns up |


## 7. Non-goals

- **Smoothing the roll.** Decide after seeing the locked version.
- **Detecting rotation or position from the images.** Still `KI-5`/`KI-7` work.
- **Brightness normalization.** Next turn; de-rotation first because it is hard
  to judge flicker while the frame is spinning.
- **Changing centring, scaling, camera selection or the degraded window.**
- **Special handling of the Titan / closest-approach window**, which carries half
  the total roll motion in 4% of frames. Noted, deliberately not special-cased
  yet.


## 8. Open questions

1. **Does the roll hold up outside the subset it was measured on?** The 1.5°
   figure comes from 194 frames chosen for measurability — fresh pointing,
   narrow angle, Saturn 60–300 px, ring opening 6–30°, clearly elongated. It is
   not a whole-dataset number. **Checked first, before building anything.**
2. **Do the rotating black margins compound badly?** Centring already makes them
   swing; rotation makes them swing and spin. Liked before, but this compounds.
3. **Is a fully locked scene too static** through the long approach, where roll
   is nearly constant anyway and the lock therefore does almost nothing?


## 9. Done when

- `rotation_deg` is stored for every `is_used` image, zero inside degraded windows.
- A frame's centre point still lands on the canvas centre at every rotation —
  the affine must not break centring, which is the likeliest bug.
- The affine path reproduces the existing crop-then-resize output when
  `rotation_deg = 0`, so `saturn_centered_scaled` is provably unchanged.
- Predicted ring angle in the rendered output is constant (rings level) across
  frames where the pointing is fresh.
- A rendered video shows Saturn upright and the scene no longer spinning.
- `uv run inv test` and `inv lint` pass; `SPEC.md` and `KNOWN_ISSUES.md` updated.
