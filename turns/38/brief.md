# Turn 38 — the same trial with SIFT

*Written by Claude at Bryce's request ("can you please do the same type of thing but using SIFT?
is that a sensible thing to do, with all the same outputs?"). Bryce went to bed, so the decisions
that would normally be questions are recorded below as defaults.*

## What I want

Run turn 37's off-to-the-side trial with SIFT in place of ORB, over all 8,808 film frames, with all
the same outputs. Then say how the two compare.

## Why it is sensible

Only detection and the match score change. The vote, the solve, the evaluation and the renders stay
the same, so differences between the runs come from the detector. An earlier 80-pair benchmark
favoured ORB, which is too small to settle it, particularly for frames 4710–5060: Bryce watched the
ORB video and named that stretch (2:37–2:49) as the main problem.

## The questions

1. Does SIFT link more frames than ORB, especially in 4710–5060?
2. Where both produce a link and they disagree, which lines the frames up better?
3. Does it do better at held-out pins?
4. How many hand pins would 4710–5060 need under each?
5. Where the two disagree, which looks right to Bryce in a video?
6. Is it worth the extra time and disk?

## Scope

Off to the side, as in turn 37: nothing here touches the pipeline database or the film. Out of scope:
wiring into `inv export`, and the improvements discussed after turn 37 (guided matching, placing
linkless frames by neighbours).

## Decisions made without asking

| Decision | Default chosen | Why |
|---|---|---|
| Where it lives | The `orb_trial` package, with `ORB_TRIAL_DETECTOR=SIFT` selecting SIFT | Same code is what makes the comparison fair |
| Where results go | `data/cache/sift_trial/` | ORB's results stay intact, and both can be read at once |
| Detector settings | Tuned on sampled pairs, as ORB's threshold was | ORB's default found almost nothing, so SIFT's might not work either |
| Blemish filter | Kept, despite being measured as doing almost nothing for ORB | Removing it would make one more difference between the runs |
| Render brightness and dwell | Unchanged: gamma 0.5 and no dwell stills, despite Bryce's notes on the ORB video | The scores are computed on these renders, so changing them breaks the comparison with ORB. Fixing them for both is a separate job |
| Extra output | A comparison report and an ORB-vs-SIFT video | The point of running it is the comparison |
