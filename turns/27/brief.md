# Turn 27 — a parameter-space family of synthetic Saturn images

*Written by Claude from the user's instructions of 2026-09-22, given
conversationally across several rounds of range/budget negotiation. §1
restates the finalized parameter grid. §2 is the technical approach. §3 is
the one thing still open.*

## 1. What this is

Turn 26's renderer (`voyager_flyby.synth_render`) only ever runs against the
real mission's own frames — its inputs (`saturn_pos_km`, `saturn_pole_j2000`,
`sun_from_saturn_km`, the camera matrix) always come from a real
`spice_geometry` row. This turn detaches it from the mission entirely: given
seven camera/sun pose parameters chosen directly, render whatever Saturn
*would* look like at that configuration — no real frame, no database, no
`export.select_frames()`. The motivation, from conversation: understanding
how a correlation surface behaves across off-ideal configurations (large
pointing error, heavy truncation, a near-edge-on ring) needs synthetic
coverage of configurations the real 114-day flyby never actually visited,
not just the ones it did.

**The finalized parameter grid**, after several rounds of range and budget
negotiation (target ≈5,000 images; actual 5,184):

| Parameter | # values | Distribution | Values |
|---|---:|---|---|
| Distance (apparent size) | 4 | Explicit, not evenly spaced — user-chosen | Saturn's diameter = 0.1×, 0.33×, 1.367×, 2.0× canvas width |
| Sun elevation above ring plane | 2 | Two named magnitudes | 15°, 60° |
| Pointing offset, row | 3 | Fraction of that sample's sliver-limit (10px sliver — see §2) | 0%, 50%, 75%, always non-negative |
| Pointing offset, col | 3 | Same, independent of row | 0%, 50%, 75%, always non-negative |
| Camera roll | 2 | Named values | 0° ("straight up"), 45° |
| Camera inclination | 6 | Denser near 0° (ring-plane crossing), asymmetric range | −60°, −20°, 0°, 15°, 40°, 80° |
| Camera azimuth | 6 | Uniform 7-point spacing (360°/7 ≈ 51.4°) with the last point dropped — leaves a deliberate gap between 257.1° and 360°/0° | 0°, 51.4°, 102.9°, 154.3°, 205.7°, 257.1° |

**Total: 4 × 2 × 3 × 3 × 2 × 6 × 6 = 5,184 images.** A full Cartesian grid
over all seven — not a one-parameter-at-a-time sweep (considered and
rejected in favor of full coverage, budgeted by taking roughly the 7th root
of the target count per dimension, then hand-adjusted per parameter).

**Camera azimuth is measured from the sun's direction, not an arbitrary
reference** — azimuth 0° means the camera is aligned with the sun's own
azimuthal direction around Saturn (roughly "between Saturn and the sun,"
the user's own example). This is a deliberate choice, not a default: it's
what makes azimuth alone a meaningful thing to sweep at all under this
renderer's current model, since Saturn's disk has no surface texture and is
otherwise rotationally symmetric about its pole (see the conversation this
turn is built on). Two quantities that look like they should be independent
parameters, and aren't: **phase angle** and **the sun's apparent clock angle
in the image** are both fully determined by (inclination, azimuth, sun
elevation) once this convention is fixed — not free inputs, and not swept
directly.

**Pointing offset is one-sided by the user's explicit choice** — 0/50/75%
toward the sliver-limit on each axis, never negative. Confirmed
deliberately: diagonal combinations (row and col both positive) already
reach into the other quadrants' *effect*, even though no single axis alone
reaches a negative offset.

## 2. Technical approach

**No pipeline dependency at all.** Unlike `synth-compare`, this reads
nothing from the database and calls nothing in `export.py` — every input is
constructed directly from the seven sweep parameters. The one existing piece
reused unchanged is `render_synthetic_pane(row, pane_px)` itself (disk ray
trace, Lambertian shading, both shadow directions, ring bands with the
Cassini gap) — turn 26's renderer doesn't care where its `row` dict came
from.

**Distance → `distance_km`.** Converted from the requested apparent-size
fraction at a fixed, chosen plate scale (proposed: a representative real
value, e.g. the narrow-angle camera's own `0.0004496` deg/px, so "distance"
means the same thing here as it would in a real frame) by inverting
`spice_geom.angular_radius_px`.

**Inclination, azimuth, sun elevation → `saturn_pole_j2000` and
`sun_from_saturn_km`.** The one real piece of new geometry this turn needs:
building a camera pose from spherical coordinates around a *fixed* pole+sun
pair (both fixed relative to each other, since both are physically fixed in
inertial space — the camera orbits them, not the other way around), then
expressing that pose in the reference frame this renderer already expects
(camera at the origin, boresight +Z, `saturn_pos_km` on-axis). Getting this
composition right — and correctly leaving `roll` as the one remaining
rotational degree of freedom, rather than accidentally baking a fixed roll
into the inclination/azimuth construction — is the thing to derive carefully
and pin down with tests in the plan, the same way turn 26 derived
`ray_ellipsoid_intersection` and the terminator formula against hand-checked
boundary cases rather than trusting the algebra alone.

**Pointing offset → `saturn_row`/`saturn_col`.** No new geometry needed —
turn 26 already separates "where the true 3D content is" from "which canvas
pixel it's centered on" (`camera_rays` takes `saturn_row`/`saturn_col` as a
free recentering parameter). The sliver-limit itself
(`canvas_half_width + apparent_radius_px − 10`) is computed fresh per
distance sample, per the coupling issue raised earlier this session.

**Roll → composed into the same camera-orientation construction** as
inclination/azimuth, as the residual rotation about the boresight that
construction leaves free.

**Cost.** No pickle loading, no real-pane rendering, no per-invocation
pipeline dependency checks (`synth-compare`'s ~35–40s of `ingest`/`qc`/
`spice` checks every run) — 5,184 pure synthetic renders should be
substantially cheaper than turn 26's 8,808-frame mission run, which took
under an hour including all of that overhead.

## 3. Output format — settled

- One **PNG** per configuration, filename encoding all seven parameter
  values (not just an index) so a file is self-describing out of context.
- A **caption drawn on each image in blue text, bottom-left**, stating all
  seven parameter values — same "self-describing, survives separation from
  its filename" reasoning every other diagnostic tool in this project
  already follows.
- A **CSV manifest** — one row per image, its filename, and its seven
  parameter values — for filtering or sorting later without parsing
  filenames.
- Output lands in a **new top-level directory, `output/synthetic_configurations/`**
  (images in their own subdirectory, manifest alongside — same shape
  `synth_compare`/`filter_compare` already use).

No browsing UI, contact sheet, or grid video — not asked for, not built.

## 4. Not in scope

- Anything resembling matching/correlation — this is image generation only,
  same Phase 1 spirit as turns 25/26, just detached from the real mission
  timeline instead of following it.
- Any change to `synth_render.py`'s existing rendering functions
  (`disk_hit`, `disk_shading`, `ring_band_masks`, etc.) — reused exactly as
  turn 26 left them.
- Any change to `synth-compare` or the real-mission video.
