# Turn 38 — plan

*Implements `turns/38/brief.md`.*

## Ground rules

Never commit. Never write to the pipeline database or image pickles. ORB's results in
`data/cache/orb_trial/` stay as they are, and must stay readable.

## Code changes

Only what lets the same code run on either detector:

- `config.py`: `ORB_TRIAL_DETECTOR` selects the detector and the results directory
  (`data/cache/sift_trial/`). Placements and videos are named from it. SIFT gets its own settings.
  ORB's settings and stored fingerprint do not change.
- `step1_features.py`: SIFT with those settings, in one process with two OpenCV threads. SIFT
  doubles its input and reaches 1.2 GB on a 2200 px view (measured), which two processes would not
  fit on this 3.9 GB machine.
- `step6_render.py`, `step7_report.py`, `inspect_pair.py`, notebook: name the detector in use.
- `compare_detectors.py` (new): ORB against SIFT, writing `data/cache/trial_comparison/`.
- `tasks.py`: `sift-trial`, `sift-trial-inspect`, `notebook-sift-trial`, `compare-detectors`.

The vote, the solve, the evaluation and the render are unchanged. `step3_links` picks L2 distance
for float descriptors, an existing branch.

## Tuning SIFT

ORB's threshold was chosen on sampled pairs by "linked" and "within 10 px of the film". SIFT gets
the same test, on 60 random pairs plus 40 from 4710–5060 and 30 from 5060–6000, with ORB's stored
links on the same pairs as a baseline. The chosen values and the table go in `results.md`.

## Run order

1. Tests and lint.
2. A 200-frame pilot with `ORB_TRIAL_ROOT` pointing at the scratchpad, checking artifacts.
3. The full run, in the background, under a retry loop, since each step resumes except the render.
4. Check artifacts: row counts, blemish map, stills from the videos.
5. `compare_detectors`, including the ORB-vs-SIFT video.
6. `results.md`, `SPEC.md`, `KNOWN_ISSUES.md`.

## Verification

- SIFT recovers a known shift end to end through the real link code.
- Each detector resolves to its own directory, and ORB's fingerprint still matches its finished run.
- The blemish map must not delete Saturn: check its flagged share and picture.
- Report only what was measured, including where SIFT loses.
