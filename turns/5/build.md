# Turn 5 — Scale continuity across the camera transitions

<!--
Delta for this turn. System description lives in /SPEC.md; issue catalog in
/KNOWN_ISSUES.md. Background reasoning in
turns/5/what_to_improve_next_discussion.md.

Revision 2: incorporates the recipe name, the z_NA parameter, parameterized
regime bounds, "sit small in frame", highest-fidelity resampling, and DB-backed
per-frame scaling records. The maths in §3 has been re-expressed in terms of
output scale (§3.2), which makes the no-pop property structural rather than a
condition to be satisfied. Every figure below is measured against the real
geometry over all 9,802 export frames.
-->

## 1. Goal

Remove the two violent apparent-size jumps at the narrow↔wide camera
transitions by rescaling frames on a continuous schedule, so Saturn's on-screen
size never pops.

Done means: a rendered video, `saturn_centered_scaled`, in which Saturn's
displayed diameter is **continuous across both cutovers** and **monotonic**
through approach and departure, with the per-frame scaling recorded in the
database so it can be referenced later.


## 2. Why now

The turn-4 `saturn_centered` video contains two instantaneous size
discontinuities, measured from `spice_geometry`:

| boundary | before | after | jump |
|---|---|---|---|
| Nov 1 (NA → WA) | 471 px radius | 63 px radius | **7.5× shrink** |
| Nov 25 (WA → NA) | 63 px radius | 453 px radius | **7.1× growth** |

Saturn swells through October, abruptly collapses at the moment of closest
approach, grows again, then abruptly explodes. Largest measured defect in the
current output — see `turns/5/what_to_improve_next_discussion.md` §1.

The cause is `CAMERA_SWITCH_START/END` being a hard *date* window applied to two
cameras whose plate scales differ by 7.5×, with no scale compensation. The dates
themselves are sound: Saturn's angular diameter at the two boundaries is 0.4238°
and 0.4270°, against a narrow-angle field of 0.4496° — the switches already land
almost exactly where the planet stops fitting. **Only the rescaling is missing.**


## 3. The maths

### 3.1 Notation

| symbol | meaning |
|---|---|
| `s_NA = 0.0004496` | narrow-angle plate scale, deg/px (GEOMED, from PVL) |
| `s_WA = 0.00337` | wide-angle plate scale, deg/px |
| `R = s_WA / s_NA = 7.4956` | the plate-scale gap |
| `θ(t)` | Saturn's true angular **diameter**, deg — camera-independent, from `spice_geometry` |
| **`σ(t)`** | **output scale**: deg per *canvas* pixel — the quantity actually scheduled |
| `z` | magnification applied to a source frame, `z = s_cam / σ` |

### 3.2 Schedule the output scale, not the zoom

The scheme is easier to reason about — and safer — when expressed as a schedule
on `σ` rather than on per-camera zoom. Saturn's displayed diameter is

```
D(t) = θ(t) / σ(t)          [canvas px]
```

which **contains no camera term at all**. So if `σ` is continuous, `D` is
continuous, and a pop at a camera change is *structurally impossible* rather
than something we arrange. Each frame then derives its own magnification:

```
z = s_cam / σ(t)
```

The no-pop condition from the earlier draft, `z_WA = R · z_NA`, falls out
automatically — verified numerically: at the cutover `σ` gives `z_NA = 0.660`
and `z_WA = 4.947`, whose ratio is `7.4956 = R` exactly.

This is the same scheme you proposed, re-expressed. It also generalizes for
free: any frame from either camera at any instant has a well-defined `z`, which
matters for §5's database records.

### 3.3 Anchors

Three anchor values of `σ`, all derived from one tunable:

| anchor | value | meaning |
|---|---|---|
| `σ_start` | `s_NA` = 0.000450 | narrow-angle native; no rescaling at the extremes |
| **`σ_cut`** | `s_NA / z_NA_cut` = 0.000681 | at both cutovers |
| `σ_closest` | `s_WA` = 0.003370 | wide-angle native at closest approach |

**`z_NA_cut = 0.66` is the single tunable** (§3.7). Everything else follows.

### 3.4 The four regimes

| regime | span | camera | `σ` from → to | `z` from → to |
|---|---|---|---|---|
| A — approach | start → cut 1 | NA | `s_NA` → `σ_cut` | 1.00 → 0.66 |
| B — closing | cut 1 → closest | WA | `σ_cut` → `s_WA` | 4.947 → 1.00 |
| C — receding | closest → cut 2 | WA | `s_WA` → `σ_cut` | 1.00 → 4.947 |
| D — departure | cut 2 → end | NA | `σ_cut` → `s_NA` | 0.66 → 1.00 |

Regimes B and C describe the wide-angle magnification falling to native and
rising again; the wide-angle frame is enlarged throughout that period, and
"native" (`z = 1`, full field visible) occurs only at closest approach.

### 3.5 Interpolate in log θ, not in time

Within each regime, parameterize by Saturn's angular size rather than clock time:

```
u = (log θ − log θ_start) / (log θ_end − log θ_start)      ∈ [0, 1]
σ = σ_start · (σ_end / σ_start) ^ u
```

**This is load-bearing.** From `D = θ/σ`:

```
d(log D) / d(log θ)  =  1 − d(log σ) / d(log θ)
```

so displayed size is monotonic exactly when `θ` grows faster than `σ` coarsens.
Interpolating on *time* instead does not have this property — an earlier draft
made Saturn shrink 886 → 540 px during the first week of approach while the
spacecraft was closing. Tying `σ` to `θ` cannot produce that failure.

**Verified over all 9,802 export frames**, not just sample dates:

- approach: **5,973 / 5,973** steps non-decreasing
- departure: **3,827 / 3,827** steps non-increasing
- displayed diameter range: **143 → 11,345 px**

### 3.6 Measured schedule

| date | θ (deg) | cam | z | displayed px | resolution |
|---|---|---|---|---|---|
| Aug 25 | 0.066 | NA | 0.995 | 145 | 99% |
| Oct 15 | 0.182 | NA | 0.795 | 321 | 80% |
| Oct 28 | 0.331 | NA | 0.697 | 513 | 70% |
| **Nov 1 — cut 1** | 0.424 | NA→WA | 0.660 → 4.947 | **622 → 622** | 20% |
| Nov 5 | 0.665 | WA | 4.215 | 832 | 24% |
| Nov 9 | 1.445 | WA | 3.200 | 1372 | 31% |
| Nov 12 — closest | 38.2 | WA | 1.000 | 11345 | 100% |
| **Nov 25 — cut 2** | 0.427 | WA→NA | 4.947 → 0.660 | **627 → 610** | 66% |
| Dec 15 | 0.159 | NA | 0.997 | 352 | 100% |

**On the 2.68% at cut 2** — the two frames straddling that boundary are not
simultaneous, and `θ` genuinely changes between them. `σ` itself is continuous
to 0.01%. The acceptance test in §9 therefore checks `σ`, not `D`; testing `D`
would be testing the passage of time.

### 3.7 What it costs, and the one dial

- **The approach is compressed.** Over regime A, `θ` grows 6.9× but displayed
  size grows only 4.6×. The sense of approach is attenuated ~1.5× in exchange
  for eliminating the pop.
- **The wide-angle period is soft**, bottoming at 20% of native resolution at
  cut 1 and recovering to 100% at closest approach. Unavoidable: matching scale
  across a 7.5× plate-scale gap requires enlarging the wide-angle frame.

| `z_NA_cut` | `z_WA_cut` | worst resolution | approach compression |
|---|---|---|---|
| **0.66** (default) | 4.95 | 20% | 1.5× |
| 0.50 | 3.75 | 27% | 2.0× |
| 0.40 | 3.00 | 33% | 2.5× |
| 0.33 | 2.50 | 40% | 3.0× |

Sharper wide-angle imagery is bought with a more compressed approach.


## 4. Scaling happens after centring

Confirmed, and it is exactly what the implementation does — but by a cheaper
route that is provably identical.

**The equivalence.** Scaling the centred canvas about its centre, versus scaling
the source and pasting at a corrected offset, give the *same* offset:

```
scale-then-paste :  canvas/2 − z · saturn_row
centre-then-scale:  canvas/2 + z · ((canvas/2 − saturn_row) − canvas/2)
```

These are algebraically the same expression, and were checked numerically on a
real frame — identical to 1e-9. Saturn sits at the centre of the scaling, so it
is the fixed point and stays put.

**Why not literally scale the finished canvas.** At `z = 4.947` that means
resampling a 2000² canvas to 9894² and cropping back — 98 Mpx per frame, almost
all of it black margin that gets thrown away. Scaling the source instead is
150× cheaper for the same output.

**Consequences that must be implemented:**

1. **Saturn's predicted position scales too.** `saturn_col/row` are in *source*
   pixels; after scaling, Saturn is at `z · (saturn_row, saturn_col)`, so

   ```
   offset = ( canvas/2 − z · saturn_row,  canvas/2 − z · saturn_col )
   ```

   Getting this wrong breaks centring in proportion to the zoom — subtly on
   approach, badly at the cutover. It gets its own test.

2. **Crop before resizing.** Only `canvas / z` source pixels are ever visible
   (404 px at maximum zoom). Crop that window — centred on Saturn's predicted
   position, padded where it runs off the source — then resize the crop to the
   canvas. Same result, 150× fewer pixels touched.

### 4.1 Resampling fidelity

- **Lanczos** for both directions (`Image.Resampling.LANCZOS`), the highest
  quality Pillow offers. Pillow scales the filter support on downscale, so this
  is a correct area-weighted reduction, not naive subsampling.
- **Resample in float32, before the percentile rescale.** Resampling models an
  optical/geometric mapping, which acts on linear radiance; the percentile
  rescale is a display transfer function with clipping, and clipping before
  averaging is wrong. So: `float32 source → crop → Lanczos resize (PIL mode
  "F") → percentile rescale → uint8`. One quantization, at the end.
- Ringing near hard edges is the known Lanczos artifact; on a limb against black
  it may show as a faint halo. Worth a look in the slice render; bicubic is the
  fallback if it is objectionable.


## 5. Database records for the scaling

The export is deliberately untracked, so the scaling is computed by a **new
pipeline stage** and merely *consumed* by the recipe. That keeps it inspectable,
resumable and traceable in the usual way, and means changing `z_NA_cut` costs a
`mark-dirty` and a few seconds rather than a re-render.

**Stage `saturn_centered_scaled`** — depends on `ingest`, `qc`, `spice`.

Table `saturn_centered_scaled`, one row per `is_used` image:

| column | meaning |
|---|---|
| `product_id` | TEXT PK |
| `regime` | `A`/`B`/`C`/`D` |
| `theta_deg` | Saturn's angular diameter |
| `output_scale_deg_px` | `σ` — the scheduled quantity |
| `zoom` | `z = s_cam / σ` for *this image's own* camera |
| `displayed_diameter_px` | `D = θ / σ` |
| `scaled_saturn_col`, `scaled_saturn_row` | Saturn's position after scaling |
| `paste_col`, `paste_row` | final integer paste offset |
| `crop_window_px` | source window actually needed |

Rows are written for **every** `is_used` image, including ones the camera-by-date
rule will not select — `σ` is camera-independent, so `z` is well defined for
either camera at any instant, and having the counterfactual recorded makes
"what if we switched on a different date" answerable from a query.

Consistent with the turn-3 precedent, **no derived flags are stored**: whether a
frame is export-selected follows from `image_time` and `instrument_name`, so it
stays a query rather than a column.

Config changes do not auto-dirty the stage; the operator runs
`inv mark-dirty saturn-centered-scaled`.


## 6. Scope — what to build

1. **Stage `saturn_centered_scaled`** and its table (§5), with the four-regime
   `σ` schedule (§3).
2. **`inv saturn-centered-scaled`** task, dependencies declared.
3. **Recipe `saturn_centered_scaled`** in the export: reads `zoom` and the paste
   offset from the table, crops, resamples, pastes.
4. **Generalize the recipe contract** from `offset(row) → (r, c)` to
   `placement(row) → (zoom, offset)`. `basic` and `saturn_centered` return
   `zoom = 1`. This keeps all three recipes renderable and comparable over one
   shared frame list, which is what makes `--compare` meaningful.
5. **Config**: `SCALE_Z_NA_CUT = 0.66`, regime boundary epochs (cut 1, closest
   approach, cut 2) — all parameters, per §7.
6. **Diagnostic notebook** panel: `σ`, `z` and `D` vs time, with the regime
   boundaries marked; plus the monotonicity and continuity checks as numbers.
7. **Tests** (§9).
8. **`SPEC.md`** and **`KNOWN_ISSUES.md`** updated.


## 7. Parameters

All in `config.py`; all changeable without touching code.

| parameter | default | effect |
|---|---|---|
| `SCALE_Z_NA_CUT` | `0.66` | the one dial — sets `σ_cut`, hence worst-case blur and approach compression (§3.7) |
| `SCALE_REGIME_B_START` | cut 1 (Nov 1) | where regime B begins |
| `SCALE_REGIME_B_END` | closest approach (Nov 12 23:46) | where regime B ends and `z` reaches native |
| `SCALE_REGIME_C_START` | closest approach | mirror of B |
| `SCALE_REGIME_C_END` | cut 2 (Nov 25) | |
| `SCALE_RESAMPLE_FILTER` | `LANCZOS` | fallback to `BICUBIC` if ringing is objectionable |

Regime B runs to closest approach as specified, but its bounds are parameters so
ending it earlier — holding `z = 1` across the encounter for full native
resolution — is a config change, not a code change.


## 8. Decisions already made

- **Recipe and stage are both named `saturn_centered_scaled`.**
- **Scaling is applied after centring**, implemented as crop → resize → paste,
  proven equivalent in §4.
- **Schedule `σ`, derive `z`.** No-pop becomes structural.
- **Interpolate in `log θ`.** Monotonicity depends on it.
- **Keep the existing cutover dates.** They already sit where Saturn stops
  fitting the narrow-angle frame.
- **Canvas stays 2000 px and the approach imagery sits small in frame.**
- **A global zoom profile over the whole flyby was considered and rejected** —
  75% of frames sit in a disc regime with only a 7× dynamic range.
- **Downscaling near closest approach is not an option.** The narrow-angle frame
  covers ~4% of Saturn's width there; fitting the whole planet would render a
  small grey square on a black canvas.
- **`basic` and `saturn_centered` are unchanged** and remain renderable.


## 9. Done when

- **`σ` is continuous across both cutovers to < 0.1%** (measured: 0.01%). This,
  not `D`, is the pop test — see §3.6.
- Displayed diameter is **monotonic** across all rendered frames on approach and
  departure (measured: 9,800 / 9,800 steps).
- A rendered video shows no visible size pop at either transition.
- **Centring still holds at every zoom level** — Saturn at canvas centre through
  both cutovers, with the scaled-position correction in place.
- `saturn_centered_scaled` has a row for every `is_used` image, and the stage is
  resumable and dirty-able like every other.
- Tests cover: regime endpoints, `z_WA = R · z_NA` at the cutovers, `σ`
  continuity, monotonicity, the scaled paste offset, and crop-then-resize
  agreeing with naive full-frame resize on a small case.
- `uv run pytest` passes; `SPEC.md` and `KNOWN_ISSUES.md` updated.


## 10. Open questions

1. **Does the approach look right sitting small?** At `σ_start` Saturn is 145 px
   on a 2000 px canvas, inside a source frame occupying half the canvas width.
   Intended, but worth confirming on a slice before the full render.
2. **Lanczos ringing** on the limb against black — check on the slice.
3. **Render cost.** Crop-then-resize keeps it bounded, but the per-frame cost
   should be measured on the slice before committing to a full run.


## 11. References

- `turns/5/what_to_improve_next_discussion.md` — why this was chosen first, and
  the 75% / 23.5% / 1.4% regime analysis.
- `turns/4/brief.md`, `turns/4/plan.md` — the export this extends.
- `/SPEC.md` § *Export & compilation*, § *Stages*.
- `/KNOWN_ISSUES.md` — KI-5 (pointing error is magnified by `z_WA`, up to ~150 px
  at cut 1; worth watching in the result).
- All figures measured against the populated cache DB; none required re-reading
  images.
