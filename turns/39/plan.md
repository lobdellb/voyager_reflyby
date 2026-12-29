# Turn 39 — plan

*Implements `turns/39/brief.md`.*

## Ground rules

- Never commit. Never write to the pipeline database, the image pickles or `data/cache/orb_trial/`.
- Everything new is in `src/frame_checks/` and writes under `data/cache/frame_checks/`.
- `FRAME_CHECKS_ROOT` redirects a pilot run.

## Steps

| File | Does | Writes |
|---|---|---|
| `solving.py` | The trial's solve at any minimum inliers, in memory, as placements | nothing |
| `rendering.py` | Film brightness, dwell stills, the three-colour overlay | nothing |
| `inlier_video.py` | Side-by-side 8 vs 5 video, with how far apart each frame is burned in | `video/` |
| `dense_matches.py` | Each frame against 11 neighbours: raw matches, the trial's vote, and a similarity fit | `matches/*.npz`, `pairs` table |
| `rotation.py` | Robust solve for each frame's rotation error, episodes, re-vote and re-solve | `rotation_*` and `revotes` tables |
| `rotation_review.py` | Plot against pins, independent ring-axis check, stacked images, episode videos | `rotation/` |
| `indicators.py` | The five indicators per frame, and frames moved by known amounts | `indicators_min8.pkl` |
| `planted.py` | Wrong links and deleted links planted on sound frames | `planted_*.pkl` |
| `gallery.py` | Overlay stills, single frames for blinking, a labelling page | `gallery/` |
| `report.py` | `summary.md` | `summary.md` |

## Rotation sign convention

For zoom-only keypoint positions, the fit is `v_j = s R(theta) v_i + t` with the trial's `R`. If
frame k's true rotation is its schedule plus `delta_k`, then
`theta - (rot_i - rot_j) = delta_i - delta_j`. A unit test builds two frames with known `delta` and
checks this; another checks the similarity fit against a known rotation.

## Verification

1. Unit tests in `tests/test_frame_checks.py`.
2. A pilot on frames 4000–4400 first: the rotation measured at the 7 pins with rotation changes,
   and the gallery and stacked images viewed as images.
3. On the full run, check artifacts: the video's frame count against 8,808 plus the 450 dwell
   frames, the gallery images opened, `summary.md` read.
4. `inv lint` and `inv test`.
