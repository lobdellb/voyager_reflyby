# Turn 40 — results

*Written by Claude after the run. Claude checked the numbers below and stills from both videos
(the overlays, the pinned frame 1857, the tool's render of it), but has not watched either video
through.*

## 1. The run

| stage | time | rows | in the database |
|---|---|---|---|
| `orb_features` | 14.3 min | 8,808 frames, 32.1 M keypoints | 1,485 MB |
| `orb_blemishes` | seconds | NAC: 864 bins, 4.7% of keypoints set aside; WAC: 2,286 bins, 21.7% | 5 MB |
| `orb_matches` | 76 min (2 workers) | 96,813 pairs | 111 MB |
| `rotation_fix` | not timed separately | 83,601 of 96,813 fits believed | 0.5 MB |
| `orb_links` | 45 s | 44,021 links; 41,388 usable | 7 MB |
| `orb_solve` | 0.9 s | 8,808 frames, median link residual 0.47 px | 1 MB |

The database grew from 535 MB to 2.15 GB. A first `orb_matches` run stalled, because it rebuilt its
to-do list once per frame. It was stopped, fixed and restarted, and no work was lost.

## 2. Rotation gate

Of the eight episodes found, only **4163–4252** passes the ring-axis gate (scatter 1.25° → 0.25°,
peak −3.14°, 90 frames). The seven in 7817–8752, which the trial applied by mistake, are rejected:
the axis got worse in six and improved by 8% in one (1.89° → 1.74°, short of the 25% needed).

## 3. Against the trial

Compared with the denoised trial's rotation-corrected solve with pins
(`scratch/turn40/compare_with_trial.py`):

- median difference 0.001 px; 418 frames differ by 1 px or more, none by 5 px;
- outside 7817–8752: 55 frames at 1 px or more, the largest 1.5 px, all just after 8752 and
  linked to frames whose rotation now differs; rotation agrees everywhere there.

## 4. The pinning review

`inv orb-review` → `scratch/orb_review.txt`, 255 frames (the same lists in the annotation tool):

| kind | frames |
|---|---|
| `pin_conflict` | 48 |
| `no_links` | 84 |
| `loose_group` | 22 |
| `few_links` | 101 |

- **By region:** 174 of the 255 are in 4500–5499, and 20 in 4000–4499. The rest are scattered,
  mostly single frames before 1000.
- **Pin conflicts changed while building.** Holding each pin out flagged 86 pins with weights held
  fixed, and 78 with a full re-solve. Both measure how far a pin moves its frame, which is large for
  a good pin that corrects a drifting run. The rule now flags a pin when at least two of its usable
  links, and at least half, are off by over 25 px in the final film: the film breaks at the pin.
  That gives 48 (`KI-66`), most in 4783–4884. They were placed against `register`'s neighbours.
- **Two large blocks float.** 6946–8807 (1,857 frames) and 5214–5723 (506 frames) are each well
  linked inside but joined to the rest by no good link. Across 6946, every link has 3–12 inliers and
  most are ambiguous. With no pin they sit where the weak centre-of-brightness pull puts them on
  average. One pin each would fix them by hand; the list suggests their middle frames.

## 5. The review film

`output/export_saturn_stabilized_20261109_041529/video.mp4` (269 MB, 9,258 frames, 46 min to
render). `--triage` burns in `links N [pinned]`, plus a red `REVIEW: <kind>` on listed frames.

## 6. `register` vs ORB

`data/cache/frame_checks/video/register_vs_orb.{mp4,csv,txt}` (`inv register-vs-orb-video`).

- **Placed 25+ px apart: 4,269 frames.** That is mostly slow drift in where the whole film sits,
  60 px or so on a 2000 px canvas. It does not show as a jump. So the video and `.txt` now also
  give `local`, the difference less its 31-frame running median.
- **Locally 25+ px apart: 521 frames** (100+ px: 246). On these, one film jumps and the other does
  not.
  - **Likely `register` better (65):** ORB has 0–2 good links and `register`'s agreement is at
    least 0.9. 36 of the 65 are in 4769–5114. The rest include 90, 105, 170, 459, 572, 726, 755,
    790, 800, 957, 1853, 4105–4278 (around the rotation episode), 4555, 4618–4629, 5214, 5217,
    6581, 6970 and 8172.
  - **Likely ORB better (32):** 8+ good links and agreement at most 0.6. 21 of them are in
    2000–4000, where `register` makes single-frame jumps.
  - **Unclear (424):** neither film is confident; the video shows which.
- 17 of the 65 `register`-better frames are pinned, so their neighbours, not the pin, are what
  differ.

## 7. Not verified

- Nobody has watched either video through yet.
- Whether the 48 conflicting pins or the links around them are wrong.
- The tool's save path was not exercised on the real database (only the GET routes); the tests
  cover saving.
