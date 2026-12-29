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

## 3. Resolved direction, from 2026-10-19 conversation

### A. Backend: live local Python server

A Python backend, so it can import `voyager_flyby.register`/`jump_triage`
directly rather than duplicating them in JS (the `KI-33` risk). It serves a
thin JSON+image API; the browser page is close to presentation-only (draw
the two panels, draw/drag the ellipse, call the API). Single machine, so
network latency doesn't matter — all compute (correlation, rendering, DB
I/O) stays server-side. Framework choice (Flask vs. stdlib `http.server`)
still open — see §4.

### B. Chain propagation: model (a), `register.py` unchanged

Fixes are applied by hand, frame by frame, walking forward through a bad
run. `register.py` itself is not touched this turn — this turn is entirely
the annotation tool plus the override table it writes (§C).

### C. Save target: new table, for now

Lands in a new `register_override` table in `voyager_cache.sqlite`
(gitignored, like every other derived table), not a checked-in file. The
user intends to eventually commit these by hand once a bad stretch is fully
annotated (it will represent hours of manual work, not reproducible by
re-running anything) — that implies a **future** turn builds an
export/import round-trip to a checked-in file under `data/inputs/` (e.g.
JSON keyed by `product_id`); noted here, not built now. Per `KI-17`, a saved
row carries more than the final numbers — see the schema sketch in §4.

### D. Adjustments: translation, rotation, and scale

Translation, rotation, and scale (size) of the ellipse are all
user-adjustable, not just position. This means `register_override` needs
columns for a rotation delta and a scale factor in addition to
`(drow, dcol)`, and raises a question not in the original brief — see §4
("rotation/scale correction model").

### E. Prior-frame reference: always the most current known position

The left overlay's "prior frame" always uses the most up-to-date position —
the saved override for frame N−1 if one exists, else `register`'s original
chained value. This is what keeps the overlay meaningful while fixing a run
in order (comparing against a stale N−1 would compound the very
discontinuity being removed), and it's the same override-if-present-else-
register preference order a future `export` would use — no change to
`register.py` needed (consistent with §B/§C).

### F. Auto-register: correlates against the prior frame, constrained by the manual placement

Auto-register's match target is the prior frame's content — ordinary
frame-to-frame phase correlation, same as `register.py`'s normal step — not
an independent anchor/CoG target, so there's nothing else to weight toward.
It still needs a **center to bound the search window**, even though the
match target is content rather than a point: the few-pixel radius is
centered on the human's manual placement. Actual radius value and whether
it reuses the multi-candidate shortlist or just takes the nearest peak to
the seed — see §4.

### G. Working group: adjustable percentile range, in-app

A control in the tool sets a lower and upper percentile bound over the same
`delta_e` ranking as turn 30 (not a fixed px threshold or rank count), live
-adjustable rather than fixed to turn 30's three canned bands. Default
bounds on first load — see §4.

### H. Navigation: within the working group only

Resolved — back-and-forth navigation is scoped to the current group, not
all 8,808 frames.

### I. No "done" marker

Resolved — no per-frame completion flag. A later consuming step uses the
override when present and falls back to `register`'s default otherwise
(§E/§C).

### J. Stack: Python backend, single static HTML page, plain JS, no framework

Resolved — matches §A, no bundler, no frontend framework.

## 4. Defaults chosen to keep moving (flag any of these to override)

- **Flask**, not stdlib `http.server` — a thin JSON+image API is enough
  boilerplate that stdlib routing would fight; Flask is one new dependency
  and matches "logic-heavy things on the backend" (§J).
- **Auto-register's search radius: 8 canvas px**, as a new
  `REGISTER_ANNOTATE_SEARCH_RADIUS_PX` config constant, taking the single
  correlation peak nearest the manual-placement seed rather than
  `register`'s full multi-candidate shortlist — the search window is small
  enough that "nearest peak" and "best of a shortlist" should coincide, and
  a shortlist/agreement score has no clear meaning for a window this size.
- **Rotation/scale correction is absolute, per-frame, not chained.** A
  saved override replaces that frame's effective
  `rotation_deg`/`zoom` outright; it does not propagate to neighboring
  frames the way translation does, because `saturn_centered_scaled`
  already derives rotation/zoom independently per frame from the ephemeris
  schedule rather than by chaining. Whether bad-rotation frames cluster
  into runs needing the same forward-walk as bad-position frames is
  unknown — noted as a `KNOWN_ISSUES.md` entry for this turn rather than
  solved, since it's an empirical question the tool itself will answer
  once used.
- **Default group bounds on first load: 0–10%** (delta_e percentile),
  matching turn 30's `worst_10pct` band; adjustable immediately from the
  in-app control (§G).
- **`register_override` schema**, final:
  `product_id TEXT PRIMARY KEY, canvas_drow REAL, canvas_dcol REAL,
  rotation_delta_deg REAL, scale_factor REAL, auto_refined INTEGER,
  e_at_flag REAL, delta_e_at_flag REAL, attribution_at_flag TEXT,
  updated_at TEXT`.

Proceeding to `plan.md` on this basis.
