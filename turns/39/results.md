# Turn 39 — results

*Written by Claude after the run. Numbers come from `data/cache/frame_checks/summary.md` (gitignored).
Claude checked metrics, the stacked images and samples of the gallery, but has not watched the
videos through.*

## 1. Minimum inliers 8 vs 5

`video/min_inliers_8_vs_5.mp4`: 9,258 frames (8,808 plus the 450 dwell frames), film brightness.

- The two settings place 599 frames at least 5 px apart, 241 at least 25 px and 102 at least 100 px.
- By region (frames at least 25 px apart): 28 in 0–4710, 144 of 350 in 4710–5060, 69 in 5060–6000,
  none after 6000.
- Unpinned frames with no good link: 493 at 8, 408 at 5.
- 5 also moves some isolated frames a long way on one weak link, for example frame 498 (0:16.6) by
  459 px. Whether those moves are right is for the video to show.

## 2. Rotation

**One episode, frames 4163–4252 (1980-10-29 to 10-31), the degraded-pointing window of `KI-36`.**

- **It is a per-filter pattern, not noise.** Outside the window the schedule's roll differs by
  filter within each colour sequence (around frame 4150: blue 19.6°, violet 17.1°, orange 18.4°).
  Inside it, the carried-forward rotation holds one value, 19.83°, for every frame. The measured
  errors are about −2.2° for violet, −0.4° for orange and +0.6° for blue, which restores that
  pattern.
- **It agrees with the pins.** All seven pins with a rotation change are violet frames, at −2.0 to
  −3.0°. The four with measurements read −2.6, −2.5, −2.1 and −1.9°; the other three get −2.1 to
  −2.3° from their filter's neighbours. Pins were not used in the measurement.
- **An independent check agrees.** The long axis of Saturn and its rings, measured from pixels
  alone, scatters 1.18° inside the episode with the schedule and 0.32° after correction (90
  frames). The stacked image is visibly sharper.
- **Links barely change.** Of 468 re-voted pairs touching corrected frames, 354 had at least 8
  inliers before and 360 after.

**A false start, recorded because it affects how to read the method.** With only a weak pull
toward the schedule, the solve found 10 more "episodes" of 0.8–1.7° after frame 5200. The ring axis
did not improve in any of them, and in some it got worse. They were slow drift: small biases in the
fits adding up along the chain. Detection now uses a 100× stronger pull, which keeps only 4163–4252,
and the size is then measured with the weak pull, since the strong one shrinks real errors.

Outside the episode, measured errors have a median of 0.13° and a 99th percentile of 0.86°, so
smaller real errors elsewhere cannot be ruled out, but none was confirmed.

## 3. Miss indicators

Judged on the ORB solve with pins at minimum inliers 8. Unpinned frames flagged:

| Indicator | All | 0–4710 | 4710–5060 | 5060–6000 | 6000+ |
|---|---:|---:|---:|---:|---:|
| 1a Images point elsewhere | 134 | 40 | 50 | 44 | 0 |
| 1b No image evidence | 384 | 1 | 28 | 354 | 1 |
| 2 Inconsistent | 251 | 108 | 116 | 19 | 8 |
| 3 Unstable | 1,298 | 568 | 206 | 291 | 233 |
| 4 Uncertain | 540 | 32 | 73 | 434 | 1 |
| 5 Rotation | 56 | 50 | 0 | 0 | 6 |
| Any | 1,861 | 628 | 268 | 725 | 240 |

### Planted errors

- **Moved frames (indicator 1).** On frames with 20+ supporting matches: 1% flagged at 5 px, 83% at
  10 px, 100% at 25 px and above, against 3% of the same frames unmoved. Frames with fewer than 5
  matches mostly read as "no image evidence" (70%) rather than contradicted, at any offset.
- **Wrong links (indicator 2).** Half of a sound frame's links given a known error: 0% flagged at
  5–10 px, 100% at 25 px and above, with 0% flagged before planting. The robust solve resisted the
  error in about 40% of cases, but those frames are still flagged.
- **Deleted links (indicators 3 and 4).** With no links left, frames moved a median 42 px; all 93 that
  moved over 25 px were flagged uncertain, along with 40 that did not. Stability flagged none of
  them, since a frame with no links does not move when links are dropped. One link left was enough:
  median error 0.9 px.

### By eye, on samples from each list

- **Combined and "unstable" (mostly 4710–5060):** clear misplacements, with large red and green offsets.
- **"Links disagree":** mostly real, for example frame 726, which sits off both neighbours while they
  agree with each other.
- **"Images point elsewhere":** mixed. Frames 4084–4088 alternate: some are misplaced, and others
  look aligned but are flagged because their neighbours are misplaced. The indicator says the frame
  and its neighbours disagree, not which of them is wrong.
- **Controls:** the four checked are cleanly aligned.

### What this does and does not show

- Planted errors show sensitivity: about 10 px for 1 on well-supported frames, and 25 px for 2. They
  do not give hit rates on real misses.
- "Unstable" is the noisiest flag. Over 1,000 frames carry it alone, and dropping pins as well as
  links means it also reflects how much a frame depends on one pin.
- 55 of the 109 pins are contradicted by the images, consistent with `KI-59`.
- No indicator can see a linked group sitting off-centre as a block.

The gallery has a labelling key. Labels from it would turn these into measured hit rates.

## 4. Follow-up: denoising before ORB (`KI-63`)

**Why.** Frames 5250–5725 (Nov 17–18, wide-angle, alternating colour filters; 2:55–3:11 in the
trial's videos) had no usable links, so the solve placed them by the centre-of-brightness pull,
which shifts between filters, and they jiggled. Links returned at 5726, where the camera switches
to the clear filter and the film's sky turns from grey to black. On those frames the sky sits at
−20 to −35 DN with about twice the clear frames' noise, and all 4,000 keypoints landed on sky noise.
On clear frames, scattered exact-zero sky pixels were being taken for padding, which by accident
shut the sky out of detection. Not blur: the crescent and ring edges are sharp. Detecting at native
resolution instead of the enlarged view did not help (scratch test, 30 pairs per stretch).

**Change, off to the side.** `ORB_TRIAL_PREP=denoise` (`data/cache/orb_denoise_trial/`): padding is
only zeros joined to the border, dropouts are only sub-floor runs of 9+ px, and the image is clamped
to the floor and blurred by 1 source px before the stretch. The plain trial is unchanged.

**Whole film.**

- Unpinned frames with no good link: 493 → 84; in 5250–5725, 386 → 0 of 474.
- Separate linked groups 565 → 109; frames with no links at all 519 → 88.
- Held-out pins, median error: 205 → 163 px (5060–6000: 463 → 118; before 4710: 50 → 67, worse
  mostly in 4163–4330, the rotation episode, where the denoised run finds more links measured under
  a scheduled rotation that is ~2° off — a guess, not tested).
- Consecutive-frame edge correlation, median, plain → denoised: 5214–5723 0.15 → 0.65 (the film:
  0.65); 4330–4690 0.54 → 0.58; 4776–5104 0.07 → 0.18 (both still bad); elsewhere equal.
  This cannot see a group off-centre as a block.
- 1,149 frames placed 25+ px apart, listed with video times in
  `data/cache/frame_checks/video/orb_plain_vs_denoise.txt`.
- The blemish map flags 3–4× more bins: with the sky eligible, more keypoints fall on the cameras'
  fixed marks (22% of wide-angle keypoints removed, up from 5%).

**To watch:** `data/cache/frame_checks/video/orb_plain_vs_denoise.mp4` — plain left, denoised right,
gamma 0.5, dwell stills included. The miss indicators and gallery rerun on the denoised links are in
`data/cache/frame_checks_denoise/`.

**Frame checks on the denoised links** (`data/cache/frame_checks_denoise/summary.md`), unpinned
frames flagged, plain → denoised:

| Indicator | All | 5060–6000 | 6000+ |
|---|---|---|---|
| 1a images point elsewhere | 134 → 57 | 44 → 8 | 0 → 5 |
| 1b no image evidence | 384 → 40 | 354 → 1 | 1 → 0 |
| 2 inconsistent | 251 → 152 | 19 → 12 | 8 → 2 |
| 3 unstable | 1,298 → 1,846 | 291 → 700 | 233 → 208 |
| 4 uncertain | 540 → 99 | 434 → 6 | 1 → 5 |
| 5 rotation | 56 → 195 | 0 → 0 | 6 → 163 |

"Unstable" rises because 5250–5725 is now one long chain held by few pins (its re-solves drop
pins). The rotation flags after 6000 come from 7 false episodes in 7817–8752: correcting them makes
the ring long-axis scatter worse. The real episode, 4163–4252, is found again (scatter 1.19° →
0.30°), and its size now reads −2.7° to −3.3° on the pinned frames, against the pins' −2° to −3°.
Planted-error sensitivity is unchanged. 4710–5060: every unpinned frame carries some flag.

## 5. Verdict (2026-11-08)

By eye, the denoised preparation is vastly better and fixes the 5250–5725 stretch, and the rotation
correction for 4163–4252 works pretty well. Both are to be built into the pipeline.
