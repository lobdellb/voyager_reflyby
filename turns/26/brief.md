# Turn 26 — real ray-traced shading and ring shadow for the synthetic renderer

*Written by Claude from the user's instructions of 2026-09-22, given
conversationally, with the user leaving for work shortly after asking —
§3's open questions are answered with a stated lean rather than left
blocking, so a plan could be written the same session. Revise on return.*

## 1. What prompted this

Watching turn 25's `inv synth-compare` output, the user flagged three
things: no ring shadow, ring shape "a little off", and no shading. Each was
checked concretely (not guessed) before this brief was written:

- **Ring shadow**: confirmed absent. Turn 25 never modeled it
  (`KI-39` already said so explicitly).
- **Ring shape**: the *radial scale* is exact — measured directly against
  the physical km ratios (74500/117580/136775 vs. Saturn's 60268 km
  equatorial radius), matched to three decimal places on a real frame.
  What's actually missing is the **Cassini division**: `SPICE_RING_RADII_KM`
  has three radii, drawn as two bands that touch directly at the middle
  radius — no gap. The real rings show a visible dark separation there; ours
  shows one continuous slab. That reads as "shape is off" even though the
  outer boundary is dimensionally correct.
- **Shading**: also checked directly, not assumed present or absent.
  Limb darkening is real (measured 200→147 DN, a genuine ~27% falloff from
  centre to 90% of the disk radius on frame 1) and the terminator is real —
  dramatically so on departure frames, where phase angle reaches ~118-122°
  and the render correctly shows a crescent. So *something* is there. Two
  honest caveats: the existing terminator is built from a 2D proxy
  (`phase_angle_deg`/`sun_pos_angle_deg`), not a true 3D surface normal
  (`KI-39`'s stated oblateness/terminator decoupling), and there is no
  latitude-band (cloud zone/belt) texture at all — if that's what read as
  "no shading" to the eye, it's a different, unrelated feature this turn
  does not add (see §4).

Separately, the user recalled having built a raytracer before — with
shading and shadows that worked well — possibly not on this branch, and
asked for that capability applied here.

## 2. Direction

Replace the disk's current 2D-ellipse-membership-plus-heuristic-`mu`
approach with genuine per-pixel ray/oblate-spheroid intersection: real 3D
hit points and real surface normals, Lambertian shading against Saturn's
actual sun direction, and a real shadow ray from each lit surface point
toward the sun, tested against the ring plane. This is a **replacement**,
not an addition alongside the old code — the new method produces the disk
mask, the limb, the terminator, and the shading all from one physically
consistent computation, instead of three separate approximations
(`disk_mask`'s ellipse test, `mu`'s heuristic, and the 2D terminator formula)
that happened to individually check out but don't share one underlying
model. This also directly closes the specific gap `KI-39` named
("terminator and disk oblateness are computed independently") — a true 3D
normal makes that decoupling unnecessary, not just smaller.

Concretely, per canvas pixel: unproject to a camera ray (already built,
turn 25's `spice_geom.unproject_pixel`), intersect it with Saturn's real
oblate spheroid (new — nothing today ever finds an actual 3D surface point,
only 2D ellipse membership), get the true outward normal there, shade by
`max(0, normal · sun_direction)`, and cast a second ray from that same point
toward the sun to test whether it crosses the ring plane inside a real ring
radius before reaching the sun — reusing the exact ray/plane-intersection
math already built for ring occlusion, just from a different origin.

Saturn's true sun direction (`state_json.sun_from_saturn_km`, already stored
and already used for the ring math) replaces the old 2D
`phase_angle_deg`/`sun_pos_angle_deg` proxy entirely — one real 3D vector
instead of two derived scalar approximations of it.

The Cassini division gets fixed the same turn, separately and much more
cheaply: give the ring bands their own explicit (inner, outer) radius pairs
with a real gap between them, instead of the three radii implicitly pairing
into two touching bands.

## 3. Open questions — answered with a lean, not left blocking

**Q1 — Disk-shadow-on-rings too (the reverse of what was asked)?**
Real Saturn imagery also shows the planet's shadow falling across the
rings, not just the rings' shadow on the planet. Once the shadow-ray
machinery exists for one direction, doing the other is a small addition
(same ray/spheroid intersection, tested from a ring point toward the sun
instead of a disk point).
*Lean: yes, include it.* It wasn't explicitly asked for, but the marginal
cost is small given the infrastructure this turn already builds, and the
user's own framing (a raytracer that did "shading and shadows beautifully")
reads as wanting the complete picture, not exactly the three items named.
Flagged here rather than silently added, so it's easy to say no.

**Q2 — Shading model: plain Lambertian, or something more textured?**
`max(0, N·L)` is the simplest physically-motivated law and is enough to
produce real, visible shading and a geometrically correct terminator. A
Minnaert-style law (closer to how Saturn's disk actually looks — most
planetary photometry uses it rather than pure Lambertian) would look more
realistic but adds a tunable exponent with no measured value to set it to.
*Lean: plain Lambertian.* Consistent with this session's running "don't
chase photometric realism yet" agreement (`KI-37`/`KI-38`/turn 25 §1) — the
complaint was "no shading exists," not "the shading curve is wrong shaped."
A fancier law is a cheap follow-up once there's something to compare it
against.

**Q3 — Cloud-band (latitude) texture: in scope this turn?**
Raised in §1 as a possible second meaning of "no shading." There is no
SPICE field that gives this — it would need a fabricated or measured
brightness-by-latitude profile, not derived from geometry, and is a
materially different, more open-ended task than making the existing
geometric shading actually visible and correct.
*Lean: not in scope this turn.* Flagged explicitly rather than silently
assumed, since it's a real possible reading of the original complaint — if
this is what was meant, say so and it becomes its own, separate turn.

**Q4 — Keep the old ellipse-based disk code as a fallback, or remove it?**
*Lean: remove it.* The new ray-traced path produces the disk mask as a
byproduct (a valid intersection *is* the mask), so keeping the old
`disk_mask_and_shading` around would be dead, unmaintained code duplicating
what the new path already does more correctly. `render_real_pane` and
everything about placement/comparison/frame selection is untouched — this
is scoped to the synthetic disk's own content only.

## 4. Not in scope

- Cloud-band/latitude texture (§3 Q3, unless the answer comes back
  otherwise).
- Any tuned photometry — `SYNTH_DISK_BASE` stays a display-brightness
  constant, not fit to any real filter, per the standing agreement.
- Fine ring structure beyond the Cassini division (the actual C/B boundary,
  F ring, etc.) — the division is the one specific, named gap; not a general
  ring-detail pass.
- Any change to placement, frame selection, or the real pane — untouched.
- Matching/correlation against the synthetic render (still Phase 2, still
  not this turn, still not attempted).
