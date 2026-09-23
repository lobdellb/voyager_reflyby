# Turn 28 — ring brightness: illumination angle and lit/dark face

*Written by Claude from the user's instructions of 2026-09-22, given
conversationally. The user explicitly scoped this down ("let's implement the
two easy things... I'm willing to punt on this") — real ring photometry
(opposition surge, translucency, partial attenuation) stays out of scope,
recorded but not attempted.*

## 1. What prompted this

Asked directly whether the rings are shaded, and whether shading would even
be visible on something flat: checked the code rather than guessed. They
are not — every visible, unshadowed ring pixel gets one constant value
(`SYNTH_DISK_BASE * albedo`) per band, regardless of illumination geometry.
The "flat surface, no gradient" intuition is right for spatial shading (a
ring's normal doesn't vary across its face the way a sphere's does, so
there's no limb-darkening-style gradient to add) — but it was hiding two
real, currently-missing effects that don't need a spatial gradient to be
visible:

1. **Ring brightness should scale with illumination angle.** A flat surface
   lit nearly edge-on receives much less light per unit area than one lit
   face-on — physically `|sin(sun elevation above the ring plane)|`, the
   same Lambertian physics as the disk, just without a spatial gradient
   since the ring's normal is constant. Currently ignored — brightness is
   identical at every sun elevation.
2. **Which face of the ring the camera sees is currently ignored entirely.**
   If the camera and the sun are on the same side of the ring plane, the
   camera sees the sunlit face. If they're on opposite sides, it sees the
   dark, backlit face — a ring is a thin, mostly opaque-but-not-fully sheet,
   not a solid, so the backlit face should render much dimmer, not
   identically to the lit face. About half of turn 27's 5,184-image sweep
   (any combination where `inclination` and `sun_elevation` have opposite
   sign) is actually in this regime right now, rendered as if it were the
   bright face.

## 2. Scope — the two things, not the rest

**In scope:**
- Illumination-angle brightness scaling, from the real 3D pole/sun vectors
  already in every `row` (no new inputs needed).
- A lit-face/dark-face brightness split, from the sign relationship between
  the camera's direction and the sun's direction relative to the ring
  plane's pole — one new, explicitly untuned constant for how much dimmer
  the backlit face renders.

**Explicitly out of scope, per the user's own call:**
- Real ring photometry: opposition surge (particles brighten sharply near
  zero phase angle from mutual shadow-hiding), genuine forward/backward
  scattering asymmetry, partial translucency as a function of viewing/sun
  geometry rather than a flat fraction. Fixing the two items above makes
  the rings *qualitatively* more correct, not photometrically accurate —
  same caveat every photometric constant in this renderer already carries
  (`KI-39`).
- Any change to shadow behavior (rings-on-disk, disk-on-rings) — still
  opaque/binary, untouched by this turn.

## 3. Where this lands

Both effects are computed from vectors `render_synthetic_pane` already has
(`saturn_pole_j2000`, `sun_from_saturn_km`, `saturn_pos_km`) — no new fields
needed on the `row` dict, no change to `synthetic_row`/`camera_pose` (turn
27) or to placement/occlusion/shadow logic (turn 26). This is a change to
one piece of `synth_render.py`'s ring-brightness calculation only.

**This affects both consumers of `render_synthetic_pane`** — turn 27's pose
sweep (`synth-sweep`) *and* turn 26's real-mission video (`synth-compare`),
since both call the same shared function. This turn regenerates the sweep
family only, into a new sibling directory
(`output/synthetic_configurations_ring_shading/`, the existing
`output/synthetic_configurations/` left as-is for comparison). It does
**not** re-render the mission video — that's a ~similar-length job to
turn 26's original run and wasn't asked for; flagged for a decision, not
done silently.

## 4. Not in scope

- Real ring photometry (§2).
- Re-rendering `synth-compare`'s mission video (§3) — offered, not assumed.
- Any change to the disk's own shading, the Cassini gap, or shadow logic.
