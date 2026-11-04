# Turn 37 — results of the ORB trial

*Written by Claude after the run. The full tables are generated in
`data/cache/orb_trial/report/summary.md`, which is gitignored; this note holds the conclusions.
The videos have not been watched by anyone yet, and Claude only checked stills and metrics.*

## Short version

ORB plus the all-frames solve works well on about three quarters of the film (frames 0–4000 and
6000–8808), and it fails in the stretch where placement is hardest. It is not a replacement for `register` as it stands, but its
links look like a better measurement of frame-to-frame shift than the film's own.

## What was run

All 8,808 film frames: 44,021 pairs measured (offsets 1, 2, 3, 5, 8), 13.3 million keypoints.
With two workers, features took 9 minutes, links 10 minutes, each solve under a second, and
rendering 11 minutes.

## Results

### Coverage

86% of links are usable. 562 frames (6.4%) have no accepted link. Failure is concentrated:

| Frames | Median zoom | No accepted link | Edge corr., film | Edge corr., ORB | Film under 0.2 | ORB under 0.2 |
|---|---:|---:|---:|---:|---:|---:|
| 0–4000 | 0.89 | 0% | 0.775 | **0.797** | 70 | **25** |
| 4000–4500 | 4.08 | 6% | 0.488 | 0.518 | **19** | 67 |
| 4500–5000 | 2.86 | 15% | 0.499 | 0.549 | 160 | 155 |
| 5000–5500 | 3.13 | 52% | **0.659** | 0.210 | **67** | 244 |
| 5500–6000 | 3.54 | 35% | **0.650** | 0.559 | **6** | 189 |
| 6000–8808 | 0.92 | 0% | 0.637 | 0.646 | 8 | 11 |

Edge correlation is between consecutive rendered frames. Links also fail when the scheduled
rotation changes: 89% are usable under a 1° change, 60% at 1–5°, 22% over 5°. Across a camera
change only 11% are usable, out of just 38 attempts.

### Link quality

Against the film, usable links have a median difference of 3.5 px, with 85% within 10 px. Where
the two differ by at least 5 px, the link's shift lines the frames up better in 75–97% of
sampled pairs, depending on zoom and link length (60 pairs per group).

The inlier count is a useful warning, up to a point. With 1–3 inliers, the median difference
from the film is 602 px. It is 10 px at 4–8, and about 3–4 px from 16 upward, where more inliers
stop helping.

### Hand pins

| Placement | Median error, px | Within 25 px |
|---|---:|---:|
| SPICE | 257 | 2% |
| `register` | 140 | 39% |
| ORB, pin held out | 205 | 7% |
| ORB, no pins | 295 | 8% |

ORB is closer than `register` on 38 of 109. On this measure it loses, but the measure has
problems in both directions:

- 86% of pins sit in frames 4000–6000, where ORB's links are weakest.
- 37 of the 109 pins are on frames with no accepted link once the pin is held out. Their median
  ORB error is 540 px, against 320 px for `register`. For the 66 linked to an anchor, it is
  70 px against 27 px.
- Pins are probably authored as nudges from `register`'s position, which would flatter it:
  some have a `register` error near zero.
- Pins are imprecise. On all 20 usable links joining two pinned frames, the link lines the frames
  up better than the pins do (edge correlation 0.328 vs. 0.108), with a median gap of 68 px.
  One pair viewed directly (4075 → 4078) has its inliers on Saturn's rings and visible fringes
  under the pins.

### Review queue

The top 5% of the queue is 95% frames 4000–6000, so it mostly says "this stretch is hard". Of
the 691 frames where ORB's placement correlates under 0.2 with the previous frame, it catches
45% in the top 5%, 81% in the top 10%, and 97% in the top 20%. These two measures are not
independent, since both follow link failure. Treat this as promising, not proven.

## Mistakes and wrong guesses along the way

Recorded because they affect how far to trust the numbers.

- **Fork deadlock.** Forking after OpenCV started threads hung the workers. Fixed with `spawn`.
- **Blemish filter deleted Saturn.** An absolute threshold flagged the region Saturn occupies all
  mission, removing 60% of keypoints. It is now a local-spike test with a regression test, and
  every result here is from after the fix.
- **FAST threshold.** The default of 20 finds almost nothing here. The threshold of 3 was chosen
  on 150 random pairs, using agreement with the film. That leans slightly toward the film, and
  those pairs were not excluded from later scores, though they are a tiny share of the 44,021.
- **Two wrong hypotheses.** Detection scale did not matter. A stronger CoG pull did not help the
  pins, and made them worse.
- **Drag explains little of the disagreement.** On offset-1 links, film-minus-link does correlate
  with the CoG gap (slope 0.015 vs. an expected 0.023, correlation 0.26), but removing it only
  moves the median difference from 1.67 to 1.52 px. The rest is unexplained.

## What this does not show

- No independent ground truth exists. Edge correlation is a proxy, and it can favour alignment
  of bright edges, including frame boundaries.
- The head-to-head sampled only links that disagree with the film. Most links agree.
- The solve is translation only. Rotation errors appear as failed links, which may be a large
  part of the failure in frames 5000–6000, but that is untested.

## Suggested next steps, in order

1. **Watch `data/cache/orb_trial/video/film_vs_orb_all_pins.mp4`**, particularly frames 0–4000
   (0:00–2:13) and 5000–6000 (2:47–3:20). The film runs 30 frames a second. That is the real test.
2. **Look at why 5000–6000 fails.** `report/link_examples/` and `inv notebook-orb-trial` show
   individual links. The first things to test are a rotation-tolerant vote and whether these
   frames share enough content at all.
3. **Treat pins as soft.** Right now a pin overrides links that disagree with it. Given the pair
   check, a pin should probably carry a tolerance of tens of pixels, or a pin-and-links solve will
   bend good links to fit it.
4. **Try a hybrid.** Feed correlator shifts in as a second source of links where ORB has none.
   The solve doesn't care where a link came from, and `register` scores better in 5000–5500 on
   edge correlation, though many of the pins are in that stretch too.
