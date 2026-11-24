# Turn 43 — list of remaining issues (review draft)

Not a brief. This is a record of the ten things raised on 2026-11-23 while
reviewing the colour film (`output/export_colour_20261123_024227`, the
render behind the "Saturn colour flyby" artifact — 1,736 colour + 338 CLEAR +
150 dwell = 2,224 frames @ 10 fps, 3:42), with my best answer to each, grounded
in the current code/config/data rather than guessed. Meant for Bryce to read,
correct, and prioritize before any of this becomes a real `brief.md`.

---

## 1. Natural vs. enhanced colour

**The current film is enhanced, not natural.** `colour.compose_group` calls
`to_rgb(..., config.COLOUR_SATURATION)` (`colour.py:378`), and
`COLOUR_SATURATION = 2.5` in `config.py:587`, with its own comment: *"1.0 =
natural, 2.5 = the 'enhanced' frames Bryce chose."* There is no natural
render anywhere — 2.5 is the only saturation that has ever been rendered into
`output/`. `to_rgb` already takes `saturation` as a plain parameter
(`colour.py:303`); the constant is just hard-coded at the one call site.

**To get a natural version:** cheapest is a one-line edit
(`COLOUR_SATURATION = 1.0`) and a re-render. Better: add a
`--saturation` flag to `inv export-colour` (small plumbing change, since the
function already takes it as an argument) so both versions can be rendered
and compared without hand-editing config each time, and so "natural" isn't a
one-off you have to remember how to reproduce.

**Open question:** do you want *only* natural going forward, or a flag to
pick either? I'd lean toward the flag — gamma and saturation are both
judgment calls and you've already reversed one of them once.

---

## 2. Jumps — are they handled by pinning, and are stale pins the fix?

Yes, pinning is the mechanism, and it's partially done. Current DB state:
**277 pins**, of which **44 are `pin_conflict`** (the pin disagrees with at
least two of its own ORB links by >25 px) — down from the 48 recorded at
turn 40 in `KI-66`, so a handful have already been rechecked. Stale pins
aren't stored; `annotate.stale_pins` computes them on each request to the
annotation tool from `authored_prior_*` stamps (`SPEC.md` §*Jump-correction
annotation tool*), so there's no static count to quote — open `inv
annotate-jumps` and pick "stale pins" to see today's list.

**Will re-pinning fix most of what you're seeing?** Probably, for anything
that looks like a frame-to-frame snap within a linked group — that's exactly
what `pin_conflict` and stale-pin review are for, and the tool's loop (pin →
`inv orb-solve` → look) is built for it. Three things pinning will *not*
fix:

- **`KI-70` — the Dec 1 camera-switch jump is not a pin problem.** Wide-angle
  frames up to Nov 30 and narrow-angle frames from Dec 1 21:00 are two
  separate ORB-linked groups with **no link crossing the boundary at all**,
  so only pins and the weak centre-of-brightness pull decide where they
  meet. Measured jump: ~75–110 px down, ~20–25 px across, visible between
  (greyscale) frames 7359–7364; in the current colour render it's frame
  **1776** (1980-12-01 21:06, video ≈ 2:57.6), squarely inside the 2:40–3:40
  stretch you want shortened (item 9). `KI-70`'s own fix is a single
  targeted pin: one on the first narrow-angle frame, lined up by eye against
  the last wide-angle one. That's a real, doable fix today in the
  annotation tool — it just isn't "re-pin the stale list," it's "place one
  new seam pin no one has placed yet."
- **`KI-59`** — hand pins are imprecise *relative to each other* (median
  edge correlation 0.108 vs. 0.328 for ORB links across pinned pairs) and
  biased toward the retired `register` stage's old placement. A pin can look
  right alone and still not agree tightly with its neighbours.
- **`KI-74`** — if you ever move `CAMERA_SWITCH_START`/`END`, expect most
  pins to show as stale, because the zoom schedule shifts with it; that's a
  measurement artifact of the stale check (absolute-position test), not 277
  pins actually going bad.

---

## 3. The reseau/blemish spots — why still salient, what else to try

Turn 42 built real repair for this (`repair_mask` stage + `colour.refill`,
`KI-18`'s "Update (turn 42)"): each camera's ~100 fixed patch locations
(reseau-removal residue, ~11 px native, 20–45 px in the rendered film) are
rebuilt per channel from the other channels, since each filter frame is
pointed slightly differently. Two things are **not** covered by that, and
are the likely source of what you're still seeing:

- **The 338 grey CLEAR gap frames are never repaired at all** — `colour.py`
  explicitly skips them ("the CLEAR frames are not repaired (there is only
  one channel)"), because there's nothing to rebuild from. If what you're
  seeing is concentrated in the grey CLEAR-fill stretches, that's this: a
  single-channel frame with no other channel to borrow from.
- **Where every channel's patch overlaps at the same canvas location**,
  `colour.refill` falls back to the archive's own interpolated repaint,
  **uncoloured** — still a soft spot, just grey instead of a colour blob.

**Before guessing further, worth checking which case it is**: pull a few
`frames/clear_*.png` vs. `frames/colour_*.png` from the current render where
you've noticed spots and see which filename prefix they fall under. If it's
mostly `clear_`, the fix (if any) would have to borrow a *temporal* neighbour
(same CLEAR patch location, different time, likely clean) rather than a
*spectral* one — a legitimately new idea, not yet designed, and probably not
worth it for 338 frames unless they're visually dominant. If it's mostly
`colour_` at overlap locations, the next step is just counting how often the
all-channel-overlap case actually fires — if it's rare, it's not worth
chasing.

---

## 4. Moons as one dot instead of two or three

This is `KI-71`, open, explicitly *accepted* as of turn 42 — not "nothing can
be done," just not built. A colour group stacks filter frames taken minutes
apart; Saturn barely moves in that time once placed, but a moon does, so each
channel shows it somewhere slightly different → a red blob, a green blob, a
blue blob. Two sketched paths, neither built:

- **Draw moons from one reference channel only** (turn 41's own alternative,
  never implemented) — moons would render white/grey rather than coloured,
  since they'd lose the other channels' data entirely.
- **Detect each channel's moon as a small moving bright blob outside the
  Saturn mask, and recombine per-moon** rather than per-pixel — keeps colour,
  more code, more fragile (has to find a moving blob near each moon's
  predicted ephemeris position in each of up to 3 frames per channel).

Worth a small scoped turn if you want it; not a quick fix either way.

---

## 5. Better dwell stills, improved and in colour

**Selection today:** 109 frames are flagged `dwell_candidate` in
`image_quality_labels.json`; `data/inputs/dwell_sequence.json` lists all 109
with `enabled`/`hold_seconds`/`stretch` per entry, but only **5 are enabled**,
chosen by a fixed random seed as a placeholder (`KI-20`) — literally no
curation has happened yet. `inv dwell-options` renders every one of the 109
(selected and unselected) as a 5-stretch review sheet
(`pipeline|wide|asinh|flat|equalized`) into
`output/dwell-options/{selected,unselected}/` — that's the review process:
look at the sheets, hand-edit `dwell_sequence.json` (`enabled: true`, pick a
`stretch`, adjust `hold_seconds`), no code changes needed.

**"Improve them"** — the per-frame stretch choice already exists as a knob
(5 options above); if a still still looks bad under all 5, that's a case for
`image_quality_labels.json` review rather than the dwell file.

**"Make them colour" — they currently aren't.** `SPEC.md` is explicit: dwell
stills in the colour film are "drawn as the greyscale export draws them...
resized to `COLOUR_CANVAS_PX`" — i.e. every dwell still in the colour video
today is a grey, single-frame stretch, not a composite. To fix that for real,
`colour.plan_groups`/`compose_group` would need to also build a group
*centred on* each dwell candidate (closest-approach frames are generally
dense in multi-filter imaging, so candidates should usually have nearby
ORANGE/GREEN/BLUE/VIOLET frames within `COLOUR_MAX_DT_S`), then hold that
composite for `hold_seconds` instead of cutting to a still mid-timelapse.
That's a real, scoped feature — reuse of existing machinery, not a new
algorithm — but it is new code, not a config edit.

---

## 6. CLEAR-frame tone: grey crescent instead of white, more ring contrast

Current behaviour (`colour.clear_tone`, `colour.py:463`): when the vidicon
clips the lit crescent (≥3% of Saturn within 3% of its own 99.7th
percentile), the range from `CLEAR_FILL_KNEE × c` to `c` is smoothstep-lifted
so the plateau lands at `CLEAR_FILL_TOP` (currently **0.9**, i.e. 230/255 —
already short of full white, just not short enough for you) rather than
clipping to 1.0. `CLEAR_FILL_KNEE` is currently **0.5**; the config comment
already records the direction of each knob from earlier tuning: *"0.75
speckles the plateau, 0.35 lifts the rings."*

So both things you want are existing, already-tuned-once knobs, not new
mechanism:

- **Lower `CLEAR_FILL_TOP`** (0.9 → try 0.75–0.8) for a light-grey plateau
  instead of near-white.
- **Lower `CLEAR_FILL_KNEE`** toward 0.35–0.4 to lift/brighten the rings
  (the sub-knee range, which is what's currently under-lit relative to the
  crescent) — the comment's own note that 0.75 "speckles" warns the knee
  shouldn't move the other direction.

Both are cheap to try: `inv export-colour --since <date> --until <date>`
over just one CLEAR-heavy stretch (e.g. around the Aug 23–Nov 8 approach
CLEAR frames, `KI-38`'s overexposed set) renders in a couple of minutes
rather than the full 35. If a plain knee/top retune doesn't get "maximized
ring contrast," the next step up is a genuinely separate tone segment for
the ring DN range (identified via the predicted ring ellipse mask, which
already exists for other diagnostics) rather than one shared curve — but
I'd try the cheap retune first.

---

## 7. Showing Saturn's rotation texture (swap in CLEAR sequences)

Right now colour composites smear rotation because a group's channels are
taken minutes apart (up to `COLOUR_MAX_DT_S` = 20 min) and Saturn's cloud
bands move in that time — this isn't logged as a KI yet because it's new
territory, not something found and set aside. Your instinct — swap a stretch
of composite frames for a denser run of single-filter CLEAR frames — is
architecturally close to the existing `CLEAR_FILL` mechanism
(`colour.plan_clear_fill`), just **forced** over a chosen time window instead
of triggered only by a timing gap.

**What I don't know yet and would need to check before scoping this
properly:** whether any stretch of the archive actually has CLEAR (or any
single filter) at a cadence fast enough, for long enough, to show rotation —
Saturn's period is ~10h 14m, so you'd want multiple frames per rotation over
several rotations, same camera, ideally minutes apart. That's a query over
`image_metadata`, not a design question — I haven't run it. If such a
stretch exists, the mechanism is: skip colour-group composition over that
window, pull the window's CLEAR frames at native cadence (not thinned to
colour pace the way `CLEAR_FILL_NEIGHBOURS` thins today), and splice them in
as their own run of grey frames, captioned as such. If no such stretch
exists at useful cadence, this isn't buildable from what we have and is worth
knowing before you spend more thought on it.

---

## 8. Music

Deferred, per your note — nothing to answer yet.

---

## 9. Shortening the 2:40–3:40 departure stretch

Confirmed against the current render's `frames.csv`: video time 2:40–3:40
(10 fps → output frames **1600–2200**) spans **1980-11-26 16:35 → 1980-12-15
13:27** — the whole late-departure leg, wide-angle through the Dec 1 camera
switch (frame 1776, see item 2) into narrow-angle recession. That matches
"Saturn recedes slowly, not interesting": this is exactly the trailing end of
the mission, already running close to its native per-frame cadence (CLEAR
fill already thinned the biggest gaps once; the colour frames here are real
imaging cadence, not padding).

Three ways to decimate it, cheapest to most structural:

- **Flat stride** (keep every 2nd output frame in that index range) — a
  one-line filter in export_colour's final sequence-assembly pass
  (`export_colour.py`'s step 4, "everything by time... then `video.mp4`").
  Exactly halves the stretch's screen time. Simple, but can leave uneven
  jumps where the native cadence was already irregular.
- **Target-spacing thinning**, reusing the same pattern `plan_clear_fill`
  already uses (roll a local median spacing, keep frames nearest to 2×-apart
  target times) — more even-looking motion, more code, but it's copying an
  existing recipe rather than inventing one.
- **A scoped `COLOUR_DECIMATE_RANGES`-style config list** (time range →
  keep-fraction), applied in the same sequence pass — a small, deliberately
  narrow step toward `SPEC.md`'s future-work item 7 ("warp the time scale")
  without building that item's full general timeline. I'd suggest this as
  the actual shape: it solves today's ask and is a real subset of the
  feature you already have on the roadmap, rather than a one-off hack.

Either of the first two gets you a result to look at fast; the third is what
I'd actually build if this is going in the pipeline rather than staying a
one-off trim.

---

## 10. The wrong-side/tiny-Saturn glitch — exclude-list process

Process, once you have the product id or frame number: open `inv
annotate-jumps`, find the frame, press the "mark bad" key. That writes an
entry to `data/inputs/marked_bad.json` (`annotate.set_marked_bad`) — the file
already holds 32 marks from an earlier pass, all narrow-angle, mostly UV,
none matching a "briefly tiny" symptom, so this would be a new one, not
something already flagged. Then:

```
inv mark-dirty qc
inv run-all        # or whatever reaches qc + its dependents
inv export-colour --resume ...   # or a fresh render
```

**Cost to know going in:** removing even one frame changes the film's frame
pairs, so `qc` reads the mark but everything downstream that depends on
pairs re-runs — last time 32 marks were applied this way, `orb_matches`
re-matched 7,473 of 8,776 frames (~70 minutes), not just the frames whose
pairs actually changed (`KI-67`'s fix note). One more mark added today would
ride along with whatever else is pending, but if this is the *only* thing
dirtying the pipeline, budget for that re-match, not just a quick re-render.

One more note in case it helps you find it: the Dec 1 camera-switch jump
(item 2, frame 1776) is a *position* jump, not a size change, so it's
probably not this. But if the glitch you saw is near there in time, it's
worth checking whether they're actually the same event seen two different
ways before treating them as two separate bugs.

---

## From `KNOWN_ISSUES.md`: open items that look like unfinished intentions

Scanned the full catalog (75 entries) for things that read as "meant to get
back to," as opposed to accepted/external/deliberate. These are the
candidates, roughly in the order they'd be cheapest to close:

| ID | What's still open | Why it's on this list |
|---|---|---|
| `KI-70` | Dec 1 camera-switch jump, no ORB link crosses it | Directly actionable today — see item 2 above. One pin. |
| `KI-20` | Dwell stills are a random 5-of-109 placeholder | You've now explicitly said you want to pick these (item 5) — this is the issue that closes when you do. |
| `KI-66` | 44 (was 48) pins conflict with their own ORB links | Mechanical re-check work in the annotation tool; no design needed. |
| `KI-72` | Colour film's white point is set per group, so brightness breathes frame to frame | Not asked about this session, but it's the same family as item 6/item 1 (tone) and is open from turn 42 with no plan. |
| `KI-73` | Colour path trusts `EDIT_MODE_ID` for partial-readout frames; `KI-28`'s 3 mislabelled frames unchecked in colour | Cheap to check (3 specific frames), never actually looked at. |
| `KI-56` | Turn 35's cross-layer read-only view and standard column set were dropped from the plan without saying so | Called out in its own entry as "recorded, not scheduled" — exactly the kind of thing worth either doing or explicitly closing as declined. |
| `KI-53` | `annotate-jumps` has no `--db` flag | Small, and you use that tool constantly. |
| `KI-75` | Pre-commit's ruff (0.8.4) formats asserts differently than the project's ruff (0.15), `inv lint` noisy on two files | Pure maintenance, zero design, five-minute fix (bump the hook's pinned rev). |

Separately, two *future-work* items (not `KI`s) have been sitting with stated
intent and no progress, and one of them overlaps what you're asking for this
session:

- **Item 7, "warp the time scale"** — this is the generalized version of
  item 9 above (shorten the boring stretch). You've now hit the concrete
  case the general mechanism was deferred for.
- **Item 8, "telemetry on screen"** — stated as cheap and independent,
  `--annotate` already exists as a path; just never done.

Everything else open in the catalog reads as genuinely accepted (moons,
KI-71; barycenter/TDB precision, KI-2/KI-3) or externally imposed (SEDR
pointing error, reseau grid) rather than forgotten.
