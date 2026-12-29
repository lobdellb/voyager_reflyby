# Turn 8 Plan

Implementation plan for `turns/8/build.md`. Small turn: one config block, one
helper, one stage re-run.

## 1. Decisions taken

- `rotation_for` gains `image_time` as its first argument. It already receives
  `centering`, which is derived from the epoch, but passing the epoch explicitly
  is clearer than re-deriving a leg from a centring mode.
- **No schema change**, so no table drop — `rotation_deg` already exists and only
  its value changes. `inv mark-dirty saturn-centered-scaled` and re-run (~40 s).
- Targets are **modulo 360 and wrapped to the short way round**, as turn 7's
  rotation already is, so no frame ever rotates more than half a turn.

## 2. `config.py`

```python
TILT_INBOUND_TARGET_PA_DEG = 47.5    # pole angle held before closest approach
TILT_OUTBOUND_TARGET_PA_DEG = 248.5  # ... and after
TILT_SEGMENT_BOUNDARY = CLOSEST_APPROACH
```

`SCALE_POLE_TARGET_PA_DEG` is removed; nothing else references it.

## 3. `scale_schedule.py`

```python
def tilt_target_for(image_time) -> float
def rotation_for(image_time, pole_pos_angle_deg, centering) -> float
```

## 4. Stage

`compute_row` passes the epoch. Summary reports the rotation range per leg.

## 5. Tests

- `tilt_target_for` returns the inbound target before the boundary, outbound at
  and after it.
- `rotation_for` puts the pole **on its leg's target**: for a set of input pole
  angles, `pole + rotation == target` (mod 360).
- Still zero inside a degraded-pointing window and for a missing angle.
- Still wrapped to (−180, 180].
- Update the turn-7 tests that assumed a 90° target.

## 6. Order of work

1. `config`, `tilt_target_for`, `rotation_for`, unit tests.
2. Mark dirty, re-run the stage, check the summary: inbound rotations should
   centre on ~+8.8° median, outbound on ~0.5°.
3. Verify from the stored geometry that `pole + rotation` lands on target.
4. Slice render on the approach, where the wobble was worst — look at it.
5. Full render.
6. `SPEC.md`, `inv test`, `inv lint`.

## 7. Risks

- **Sign error** would tilt the wrong way — caught by the "pole ends on target"
  test, which is stated in terms of the outcome rather than the arithmetic.
- **Wrap-around near 0/360** on the outbound target (248.5°) — covered by
  testing across the full range of input angles.
- The outbound lock is nearly a no-op (0.5° median), so a bug there would be easy
  to miss; the test asserts the outcome, not the magnitude.
