# Turn 37 — keypoint and tool-based registration options (reference notes)

*Reference notes, not a brief or plan. No code or pipeline state changed. Written
2026-11-02 at Bryce's request.*

Sources for this note:

- The original discussion, session `74d88b43-1e6c-4d01-a501-f693402655dd`,
  2026-10-23 to 2026-10-24 (UTC). It is not in `edac7cbb`.
- ISIS application documentation, read from the XML in the
  [ISIS3 repo](https://github.com/DOI-USGS/ISIS3) (`dev` branch) on 2026-11-02.
- A point-source survey of our own frames, run on 2026-11-02.

## Short answers

- **Does ISIS need a human in the loop constantly?** No. It is a suite of several
  hundred separate programs, nearly all scriptable. The GUI tools are optional in
  principle, though how much hand repair our data would need is unknown.
- **Is ISIS the right tool?** Probably not as software, though its central idea looks
  right. It is built to fix camera pointing using points fixed on a solid surface,
  and Saturn has no solid surface. This is weaker than my October recommendation.
- **Are stars too scarce?** Yes. In our sample, about 1% of narrow-angle pairs and 3%
  of wide-angle pairs showed three or more point sources moving with the camera.

## Why keypoints came up

Correlation, centre-of-gravity and overlay methods all assume that most of the frame
agrees. Keypoints plus RANSAC do not. RANSAC finds the largest self-consistent set of
matches and throws out the rest, rather than averaging bad regions into the score.

## The options

### 1. Classical keypoints + RANSAC

These run in OpenCV and need no training.

| Method | How it works | Trade-off |
|---|---|---|
| **SIFT** | 128-dimensional float descriptor | Slowest; most robust to scale, rotation and illumination changes |
| **ORB** | FAST keypoints + rotated BRIEF binary descriptor | Very cheap; less robust to extreme illumination or scale |
| **AKAZE** | Binary descriptor on a nonlinear diffusion scale space | Middle ground between ORB and SIFT |

Links: [OpenCV features2d docs](https://docs.opencv.org/3.0-alpha/modules/features2d/doc/features2d.html),
[comparison thread on the OpenDroneMap forum](https://community.opendronemap.org/t/feature-type-explanations/11305)

### 2. Pretrained learned matchers

These are neural feature matchers, not LLMs. Pretrained weights mean they can be tried
without training.

- **SuperPoint + SuperGlue:** a learned detector and descriptor, plus a graph neural
  network that does the matching. [Repo](https://github.com/magicleap/SuperGluePretrainedNetwork)
- **LightGlue:** the faster successor to SuperGlue.
- **LoFTR:** skips keypoint detection and uses a transformer to produce matches
  directly, refined to sub-pixel. Its strength is low-texture regions.
  [Repo](https://github.com/zju3dv/LoFTR), [paper](https://arxiv.org/pdf/2104.00680)
- **RoMa (successor to DKM):** dense matching on frozen DINOv2 features. Strong, but
  heavier to run. [Repo](https://github.com/Parskatt/RoMa), [paper](https://arxiv.org/pdf/2305.15404)

### 3. Domain-specific tools

- **USGS ISIS:** see the next section.
- **astroalign:** registers astronomical images by matching triangles of stars. Its
  docs say the minimum is 3 stars, and that it "may not work, or work with special
  care, on images of extended objects with few point-like sources". They also warn
  that hot pixels can cause incorrect registration. [Docs](https://astroalign.readthedocs.io),
  [paper](https://arxiv.org/pdf/1909.02946)

### Other evidence from October

- **Local correlation works on giant planets.**
  [Cloud-feature tracking](https://arxiv.org/pdf/1301.6124) correlates small patches
  against a search window to measure winds. That suggests the failure is specific to
  full-frame correlation.
- **SuperGlue/LightGlue vs. LoFTR.** LoFTR won on low-texture scenes in its own paper
  and in [GV-Bench](https://arxiv.org/pdf/2407.11736). A
  [SAR/optical registration review](https://arxiv.org/pdf/2502.01002) found the reverse
  when image content differed a lot, which seemed closer to our problem.
- **Closest published comparison.** A
  [Chandrayaan-2 lunar benchmark](https://papers.cool/arxiv/2509.04775) compares SIFT,
  ASIFT, AKAZE, RIFT2 and SuperGlue. No direct comparison on anything Saturn-like
  turned up.

## USGS ISIS in more detail

### What it is

ISIS is a set of 367 applications (counted from the repo's `dev` branch) for processing
planetary images. They are installed through conda and need a separate data area for
kernels. Each program does one job and is called like
`voy2isis from=input.imq to=image.cub`, so a workflow is a shell script around them.

### The automated workflow

| Step | Program | What it does |
|---|---|---|
| Import | `voy2isis` | Converts a Voyager EDR, or a decompressed LBL/IMG pair, into an ISIS cube |
| Attach geometry | `spiceinit` | Attaches camera and spacecraft geometry |
| Find overlaps | `footprintinit`, `findimageoverlaps` | Works out which images cover the same ground |
| Seed points | `autoseed` | Places candidate tie points in those overlaps |
| Or seed by features | `findfeatures` | Builds a network with OpenCV SIFT, ORB, AKAZE and others, plus ratio, symmetry and RANSAC checks |
| Refine | `pointreg` | Pattern-matches each measure to sub-pixel; failed measures are marked ignored |
| Solve | `jigsaw` | Bundle adjustment of camera pointing, optionally position, and point coordinates, with optional outlier rejection |

The result is updated camera pointing, plus residual tables that can be read by a script.

### Where humans come in

- `qnet` is the interactive GUI for creating and repairing control networks.
- `qview` and `qtie` are also GUI tools.
- None of the automated steps above requires them.
- In practice, I would expect some hand repair where automatic matching fails and
  leaves images poorly connected. I have no figure for how much our data would need.

### Why it probably doesn't fit here

1. **It assumes a tie point stays put.** `jigsaw` solves for one set of coordinates per
   control point, and its documented uses are on solid bodies. Saturn's clouds shear
   with latitude. As a rough estimate, using winds of about 450 m/s from memory and the
   narrow-angle pixel size, a feature drifts about 35 px per hour at 5 million km. Close
   pairs might tolerate that, but long-baseline ties would not.
2. **Rings aren't a surface either.** They rotate at different rates with radius. ISIS
   has ring-plane tools (`ringscam2map`, `ringsautomos`, `ringspt`), but the docs for
   `autoseed`, `pointreg`, `jigsaw` and `qnet` never mention rings or Saturn. That
   doesn't prove it can't work; I just found no precedent.
3. **The standard path starts from SPICE.** `pointreg` says it requires SPICE data, and
   `autoseed` picks overlaps from SPICE-derived footprints. Our pointing errors feed
   directly into both, though wider search windows or `findfeatures` might help.
4. **It wants a different input.** ISIS expects un-projected level 1 cubes made from the
   raw product, while our pipeline uses `_GEOMED`. We would need to process `_RAW` and
   convert corrected pointing back into canvas placement. Whether `voy2isis` accepts our
   `_RAW` labels is untested.
5. **The setup is heavy.** One install guide says the conda install may take 1–2 hours,
   before any learning curve.

### Corrections to what I said in October

- **"No inherent automation" was too strong.** It came from one non-USGS source, seen
  only in a search summary. The documentation describes an automated workflow.
- **"About a pixel" is not a demonstrated ceiling for us.** The Titan network was limited
  by low signal-to-noise and haze, and was anchored to radar data. It is a different
  problem, and that figure also came from a search summary.
- **The USGS quote on Voyager SPICE is unverified.** The source page now returns 404, so
  I could only find the sentence in that October search summary. The `deltack` page
  itself confirms the tool corrects camera attitude. It also needs a known lat/lon for
  each image, which is hard to supply on a planet with no fixed surface features.

### What to borrow

Build the same kind of solve on our own terms: one global least-squares fit over a graph
of frames.

- **Unknowns:** one placement per frame.
- **Links:** measured shifts between each frame and several neighbours (N-1, N-2, N-k),
  not just the previous frame.
- **Anchors:** the 109 hand-pinned frames, held fixed.
- **Bad links:** handled with a robust loss, so one bad match can't shift everything
  after it.

This keeps ISIS's main advantage over chaining without its surface assumption. A search
of `SPEC.md` and `KNOWN_ISSUES.md` for bundle adjustment, graph solves and global solves
found nothing relevant, so it appears to be untried. Any method above could supply the
links.

## Are there enough stars?

Bryce's observation is that a lot of frames show no visible stars. The survey agrees.

### Method

- Took 500 random consecutive pairs from the 8,808 film frames (979 distinct frames).
- Detected compact sources at 6σ or more, outside the planet and rings, and kept the 60
  strongest per frame.
- Predicted each pair's camera shift from the change in Saturn's centre of gravity.
- Counted sources in the first frame that landed within 5 px of a source in the second
  at that shift. Real stars must follow the shift, while noise and blemishes generally
  do not.
- Dropped 87 pairs where the camera moved under 8 px, because blemishes would look like
  matches.
- As a control, repeated the count with scrambled shifts.

### Results

| Camera | Pairs | 0 matches | 1–2 matches | 3 or more | Mean matches | Scrambled control |
|---|---:|---:|---:|---:|---:|---:|
| Narrow-angle | 334 | 96% | 4% | 1% | 0.15 | 0.03 |
| Wide-angle | 79 | 70% | 28% | 3% | 0.53 | 0.16 |

Percentages are rounded, so rows may not sum to exactly 100%.

Matches exceed the control, so some real signal exists, but three matches is astroalign's
bare minimum and few pairs reach it.

### Caveats

- **Likely an undercount:** centre-of-gravity shifts can be off by more than 5 px when
  lighting or filter changes, and faint or trailed stars would be missed.
- **Stars and moons are not separated:** both count as matches, so stars alone would score
  lower.
- **Closest approach is thinly sampled:** only 12 frames in the initial sample were wide-angle
  frames within 3 million km.
- **A plain source count is useless here:** it reported hundreds of "sources" on noisy
  frames, which were vidicon speckle and streaks on visual inspection.
- **One outlier not inspected:** `C3346755` → `C3346801` had 26 matches.

### Why this is expected

- The narrow-angle field is 0.424° across, about 0.18 square degrees. Using a star density
  from memory of about 8 per square degree brighter than magnitude 10, that is roughly 1.4
  such stars per frame.
- Exposures are set for a bright planet. The median across the sample is short, and the
  vidicon noise floor is high.
- Stars are least likely where they would help most: the hard frames near closest approach
  have the planet filling more of the field.

### A possible variant: moons

Many frames show bright dots near Saturn, and some appear to line up with the ring plane.
That is a visual impression, not a verified identification. If they are moons, their
offset from Saturn depends on position ephemerides (`sat337.bsp`, already in the kernel
set), not on the camera pointing kernels (`vg1_sat_qmw_*.bc`). So they could be useful even
though the pointing is poor. This is untested, including the accuracy of those
positions for 1980.

## Recommended order

1. **Cheap test first:** run ORB or SIFT + RANSAC on the known-hard frames, scored against
   the 109 pinned frames. It should take about an afternoon and shows whether enough
   shared structure survives.
2. **If those are too weak:** try SuperGlue or LightGlue before LoFTR.
3. **If the matches are good but chaining still drifts or jumps:** build the global graph
   solve above.
4. **Keep ISIS in reserve:** only return to it if a small trial shows it can tie Saturn
   frames together, as this note's objections are reasoning from documentation and not
   test results.

The original October order had ISIS as step 3. It is demoted here for the reasons above.
