# Turn 31 — browser-based manual jump-correction annotation tool

*Written by Claude from the user's instructions of 2026-10-19, given
conversationally, while turn 30's `inv register-jump-triage` render was still
finishing in the background. §1 restates the direction. §2 grounds it
against what already exists and is reusable. §3 is open questions — several
are real architecture forks, not details to wave through.*

## 1. Direction, from conversation

Turn 30 built the funnel (`register_jump`'s metric, the three percentile
bands, the red/green overlay renders). This turn is the actual
hand-correction tool `KI-32`'s resolution was pointed at
([[registration-robustness-decision]] in memory): a browser-interactive,
keyboard-driven page for fixing the frames where the film visibly jumps.

As described:

- **Selection** is driven by the `register_jump` metric from turn 30 — a
  control shows how large a jump the current working group represents and
  how many frames are in it, and you can move freely back and forth through
  that group.
- **Two panels, side by side**, per frame under review:
  - **Left — red/green overlay against the prior frame**, exactly turn 30's
    `jump_triage` compositing: prior frame red, current (jump-side) frame
    green, summed.
  - **Right — a green/blue view of the current frame alone**: the frame
    in green, with an interactive **oblate-ellipse overlay in blue**,
    pre-sized and pre-shaped to Saturn's predicted apparent radius and
    oblateness at this frame. The user maneuvers the ellipse with the arrow
    keys until it sits over Saturn's actual limb in the image — which,
    since the ellipse starts at the frame's *predicted* centre, is the same
    act as correcting the frame's position, and (done frame-by-frame through
    a bad stretch) is what keeps it registered against its neighbours too.
- **An "auto-register" button**: once the manual placement is roughly right,
  this runs a *constrained* correlator pass — no more than a few pixels of
  search — seeded from the manual position, to pick up the sub-pixel
  precision a mouse/keyboard placement can't give directly. Runs inside the
  tool itself, specifically so a bad or surprising result is caught and
  re-tried immediately rather than discovered later in a render.
- **A "save" button** commits the current frame's state (manual position,
  and the auto-register result if run) to the database.
- Free navigation back and forth through the working group; a live readout
  of the jump-size cutoff in effect and how many frames that selects.

## 2. What already exists and is reusable

- **`register_jump`** (turn 30) is exactly the selection input this tool
  reads from. Current real numbers, from the live table: 8,795 ranked
  frames, attribution split `anchor` 5,744 (65%) / `both` 2,637 (30%) /
  `correlator` 414 (4.7%), worst `delta_e` 1,357 canvas px
  (`C3492625_GEOMED`). The dominance of `anchor` is itself worth keeping in
  mind for §3 — most of what's being flagged is the CoG target moving, not
  the correlator picking a wrong peak.
- **`jump_triage.canvas_u8`/`render_pair`** (turn 30) is the red/green
  compositing, already rendering each frame exactly as `export` would place
  it. This tool needs the same math live rather than batched to disk — not
  a new renderer.
- **The oblate limb ellipse already exists and is already validated**:
  `notebook_helpers.limb_ellipse_points(col, row, eq_radius_px,
  polar_radius_px, pole_pa_deg)` computes exactly this projected ellipse,
  and `notebook-spice`'s own overlay (SPEC.md § SPICE geometry) is the
  "real acceptance test" that it lines up with real frames across the
  encounter. `spice_geometry` stores `saturn_eq_radius_px`,
  `saturn_polar_radius_px` and `pole_pos_angle_deg` per frame already — this
  is in **source-image** pixels, so needs multiplying by the frame's `zoom`
  (`saturn_centered_scaled`) to land at canvas scale like everything else
  rendered this project.
- **`voyager_flyby.register.select_shift`/`measure_chain_step`** is the
  correlator itself — whitening, candidate peaks, agreement. A constrained
  search is a parameter choice (search radius, maybe skipping the
  multi-candidate shortlist entirely since the human has already picked
  roughly where to look), not a new algorithm to write.
- **`export.place_on_canvas`/`rescale`** is, as always, the one true
  renderer. This tool should look exactly like the film would, not reinvent
  its own placement math — the `KI-10` lesson, already applied twice on
  this project (`jump_triage`, `notebook-centering`).

Nothing above needs changing to build this turn; it's existing, validated
pieces this tool assembles live instead of to disk.

## 3. Open questions

### A. Does this need a live backend, and what kind?

The auto-register step needs real phase correlation (numpy/FFT) against
pickled image arrays, plus DB reads/writes — not reasonably reimplemented in
client-side JS without a second copy of `register.py`'s correlator (exactly
the duplicated-logic risk `KI-33` already names once on this project, and
`register_jump` was explicitly built this turn to avoid repeating). That
implies a small local Python server the browser page talks to over HTTP —
started by something like `inv annotate-jumps`, serving the two rendered
panels and a JSON API for navigate/auto-register/save. Is a local dev server
the right shape, and is adding a lightweight framework (e.g. Flask) okay, or
should it stay dependency-free (stdlib `http.server`)? Nothing in this repo
runs a live server today, so this is a genuinely new category of tooling,
worth agreeing on deliberately rather than defaulting.

### B. The chain-propagation problem — the biggest open question

`register`'s chain is sequential: frame N+1 was measured **relative to frame
N's corrected position**. If a human fixes frame N by hand, every frame
after it that `register` already chained was measured against N's *old,
wrong* position — and will now look newly discontinuous against the fixed
N, until either:

- **(a)** those frames get fixed too, by hand, one at a time, walking
  forward through the bad stretch — plausible, since `KI-32`'s "closing-WA
  ... sustained loss of lock" finding suggests bad frames already cluster in
  runs rather than appearing as isolated singletons; or
- **(b)** `register` itself is taught to treat a saved manual correction as
  a **trusted restart point** — like its existing `chain_breaks` seeds, but
  triggered by a human verdict instead of a dwell/centering boundary — and
  re-run so everything downstream re-chains from it automatically.

(a) is buildable entirely within this turn's scope, as described. (b) means
this turn also changes `register.py` and most likely needs a follow-up
"re-run register with overrides" step outside the annotation tool itself.
Which is this turn building? (If (a): does the tool actively encourage
walking forward through a contiguous run after fixing one frame, e.g. by
auto-advancing, or is that left to the user's judgement?)

### C. Where does a save actually land?

A new table (e.g. `register_override`) that `export`/a re-run `register`
reads preferentially — mirroring the existing one-way dependency where
`export` adds `register`'s correction on top of `saturn_centered_scaled`
without `register` ever reading `export` — or a direct write into
`register` itself? Per `KI-17`'s lesson (a verdict with no reason and no
way to re-examine it costs turns later), a saved row probably wants more
than the final `(drow, dcol)`: at minimum, whether it's manual-only or
manual-then-auto-refined, and the `register_jump` metrics at the time it was
flagged, so it stays legible why a frame's position is what it is.

### D. What can the user actually adjust — position only?

The description moves the ellipse, never resizes or rotates it.
`register`'s own correction is a pure 2D translation
(`canvas_drow`/`canvas_dcol`); `zoom`/`rotation_deg` come from
`saturn_centered_scaled`'s schedule and are assumed already correct.
Confirm: arrow keys **translate** the ellipse only, and size/rotation are
fixed from the predicted geometry and never user-adjustable — even on a
frame where they're visibly wrong (e.g. inside a `KI-36` degraded-pointing
rotation episode)? If so, such a frame is out of this tool's reach as
scoped, worth naming rather than discovering later.

### E. Whose "prior frame" position does the left overlay use?

If frame N−1 was manually corrected a minute ago in the same session, does
frame N's red channel use N−1's just-saved position, or the stale value
`register` originally computed? It has to be the former for the overlay to
mean anything once a run of bad frames is being fixed in order — otherwise
fixing frames in sequence compounds the very discontinuity being removed
rather than closing it. (Same question as B, from the rendering side rather
than the chain side.)

### F. Auto-register's search radius, and what it's centered on

"No more than a few pixels" — what's the actual number (presumably a new
config constant, consistent with every other tunable in this pipeline), and
is the search centered on the manual placement alone, or does it also
weight toward the prior frame's position / SPICE's prediction the way the
existing chain's CoG-proximity prior does? And does it reuse
`REGISTER_WHITENING_GAMMA`/the existing candidate-shortlist machinery
as-is, or is a human-seeded, radius-bounded search simple enough to want its
own, simpler scoring (e.g. just the single correlation peak nearest the
seed, skipping the shortlist entirely)?

### G. How is "the working group" actually defined?

Turn 30's three bands were **percentile**-based specifically to defer
picking an arbitrary px cutoff until someone had looked at actual frames.
Now that there's something to look at (`output/register_jump_triage/`),
does this tool's group control use a live `delta_e` **percentile**
(consistent with turn 30), a raw **px threshold**, or a plain **rank**
("work through the worst N")? And is the group ever allowed to include the
unranked middle band or `best_50pct`, or is the working set always confined
to frames actually flagged as jumps?

### H. "Move back and forth through all the images" — all of what?

All frames in the currently selected group, with the group control only
changing where you start / what's highlighted — or literally all 8,808
rendered frames, with the group control narrower than full navigation?
If the latter, panels are presumably rendered on demand as you navigate
(8,808 × two full-canvas placements is a lot to precompute up front) rather
than pre-rendered like turn 30's batch.

### I. Does the tool need a notion of "done"?

So reopening it resumes where you left off, skipping already-saved frames —
consistent with every pipeline stage's own resumability — or is "already
saved" visible enough just from the data (e.g. a saved row exists)?

### J. Stack preference

No JavaScript exists anywhere in this repo yet. Absent a preference, I'd
default to the simplest thing that works — a single static HTML page, plain
JS, no build step, no framework — talking to whatever §A's server turns out
to be. Flag now if something else (a particular framework, a bundler) is
wanted, since it changes the shape of everything downstream.
