# Turn 16 — set the upper threshold from Saturn's predicted size

*Written by Claude at the user's request. Small, well-specified, and independent
of turn 17. The user chose to do it first (2026-08-26, answer to Q8) so that the
next render is easier to judge registration against.*

A slice of future work item 5 — **not** item 5 entire. It fixes one specific
failure with a known cause and a known input, and deliberately does not touch
the frame-to-frame coupling that item 5 proper is about.


## 1. What is wrong

`normalize` sets the display range from the 1st and 99th percentile of the
frame. That works only while Saturn occupies enough of the frame for the 99th
percentile to land *on it*. When it does not, `p99` lands on empty sky, the
threshold collapses onto the noise, and Saturn clips to flat white.

Measured at `CAMERA_SWITCH_START`, where the plate scale changes 7.5× between
one frame and the next (`turns/15/artifact_catalog.md` §8):

| product | camera | Saturn as % of source frame | `p99` | disc DN | renders at |
|---|---|---|---|---|---|
| `C3449228` | NA | **44.8%** | 1270 | 1071 | 215/255 |
| `C3449412` | NA | 45.1% | 1617 | 676 | 107/255 |
| `C3449423` | **WA** | **0.8%** | 310 | 802 | **255/255** |
| `C3449437` | WA | 0.8% | 249 | 564 | **255/255** |
| `C3449451` | WA | 0.8% | 397 | 1105 | **255/255** |

Saturn goes from a planet with visible banding to a featureless white disc, in
one frame, and stays that way until it grows back past about a percent of the
frame. The same thing happens in reverse at `CAMERA_SWITCH_END` — there the
wide-angle frames have `p99` = 37 DN, so the rings blaze pure white, and the
narrow-angle frames immediately after render the same rings dark (§9.1).

It also accounts for the largest remaining population of bad-looking frames:
**1,135 frames (7.8%)** whose dynamic range is about 12 DN (`p01` −8, `p99` +4),
identified in `turns/12/artifact_catalog.md` §5.2 once the turn-13 pedestal
floor had separated them from the lower-threshold failures.

This is `KI-12`, whose worked example — `C3494104`, the faint ring frame — has
been sitting open as the designated test case since turn 7.


## 2. What I want instead

**Choose the upper percentile from the subject's predicted angular size.** The
information is already in the database and simply is not consulted:
`spice_geometry` stores `saturn_eq_radius_px`, `saturn_row` and `saturn_col` for
every frame.

If Saturn's predicted disc covers a known fraction of the frame, we know where
the percentile has to sit to land on the planet rather than beside it. A disc
covering 45% of the frame wants a high percentile; a disc covering 0.8% wants a
percentile above 99.2 or it is measuring sky by construction.

The turn-13 floor is the same idea applied to the *lower* threshold, and it
worked: measured across every artifact class the sky went from 44–243/255 to
0.7–11/255, and on 400 healthy frames the median change was zero on every
statistic. This is its counterpart at the other end.


## 3. What this must not do

- **Not touch `p01`.** The turn-13 floor is correct and settled.
- **Not couple frames together.** A per-frame target histogram, or anything that
  makes a frame's rendering depend on its neighbours, is item 5 proper and a
  genuine change of the stage's shape. This turn keeps `normalize` per-image
  independent.
- **Not make any healthy frame worse.** The turn-13 floor was one-sided by
  construction — it could darken a frame and never brighten one — and that
  property is what made it safe to apply to all 14,468 frames without reviewing
  them. This change has no equivalent guarantee available, so it needs measuring
  rather than arguing: before/after on a large random sample, reported per
  regime, with any frame that moves substantially inspected.
- **Not silently rescale a saturated frame.** Where the source is genuinely
  clipped, the information is gone and no threshold recovers it.


## 4. Success

- `C3494104` renders as a recognisable faint-ring frame. It is `KI-12`'s named
  test case and the reason that issue says *"a normalizer that handles this
  frame correctly is doing the right thing in general"*.
- The camera-cut frames render Saturn with visible banding instead of a white
  disc, on both sides of both cuts.
- The 1,135 low-dynamic-range frames stop rendering their sky above 100/255.
- Measured on a large random sample of healthy frames: no significant change.
- Asserted on **rendered PNGs**, not on stored thresholds. `KI-10` and `KI-22`
  both shipped because the intermediate data was verified and the artifact was
  not, and turn 13's regression test is the pattern to copy.


## 5. Open questions

**Q1 — how should the percentile be chosen?** Two shapes, and I have not decided:

- *Percentile from predicted area.* Compute the disc's predicted area fraction
  `f`, then set the upper percentile to something like `100 − f/k`. Simple,
  continuous, no masking, but it assumes the disc is the brightest thing and
  that it is fully in frame.
- *Percentile over a predicted mask.* Build the predicted disc (plus rings) as a
  mask and take a high percentile **within it**. More directly says what we
  mean, handles a partly off-frame Saturn correctly, and reuses the geometry
  that `pointing_check` already constructs — but it depends on the prediction's
  ~30 px accuracy in a way the area version does not.

I lean to the mask version, dilated generously to absorb the pointing error.

**Q2 — what about frames where Saturn is off-frame entirely?** `C3494104` is
exactly this: the disc misses the frame and what we see is the rings.
`pointing_check.disc_misses_frame` already identifies these (65 frames). They
need the ring geometry, not the disc — which `KI-12` predicted: *"it likely
needs the ring geometry, not just the disc, to define where the signal is."*

**Q3 — is a linear stretch still the right shape here?** Item 5's own text asks
for a non-linear map to show stars and moons beside a well-exposed Saturn, and
`triage` already carries `asinh` as a named stretch. That is a bigger change and
I propose leaving it to item 5 proper, but it is worth confirming you do not
want it now.
