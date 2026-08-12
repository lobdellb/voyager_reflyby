# About SPICE — where it comes from, what's in it, what we store

Background reference for `turns/3/brief.md`. Written after a proof-of-concept
that validated the whole chain end-to-end against real frames.

The durable parts of this document should fold into `/SPEC.md` when the stage is
built; this file stays as the turn-3 working reference.


## 1. What SPICE is

SPICE is NASA/NAIF's system for spacecraft and planetary geometry: a set of data
files called **kernels**, plus a library that reads them. `spiceypy` is the
Python binding to the official C/Fortran toolkit.

The function names are terse because they're inherited from Fortran's
6-character limit:

| Call | Expands to | Answers |
|---|---|---|
| `spkpos` / `spkezr` | SPK POSition / Easy Reader | where was body A relative to body B at time T (and how fast) |
| `ckgp` | C-Kernel Get Pointing | which way was the instrument aimed at time T |
| `pxform` | Position transformation | rotation matrix between two reference frames |
| `utc2et` | UTC to Ephemeris Time | calendar time → seconds past J2000 TDB |
| `sce2c` | SC Epoch to Clock | ET → onboard spacecraft clock ticks |

The critical one is **`ckgp`**. It returns the **C-matrix**: a 3×3 rotation
taking J2000 sky coordinates into camera coordinates, where **+Z is the
boresight**. It encodes both where the camera pointed *and* how it was rolled
about that axis. Nothing else we have carries that roll — which is why OPUS's
RA/Dec footprint could tell us how far Saturn was from frame centre but never in
which direction.


## 2. Where it comes from

All from NAIF at `https://naif.jpl.nasa.gov/pub/naif/`. Nothing is derived from
our images or the PDS volumes.

| Kernel | Type | Size | What it provides |
|---|---|---|---|
| `VOYAGER/kernels/ck/vg1_sat_qmw_na.bc` | CK | 452 KB | **NA camera pointing**, 1980-08-23 12:43:44 → 12-15 23:48:33 |
| `VOYAGER/kernels/ck/vg1_sat_qmw_wa.bc` | CK | 227 KB | **WA camera pointing**, 1980-10-25 01:31:45 → 12-15 23:50:57 |
| `VOYAGER/kernels/spk/Voyager_1.a54206u_V0.2_merged.bsp` | SPK | 6.1 MB | Voyager 1 trajectory |
| `VOYAGER/kernels/spk/sat337.bsp` | SPK | 2.3 MB | Saturn system: planet + satellites |
| `generic_kernels/spk/planets/de440s.bsp` | SPK | 31 MB | Planets + Sun (needed for phase angle) |
| `VOYAGER/kernels/sclk/vg100051.tsc` | SCLK | 89 KB | Voyager 1 clock ↔ ET |
| `generic_kernels/lsk/naif0012.tls` | LSK | 5 KB | Leap seconds (UTC ↔ ET) |
| `generic_kernels/pck/pck00011.tpc` | PCK | 128 KB | Body radii and pole orientations (Saturn's pole → ring plane) |
| `VOYAGER/kernels/ik/vg1_issna_v02.ti` | IK | 1 KB | NA camera FOV definition |
| `VOYAGER/kernels/ik/vg1_isswa_v01.ti` | IK | 1 KB | WA camera FOV definition |

**Total ≈ 40 MB** using `de440s.bsp`. The proof-of-concept used the full
`de440.bsp` (120 MB); `de440s` covers 1849–2150 and is sufficient.

### Provenance of the pointing

The CKs are 1996-vintage, built by Mitch Gordon at Queen Mary & Westfield College
from the Voyager **SEDR** (Supplemental Experiment Data Record). Their comment
area states plainly:

> *"Discrete pointing instances at times of ISS-NA shutter close."*
> *"No additional image navigation has been included. Any pointing errors
> contained in the original SEDR are retained in this file."*

Two consequences:

1. **One pointing record per image**, sampled at shutter close — which matches
   `image_metadata.image_time` exactly (PVL `IMAGE_TIME` == `STOP_TIME`).
2. **The pointing was never image-navigated**, hence the residual error (`KI-5`).


## 3. How the geometry is computed

Six steps. Only two touch kernel data; the rest is arithmetic.

```
utc2et   image_time (UTC)          →  et
sce2c    et                        →  spacecraft clock ticks
ckgp     clock, instrument code    →  C-matrix          [CK]
spkpos   Saturn(699) from VGR1(-31), J2000, LT+S  →  position vector  [SPK]
   ·     v_cam = C-matrix @ position
   ÷     col = 500 + degrees(atan2(v_cam.x, v_cam.z)) / plate_scale
         row = 500 + degrees(atan2(v_cam.y, v_cam.z)) / plate_scale
```

Worked example — `C3317515_GEOMED`, 1980-09-15T00:45:22Z:

```
boresight        RA 194.2061°, Dec -3.2213°
Saturn           (-75618054, -19159525, -4398300) km, 78.131 M km away
in camera frame  (-17081, -5506, +78131442) km
off-axis         x = -0.01253°,  y = -0.00404°
→ Saturn centre  col 471.6, row 490.5    radius 98.3 px
```

### Axis convention

Determined empirically by testing all eight possibilities against measured disc
centres. `col = 500 + x`, `row = 500 + y` beat every alternative by ~3×
(median error 35 px vs 112+). **This is the correct mapping; do not re-derive it
from first principles.**

### Plate scale

From the PVL label, already in `pvl_json` — `IMAGE.HORIZONTAL_PIXEL_FOV`:

| Camera | deg/pixel | Full frame |
|---|---|---|
| Narrow angle | 0.0004496 | 0.4496° over 1000 px |
| Wide angle | 0.00337 | 3.37° over 1000 px |

Note these are the **GEOMED** values, for the resampled 1000×1000 grid. They
differ from the instrument kernels' nominal raw-frame FOVs (0.424° / 3.169°).
**Use the PVL values** — they're what validated.


## 4. What's available

Everything below is derivable per frame from one C-matrix plus a few state
vectors. This is the full menu, not what we necessarily store.

**Position and scale**
- Saturn centre in pixel coordinates (valid even when far off-frame)
- Saturn angular radius in pixels; equatorial vs polar (Saturn is visibly oblate)
- Distance to Saturn; range rate
- Boresight RA/Dec; camera twist

**Illumination**
- Phase angle at disc centre (Sun–Saturn–spacecraft)
- Sub-solar latitude/longitude
- Direction to the Sun projected into image coordinates — i.e. which way the
  terminator faces on screen

**Ring geometry**
- Ring opening angle as seen by the observer (ring tilt), and by the Sun
- Position angle of the ring plane's projected major axis in image coordinates
  (the ring "roll" on screen)
- Position angle of Saturn's north pole in image coordinates — 90° from the
  above; this is the roll about the Saturn line-of-sight
- Ring radii intersecting the frame; whether we're above or below the ring plane

**Motion**
- Velocity vector relative to Saturn, projected into image coordinates: where
  we're heading. Usually off-frame, since the camera pointed at Saturn rather
  than along the flight path
- Speed relative to Saturn

**Other bodies**
- Any of the above for Titan, Rhea, Dione, Mimas … via `sat337.bsp`
- Which moons fall inside the FOV

Sanity check from the proof-of-concept — phase angle runs 14° on approach → 137°
at closest approach → 118° departing (a crescent), and ring opening angle flips
sign at the Nov 12/13 ring-plane crossing. Both are physically correct.


## 5. What we store

Proposed. Two principles, both inherited from existing stages:

1. **Store the raw inputs** (`C-matrix`, state vectors) the way `opus_json` and
   `pvl_json` are stored, so a new derived field never requires re-running
   against kernels.
2. **Curate the columns** the notebooks and downstream stages actually need.

### `spice_geometry`

| Column | Type | Meaning |
|---|---|---|
| `product_id` | TEXT PK | join key |
| `has_pointing` | INTEGER | 0 when no CK record exists within the tolerance |
| `pointing_dt_s` | REAL | **signed** seconds from `image_time` to the record actually used (negative = record precedes the image) — the freshness/quality signal. Store signed; take `abs()` at the point of use. Sign tells you whether borrowed pointing came from an earlier or later observation, which matters when reconstructing what the scan platform was doing |
| `saturn_col`, `saturn_row` | REAL | Saturn body centre, GEOMED pixels; may fall far outside 0–999 |
| `saturn_eq_radius_px` | REAL | equatorial angular radius in pixels |
| `saturn_polar_radius_px` | REAL | polar angular radius in pixels (see §5.1) |
| `distance_km` | REAL | spacecraft → Saturn body centre |
| `speed_km_s` | REAL | relative speed |
| `phase_angle_deg` | REAL | at disc centre |
| `sub_sc_lat_deg`, `sub_sc_lon_deg` | REAL | sub-spacecraft point |
| `ring_opening_deg` | REAL | observer elevation above ring plane; **positive = north face visible** |
| `solar_ring_opening_deg` | REAL | Sun's elevation above ring plane, same sign convention |
| `ring_pos_angle_deg` | REAL | ring major axis in image coords |
| `pole_pos_angle_deg` | REAL | Saturn north pole in image coords |
| `sun_pos_angle_deg` | REAL | direction to Sun in image coords |
| `velocity_col`, `velocity_row` | REAL | flight direction projected to pixels |
| `boresight_ra_deg`, `boresight_dec_deg` | REAL | camera aim point |
| `plate_scale_deg_px` | REAL | convenience copy of the PVL value |
| `cmatrix_json` | TEXT | the 9 C-matrix elements — the raw pointing |
| `state_json` | TEXT | Saturn state vector, Sun vector, Saturn pole vector |

**Position angle convention:** measured in image coordinates, counter-clockwise
from image-right, accounting for row increasing downward —
`PA = degrees(atan2(-(Δrow), Δcol)) mod 360`.

**No derived flags.** Deliberately absent: `saturn_in_frame`, or any
"pointing is good" boolean. Both are one comparison away from the stored
columns, and the CoG stage already set the precedent of storing raw diagnostics
and refusing to bake in a confidence scalar (`SPEC.md` § Center of gravity). Same
reasoning: a threshold chosen now would be wrong later, and changing it would
mean re-running the stage instead of editing a query.

### 5.1 Why two radii — Saturn is not a sphere

The PCK gives Saturn's radii as `(60268, 60268, 54364)` km. The poles sit **10%
closer to the centre** than the equator, and it is plainly visible in the frames.

So on the sky Saturn projects as an *ellipse*, not a circle. On a typical
September frame that's 98.3 px equatorial but only ~88.7 px pole-to-centre — a
~10 px discrepancy, comparable to the entire frame-to-frame pointing jitter we're
trying to control. Storing one radius and drawing a circle would make the
diagnostic overlay visibly wrong, and would make "my maths is broken" hard to
distinguish from "Saturn is squashed."

With both radii plus two columns already in the table, the exact projected
ellipse is recoverable:

```
semi-major  = saturn_eq_radius_px                      (perpendicular to the projected pole)
semi-minor  = sqrt(polar²·sin²B + equatorial²·cos²B)    B = sub_sc_lat_deg
orientation = pole_pos_angle_deg
```

This is not analysis-by-synthesis — nothing is fitted to pixels. It is recording
a second known constant rather than assuming a sphere. It also happens to be
exactly what a future image-based refinement stage would need.

### 5.2 The optical-axis assumption

Every position we compute is an **offset from the boresight**, and we assume the
boresight lands at pixel **(499.5, 499.5)** — dead centre of the 1000×1000 grid.

GEOMED is a resampled product: the raw frame is warped onto a 1000×1000 grid
using tabulated reseau marks. Nothing guarantees the optical axis ended up
exactly at the centre of that grid. If it actually sits at, say, (502, 497),
every predicted position carries that constant error.

It validated well enough that any such offset is buried inside the ~30 px SEDR
error — which is also why we can't currently measure it. **This is an untested
assumption, not a verified fact**, and should be stated as such in `SPEC.md`. If
a future refinement stage produces per-frame corrections, their mean is a direct
estimate of this offset.

### Kernel provenance

Kernels are versioned files that can be superseded upstream. A `spice_kernels`
table (filename, URL, bytes, sha256, fetched_at) makes a result traceable to the
exact inputs that produced it, and is cheap.


## 6. Gotchas

1. **Instrument codes differ between CK and IK.** The CK segments are `-31001`
   (NA) and `-31002` (WA). The instrument kernels use `-31101` / `-31102`. Using
   the IK codes with `ckgp` fails. Verified by `ckobj` on both CKs.
2. **WA pointing starts 1980-10-25**; the first WA `is_used` image is 10-26. Fine
   in practice, but there is no WA pointing before that date.
3. **CK lookup tolerance trades coverage against freshness.** `ckgp` returns the
   nearest pointing record *within a tolerance*; the CK is discrete (a 0.5 s
   tolerance yields 0% coverage, proving it never interpolates). Coverage vs
   tolerance (1 tick = 1/16.67 s):

   | tolerance | coverage of `is_used` |
   |---|---|
   | 1 s | 1.2% |
   | 2 s | 96.69% |
   | 15 s | 96.69% |
   | 60 s | 96.75% |
   | 240 s | 99.27% |
   | ~800 s | ~100% |

   The 2–15 s plateau is where each image gets a record from **its own** shutter
   close. Beyond that, images are handed pointing from a *neighbouring
   observation*. The floor at 1 s is not a gap — PVL `STOP_TIME` is rounded to
   whole seconds, so a ~2 s tolerance is absorbing label quantization, not
   staleness.

   **Decision:** use a wide tolerance (`SPICE_CK_TOLERANCE_SEC = 800`, in config)
   and record `pointing_dt_s` — the actual offset to the record used — so
   staleness is auditable per row. A wide tolerance plus a staleness column is
   strictly better than a tight one: nothing is discarded, downstream can filter
   or preferentially refine, and the threshold can be tightened later without
   re-running the stage.

4. **Stale pointing is degraded, not garbage.** Measured on 1980-10-29/31 against
   disc centres found by cross-correlation:

   | staleness of record | n | median position error |
   |---|---|---|
   | 0–2 s | 4 | 13 px |
   | 60–300 s | 88 | 82 px |

   ~6× worse, but Saturn remains findable (82 px where its radius is ~200 px).
   The 300–800 s band is unmeasured. Images needing >240 s cluster on
   1980-10-29/30/31 and 1980-12-09.

5. **Do not match on the label's spacecraft clock count.** Tempting, since the CK
   is indexed by SCLK and PVL carries `SPACECRAFT_CLOCK_STOP_COUNT` at full
   precision while `STOP_TIME` is rounded to the second. Tested and **it is
   worse**: 71% coverage vs 96.7%, and `scencd(label)` differs from
   `sce2c(utc2et(image_time))` with a std of ~150 s. The label counts are not a
   reliable index. Use the UTC route.

6. **Aberration correction matters.** Use `LT+S` (light time + stellar
   aberration) — that's "where does it *appear*", which is what a camera records.
   Tested `NONE`/`LT`/`LT+S` against OPUS; `LT` and `LT+S` agree with it best.

7. **Saturn body centre is 699, not barycenter 6.** The existing `horizons_state`
   uses the barycenter (`KI-3`).

8. **SPICE handles time scales properly** via `utc2et`, so this stage does not
   inherit `KI-2` — but `horizons_state` still has it.

9. **Pointing is a strong prior, not truth** (`KI-5`): ~30 px absolute error,
   with ~11 px of frame-to-frame residual. Slowly varying, so ~6× better than no
   centring at all.

10. **Evaluate at shutter close, not mid-exposure.** Measured over 694 frames,
    the difference in predicted Saturn position is a **median of 0.0004 px**
    (max 1.1 px) when the lookup returns the same record. In 8 of 694 cases
    mid-exposure snapped to a *different* record, shifting the prediction by
    73–159 px. Mid-exposure is physically the more correct instant for a smeared
    frame, but the CK is sampled at shutter close, so asking for any other time
    buys ~0.0004 px and risks a 100 px error.


## 7. Validation available

The 56% of images where OPUS geometry exists is a free regression test. From the
proof-of-concept, over 359 frames, SPICE minus OPUS:

| Quantity | median | p90 \|Δ\| |
|---|---|---|
| Ring opening angle | +0.0001° | 0.048° |
| Ring-centre phase angle | +0.0043° | 0.015° |
| Sub-observer latitude | +0.0001° | 0.048° |
| Boresight vs OPUS bbox centre | +0.0000° | 0.099° |

**Caveat:** OPUS's VGISS geometry is derived from the same SEDR, so this
validates *our arithmetic*, not the underlying pointing. A boresight agreement of
0.0000° at the median is the tell.

Independent checks that don't share that weakness: projecting the predicted limb
and ring circles onto real frames and looking at them, and comparing predicted
Saturn positions against measured disc centres.
