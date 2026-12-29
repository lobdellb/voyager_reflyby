# Single-filter dwell options to enhance

*Moved here from the repo root on 2026-12-25, as the trial turn 46 follows from.
The script it cites, `scratch/single_filter_enhance.py`, lived in gitignored
`scratch/` and is not in the repo.*

Hand-picked by Bryce (2026-11-24) from `output/dwell-options/`: single-filter frames
whose contrast is worth trying to recover. Listed as given.

C3494401, C3495926, C3497511, C3483201, C3487158, C3487903, C3487639, C3487917,
C3492654, C3492658, C3492707, C3492714, C3492728, C3492734, C3492746, C3492756,
C3492803, C3492817, C3492821, C3492832, C3492836, C3492840, C3492844, C3493316,
C3493320, C3493334, C3493638, C3493644, C3493654, C3493701, C3493827, C3493845,
C3493940, C3494048, C3494100, C3494104, C3494116, C3497504

38 ids. Two are not in the archive at all (no product with that id was ingested):

| Given | Nearest dwell candidate (one digit off) | That frame |
|---|---|---|
| C3493940 | C3493910 | 1980-11-12 19:50:58, WA GREEN 0.24 s |
| C3495926 | C3495626 | 1980-11-13 09:42:10, WA ORANGE 1.44 s |

The trials below use the guesses, marked "(typo guess)"; correct them here if they
are wrong.

## Results (2026-11-24 trial)

Off-pipeline: `scratch/single_filter_enhance.py` (~40 s). It reads the DB read-only, the
ingest pickles and the `repair_mask` reseau masks, and writes only to
`output/single_filter_enhance_20261124/`:

- `NN_<yyyymmdd_hhmm>_<id>/` — one folder per frame, in time order, holding full-res
  (1000 px) PNGs `0_pipeline.png` … `7_gamma_clahe.png`.
- `_sheets/NN_<id>.png` — all eight side by side, for comparing.
- `index.csv` — per frame: camera, filter, exposure, the sky level/noise it found, the
  target fraction and the fraction of saturated pixels.

### Preparation (shared by every method except 0)

1. **Reseau marks filled.** The archive's reseau repairs leave soft dark smudges, which
   every local-contrast method turns into rings. The `repair_mask` discs, grown by 4 px,
   are filled from their surroundings (OpenCV `inpaint`, Telea).
2. **Saturation removed.** The archive writes 32767 where the vidicon saturated. That
   value, plus a 25 px band around it (the bleed ramps up towards it), is treated as no
   data and drawn black. **This alone is the fix for the NA frames 02–05:** a small
   saturated corner was setting the pipeline's white point, so the whole disc rendered
   near-black.
3. **Sky vs scene.** Sky is claimed only when the sigma-clipped background sits near
   0 DN (calibrated sky does), its noise is < 20 DN, it covers > 10 % of the frame, and
   something stands > 8σ above it. Otherwise the whole frame is scene. Without this, the
   dim night side and the ring shadow (31, 33) were blacked out as "sky". Only 7 of the
   38 have real sky (01, 06, 08, 15, 16, 37, 38).
4. **Statistics from the target only.** Black/white points come from the target's
   0.5/99.9 percentiles, not the frame's. Where there is sky, it is drawn black.

### Methods

| # | Name | What it does |
|---|---|---|
| 0 | pipeline | The dwell sheet's p1/p99 (`triage.stretch_pipeline`), for reference. No preparation. |
| 1 | target_linear | Linear between the target's own 0.5 and 99.9 percentiles. |
| 2 | target_gamma | Sky to black, white at target p99.9, then a power curve chosen so the target's median lands at mid-grey. It expands a bright, flat disc (γ ≈ 2–3) and pulls up a dim one. |
| 3 | highpass | Log space: a local mean over the target only (30 px Gaussian, normalised so sky never bleeds in), with the detail around it boosted ×5. |
| 4 | flatten | Log space: divides out the large-scale shading (60 px) and keeps 15 % of it, so limb darkening and illumination gradients go. |
| 5 | tonemap | Edge-preserving local tone map: a self-guided filter (r = 24) splits base from detail in log space; base ×0.3, detail ×5. Because the guided filter keeps ring/disc edges in the base, it halos much less than 3 or 4. |
| 6 | clahe | Contrast-limited adaptive histogram equalisation (clip 2.5, 8×8 tiles, 16-bit) on the target-linear image, after a 0.8 px denoise. |
| 7 | gamma_clahe | 2, then a mild CLAHE (clip 1.5, 4×4 tiles). |

Every detail-boosting method first smooths the detail layer by 0.8 px, so the boost
lands on cloud structure rather than pixel noise.

### What I saw

- **Best at recovering cloud bands: 5 (tonemap) and 6 (clahe).** Examples: 02, 03, 28
  (the wavy band edge), 08 and 20 (the CH4 frame's banding).
  - Tonemap shows the most structure, but on the noisier frames (28, 31, 33) it looks
    grainy and over-processed.
  - CLAHE looks more natural, but can go blotchy in tile-sized patches on a smooth
    disc (08).
- **Best natural-looking compromise: 7 (gamma_clahe), then 2 (gamma).** They keep the
  globe's shading and tonal order, while showing the bands clearly more than 0.
- **3 (highpass) and 4 (flatten) are the weakest.** They leave bright rims along the
  limb and ring edges, and amplify sky noise. I'd drop them.
- **1 (target_linear) is the minimum fix.** For 02–05 it is already a huge improvement,
  purely from (2) above.
- **Noise-limited frames:**
  - 33 (C3494104, ring shadow, 0.36 s BLUE) has very little signal; every method mostly
    shows noise, and the pipeline version is about as good.
  - 31's night side is similar.
- **Camera blemishes appear.** The camera's fixed blemish rings (small "donuts", e.g.
  02, 03) and the 03 horizontal dropout line (KI-25) become visible under 5 and 6.
  They are in the data.
- **Artefact of mine:** reseau marks that sit on the frame's own edge can't be filled
  from outside, and show as small black notches along the borders. This is fixable if a
  method is kept.

### If one is taken forward

I'd pick between 5, 6 and 7 per frame. They are stretches, so they could join
`triage.STRETCH_BY_NAME` and be chosen per dwell still the same way. The preparation
steps (saturation band, sky test) are what make any of them work.
