# Turn 39 — inlier comparison, rotation correction and miss indicators, off to the side

*Written by Claude from Bryce's request on 2026-11-05. Bryce was back at work, so decisions that
would normally be questions are recorded below as defaults.*

## What I want

Three things, all off to the side of the pipeline, like turns 37 and 38:

1. **Minimum inliers 8 vs 5.** One side-by-side video of the ORB solve with pins at both
   settings, placed the same way as the earlier trial videos, so Bryce can judge whether 5 helps.
2. **Rotation.** In one episode the scheduled rotation is visibly wrong, and Bryce pinned some of
   those frames with rotation changes (but not all of them). Detect the affected frames, correct
   their rotation, and give a way to inspect the result.
3. **Miss indicators.** Try the five indicators proposed after turn 38: image support at the solved
   position, consistency of links and loops, stability when links are dropped, the fit's error bar,
   and rotation or zoom fit. Show the flagged frames as stills: the previous frame in red, the
   following frame in green and the frame itself in light blue, added on one canvas as aligned.
   Bryce will browse them and discuss. A better display is welcome.

If the indicators work, they move into the main code path, to be used in a loop: run, add pins by
hand, rerun the pipeline with the new pins, repeat.

## What Bryce ruled out

- Edge correlation and disagreement with other methods (`register`, SPICE, the brightness centre)
  as indicators.
- Combining SIFT and ORB.
- Compute time as a constraint.

## Decisions made without asking

| Decision | Default chosen | Why |
|---|---|---|
| Where the code lives | A new package, `src/frame_checks/`, reading `orb_trial`'s results | Leaves the trial as it was; easy to delete or promote |
| Brightness in the new videos and stills | The film's (no gamma), with the dwell stills | Bryce's two notes on the earlier videos (`KI-61`) |
| Which solve the indicators judge | Minimum inliers 8 with pins, as in the trial | It is what the earlier video showed; 5 is a flag away |
| Denser matching | Every frame against 11 neighbours (1–8, 10, 13, 16 later) | More redundancy for loops and pooled support; compute is free |
| Rotation measurement | A similarity fit per pair that assumes no rotation, then a robust solve like the position one | The vote assumes the rotation, so it cannot measure it |
| Where rotation is changed | Only inside detected episodes | Elsewhere the schedule is trusted (`SPEC.md`, de-rotation) |
| Hand-set pin rotations | Held out of the measurement, then kept in the corrected placements | They check the measurement, and are Bryce's choice where they exist |
| Judging the indicators | Planted errors, plus the gallery with random unflagged controls and a labelling key | Without controls, a gallery can only show that flags can be right |
| Display | Bryce's three-colour overlay, plus each frame alone for blinking between them | Blinking shows small offsets that colour fringes hide |
