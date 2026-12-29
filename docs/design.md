# Design objectives

What the project is for, the choices about how the film should look, the
engineering rules the pipeline is built to, and what it deliberately does not
do. How the system meets these is in `docs/how-it-works.md`.

## The goal

Voyager 1 photographed Saturn from August to December 1980, approaching, sweeping
past and flying away. The aim is to turn those photographs into a timelapse film
that feels **first-person, as if you were sitting in a chair on the
spacecraft**: something visually beautiful that carries some of the science and
engineering of the flyby with it, implicitly.

The project is for **art and inspiration, not science**. Where fidelity and
beauty conflict, beauty wins, but deliberately: each such choice is written down
(below, and in the reference where it is implemented) so that it is not mistaken
for a bug or quietly reversed.

The toolkit is meant to work on other planetary datasets later, which is one
reason the pipeline is general (stages, tables, recipes) rather than a script.

## How the film should look

- **Tilt is wanted; wobble is not.** Saturn's roll about the camera axis is held
  at a constant, non-vertical angle on each leg of the flyby (47.5° inbound,
  248.5° outbound) rather than stood upright. The constant tilt is part of how
  the flyby looks; only the frame-to-frame variation is removed.
- **Moving black margins are wanted.** Centring makes the source frame slide
  within the canvas and de-rotation makes it turn, so the borders swing. This is
  liked, and is why the canvas is not cropped to an always-covered region.
- **Slow drift is fine; jumps are not.** Saturn may wander slowly across the
  frame. A sudden jump from one frame to the next is a fault. The frame-to-frame
  shake of the raw pointing (a 90th-percentile step of a third of the planet's
  diameter) is a fault, not character.
- **The plainest version first.** No cross-fades, no blending, no derived
  confidence scores until the unadorned version has been watched and judged.
  Centring, scaling and de-rotation each shipped unsmoothed first for this
  reason. The exception is alignment, which was smoothed from the start because
  the answer was already known.
- **Compressing the approach is accepted** in exchange for continuity. Over the
  inbound leg Saturn's true angular size grows 6.9× but its displayed size only
  4.6×, because the scale schedule trades that against removing a 7.5× jump in
  size at each camera change.
- **The most interesting frames scientifically are not the best frames
  visually.** The SODIUM, CH4_U and CH4_JS frames (a methane and sodium
  photometry campaign) are left out of the film: their narrow passbands and long
  exposures put them at a brightness that cannot be reconciled with their
  neighbours, and the film is the deliverable.
- **Colour is the film.** The colour version, made from the ORANGE, GREEN, BLUE
  and VIOLET frames taken close together, at 10 frames per second, is the main
  deliverable. The greyscale film is still built, from the same placement.
- **Hold the close approach still.** Near closest approach the photographs are
  too sparse and the camera swings too much to read as motion, so the timelapse
  stops there and plays a short sequence of held stills (the *dwell section*).

## Engineering principles

- **Every processing step is a stage** with a fixed name, one output table (or
  a mutation of an existing table) named after it, and declared dependencies, so
  any value in the database can be traced to the step that made it.
- **Every stage is resumable** (it skips work already done) and **dirty-able per
  product** (one image can be redone without redoing all of them).
- **No cross-stage parallelism.** Simplicity matters more than throughput. Within
  a stage, the two heaviest ORB stages use a small process pool.
- **Stale inputs are loud.** A stage records what it consumed, dirties itself
  when that changes, and a render refuses to start on stale inputs rather than
  quietly producing a film that does not match the code.
- **No side doors.** A stage's table is written only by that stage, run through
  its task. Nothing deletes a stage's rows and re-runs it by hand, and no script
  writes a stage table.
- **Store raw measurements, not verdicts.** Stages keep the numbers they
  measured (how stale a pointing record is, how far a frame's bright subject
  sits from the prediction) rather than a boolean derived from a threshold
  chosen today. A later decision is then a query, not a re-run.
- **Never drop a frame silently.** A frame without the data it needs fails the
  run, is rendered black with its number kept, or is counted in the run's
  summary. Unknown never means excluded.
- **Every hand-made decision lives in a checked-in file** under `data/inputs/`.
  Everything else is computed from the archives, the downloaded data and
  `config.py`, so the film can be rebuilt from scratch.
- **All tunables live in `config.py`**, not scattered through the code.
- **Named recipes only.** Each way of rendering the film is a fixed, named
  recipe; flags narrow or annotate a render but never change its shape.
- **Every data source stays available** rather than being deleted when a better
  one supersedes it. Horizons remains alongside SPICE because it is an
  independent trajectory solution.
- **Check the artifact, not just the data.** A change is verified at the level
  it is claimed: a renderer change is checked against rendered pixels, not only
  against the values in the database.

## Deliberately not done

Listed so they are not drifted back into by accident. The evidence behind each
is in `HISTORY.md`.

- **Finding Saturn's disc with Hough circles**, or **fitting its limb** for the
  centre: on real frames the edge points are dominated by the rings, the
  terminator and noise.
- **One video per filter.** Each is too sparse in time to read as motion.
- **A derived confidence score** for the centre-of-brightness stage: its raw
  diagnostics are kept instead.
- **Retouching a frame's pixels by hand.** A frame is either excluded by hand or
  rendered by the pipeline. Its *placement* can be corrected by hand, with a pin,
  which moves the frame without touching its pixels. The single exception is
  the dwell section, where a still is looked at for seconds: each grey still
  carries its own black point, white point, global tone curve and zoom, kept in
  `data/inputs/`, never applied ad hoc. That permission stops at the cut.
- **Local contrast and re-filling the reseau marks in grey dwell stills.** One
  global curve is more faithful and more convincing; refilling the marks made
  blobs.
- **Ad-hoc export flags** such as `--through-stage`: a new shape is a new named
  recipe.
- **Schema migrations.** A schema change means dropping the table and re-running
  the stage. Appending a nullable column in place is the one exception.
- **Anything for the non-imaging instruments**, which are filtered out at ingest.

Two things were once on this list and are now done, on stated terms:

- **Hand corrections.** Allowed only as above: per-frame placement pins
  everywhere, and pixel tuning only inside the dwell section.
- **Measuring alignment from the pixels.** Frame-to-frame alignment is measured
  from image content. The original terms said SPICE would stay the absolute
  reference, with image measurement correcting only the frame-to-frame part; that
  did not survive measurement. SPICE's own frame-to-frame disagreement is too
  large (90th percentile 40 px, maximum 81 px) to correct around, so the film's
  position now comes from image matching, anchored weakly to each frame's centre
  of brightness. SPICE still sets scale, rotation, the choice of camera and the
  guard against contradicted pointing; it no longer places the frame.
