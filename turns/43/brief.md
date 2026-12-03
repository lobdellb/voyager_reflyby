# Turn 43 — colour film cleanup, round 1

Delta from `turns/43/list_of_remaining_issues.md`'s review of the turn-42
colour film. Bryce's calls on that list, plus one new request:

1. **Switch the colour film to natural saturation.** `COLOUR_SATURATION`
   goes from `2.5` ("enhanced") to `1.0` ("natural") as the default.
2. **`KI-70` (the Dec 1 camera-switch jump) doesn't concern Bryce right now.**
   Leave it open, not scheduled. (It remains closeable later by a single pin,
   per its own entry.)
3. **Retune the CLEAR-frame tone.** Bring the clipped-crescent plateau down
   "just slightly, like 10%" (light grey, not white), and separately raise
   the rings' brightness and contrast.
4. **Decline `KI-71` (moons show every filter's colour).** Both sketched
   fixes (reference-channel-only moons, or per-moon detect-and-recombine)
   were judged not worth the effort. No code change; leave it accepted.
5. **Shorten the late-departure leg (list item 9) by flat decimation.** Keep
   every other frame over the stretch identified in the review (video
   2:40–3:40 in the turn-42 render = 1980-11-26 16:35 → 1980-12-15 13:27),
   rather than building the more structural alternatives the review sketched.
6. **New: change the on-screen caption.** Drop the literal "UT" label from
   the timestamp (the value stays, just not spelled out as UTC — it's always
   UTC). Keep the existing `span` field (the group's channel-capture spread,
   already in the caption). Add two new fields, every frame: the
   spacecraft's speed relative to Saturn in km/s (at most 4 significant
   figures), and its distance from Saturn in thousands of km. Both come from
   `spice_geometry` (`speed_km_s`, `distance_km`), which the review already
   confirmed carries both per image.

**Explicitly out of scope this turn** (from the same review, not forgotten):
list items 2's actual pin-placement, 3 (reseau-spot investigation), 5
(picking/colouring the dwell stills), 7 (forcing a CLEAR sequence to show
rotation texture), 8 (music), and 10 (finding and excluding the wrong-side
frame) — Bryce is doing the pins and the dwell selection by hand next, and
the rest needs more groundwork than this turn covers.

**Deliverable:** a low-resolution preview render of the whole film with
everything above applied, so Bryce can check it before doing the pin pass
and picking dwell stills. The full-resolution (1000 px canvas) render is not
part of this turn — it's cheap to produce once the preview looks right, and
expensive (~35 min) to redo if it doesn't.

---

## Round 2 (after watching the first preview)

1. **A little colour enhancement:** saturation halfway between natural and
   enhanced. (It is `COLOUR_SATURATION`, not gamma: 1.75.)
2. **Caption:** date as MM/DD/YYYY and the time as 12-hour AM/PM (still UTC);
   a 5th significant figure on the speed; distance labelled "thousand km";
   drop the filter annotation; `span` always the same width; nothing in the
   caption may wiggle; caption colour cornflower blue.
3. **Find the frame just before 2:30** where Saturn shrinks and comes back,
   and say what it is.
4. **Report the top brightness in the departure phase** — Bryce suspects the
   max is capped and rescaled, since departure looks as bright as approach.
5. **Reseau spots:** give up on them, if the diagnosis holds.

Deliverable: re-rolled low-res preview, published as an artifact so it can be
watched in a browser. Bryce does next: pick the dwell stills, re-do the 44
conflicting pins.

## Round 3 (after watching the second preview)

1. Colour: keep 1.75.
2. Caption: the thousands separator must read as a comma, not a period.
3. Exclude the 2:30 half-scale frame (`C3517259`).
4. Departure brightness: leave as is.
5. Reseau spots and stills running into the caption: accepted.
