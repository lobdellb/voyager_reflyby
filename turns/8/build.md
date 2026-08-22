# Turn 8 — Keep the tilt, remove the wobble

<!--
Delta for this turn. System description lives in /SPEC.md; issue catalog in
/KNOWN_ISSUES.md. Measurements and reasoning in turns/8/discussion.md.
-->

## 1. Goal

Hold Saturn at a **constant, non-vertical tilt** rather than standing its pole
upright, so the pleasing tilt survives while the frame-to-frame wobble is still
cancelled.

Done means: `saturn_stabilized` renders with Saturn's pole held at a fixed angle
per leg of the flyby — one angle inbound, another outbound — and the wobble is
gone.

## 2. Why

Turn 7 de-rotated to `pole_pos_angle = 90°`, i.e. pole vertical, tilt zero. That
removed the wobble but also removed a tilt that is worth keeping. The fix is a
one-line change in intent: the target angle becomes a **tunable constant per
leg** instead of the fixed 90°.

## 3. What changes

```
rotation_deg = tilt_target(image_time) - pole_pos_angle_deg
```

with

| leg | span | target pole angle |
|---|---|---|
| inbound | start → closest approach | **47.5°** |
| outbound | closest approach → end | **248.5°** |

Both taken from the opening frames of their leg, where the pole angle is stable
to better than a quarter of a degree (`discussion.md`). Rotation stays **zero**
inside degraded-pointing windows, unchanged from turn 7.

Everything else — centring, scaling, camera selection, the degraded window — is
untouched.

## 4. Scope

1. Replace `SCALE_POLE_TARGET_PA_DEG` with `TILT_INBOUND_TARGET_PA_DEG`,
   `TILT_OUTBOUND_TARGET_PA_DEG` and `TILT_SEGMENT_BOUNDARY`, all in config so
   the tilt is a dial rather than a code change.
2. `scale_schedule.tilt_target_for(image_time)`; `rotation_for` gains the epoch.
3. Stage recomputes `rotation_deg` (schema unchanged — drop not needed, just
   re-run dirty).
4. Tests: targets per leg, the boundary, and that a frame's pole ends up at its
   leg's target.
5. `SPEC.md` updated.

## 5. Decisions already made

- **Two constant targets, not a smoothed track.** Simplest thing that keeps the
  tilt and removes the wobble; smoothing remains available later if a slowly
  drifting tilt turns out to be nicer than a fixed one.
- **The boundary is closest approach**, which is already in config.
- **Targets are config constants**, not derived at run time. They are measured
  values, but they are also an *aesthetic* choice, so they should be adjustable
  without re-deriving anything.
- **Degraded-pointing windows still get no rotation.**

## 6. Non-goals

- **The closest-approach passthrough window and the 5-frame dwell.** Explicitly
  deferred to a later turn; the groundwork is recorded in `discussion.md`.
- Smoothing the tilt, brightness normalization, image-based refinement.
- Any change to centring, scaling or camera selection.

## 7. Done when

- Rendered frames on the inbound leg show Saturn's pole at 47.5° ± a degree or
  so, and outbound at 248.5°, measured from the stored geometry.
- The tilt is visibly preserved — Saturn is not upright.
- Frame-to-frame rotation change on the inbound leg drops from a p99 of about 7°
  to essentially zero.
- `inv test` and `inv lint` pass; `SPEC.md` updated.
