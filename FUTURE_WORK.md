# Future work

What is planned, in the order it would be done. Each open item gives the intent
first, then why it sits where it does and what already exists.

**Item numbers are stable and never reused**, so that citations in
`KNOWN_ISSUES.md` and in frozen turn briefs keep resolving. A finished or dropped
item keeps its number and moves to *Done or dropped* below.

| # | Item | Status |
|---|---|---|
| 1 | The dwell section at closest approach | Done |
| 2 | Identify the frames that look like nothing | Done |
| 3 | Catalogue the visual artifacts | Diagnosed; the census remains |
| 4 | Frame-to-frame registration | Done (by ORB alignment) |
| 5 | A better brightness map | Open |
| 6 | Reconcile the spectral filters | Superseded by the colour film |
| 7 | Warp the time scale to the experience of the flyby | Open |
| 8 | Telemetry on screen | Done in the colour film |
| 9 | Music | Open |

## Open

### 3. Catalogue the visual artifacts: the census

The original intent: *a bunch of the photos have some visual artifact which looks
like it has a story, e.g. cut off, or a bar missing, or a bar with weird
brightness, or noise, or incomplete. Identify those types, figure out why they
look wrong, and let that feed into how to deal with them. Also the little smeary
spots, usually several in each image: what are they?*

**Every category is diagnosed.** The working record is
`turns/12/artifact_catalog.md` and its continuation `turns/15/artifact_catalog.md`.

- **Dark bars, "cut off", "incomplete", a big swatch, many thin lines**: image
  lines that never arrived (`KI-25`). Interior line loss is on 9.4% of used
  frames, 3.3% with 60 or more rows lost, and is much more common on tape
  playbacks than on real-time frames.
- **Saturn boxed in by dark bars at each side**: the spacecraft read out only a
  centred window of the vidicon to fit a real-time downlink (`KI-27`), declared
  in the label's `EDIT_MODE_ID`; 1,108 frames.
- **Bright bars and noise**: telemetry that arrived as random bytes (`KI-29`).
- **Frames at half scale**: the archive's own `_CALIB` product is wrong on 19
  frames (`KI-30`); excluded.
- **Smeary spots**: the archive's repaints over the camera's reseau marks, which
  blur where they land on a sharp edge (`KI-18`). Repaired in the colour film.

All the missing-data artifacts share one harm (they set the black point and
relevel the frame) and one fix, the missing-data floor in `normalize`, which
needs no detector.

**What remains is counting**: how many frames carry each artifact across the
whole archive. The dropout-band detector behind `inv band-review` misclassifies
in both directions (`KI-26`), so its 3.0% figure is provisional, and the noise
bands need a sweep of the `_RAW` products, because `GEOMA` destroys their
signature. None of this is on the film's critical path any more.

### 5. A better brightness map

The original intent: *the brightness map is not great. We may want a non-linear
brightness map to expose both background stars and moons, and also contrast on
Saturn and the rings. Artifacts often mess up the scaling so it is too bright or
dark, stars are invisible, Saturn is washed out or the whole image looks hazy.
Categorise the flavours of failure and find a strategy for each. Also make the
brightness histogram similar from one frame to the next so things aren't blinky,
perhaps with a gradually changing target histogram.*

Ideas carried over from an earlier note: compare the brightness distribution
inside Saturn with the rest of the frame; keep specks out of the histogram used
to set the stretch; make each rendered frame's brightness roughly match its
neighbours'.

**Where it stands.** The normalizer is a two-number linear stretch per frame:
a black point with the missing-data floor and a white point taken inside
Saturn's predicted disc and rings. Those two fix the largest measured failures
(a relevelled sky on 16.5% of frames, and Saturn clipped to white at the camera
changes). What is left is the haze and washout cases, and the frame-to-frame
coupling, which neither fix touches because both are per frame. Replacing the
normalizer with something coupled across frames changes the stage's shape, not
just its settings.

Known remaining instances:

- `C3494104`, a valid faint ring frame the normalizer destroys (`KI-12`).
- **Exposure is unused.** `exposure_duration` is stored but nothing reads it,
  while frames 90 minutes apart differ 64× in exposure (0.24 s BLUE to 15.36 s
  CLEAR). A per-frame linear stretch cannot put those on the same footing.
- **Bright noise bands** (`KI-29`) push the white point up the way dropouts used
  to push the black point down.

The colour film has its own tone (per-channel sky black, a shared white point per
group, one gamma), and its own open issue: the white point is set per group, so
its brightness can breathe (`KI-72`). Whether this item should now target the
colour film's tone, the greyscale film or both has not been decided.

### 7. Warp the time scale to the experience of the flyby

The original intent: *the time scale is arbitrary. Find out what it means in
terms of the experience of time as Saturn approaches. If feasible, give a sense
of how much more quickly Saturn comes up as Voyager 1 approaches at ~16 km/s and
speeds up to ~25 km/s at closest approach. There will likely be an artistic
compromise to work with the photos we have. Maybe slow the frame rate. Maybe
duplicate some frames and delete others to warp the time scale so it looks
good.* The time between photographs varies wildly, which makes the rate of
movement hard to read or misleading.

**Why last of the visual items.** Pacing is judged by watching, so it should not
be tuned until the picture is otherwise settled.

**What exists.** Holding one source frame for many output frames already works:
the dwell section renders a still once and copies its PNG for the length of its
hold, so ffmpeg still sees one gapless sequence at a fixed rate. The colour film
thins the late departure by dropping every other frame (`KI-76`), a fixed rule
rather than a pacing mechanism. The inputs are stored: `spice_geometry` has
`distance_km` and `speed_km_s` for every frame.

**What is missing.** The frame list is still a time-ordered query with the dwell
window cut out and the stills spliced in. A general timeline (an ordered list of
segments, each a set of source frames with a duration) does not exist, and
building it is part of this item.

### 9. Music

Add music to the film.

## Done or dropped

**1. The dwell section.** Near closest approach the timelapse stops and plays
held stills chosen and tuned by hand (`docs/reference/film.md`, *The dwell
section*).

**2. Identify the frames that look like nothing.** Done by the hand review
(`data/inputs/image_quality_labels.json`) and the review sheets of
`inv bad-image-triage`.

**4. Frame-to-frame registration.** First built as a frame-to-frame phase
correlation stage (`register`), then replaced by ORB keypoint matching with one
solve over every frame and hand pins inside it, which is how the film is placed
now (`HISTORY.md`). Alignment was judged good enough on 2026-12-19: slow drift is
accepted, sudden jumps are not. The ~38 px absolute pointing error (`KI-5`) is
still uncorrected; where the film sits overall is set by a weak pull toward each
frame's centre of brightness.

**6. Reconcile the spectral filters.** The intent was to stop the film blinking
because each filter shows Saturn and the rings differently, by dropping or
transforming some filters. The colour film combines the filters into colour
instead, which removes the interleaving that caused the blinking. The greyscale
film still interleaves them. The three rare filters stay excluded (`KI-15`).

**8. Telemetry on screen.** Every colour-film frame is captioned with the date,
the spacecraft's speed and its distance from Saturn. The greyscale film's caption
is a diagnostic one (frame number, time and product id).
