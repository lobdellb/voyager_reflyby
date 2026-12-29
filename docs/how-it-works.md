# How it works

The whole system, start to finish, without schemas or parameter lists. Each
section names the stage or module that does the work; the details are in
`docs/reference/`, and the code's own structure is in `docs/code-structure.md`.

## The raw material

The input is the Voyager Imaging Science Subsystem archive, published by NASA's
Planetary Data System as 21 compressed volumes (`VGISS_6101` to `VGISS_6121`,
about 32 GB) covering Voyager 1 at Saturn from 1980-08-23 to 1980-12-15. Each
photograph comes in several processed forms. The pipeline uses **GEOMED**: the
image calibrated to reflectance and resampled to remove the camera's geometric
distortion, a 1000 × 1000 array, with a text label describing it.

There are about 17,400 GEOMED images. They are not a film yet:

1. **Two cameras.** The narrow-angle camera sees a field 7.5 times smaller than
   the wide-angle one. Far from Saturn only the narrow angle shows it at a useful
   size; close in, only the wide angle fits it.
2. **Many filters.** Each photograph was taken through one colour filter (CLEAR,
   BLUE, VIOLET, GREEN, ORANGE, UV and three rare narrow-band ones), and each
   renders Saturn at a different brightness.
3. **Many targets.** The cameras also photographed moons, rings and stars.
4. **Damaged frames.** Some photographs lost parts of their data in transmission,
   carry noise, or were processed wrongly by the archive.
5. **Brightness varies wildly**, with exposures from a quarter of a second to
   fifteen seconds, and missing-data regions that confuse any simple stretch.
6. **Saturn jumps around.** The camera platform pointed independently of the
   spacecraft, and its recorded pointing is only good to tens of pixels, so from
   one frame to the next Saturn lands in a different place, and close in it falls
   off the frame.
7. **Closest approach is chaotic.** Saturn fills the view, the photographs are
   sparse, and the camera swung away to photograph moons.

The archive records no camera pointing at all, so where Saturn is in each frame
has to come from elsewhere: NASA's reconstructed pointing (SPICE kernels) and
Voyager's trajectory.

## The pipeline at a glance

The work is done by fifteen **stages**, each writing its own table in one SQLite
database, each skipping work it has already done. Two **renders** read the
finished tables and write a film. Hand-made decisions enter from five checked-in
files.

```
source archives
   │
 ingest ──────────────────────────────────────────────┐
   │                                                  │
  qc  ◄── hand review labels, frames marked bad       repair_mask
   │                                                  │ (colour film only)
   ├── opus, horizons      (reference geometry)       │
   ├── cog                 (centre of brightness)     │
   └── spice ──┬── normalize   (black and white points)
               └── saturn_centered_scaled  (zoom, tilt, centre)
                       │
                 orb_features ─ orb_blemishes ─ orb_matches
                       │
                 rotation_fix ─ orb_links ─ orb_solve ◄── hand pins
                       │
          ┌────────────┴─────────────┐
     inv export                inv export-colour ◄── dwell play list and tuning
   (greyscale film)              (colour film)
```

## How a raw frame becomes a film frame

Follow one photograph, a GREEN narrow-angle frame from the approach, from the
archive to the screen.

1. **Ingest.** The pipeline streams the archive without unpacking it. It parses
   the frame's label, keeps it only if it is an imaging product in GEOMED form,
   records the label's fields (time, camera, filter, target, exposure) as a row
   in `image_metadata`, and decodes the image into a 1000 × 1000 array of
   floating-point numbers, saved to the cache.
2. **Quality control.** The frame stays in play (`is_used`) if its target is
   Saturn and no one has marked it bad, either in the hand review file or with
   the annotation tool's "mark bad" button. A frame nobody has reviewed is kept.
3. **Brightness thresholds.** The `normalize` stage picks two numbers for the
   frame: a black point (the 1st percentile, ignoring regions where data never
   arrived, which sit far below the sky) and a white point (the 99th percentile,
   or a higher one taken inside Saturn's predicted disc and rings, so that a small
   Saturn is not clipped to white). The thresholds are stored; the image is left
   untouched until it is drawn.
4. **Where Saturn is.** The `spice` stage looks up the camera's pointing at the
   moment the shutter closed and Voyager's position relative to Saturn, and
   projects Saturn into the frame: its centre, its two radii (Saturn is visibly
   oblate), the angle of its pole, and the spacecraft's distance and speed. The
   predicted rotation is accurate; the predicted position is off by tens of
   pixels and jumps from frame to frame.
5. **Base placement.** The `saturn_centered_scaled` stage decides three things:
   - **zoom**, from a schedule that keeps Saturn's displayed size growing
     smoothly through the camera changes instead of jumping 7.5 times;
   - **rotation**, holding Saturn's pole at a fixed tilt for each leg of the flyby;
   - **centre**: the predicted Saturn, or the frame's own centre where the
     pointing is known to be bad.
6. **Alignment.** The six ORB stages measure how each frame sits against its
   neighbours from the pixels themselves. They find distinctive points (ORB
   keypoints) in a blurred, zoomed view of the frame, drop points that sit on
   marks fixed to the camera, match the frame against the next sixteen, correct
   runs of frames whose rotation is visibly off, turn each pair's matches into
   one measured shift (a *link*), and solve for every frame's position at once.
   The result is a small shift added to the base centre.
7. **Hand pins.** Where a person has pinned this frame in the annotation tool,
   the pin sets its centre outright. Pins also sit inside the solve of step 6,
   so a pin moves the frames linked to it too.
8. **Selection.** The frame joins the film's frame list if its camera is the
   one in use at its date (narrow angle until 1980-10-25, wide angle until
   1980-12-01, narrow angle after), its filter is not one of the three rare ones,
   and it was not taken during the three days around closest approach, which the
   dwell section replaces. The list is in time order.
9. **Drawing, greyscale.** The frame is stretched between its black and white
   points, resampled by its zoom, rotated, and pasted on a 2000-pixel canvas so
   that its placement centre lands in the middle. The canvas the frame does not
   cover stays black. A caption names the frame, and the PNG is numbered into the
   sequence that ffmpeg encodes.
10. **Drawing, colour.** In the colour film the GREEN frame anchors a group: the
    ORANGE, BLUE and VIOLET frames taken within 20 minutes by the same camera.
    Each is placed exactly as in step 9. The channels are then aligned to each
    other, the small patches where the archive painted over the camera's reseau
    marks are rebuilt from the other channels, and the three are toned together
    (black from each channel's sky, one white point, one gamma, a little extra
    saturation). The caption gives the date, the spacecraft's speed and its
    distance from Saturn. Where no colour set was taken for a long stretch, CLEAR
    frames fill the gap in grey. The dwell stills are spliced in at closest
    approach, every other frame of the slow late departure is dropped, and the
    result plays at 10 frames per second.

## Where Saturn is

The archive does not say where the camera was pointing. NASA's reconstructed
pointing (the C-kernels, read through SPICE) does, one record per photograph,
but it carries the errors of the original 1980 records: about 38 pixels on
average, and frame to frame a median of 10 pixels with one pair in five more than
20 pixels apart. That is enough to centre Saturn roughly, and far too much to
watch.

Two special cases are handled from the pixels:

- **Borrowed pointing.** For three days (1980-10-29 to 31) the kernels have a
  hole, and most frames get a record from an unrelated observation. Inside that
  window the film uses the wide-angle camera and trusts the frame's own centre, because the camera was aimed at Saturn even if the record says
  otherwise.
- **Contradicted pointing.** A few records are fresh but wrong by thousands of
  pixels. The pipeline detects them by disagreement: the record says Saturn is
  nowhere in the frame, yet the frame holds a bright subject far from the
  prediction. Those frames are also centred on themselves.

Where the pointing is refused, so is its rotation: the last trusted rotation is
carried forward instead.

## Size and tilt

The narrow-angle and wide-angle cameras differ in scale by a factor of 7.5. A hard
switch between them would make Saturn shrink or grow 7.5 times in one frame. The
pipeline schedules the *output* scale (degrees of sky per canvas pixel) instead
of each frame's zoom. Displayed size is then the planet's angular size divided by
that scale, with no camera in it, so a change of camera cannot make Saturn jump.
The schedule is interpolated against Saturn's angular size, not time, which keeps
the displayed size growing on the way in and shrinking on the way out. The cost
is that the approach is compressed and the wide-angle frames are magnified, so
they are soft.

Saturn's roll in the frame sweeps through 341° over the encounter. The roll the
pointing predicts is accurate (predicted ring ellipses sit on the real rings), so
each frame is simply rotated to hold the pole at 47.5° on the way in and 248.5°
on the way out. Where a run of frames is still visibly mis-rotated, `rotation_fix`
measures the error from the matches between frames and corrects it, but only if
the correction steadies the rings' long axis.

## Holding Saturn still: links, pins and the solve

Each frame is matched against the frames 1 to 16 places after it. A matched pair
becomes a **link**: "frame B sits this far from frame A", with a strength (how
many keypoints agree). Every frame is tied to its neighbours by up to ten links,
so a stretch of frames forms a mesh, not a chain, and one bad link is outvoted.

A **pin** is a position a person chose for one frame by eye, lining it up against
the frame before it. The solve treats pins as nearly fixed (a pin weighs 10,000
times a link) and links as springs, and finds the positions that stretch the
springs least. It also turns down links that disagree with the answer, round
after round, so a bad link stops pulling. A very weak pull toward each frame's
centre of brightness decides where the whole film sits when nothing else does.

This has a consequence worth knowing before pinning anything. If two pins
disagree with the links between them, the solve does not spread the difference
out as a slow drift: it lets the links at one place go, and the film jumps there.
So a pin should be set on one frame of a bad stretch, the solve re-run, and the
result watched, before pinning the frame's neighbours. The solve also lists the
frames worth a person's look (a pin that fights its links, a frame with no
links, a group joined to nothing), and the annotation tool walks that list.

There are places no link crosses. The biggest is the camera change on
1980-12-01: the wide-angle frames before it and the narrow-angle frames after it
share no matched points, so where they meet is set only by pins and the weak pull.

## Brightness

Each frame is stretched linearly between its own black and white points. Two
details make that work on this archive:

- **Missing data is ignored for the black point.** Regions where data never
  arrived (telemetry dropouts, parts of the frame that were not read out) were
  calibrated into values far below the sky. Left in, they would set the black
  point and wash the whole frame grey. The stage ignores everything below a fixed
  floor, so it never has to find or classify those regions.
- **A small Saturn sets the white point.** When Saturn covers only a sliver of
  the frame, the 99th percentile lands on empty sky and the planet clips to white.
  The white point is taken inside Saturn's predicted disc and rings when that is
  higher.

Neither looks at neighbouring frames, so the brightness can still flicker from
frame to frame, mostly because the filters see Saturn differently. The colour
film sidesteps most of this by combining the filters instead of interleaving
them.

## Colour

A colour frame needs a red, a green and a blue channel taken close together. The
ORANGE, GREEN and BLUE (or VIOLET, scaled to match Saturn's measured ratio)
frames are the channels; where one is missing it is synthesised from the other
two. The archive calibrates every colour filter to the same reflectance scale, so
no white balance is needed.

The channels are taken minutes apart, so each is placed through the full
placement of steps 5 to 7 and then aligned to the reference channel. The
archive's repairs over the camera's reseau marks are smooth patches that, in a
composite, show as coloured blobs, because each patch is in only one channel.
The `repair_mask` stage finds those patches from the archive's own processing
records, and the colour film rebuilds each one from the other channels, which
almost always have real data there. The grey CLEAR frames that fill the gaps have
only one channel and keep the archive's repaint.

## The dwell section

For three days around closest approach (1980-11-12 to 11-15) the timelapse stops.
Both films play a short sequence of held stills instead, chosen by hand from the
candidates flagged in the hand review: grey stills, each with its own hand-set
black point, white point and tone curve, and colour stills composed from a set of
filter frames taken together. The play list (`data/inputs/dwell_sequence.json`)
says which stills play, in what order and for how long. A still is rendered once
and its PNG repeated for the length of its hold.

## Pacing

The film plays the photographs in time order at a fixed frame rate, so its pace
follows how often Voyager took pictures rather than how fast it moved. The one
adjustment is in the colour film: every other frame is dropped over the late
departure (1980-11-26 to 12-15), which was judged too slow at full cadence.

## Hand-made decisions

Everything a person decided is in five checked-in files under `data/inputs/`:
the hand review of frame quality, the frames marked bad in the annotation tool,
the backup of the hand pins, the dwell play list, and the tuning of each grey
dwell still. Everything else is computed. What each file holds, and how to
change it, is in `docs/operating.md`.
