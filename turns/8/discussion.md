# Turn 8 — discussion: tilt vs wobble

Record of the conversation that set up this turn, plus the measurements behind
the numbers in `build.md`.

## The observation

Turn 7's de-rotation removed the wobble and looks right — but it set the tilt to
**zero**, standing Saturn's pole vertical in every frame. The operator's judgement:

> the tilt (rotation around the vector from camera to Saturn) is pretty. I don't
> think wobble is pretty.

So the goal is not "no rotation" but "**constant** rotation": keep a fixed,
pleasing tilt and remove only the frame-to-frame variation.

## The measurement

Pole position angle by segment, over the export set:

| segment | n | min | median | max |
|---|---|---|---|---|
| inbound (start → closest approach) | 5,698 | 27.0° | 40.8° | **115.1°** |
| outbound (CA → Nov 14 03:47) | 46 | 61.2° | 247.4° | 249.8° |
| outbound (Nov 14 → end) | 3,778 | 247.3° | 248.2° | 249.2° |

Candidate targets, taken from the opening frames of each leg:

| target | value | stability |
|---|---|---|
| inbound — first 20 frames | **47.5°** | ±0.07° |
| outbound — first 20 after the wrecked stretch | **248.5°** | ±0.25° |

Both are very stable, so either makes a well-defined target.

**How much work each lock does:**

| | median rotation | p90 | max |
|---|---|---|---|
| inbound, locked to 47.5° | 8.8° | 18.5° | 67.6° |
| outbound, locked to 248.5° | 0.5° | 1.0° | 174.8° |

The inbound leg is where the wobble lives — the pole wanders across 88°, and
locking removes it. The outbound leg barely moves on its own (1.9° of natural
variation), so locking there mostly just guarantees it stays put. The 174.8°
outlier is a handful of frames right at closest approach, inside the stretch that
is being dealt with separately.

The two targets are ~201° apart: Saturn is close to inverted on the way out.
That is real — the spacecraft flew past and is looking back — and it is wanted.

## Deferred to a later turn

The operator also asked for the closest-approach frames to be passed through
untouched (no scale, centre or rotation) and held for 5 frames each. **Not in
this turn**, by explicit instruction. Worked out and recorded here so it does not
have to be re-derived:

- The window is best defined **by time**, not frame index:
  **1980-11-11 18:08:34 → 1980-11-14 03:47:47** (2 days 9.7 hours).
- The originally-quoted indices (`image_05645`–`image_05753`) were from the
  render *before* twelve frames were added to the bad list. Seven of those fall
  earlier in the sequence, so the same span is now `image_05638`–`image_05743`,
  and the export is 9,522 frames rather than 9,534. Defining the window by time
  makes it immune to further curation.
- Three frames inside that span — `C3494214`, `C3496417`, `C3496445` — are now on
  the bad list, so the window covers 106 surviving frames, not 109.
- Both edges of such a window will jump, since the interior would be unrotated
  while the legs either side are locked. That is inherent to leaving the frames
  untouched, and the 5-frame dwell should make it read as deliberate.
