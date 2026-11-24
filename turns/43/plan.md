# Turn 43 — plan

## 1. Natural saturation

`config.COLOUR_SATURATION`: `2.5` → `1.0`. One constant; `colour.to_rgb`
already takes `saturation` as a parameter (turn 42 built it that way), so no
other code changes. No flag was added to pick between natural and enhanced —
not asked for, and `COLOUR_SATURATION` is one line to flip back if wanted.

## 2. `KI-70`

No code change. Added a note to the entry in `KNOWN_ISSUES.md` recording
that it's deliberately not being pursued this turn.

## 3. CLEAR tone retune

`config.CLEAR_FILL_TOP`: `0.9` → `0.8` (≈11% down, matching "slightly, like
10%" on the plateau's brightness — light grey rather than near-white).
`config.CLEAR_FILL_KNEE`: `0.5` → `0.35`. The existing code comment already
recorded this exact knob's earlier-measured behaviour ("0.75 speckles the
plateau, 0.35 lifts the rings") — `0.35` was already the known-good value for
"raise the rings' brightness and contrast," so there was nothing to
rediscover, just to apply. Both are existing tunables in `colour.clear_tone`;
no new mechanism.

Verification: `tests/test_colour.py`'s existing clear-tone tests
(`test_a_clipped_crescent_lands_at_top_and_the_dark_end_does_not_move`,
`test_an_unclipped_frame_is_not_lifted`) read the constants from `config`
rather than hardcoding the old numbers, so they still pass and still assert
the right shape of behaviour against the new values.

## 4. `KI-71`

No code change. Added a note to the entry recording that both sketched
fixes were declined this turn.

## 5. Departure decimation

New `config.COLOUR_DECIMATE_START`/`COLOUR_DECIMATE_END`
(1980-11-26T16:35:47Z / 1980-12-15T13:26:59Z — this stretch's own first and
last frame times in the turn-42 render, so the window means the same thing
independent of fps or any other turn-43 change to frame count). New function
`export_colour.decimate_range(items, start, end)`: walks the sequence pass's
already name-sorted `(name, kind, path)` list once, and for items whose
leading timestamp falls in `[start, end)`, drops every second one by
position within the window; everything outside the window passes through
unchanged. Called once, right after `items` is built and before `ts`/`at`
(the dwell splice point) are computed from it — so the dwell splice,
frame numbering, and the `colour`/`clear` counts printed at the end all see
the already-shortened list with no separate accounting needed.

Deliberately the simplest option from the review (flat stride), not the
target-spacing or general-timeline alternatives also sketched there — logged
as `KI-76` since it's a real, lossy cut rather than a general pacing fix.

Passes 1–3 (compose every colour group, plan and render every CLEAR fill
frame, render dwell stills) are untouched — every frame is still composed
and written to `frames/`; only the final sequence assembly drops half of the
in-window ones. Render time for the colour-compositing work itself is
therefore unaffected; only the final frame count and `video.mp4`'s length
drop.

Verification: two new tests in `tests/test_colour.py`
(`test_decimate_range_drops_every_other_frame_inside_the_window_only`,
`test_decimate_range_window_is_half_open`) cover the position-based (not
global-index-based) dropping, that frames outside the window are untouched,
and that `end` itself is excluded (half-open, so a frame exactly on either
boundary behaves predictably).

## 6. Caption changes

New `colour.telemetry_suffix(distance_km, speed_km_s) -> str`: formats speed
to `.4g` (at most 4 significant figures) and distance as
`round(distance_km / 1000)` with an explicit `x1000 km` label (spelled out
rather than abbreviated, so it reads the way Bryce asked for it rather than
needing a key).

`export_colour._metadata` now left-joins `spice_geometry` (`distance_km`,
`speed_km_s`) onto `image_metadata` by `product_id` — left, not inner, so a
product absent from `spice_geometry` (shouldn't happen for any `is_used`
image per `KI-4`, but the pipeline doesn't rely on that never changing)
can't silently drop rows out of `meta`, which `edit_mode`/`scale` also key
off. A `telemetry` dict (`product_id` → `(distance_km, speed_km_s)`) is
built from the full `meta` table (not narrowed to this run's frame list), so
every caption call site has an entry for any product it could possibly see.

All three caption call sites (`colour.compose_group`'s colour-frame text,
and the CLEAR-fill and dwell-still captions in `export_colour.py`) changed
the same way: drop the literal `" UT"` after the timestamp, append
`colour.telemetry_suffix(...)`. `compose_group`'s signature gained a
`telemetry` parameter (its one call site updated); it's the only one of the
three with a pre-existing non-timestamp field (`span`), which is kept as-is
immediately before the new fields.

Verification: `tests/test_colour.py`'s new
`test_telemetry_suffix_rounds_speed_to_four_sig_figs_and_distance_to_1000km`
checks the formatting directly. No test asserts the full caption string
(none did before), so there was nothing to update there; the visual check is
the preview render.

## Build verification

`uv run inv lint` and `uv run inv test` both pass clean (658 passed; the two
"would reformat" warnings on `tests/test_freshness.py`/`tests/test_register.py`
are the pre-existing `KI-75` ruff-version mismatch, untouched by this turn).

## Preview render

A low-resolution, full-length render of the whole film (every change above
applied, full date range, not narrowed by `--since`/`--until`) at a smaller
`COLOUR_CANVAS_PX` than the pipeline's normal 1000 px, so Bryce can check the
colour/tone/caption/pacing changes quickly without a ~35-minute render at
full resolution. This is a one-off: the canvas override is not a config
change and is not committed — `config.COLOUR_CANVAS_PX` stays at `1000` for
any future real render, and a throwaway driver script does the override for
this run only. Output goes to its own `output/` directory, clearly named as
a low-res preview, not a normal `export_colour_<stamp>` run, so it isn't
mistaken for one later.

The full-resolution render is not part of this turn. It's a cheap next step
once the preview looks right, and this turn's job is to get the content
right before spending the 35 minutes on it.

## Updated docs

`SPEC.md`'s *Colour film* section: the new `COLOUR_SATURATION` default and
meaning, the new `CLEAR_FILL_TOP`/`CLEAR_FILL_KNEE` values, the new
departure-decimation paragraph, and the caption paragraph rewritten for the
dropped "UT" label and the two new telemetry fields.

`KNOWN_ISSUES.md`: notes added to `KI-70` and `KI-71` recording this turn's
decision not to pursue either; new `KI-76` for the decimation's lossy-cut
compromise.
