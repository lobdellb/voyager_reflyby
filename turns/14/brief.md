# Turn 14 — stop centring on a pointing solution the pixels contradict

*Written by Claude at the user's request rather than by the user, so it states
the intent as given and marks where a judgement was made on their behalf. The
instruction was: "Let's do option (2)" — the CoG/SPICE-contradiction guard —
after the turn-13 render showed 20 blank frames.*


## What I want to be different

Twenty frames of the film are solid black. They are good photographs of Saturn.
The C-kernel hands the export a pointing solution that is *fresh* — a record at
the image's own shutter close, `dt ≈ −1.3 s`, so `KI-7` does not describe it —
and simply wrong by thousands of pixels. The renderer dutifully crops around a
centre that is off the frame, finds nothing there, and writes a blank canvas.

I want those frames in the film. Not perfectly centred — just visible.

The fix is **not** a list of product ids, and not "if the crop came back empty,
do something else". It is a test of the thing that is actually wrong: **the
prediction disagrees with the picture.** That test should be made once, in the
stage that already decides where a frame is centred, and it should be
answerable from stored numbers afterwards.


## Why not the cheaper option

Falling back whenever the crop window misses the source is three lines and
fixes all twenty. It was rejected because it is a test of a *symptom* whose
threshold happens to be safe today only by coincidence: near closest approach a
predicted centre thousands of pixels off-frame is entirely correct, and those
frames are currently harmless only because the dwell window cuts them from the
video. Move `DWELL_WINDOW_END` and the guard starts eating good frames with no
warning. A test that is right for the wrong reason is worse than no test,
because nothing will tell you when the reason stops holding.


## What the test has to distinguish

This is the substance of the turn, and it is not obvious, because "Saturn's
predicted centre is off the frame" is **normal**. Measured over the 14,486
`is_used` frames, 65 have a predicted Saturn disc that does not touch the frame
at all, and most of them are fine:

| group | n | what it is |
|---|---|---|
| `KI-16` — fresh pointing, wrong by thousands of px | 20 | **the defect** |
| a fourth clump of the same defect, 1980-09-17 | 5 | **the defect, never previously found** |
| already inside a degraded-pointing window | 29 | already source-centred; nothing to do |
| genuinely off-frame — the frame shows rings, or nothing | 11 | **must not be touched** |

The last row is the one that makes this delicate. `C3494104` is `KI-12`'s
deliberately-kept faint ring frame: Saturn's centre is 5,234 px off, its radius
is 4,087 px, and the picture is real. `C3483201` and `C3515042` show the rings
filling a corner. A guard that "fixes" those has broken them.


## The finding I did not expect

The sweep found **five more frames with the same defect** — `C3324941`,
`C3324943`, `C3324945`, `C3324947`, `C3324949`, all 1980-09-17, all narrow
angle, all with a fresh record (`dt = −1.3 s`) placing Saturn ~490 px off the
right edge while the picture shows it centred at 103 px radius. Same signature
as the three known clumps: an entire observation sequence consistently wrong,
which points at a mis-attributed scan-platform record rather than a degraded
solution.

They do not render blank — the predicted centre is only ~970 px from the
subject, so the crop still overlaps the frame — they render badly *centred*.
That is why watching the film found the other twenty and missed these.
`KI-16` says outright: *"Unknown: whether these three are all of them. They were
found by watching a render, not by a sweep."* This is the sweep, and the answer
is no.


## What I am choosing on the user's behalf

Flagged rather than assumed, since these were not in the instruction:

1. **The five new frames get the same treatment as the twenty.** They have the
   same cause and the same evidence. Treating them differently would mean
   encoding "was noticed by eye" as if it were a property of the data.
2. **A contradicted frame is not rotated.** `SPEC.md` already argues that if the
   pointing is untrusted enough to stop centring on it, it is untrusted enough
   not to rotate by it. The same argument applies unchanged here.
3. **The camera rule is not touched.** `KI-16` names this explicitly as the
   reason `DEGRADED_POINTING_WINDOWS` could not be reused: membership there also
   forces wide angle, and these are narrow-angle frames with no wide-angle
   counterpart, so reusing it would drop them rather than fix them.


## What success looks like

- The 25 frames render as visible pictures of Saturn, source-centred.
- The 11 legitimately-off-frame frames render **exactly as they do now**,
  `C3494104` included.
- The verdict and the two numbers behind it are in the database, so "why was
  this frame not centred on Saturn?" is a query rather than an argument.
- No hand-maintained list of product ids anywhere.


## Explicitly not in scope

- Recovering the *correct* pointing for these frames. That is image-based
  refinement, future work item 4 proper. This turn only stops the pipeline
  acting on a solution it can show is wrong.
- Frames whose pointing is wrong by less than a frame width. The test only
  fires when the prediction claims no part of Saturn is in the frame at all,
  which is the case it can prove. Smaller errors are `KI-5`, and registration's
  job.
- A full re-render. Verification renders only the affected span.
