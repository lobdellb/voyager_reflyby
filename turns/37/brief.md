# Turn 37 — ORB + all-frames solve, as an off-to-the-side trial

*Written by Claude at Bryce's request ("Write a brief and plan for this, if you can"),
from the discussion in `turns/37/registration_options.md`. Bryce went to bed asking for
the trial to be run through without further questions, so the decisions below that would
normally be questions are recorded as defaults under "Decisions made without asking".*

## What I want

Test whether ORB keypoint matching plus a least-squares fit over all frames can place the
film's frames well enough that most need no hand work, and whether it can say which ones
do. Bryce's stated prior: "I'm going to be shocked if this works."

Perfection is not the goal. The target is most frames right or in the ballpark, with the
remainder finished by a human or an LLM.

## Scope

- **Off to the side.** Code lives in `src/orb_trial/`. It reads the pipeline's database
  and image pickles but never writes to them, and it is not a pipeline stage.
- **Most or all of the film.** All 8,808 film frames.
- **Lots of diagnostics.** Every intermediate result is kept on disk and can be inspected
  on its own.
- **Easy to take apart.** One short file per step, each runnable alone, with the knobs in
  one place.

Out of scope: wiring this into `inv export`, changing `register`, SIFT or learned matchers,
and solving for rotation or scale.

## The questions the trial must answer

1. **Coverage:** what fraction of frames get usable links? Where does it fall off?
2. **Accuracy:** at hand-pinned frames the solve did not see, how far off is it, compared
   with `register` and with SPICE?
3. **Warning signal:** does the solve's leftover disagreement point at frames that are
   wrong? How many frames would have to be reviewed to catch most errors?
4. **Pixels:** when frames are rendered with these placements, do neighbours line up at
   least as well as with the current film? Is it watchable?
5. **Failure modes:** where and how does it fail: filters, cameras, closest approach,
   rotation jumps, camera-fixed artifacts?

## How to judge it

There is no independent ground truth, so no single number decides this.

- **Pins are biased.** The 109 pinned frames are mostly frames `register` got wrong, so
  they flatter any alternative to `register`. They measure "does it fix the known
  failures", not typical accuracy.
- **Pixel correlation favours `register`.** `register` maximizes correlation directly, so
  a tie on that measure is a good result for ORB.
- **Bryce's eye on the video is the real test.** A side-by-side video has to be part of
  the output.

## Decisions made without asking

| Decision | Default chosen | Why |
|---|---|---|
| Detector | ORB only; a config knob allows SIFT later | Bryce asked for ORB, and it beat SIFT in the 80-pair benchmark |
| Neighbours | Offsets 1, 2, 3, 5, 8 | Short links for confidence, longer ones for catching errors and bridging bad frames |
| Unknowns | Translation only; rotation and zoom stay on the schedule | Keeps the fit linear and easy to inspect; large rotation disagreements show up as failed links |
| Where keypoints are detected | A zoom-only view at canvas scale | Same scale reasoning as `register`, and neighbours with different cameras become comparable |
| Hand pins | Used as anchors, plus 5-fold hold-out and a no-pins solve | Separates "how good alone" from "how good with hand help" |
| Drift control | Very weak pull toward the existing CoG target | Stands in for the drag; frames with no links need somewhere to go |
| Dependencies | Add `opencv-python-headless` and `scipy` to `pyproject.toml` | Needed by the trial; easy to remove if it is dropped |
| Docs | Brief section in `SPEC.md`; `KNOWN_ISSUES.md` only if the trial reveals a pipeline issue | New tasks and a new package should be findable, but this is not pipeline behaviour |
