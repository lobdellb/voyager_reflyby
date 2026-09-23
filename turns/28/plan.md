# Turn 28 — plan

Builds `brief.md`'s two effects into `synth_render.py`'s ring-brightness
calculation. No new geometry primitives needed — both derive directly from
vectors already in `_geometry(row)`.


## 1. The math

Both effects are dot products against the ring plane's normal (`pole`),
exactly mirroring how `solar_ring_opening_deg`/`ring_opening_deg` are
already defined elsewhere in this project — nothing new invented, just
applied to brightness instead of an angle.

**Illumination factor** — how much light hits the ring plane at all,
independent of which face is lit:
```
illumination = |dot(pole, sun_dir)|      # = |sin(sun elevation above the ring plane)|
```
At `sun_dir` in the ring plane (grazing, elevation 0°) this is 0 — no ring
brightness at all, correctly. At `sun_dir` along the pole (elevation 90°,
never reached by this project's own sweep but worth being correct at the
limit) this is 1 — full illumination.

**Face factor** — same side of the ring plane as the sun (lit face) or
the opposite side (dark, backlit face):
```
camera_dir = -saturn_pos_km, normalized      # direction from Saturn to the camera
same_side = sign(dot(pole, camera_dir)) == sign(dot(pole, sun_dir))
face = 1.0 if same_side else SYNTH_RING_BACKLIT_FRACTION
```
`camera_dir` is computed once per frame (not per ring pixel) — consistent
with every other ring quantity in this renderer already being a single
frame-level value (albedo per band, occlusion aside), not a per-pixel
gradient, matching brief.md's point that a flat ring has no spatial
gradient to compute in the first place.

**Combined**, replacing the current flat `lit_value`:
```
lit_value = SYNTH_DISK_BASE * albedo * illumination * face
```
still zeroed wherever `shadowed` is true, exactly as before — shadow
(blocked from the sun entirely) and face/illumination (how bright the
unblocked light is) are independent and compose in that order.

**Degenerate case, named not hidden**: near the ring-plane crossing
(`inclination` near 0°), `dot(pole, camera_dir)` is near zero, so `same_side`
can flip on floating-point noise. Not specially guarded — this is the same
inherently transitional geometry already flagged elsewhere in this project
(`KI-36`, the ring-plane-crossing hazard), and the ring itself is a
near-invisible thin line there regardless of which face "wins."


## 2. Config — `src/voyager_flyby/config.py`

```python
# How much dimmer the ring's backlit (dark) face renders relative to its lit
# face, at the same illumination angle -- turn 28. A real ring is a thin,
# mostly-but-not-fully opaque sheet, not a solid; some light comes through
# to the far side, just far less. Untuned placeholder, like every other
# photometric constant here (KI-39) -- not fit to any real ring
# translucency measurement.
SYNTH_RING_BACKLIT_FRACTION = 0.2
```

No new constant needed for the illumination factor — it has no free
parameter, just the dot product.


## 3. `synth_render.py`

`render_synthetic_pane`'s ring loop gains the two factors:

```python
pos, pole, sun_dir = _geometry(row)
camera_dir = -pos / np.linalg.norm(pos)
illumination = abs(np.dot(pole, sun_dir))
same_side = np.sign(np.dot(pole, camera_dir)) == np.sign(np.dot(pole, sun_dir))
face = 1.0 if same_side else config.SYNTH_RING_BACKLIT_FRACTION

for band_mask, (_inner, _outer, albedo) in zip(
    ring_band_masks(row, pane_px), config.SYNTH_RING_BANDS, strict=True
):
    visible = ring_visible_mask(row, band_mask, disk_mask, ring_dist)
    lit_value = config.SYNTH_DISK_BASE * albedo * illumination * face
    canvas = np.where(visible & shadowed, 0.0, canvas)
    canvas = np.where(visible & ~shadowed, lit_value, canvas)
```

`illumination`/`same_side`/`face` are computed once per frame, outside the
per-band loop (they don't depend on which band) — a small efficiency note,
not just style, since `_geometry(row)` re-parses `state_json` and this
avoids doing it twice.


## 4. Tests

- **`tests/test_synth_render.py`**:
  - `test_ring_illumination_factor_scales_with_sun_elevation` — construct
    two otherwise-identical rows differing only in `sun_from_saturn_km`'s
    elevation above the ring plane (e.g. a face-on sun vs. a grazing sun,
    both on the same side as the camera so face-factor is 1.0 in both);
    assert the rendered ring brightness at the grazing-sun row is
    measurably lower, and — since the physics is exact, not just
    directional — assert the *ratio* between the two matches
    `sin(e1)/sin(e2)` within tolerance, not just "lower."
  - `test_ring_face_factor_dims_the_backlit_side` — two rows identical
    except the sign of `sun_from_saturn_km`'s pole component (same
    illumination magnitude, opposite face); assert the backlit row's ring
    brightness equals the lit row's times `SYNTH_RING_BACKLIT_FRACTION`
    (within tolerance) — an exact ratio check, not just "dimmer."
  - `test_ring_shadow_still_wins_over_face_and_illumination` — a
    hand-constructed shadowed case (reusing the existing shadow-test
    geometry style from turn 26's tests); assert brightness is still
    exactly 0 regardless of illumination/face factors.
- Full suite green (`inv test`) before regenerating anything.


## 5. Documentation

- **`KNOWN_ISSUES.md`**: `KI-39` gains two more closed sub-items (ring
  illumination-angle scaling, lit/dark face) under a turn 28 heading, and a
  new explicitly-open one recording what was deliberately punted: real ring
  photometry (opposition surge, genuine translucency, forward/backward
  scattering) — the user's own call, not an oversight.
- **`SPEC.md`**: one or two sentences added to `synth-compare`'s existing
  description, noting rings now scale with illumination angle and flip
  brightness by viewed face; cross-reference `KI-39`.


## 6. Run

1. Implement SS1-SS3, tests green, `inv lint` clean.
2. Do **not** touch `output/synthetic_configurations/` (left as the
   pre-fix baseline for comparison, per the brief).
3. `inv synth-sweep --out output/synthetic_configurations_ring_shading`
   — regenerates all 5,184 images with the new ring brightness, same grid,
   same filenames, same manifest shape, into the new sibling directory.
4. Spot-check a same-side vs. opposite-side pair (same distance/azimuth/
   roll/offset, inclination and sun_elevation signs flipped) side by side
   against the pre-fix directory, to confirm the face flip is actually
   visible, not just correct in the math.
5. Report plainly whether `synth-compare`'s mission video should also be
   re-rendered with this fix — flagged in the brief as a real, undecided
   follow-up, not assumed.


## 7. Not in scope

- Real ring photometry (opposition surge, translucency, scattering phase
  function) — `brief.md` §2, the user's explicit punt.
- Re-rendering `synth-compare`'s mission video.
- Any change to shadow logic, disk shading, or placement.
