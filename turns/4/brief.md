# Turn 4 — Brief

<!--
Delta for this turn. System description lives in /SPEC.md; issue catalog in
/KNOWN_ISSUES.md. Drafted by the agent from the turn-4 planning conversation —
edit freely, and see Open Questions, which need answers before building.
-->

## Goal

Render a video in which Saturn is held at the centre of the frame, using the
`spice_geometry` positions built in turn 3, and render it alongside the existing
source-centered video from an identical frame list so the two can be watched
back to back.

Done means: `inv export --name saturn_centered` produces a video with Saturn
pinned to canvas centre, and a compare mode produces both videos in one output
directory over exactly the same frames.

This turn is a **look-and-see**: the plainest possible centring, so the raw
effect is visible before anything is tuned.


## Why now

Turn 3 stored where Saturn is in every frame but deliberately did not use it —
the export is still source-centered, so Saturn bounces around the frame
(problem 6 in the original intentions). This is the first turn that spends the
geometry on something visible.

It is also the first real test of the geometry. Measured frame-to-frame
movement should drop ~6× (64 px → 11 px median), but a number agreeing is not
the same as a video looking right.


## Scope — what to build

1. **New export recipe `saturn_centered`.** Identical to `basic` in frame
   selection, ordering, camera-by-date filter and brightness rescale. The only
   difference: the 1000×1000 source is pasted so the predicted Saturn centre
   (`spice_geometry.saturn_col/row`) lands at the centre of the 2000×2000
   canvas, i.e. paste origin `(1000 − saturn_col, 1000 − saturn_row)`.

2. **Clip at the canvas edges.** Where the shift pushes the source partly or
   wholly off-canvas, paste whatever overlaps and carry on. No skipping, no
   clamping. Affects ~382 of 9,802 frames (3.9%), nearly all near closest
   approach where Saturn overflows the frame anyway.

3. **Fallback when geometry is missing.** A frame with no `spice_geometry` row,
   or `has_pointing = 0`, falls back to source-centered placement and is
   counted in a warning line. Currently zero frames qualify, but the recipe must
   not crash if that changes.

4. **Compare mode.** Renders `basic` and `saturn_centered` over one identical
   frame list into a single timestamped output directory, with separate image
   subdirectories and two videos. Each source pickle is loaded **once** and used
   for both frames — that is the whole reason for a compare mode rather than two
   separate runs, and it saves ~40% of wall time.

5. **Report runtime and disk as it goes.** Print a periodic rate and ETA, and a
   final elapsed time and output size. Measured cost per frame is below; the
   operator should not have to guess how long a run will take.

6. **Update `SPEC.md`** with the new recipe and the compare mode.


## Measured cost (real, not estimated)

Timed over 20 real frames including pickle load, rescale, paste and PNG write:

| | per frame | full 9,802-frame run | disk |
|---|---|---|---|
| RGB PNGs (current behaviour) | 0.178 s | **29 min** | 5.4 GB |
| Grayscale PNGs | 0.098 s | **16 min** | 3.4 GB |
| Compare mode, RGB | — | **~50 min** | 10.6 GB |
| Compare mode, grayscale | — | **~27 min** | 6.9 GB |

Video encode adds a couple of minutes on top. See Open Questions — grayscale
roughly halves both numbers and the source data is grayscale anyway.


## Known issues addressed

| ID | Disposition | Notes |
|----|-------------|-------|
| KI-5 | Exposed, not fixed | The ~30 px absolute / ~11 px frame-to-frame SEDR error is exactly what this video makes visible. That is the point |
| KI-7 | Accepted for now | 345 frames in the export set borrow pointing from a neighbouring observation (~82 px error). Expect occasional pops; decide afterwards whether to exclude them |


## Decisions already made

Settled in conversation — not to be reopened during the build:

- **Hard lock, no smoothing.** Saturn pinned rigidly to canvas centre. A
  low-pass filter on the offset would preserve deliberate scan-platform motion,
  but the unsmoothed version is what we want to see first.
- **The frame edges will jitter instead of Saturn, and that is desired.**
  Centring relocates the motion to the black borders. This project is for art
  and inspiration, not science; the effect is wanted, so no cropping.
- **A gimbal, not a chair.** Rigid centring is what a tracking mount would see
  rather than a fixed window. This is the intended look.
- **Scale is not addressed this turn.** Saturn's radius still runs 63 → 5,673 px
  across the export set. Position only.
- **Canvas stays 2000×2000** and frame selection stays identical to `basic`, so
  the A/B compares one variable.
- **`basic` is unchanged.**


## Open questions

1. **Grayscale or RGB PNGs?** The source is grayscale; RGB triples the bytes for
   nothing. Grayscale halves both runtime and disk (27 min / 6.9 GB vs 50 min /
   10.6 GB in compare mode). The catch: `--annotate` draws in `ANNOTATE_COLOR`
   (a blue), which needs RGB. *Agent leans grayscale by default, promoting to
   RGB only when `--annotate` is set.*

2. **Is `--compare` a flag or a recipe?** `SPEC.md` says "named recipes only —
   no ad-hoc export flags", though `--annotate` is already a flag. A flag reads
   better here (it does not change what a recipe *does*, it runs two of them
   over one frame list), but `--name compare` would be stricter. *Agent leans
   the flag, with a note in `SPEC.md` recording why it does not violate the
   rule's intent.*

3. **Keep the PNGs after encoding?** They are 90% of the disk cost. Keeping them
   allows re-encoding without re-rendering; deleting them makes a full run cost
   ~nothing on disk. *Agent leans keep* (matches current behaviour, and you may
   want to re-cut without a 27-minute re-render).

4. **Full 9,802 frames, or a slice first?** You said full run, wanting to know
   the cost — it is ~27–50 min depending on Q1. A ~500-frame September slice
   would render in about a minute and show the effect just as clearly. *Agent
   leans: build it, run a slice, look, then launch the full run.*


## Non-goals

- **Smoothing or low-pass filtering the centring track.** The obvious next
  refinement, deliberately not now — we want to see the unfiltered result first.
- **Scale normalization / zoom compensation.** Follow-up after watching.
- **Dragging the brightness centre-of-mass back to frame centre** to absorb
  large pointing errors (the approach used in earlier attempts). A real option
  for later; not mixed into the first look.
- **Excluding KI-7 borrowed-pointing frames.** Decide after seeing them.
- **Image-based refinement of the pointing.** Still a later turn.
- **Changing `basic`,** the canvas size, the frame rate, or the ffmpeg settings.


## Done when

- `inv export --name saturn_centered` renders 9,802 frames and a video with
  Saturn visibly locked near canvas centre.
- Compare mode produces both videos in one timestamped directory from an
  identical frame list, loading each pickle once.
- A frame sampled from the middle of each video shows Saturn at canvas centre in
  one and wandering in the other.
- Runtime and output size are printed, and the full run finishes in the measured
  ballpark.
- `SPEC.md` documents the recipe, the clipping rule and the fallback.
- `uv run pytest` passes, including a unit test of the paste-offset arithmetic
  (in-frame, off-frame, and fully-clipped cases).


## References

- `/SPEC.md` § *Export & compilation* — the recipe being extended.
- `/KNOWN_ISSUES.md` — KI-5, KI-7.
- `turns/3/brief.md`, `turns/3/about_spice.md` — where the geometry came from.
- Measured costs above come from a 20-frame timing run on real data.
