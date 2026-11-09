# Turn 38 — results of the SIFT trial

*Written by Claude after the run. The full tables are generated in
`data/cache/trial_comparison/comparison.md` and `data/cache/sift_trial/report/summary.md`, both
gitignored; this note holds the conclusions. Claude only checked metrics, a few stills and contact
sheets. After this note was written, Bryce watched the SIFT video and said it is worse than ORB's.*

## Short version

SIFT does not replace ORB. It is worse across most of the film, slower, and much larger on disk. In
frames 4710–5060, the stretch Bryce picked out by eye, it is slightly better, and it finds different
links from ORB. Using both there could cut the hand pins needed from at least 82 to at least 27,
though that combined solve has not been run.

## What was run

All 8,808 film frames and the same 44,021 pairs as ORB, using the same vote, solve, evaluation and
render code. SIFT used sigma 1.2, contrast threshold 0.00125 and edge threshold 100, with at most
4,000 keypoints per frame. The run finished on its first attempt.

| Step | ORB | SIFT |
|---|---:|---:|
| Features, wall clock | 9 min | 81 min |
| Links, wall clock | 10 min | 44 min |
| Render, wall clock | 11 min | 13 min |
| Feature files | 0.7 GB | 7.8 GB |

The whole SIFT run took 2 h 21 min.

## The brief's questions

### 1. Does SIFT link more frames than ORB?

Not overall: 62% of its links are usable against ORB's 86%. In the hard stretch it is slightly ahead.

| Frames | Usable, ORB | Usable, SIFT | No accepted link, ORB | No accepted link, SIFT |
|---|---:|---:|---:|---:|
| 0–4710 | 91% | 75% | 44 | 101 |
| **4710–5060** | **33%** | **36%** | **100** | **79** |
| 5060–5500 | 32% | 27% | 236 | 277 |
| 5500–6000 | 56% | 49% | 175 | 208 |
| 6000+ | 96% | 51% | 7 | 285 |

The losses are not from finding fewer keypoints. After frame 7000 SIFT finds somewhat fewer than ORB,
and between 6000 and 6500 it finds more, yet it gets far fewer inliers throughout: 15 against 45
between 6000 and 6500, and 8 against 41 between 7000 and 7500. Why its matches are weaker on these
frames has not been established.

### 2. Where both link and disagree, which lines the frames up better?

Where both are usable they mostly agree: the median gap is 0.7–1.8 px, depending on the stretch.
Where they differ by at least 5 px, this is the share of sampled pairs each one wins on edge
correlation:

| Frames | Disagreeing links | ORB better | SIFT better |
|---|---:|---:|---:|
| 0–4710 | 486 | 37% | 63% |
| 4710–5060 | 72 | 48% | 52% |
| 5060–5500 | 27 | 67% | 33% |
| 5500–6000 | 112 | 92% | 8% |
| 6000+ | 291 | 58% | 42% |

So 4710–5060 is a tie. The 5500–6000 result has a specific cause: in 96 of those 112 disagreements,
SIFT's inliers stayed fixed in source pixels while the scene moved, and none of ORB's did. In the one
pair viewed, 5783 → 5784, the 92 inliers sit in a block across Saturn's dark disc and bright crescent,
with a source shift of 0.2 px. The runner-up shift has 57 votes, and many of the rejected matches on
the rings run in a consistent direction, though nothing checked that they are the runner-up's votes.
That looks like SIFT locking onto a pattern fixed to the camera. Across the film, SIFT has 298 such
usable links against ORB's 128. The robust fit rejected 63% of the 244 where the film says the scene
moved over 8 px. The blemish filter does not catch them.

### 3. Does it do better at held-out pins?

Not clearly. Both are behind `register` on this measure, and `KI-59` says the measure is noisy.

| Placement | Median px | Within 25 px |
|---|---:|---:|
| `register` | 140 | 39% |
| SIFT, pin held out | 193 | 12% |
| ORB, pin held out | 205 | 7% |
| SIFT, no pins | 240 | 12% |
| ORB, no pins | 295 | 8% |

SIFT has the lower median, but ORB is closer on most individual pins: SIFT is closer on only 45 of
109.

### 4. How many hand pins would 4710–5060 need?

The stretch has 350 frames, of which 294 are unpinned. Each group of frames joined by accepted links
needs at least one pin if it does not already contain one.

| Links from | Groups | Single frames | New pins needed, at least |
|---|---:|---:|---:|
| ORB | 137 | 100 | 82 |
| SIFT | 124 | 79 | 68 |
| Both combined | 72 | 45 | 27 |

The combined row is the most useful result of this turn, and also the least tested. It merges links
each solve accepted separately, and no solve has been run on the merged set.

To check that one-detector links are real, 60 from each group in 4710–5060 were scored against the
same shift moved 40 px in a random direction, and against the film:

| Links | In the stretch | Median edge corr., link | Same, 40 px off | Same, film | Beats 40 px off | Beats film |
|---|---:|---:|---:|---:|---:|---:|
| ORB only | 174 | 0.287 | 0.105 | 0.051 | 98% | 93% |
| SIFT only | 230 | 0.392 | 0.116 | 0.125 | 97% | 83% |
| Both usable (ORB's shift) | 395 | 0.496 | 0.173 | 0.192 | 97% | 93% |

So these links line frames up far better than a wrong shift would. This tests a 40 px error and does
not rule out small ones.

The review queue did worse. SIFT's top 20% reaches 67% of the stretch, against ORB's 94%.

### 5. Which looks right to Bryce?

Bryce's verdict after watching: "The sift video is worse." He has not yet said whether that holds
for 2:37–2:49 specifically, which decides whether the combined solve below is still worth trying.

In `data/cache/trial_comparison/orb_vs_sift_all_pins.mp4`, ORB is on
the left and SIFT on the right. The solves differ most at 2:37–2:49 (frames 4710–5060): median 27 px,
and over 100 px on 129 of 350 frames. Everywhere else the median is under 14 px. Those 129 frames are
the place to look.

### 6. Is it worth the extra time and disk?

Not as a replacement: it takes about 2 h 21 min against ORB's 30 min, and 11 times the disk, for a
worse result over most of the film. As a second source for the hard stretch it may be. Those 350 frames
account for about 6 minutes of detection, 11 minutes of matching and 750 MB in this run's own
records, so running only them should take under 20 minutes.

## Other checks

- **The 4,000-keypoint cap is not what holds SIFT back in the hard stretch.** Frames there produce a
  median of 28,576 keypoints before the cap. On 40 sampled pairs, raising the cap to 16,000 made
  things slightly worse: 18 linked and 6 near the film, against 24 and 7 at 4,000. Matching took 12
  times as long.
- **The blemish filter did not damage SIFT's results.** It flagged 0.27% of NAC keypoints and 0.43%
  of WAC keypoints, and the maps show flags toward the frame edges, away from where Saturn usually sits.
- **The comparison reproduces turn 37's figures.** ORB's row gives 137 groups, 100 single frames and
  82 pins, and its queue reach of 26/44/66/94% also matches.

## Tuning

Pairs were consecutive frames. Each cell is linked / within 10 px of the film. The hard stretch is 40
pairs; the random sample is 60. Contrast 0.00125 and edge 100 came from earlier rounds on the same
samples, which also put the ratio at 0.8.

| Setting | Random | 4710–5060 |
|---|---:|---:|
| ORB, for reference | 49 / 44 | 19 / 7 |
| OpenCV SIFT defaults, ratio 0.8 | 6 / 5 | 0 / 0 |
| Sigma 1.6 | 31 / 26 | 22 / 8 |
| **Sigma 1.2 (chosen)** | **34 / 29** | **24 / 7** |
| Sigma 0.9 | 35 / 31 | 23 / 7 |
| Sigma 1.2, 5 octave layers | 35 / 31 | 25 / 7 |

The top options are within noise. Sigma 1.2 was picked because it links about as well as 0.9 at half
the matching time on the random sample, though not on the hard stretch. As with ORB's threshold, these settings lean slightly toward the film and the
tuning pairs were not excluded from later scores.

## Mistakes along the way

- **OpenCV's `nfeatures` cap.** It is applied before the mask, so bright points outside the frame used
  up the allowance: one frame fell from 15,131 keypoints to 371. One round of tuning was invalid because
  of this and was redone. The code now caps by response after detecting, with a regression test.
- **Memory.** SIFT peaked at 1.2 GB per process on a large view, on a machine with about 1.9 GB free,
  so features ran with one process and two OpenCV threads.

## What this does not show

- No independent ground truth exists. Edge correlation remains a proxy, and it disagreed with Bryce's
  eye over frames 5070–6000 in turn 37. Its verdicts here, especially the 92% for 5500–6000, should be
  read with that in mind, though the fixed-to-camera evidence there does not rest on it.
- SIFT was tuned once and on few pairs. A filter removing fixed-to-camera matches before the vote might
  recover many links, particularly with the real shift as runner-up. That has not been tried.
- The renders keep gamma 0.5 and leave out the dwell stills, so Bryce's two notes on the ORB video
  still apply to all these videos (`KI-61`). This was deliberate, so that SIFT's scores compare
  directly with ORB's.

## Suggested next steps, in order

1. **Watch 2:37–2:49 of `data/cache/trial_comparison/orb_vs_sift_all_pins.mp4`.**
2. **Run the combined solve on 4710–5060** with ORB's links plus SIFT's for those frames, and see
   whether the group count of 72 and the pin count of 27 hold up.
3. **Hand-pin what is left** and check how well the solve holds together between pins.
4. **Re-render with the film's brightness and the dwell stills** if this approach is going forward.
