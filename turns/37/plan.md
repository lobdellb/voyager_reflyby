# Turn 37 — plan

*Implements `turns/37/brief.md`. The brief holds the reasons; this file holds the steps.*

## Ground rules

- Never commit. Never write to `data/cache/voyager_cache.sqlite` or the image pickles;
  open the database with SQLite `mode=ro`.
- All trial output goes to `data/cache/orb_trial/` (gitignored).
- Every step is resumable and can be rerun alone.

## Geometry

This is the part most likely to go silently wrong, so it is written down once here and
tested against `export.place_on_canvas`.

A placement is `Transform(zoom, rotation_deg, center_row, center_col)`. With `z`, `R` and
`c0` taken from the base layer, a source pixel `p` lands at canvas offset

```
w = R (p − c) z,   where c = c0 + x / z     (x is the register-style delta)
  = R (p − c0) z − R x
```

Let `y = R x`, the correction expressed in rotated canvas axes. A scene point seen at `p_i`
and `p_j` lines up when `w_i = w_j`, which gives one linear equation per link:

```
y_j − y_i = d_ij,   where d_ij = R_j (p_j − c0_j) z_j − R_i (p_i − c0_i) z_i
```

Rows and columns separate. After solving, `x = Rᵀ y` and `c = c0 + x / z`. Pins and the CoG
target convert the same way: `y = R (target − c0) z`.

## Steps

Code is in `src/orb_trial/`, with one file per step and all knobs in `config.py`.

| Step | File | Reads | Writes |
|---|---|---|---|
| 0 | `frames.py` | Pipeline DB (read-only), pickles | Frame table, and the view and stretch helpers |
| 1 | `step1_features.py` | Frames | `features/<product>.npz`: keypoints in view, source and canvas coordinates, plus descriptors |
| 2 | `step2_blemishes.py` | Features | Per-camera map of source pixels where keypoints recur, as an array and a PNG |
| 3 | `step3_links.py` | Features, blemish map | `links` table: one row per frame pair attempted, including failures |
| 4 | `step4_solve.py` | Links | `solutions` table: one placement per frame per solve variant, plus link residuals |
| 5 | `step5_evaluate.py` | Solutions | Hold-out pin errors, baselines, review queue and hit curve |
| 6 | `step6_render.py` | Solutions, pickles | Side-by-side videos and per-frame correlation scores |
| 7 | `step7_report.py` | All of the above | `report/summary.md` and figures |
| n/a | `inspect_pair.py` | Features | A picture of the matches for any one pair, for taking a result apart |

### Step 3: per-link consensus

Ratio-test matches give candidate shifts. The link's shift is the mean of the largest group
agreeing within a tolerance, a deterministic vote. Each row also keeps what is needed to
judge it: inlier and match counts, runner-up group size, inlier spatial spread, the fitted
residual rotation and scale, and whether the inliers sit still in source pixels (a sign of a
camera-fixed artifact).

### Step 4: solve

Weighted sparse least squares with graduated robust reweighting (Cauchy loss, tightening
over rounds so an early bad link cannot lock in). Variants:

- `no_pins`: links and CoG pull only.
- `all_pins`: all pins as anchors.
- `fold_0` to `fold_4`: pins with one fifth held out.
- `no_robust`: `all_pins` without reweighting, to show what the robust step contributes.
- `no_cog`-style sensitivity: `lambda` sweep, reported rather than tuned.

### Step 5: evaluation

- Hold-out error at pins, against `base` and `register` on the same frames.
- Review queue ranking from residuals and link support, and how much of a queue is needed
  to reach frames that disagree with pins.
- Agreement between the solve and `register` across the film, to locate disagreements.

### Step 6: render

A fast warp reproducing `place_on_canvas` geometry at reduced size, checked against the real
function on real frames. It writes two side-by-side videos:

- current film vs. `all_pins`
- `register` only vs. `no_pins`

It also computes correlation between consecutive frames for each placement.

## Tasks and notebook

- `inv orb-trial` runs everything, skipping finished steps. `inv orb-trial-features`,
  `-blemishes`, `-links`, `-solve`, `-evaluate`, `-render` and `-report` run up to that step,
  each declaring its predecessor.
- `inv orb-trial-inspect` draws one pair.
- `inv notebook-orb-trial` launches the diagnostics notebook.

## Verification

1. Unit tests in `tests/test_orb_trial.py`: geometry against `place_on_canvas`, shift recovery
   on synthetic images, vote behaviour, the five-frame solve example, and read-only access.
2. A 200-frame run before the full run, checking recovered shifts against current placements.
3. On the full run, check artifacts rather than task exit: row counts, and rendered frames
   viewed as images.
4. `inv lint` and `inv test`.
5. Report only what was measured, including failures.
