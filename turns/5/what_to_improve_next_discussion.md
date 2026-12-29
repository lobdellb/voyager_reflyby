# What to improve next — discussion

Written after watching the turn-4 `basic` vs `saturn_centered` videos. This is a
**discussion document**, not a brief: it weighs candidate work and recommends an
order. The turn-5 brief follows from whatever we settle on here.

Observation that started it: the centred video is much better centred, but still
slightly jittery, and *at times shows huge variation*.

Candidates on the table:

1. Better brightness normalization
2. Pick which spectral filter(s) to use (or combine into colour)
3. Handle the narrow → wide angle transition
4. Rationalize the time scale (frames play at a constant rate regardless of the
   real time between them)
5. Improve stabilization — or deliberately leave it a little wiggly

All numbers below are measured against the current DB over the 9,802-frame
`basic`/`saturn_centered` export set.


## 1. The biggest defect wasn't on the list

The narrow→wide camera switch is not a subtlety. It is a **7.5× instantaneous
jump in Saturn's apparent size, twice**:

| Boundary | Last frame before | First frame after | Jump |
|---|---|---|---|
| Nov 1 (NA → WA) | 471.2 px radius | 62.9 px radius | **7.5× shrink** |
| Nov 25 (WA → NA) | 63.4 px radius | 453.1 px radius | **7.1× growth** |

So Saturn swells through October, abruptly **collapses** at the moment of
closest approach, grows again through November, then abruptly explodes on
Nov 25. This is an artifact of `CAMERA_SWITCH_START/END` being a hard *date*
window applied to two cameras whose plate scales differ by 7.5×
(0.0004496 vs 0.00337 deg/px), with no scale compensation.

It is very likely a large part of the "huge variation".

**It is now cheap to fix properly.** `spice_geometry.saturn_eq_radius_px` exists
for every frame in both cameras, so we can:

- switch on **apparent size** rather than date, and
- resample to a **common angular scale** so the transition is continuous.

This also subsumes the scale question deferred during turn 4 ("it fixes position
not scale — accepted, I'll follow up after I see this result").


## 2. A hypothesis that was tested and dropped

**Hypothesis:** the jumps are the video crossing large gaps of real time at a
constant frame rate — 114 days compressed into 5.4 minutes, with actual gaps
between consecutive frames ranging from 96 s to nearly 3 days.

**Result: not supported.**

| time gap between consecutive frames | n | median centre step |
|---|---|---|
| < 5 min | 5,042 | 70.1 px |
| 5–15 min | 3,757 | 94.2 px |
| 15–60 min | 110 | 83.3 px |
| 1–24 h | 890 | 144.7 px |

Correlation between `log(gap)` and centre displacement is only **0.143**, and
**40% of the >200 px jumps follow gaps under 5 minutes**. Retiming would change
the *pacing*, but it will not fix the jumpiness. Worth knowing before spending
effort on candidate 4.


## 3. Flicker is probably a normalization defect, not a filter problem

Raw material:

| filter | n | median p99 | relative brightness |
|---|---|---|---|
| ORANGE | 1,340 | 1503 | 1.58 |
| CH4_U | 21 | 1466 | 1.54 |
| GREEN | 2,041 | 1376 | 1.44 |
| BLUE | 2,132 | 1019 | 1.07 |
| CLEAR | 727 | 953 | 1.00 |
| CH4_JS | 190 | 869 | 0.91 |
| VIOLET | 2,004 | 655 | 0.69 |
| UV | 1,326 | 585 | 0.61 |
| SODIUM | 21 | 295 | 0.31 |

**94% of adjacent frames use a different filter**, and the median frame-to-frame
change in raw `p99` is 40% (p90: 64%). So the strobing is essentially every
frame.

But the export **already** rescales each frame by its own `p01/p99`, which ought
to absorb most of that. The reason it doesn't: those percentiles are computed
over the **whole frame**, which means something completely different when Saturn
is 63 px across (percentiles land on background and noise) versus when it fills
or overflows the frame (percentiles land on the planet). Saturn's radius ranges
from 63 px to 5,673 px across this set.

That is a defect in *how brightness is measured*, not a problem with the filters.

**This flips the order of candidates 1 and 2.** Fix normalization first — using
the disc position and radius we now have, measure brightness *on Saturn* — and
see how much flicker survives. Discarding filters is throwing away data to fix
something that may be an artifact of measuring brightness in the wrong place.


## 4. Recommended order

1. **Camera switch + scale continuity.** Biggest measured defect, newly cheap to
   solve, and it subsumes the deferred scale question.
2. **Brightness normalization on the disc.** Directly unlocked by turns 3–4;
   likely absorbs much of the apparent filter flicker.
3. **Filter selection** — decided *after* seeing what (2) leaves behind. Full
   colour remains a lot of work and may well be less stylish; a curated subset
   is the cheap version.
4. **Time rationalization.** A real aesthetic lever, but nothing here is broken.
   Best done once we know what the material looks like. For reference: evenly
   paced, each frame would represent ~16.8 minutes of real time.


## 5. On the wiggle

Recommend **leaving it for now**, on two grounds.

*Practical:* the residual is ~11 px frame-to-frame — small. The "huge variation"
is much more likely items 1 and 3 above. Fix those, re-watch, and judge the
remaining wiggle against a clean background. Building a stabilizer now risks
solving a problem that mostly isn't there.

*Artistic:* a little wiggle reads as real footage from a real machine. A perfect
lock reads as CGI. There is no obligation to remove something the instrument
actually did — and the project is explicitly for art and inspiration.


## 6. Open questions

1. **When, roughly, do the huge variations occur** in the 5.4 minutes? That maps
   straight back to frame numbers and would let us name the cause exactly —
   camera switch, clipped frames near closest approach, borrowed pointing
   (`KI-7`), or something not yet considered. Everything above is inferred from
   aggregate statistics rather than from the actual moments.

2. **On the camera transition, what were the approaches you had in mind?** There
   is more than one defensible aesthetic — hold a constant angular scale
   throughout, let Saturn grow continuously and crop, cross-fade at the
   boundary — and the choice is aesthetic rather than technical.

3. **Should the 345 borrowed-pointing frames (`KI-7`) be excluded** from the
   export, or left in? Only 102 of them coincide with a >200 px jump, so they
   are not the main source of jumpiness.


## Appendix — where these numbers come from

All from the populated cache DB, joining `image_metadata`, `histogram_norm` and
`spice_geometry`, filtered to `is_used = 1` and the `basic` recipe's
camera-by-date rule (9,802 frames). Nothing here required re-reading images or
re-running a stage — which is the payoff from storing geometry per frame in
turn 3.
