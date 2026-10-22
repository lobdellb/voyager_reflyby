# Turn 32 — annotation-tool usability fixes + teaching export to use `register_override`

*Written by Claude, retroactively, from conversation on 2026-10-21/22 — the
work below was requested and built in a single back-and-forth (the user
started using the turn 31 tool for real and reported what was wrong/missing
as they hit it), rather than through the usual brief → plan → build
sequence. Captured here after the fact so the turn record stays complete;
nothing below was un-reviewed or unverified, it just skipped the up-front
iteration step. §1 is the delta from turn 31. §2 is what it closes/leaves
open.*

## 1. Direction, from conversation

The user opened the turn 31 tool in a real browser for the first time and
reported two things visibly broken, then asked for a handful of usability
additions, then asked for the tool's whole point: making the hand
corrections actually show up in a rendered film.

**Bugs found by first real use:**

- Held-down arrow keys produced a visible backlog of requests that kept
  draining after the key was released. Cause: every keydown (including the
  browser's own key-repeat, far faster than a round trip) fired an
  uncoalesced server request. Fixed by coalescing into at most one
  in-flight request pair, with later edits during a request just marking
  the state dirty for one more pass once it returns.
- No visible movement at all in the browser, despite `annotate_server.py`'s
  own docstring claiming the frontend would apply the edit state as a live
  client-side transform. It never did — `app.js` only re-fetched the
  ellipse and left both panel images static. Fixed by having the backend
  re-render the current (green) image through the same `effective_geometry`
  + `canvas_u8` pipeline used for saving, on every settled edit, rather than
  hand-deriving a client-side canvas transform (which risks an undetectable
  backwards rotation sign).
- Once that was fixed, the arrow keys/Shift+arrows turned out to move the
  disk and rotate it in the *opposite* direction from the key pressed.
  Fixed by negating the translate/rotate deltas (scale was already
  correct).

**Usability additions, as requested:**

- `-`/`=` halve/double a step-size multiplier applied to translate, rotate,
  and scale nudges together (scale's step is exponentiated, since its base
  step is multiplicative).
- Mouse click-drag on either panel pans by writing into the same
  `canvas_drow`/`canvas_dcol` state the keyboard uses, for a rough
  placement to then fine-tune with the keyboard.
- Display canvases enlarged (CSS cap 800px → 1600px) so the full 2000px
  render is visible at much closer to native resolution — "a big monitor,
  don't worry about it."
- A "hide annotated" checkbox filters the working group down to frames
  with no `register_override` row yet, so already-annotated frames can be
  skipped during review; saving a frame while the filter is active drops
  it from the in-progress list immediately rather than leaving it to be
  skipped past.

**The actual payoff — a real annotated export:**

The user asked for a new export that renders the hand corrections, and
specifically "apply by default" rather than behind an opt-in flag. This
was the one piece turn 31 explicitly deferred (its `SPEC.md` entry said
`register.py` and `export` were unchanged and "a future turn would need to
teach a re-render path to prefer `register_override`"). Built this turn:
`run_export` now applies `register_override` for every frame that has one,
using the exact same `effective_geometry` formula (moved from `annotate.py`
to `export.py` to avoid a circular import, and so `export` — the actual
rendering authority — owns it) the annotation tool itself uses to save and
preview. Applied in `run_export`'s own frame loop, not inside the shared
`select_frames()`, because `select_frames` is also read internally by
`register`'s own chain measurement and by `register_jump`/`jump_triage`'s
diagnostics, which must keep seeing the plain, un-annotated geometry they
were built against.

A full production render was then launched
(`inv export --name saturn_stabilized --annotate`) to produce a real,
directly comparable video against the most recent prior baseline,
`output/export_saturn_stabilized_20260912_203147_rotation_carry_forward/`
(9,258 frames, 30fps, ~5.1 min — predates all of turns 29–32's jump-triage
and annotation work). The new run landed at
`output/export_saturn_stabilized_20261022_010640/`.

## 2. What this closes / leaves open

- Turn 31's `SPEC.md` note "a future turn would need to teach a re-render
  path to prefer `register_override`" is now done.
- `KI-43` (rotation/scale corrections not chain-propagated) and `KI-44`
  (`register_override` has no checked-in backup) are both still open,
  unaffected by this turn.
- As of this session, 109 of 8,808 frames in the current export frame list
  have a saved `register_override` row — annotation is ongoing, not
  complete; this turn's render reflects whatever was annotated at launch
  time, not a finished pass over every flagged jump.
- Three further annotation-tool capabilities were discussed but
  deliberately **not** built this turn, pending their own design decisions:
  1. Decoupling the blue ellipse from the image correction, so it can be
     dragged independently to mark where the user believes Saturn's true
     limb actually is (vs. the image-alignment correction).
  2. Overlaying the image's actual brightness center-of-gravity as a
     reference marker.
  3. Overlaying where that center-of-gravity would fall for a "clean"
     synthetic disk built from the ellipse's placement/size — the most
     open-ended of the three, since a geometrically uniform disk's COG is
     trivially its own center; a meaningfully different answer needs an
     illumination/phase model that does not currently exist anywhere in
     the pipeline.

  These remain open for a future turn to scope properly.
