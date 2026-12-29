# Turn 40 (draft): ORB alignment and the rotation fix in the pipeline

Status: approved on 2026-11-08 and built in this turn. The decisions are listed at the end; all
are made. What the build found and measured is in `turns/40/results.md`.

## Why

Two off-to-the-side results were judged by eye on 2026-11-08:

- **ORB links with the blurred preparation** (`KI-63`, `data/cache/orb_denoise_trial/`) are "vastly
  better" and fix the wobbly stretch after the encounter (frames 5250–5725).
- **The rotation fix** (`src/frame_checks/rotation.py`) "worked pretty well" on the one real
  episode, frames 4163–4252.

The goal is to move both into the pipeline, so that the film is placed by them. Then the remaining
bad frames get hand-pinned, chosen by how few good links they have, in a loop: pin a few, re-run,
look, repeat.

## How a frame is placed now

The stages run in this order: ingest → qc → opus / horizons / spice → normalize → cog →
`saturn_centered_scaled` → `register` → `register_jump`. Then `inv export` renders the film.

A frame's placement is built from three layers (`placement.LAYER_ORDER`):

1. **base** (`saturn_centered_scaled`): SPICE's pointing plus the scale schedule, which gives the
   zoom and the rotation. Nothing measures or corrects the rotation.
2. **register**: a position correction. Each frame is matched by image correlation to the frame
   before it and to nothing else, and a slow pull toward the centre of brightness limits drift.
   This is the layer that wobbles.
3. **override**: hand pins. A pin sets the frame's position outright, plus a rotation and scale
   change relative to the schedule. `register` never sees pins, so fixing frame N does not help
   frame N+1 (`KI-43`).

`register_jump` ranks frames by how visibly they jump, and the annotation tool works through that
ranking. There are 109 pins today: 7 with a rotation change and 2 with a scale change.

## Run order and placement order are different

**Run order:** ORB features → matches → rotation fix → links → solve.
**Placement order:** base (SPICE and schedule) → **rotation correction** → ORB position → pins.

So the rotation is corrected directly on top of SPICE's rotation, before any position work, even
though it is measured partway through the ORB steps. It has to be measured there, because it is
measured *from* the ORB matches: for each pair of frames, the rotation that maps one onto the
other.

Running the matching before the rotation fix costs nothing:

- ORB describes each keypoint relative to its own measured orientation, so a feature rotated by a
  few degrees still matches. Neighbouring frames in 4163–4252 differ by about 3° at most.
- Keypoints are found on the frame's own unrotated, zoomed view. The rotation is not used until
  matches are turned into a shift.
- Measured: correcting the rotation barely changed which pairs link. On the plain links, 354 of
  468 re-voted pairs had at least 8 inliers before the correction and 360 after. On the blurred
  links it was 3,575 before and 3,567 after.

Turning matches into a shift is the step the rotation affects. Each match gives a shift, and the
shift that most matches agree on wins. With a 3° error, a point 500 px from the centre is off by
about 26 px, so the matches disagree. That step (`orb_links`) runs after the rotation fix and uses
the corrected rotation.

The correction is kept as its own layer rather than written into `saturn_centered_scaled`. The
ORB features depend on that stage's zoom and centre, so writing back into it would make it depend
on its own downstream work. A separate layer also keeps "what SPICE and the schedule said" visible
on its own.

Not measured: whether rotating the images before matching would add matches. The counts above say
probably not. Matching the 90 episode frames both ways would settle it in about 10 minutes.

## New stages

All use the blurred preparation (`KI-63`'s `denoise`): padding is only zeros joined to the border;
dropouts are only sub-floor runs of at least 9 px along a row; the image is clamped to the floor
and blurred by 1 source px, then square-root stretched between the 1st and 99.8th percentiles.

| Stage | What it does | Cost | Re-runs when |
|---|---|---|---|
| `orb_features` | blurred view, then ORB keypoints for each film frame | ~10 min, `expensive` | the frame's zoom or base centre changes |
| `orb_blemishes` | the map of source pixels where keypoints recur (camera artifacts) | seconds | any features change |
| `orb_matches` | each frame matched against the frames 1–8, 10, 13 and 16 later. The raw matches are kept, plus a rotation, scale and shift fit per pair | ~80 min, `expensive` | features or the blemish map change |
| `rotation_fix` | the rotation solve and episode detection, giving a correction per frame | not timed; probably fast | matches change |
| `orb_links` | one shift per pair from the stored matches, under the corrected rotation | not timed; probably minutes | the rotation correction changes |
| `orb_solve` | the least-squares fit over all frames, with pins and the weak pull toward the centre of brightness | under 1 s | links change, **or any pin is added or edited** |

The first full run is about 1.5 hours. After that, adding pins only re-runs `orb_solve`.

Details:

- **Keys and completion.**
  - `orb_features`, `orb_matches` and `orb_links` are per frame. A frame owns the pairs that start
    at it.
  - Re-doing frame j's features also re-does the matches of frames j−16 to j, since their pairs
    reach j.
  - `orb_blemishes`, `rotation_fix` and `orb_solve` are whole-film, with completion rows using
    `product_id = ''`.
- **Storage: everything goes in the pipeline database** (decided 2026-11-08), each stage in its
  own table. Arrays are stored as binary columns: the array's raw bytes, with a fixed type and
  layout for each column, written down in `SPEC.md` and read back with `numpy.frombuffer`. No
  pickles.
  - **`orb_features`:** one row per frame. Columns: the keypoint count, then binary columns for
    the source positions (float32 pairs), strength (float32), pyramid level (int16) and
    descriptors (32 bytes each), plus the stamps. The view positions the trial kept are not
    stored, since they can be recomputed from the source position, zoom and base centre.
  - **`orb_blemishes`:** one row holding the map.
  - **`orb_matches`:** one row per pair. Columns: the two frames, how far apart they are, the
    match count, and the rotation, scale and shift fit. Then binary columns for the matches, each
    stored as the indices of the two keypoints (uint16, since a frame has at most 4,000) and the
    descriptor distance. Their positions come from `orb_features`.
  - **`rotation_fix`, `orb_links`, `orb_solve`:** ordinary columns, as in the trial's tables.
  - **Writing.** The two feature workers hand their results to the main process, which writes
    each frame's row and its completion row in one transaction. So a frame can't be marked done
    without its data.
  - **Size.** Measured on the denoised trial and scaled to this layout:
    - keypoints: ~1.6 GB, ~180 KB a frame (~3,900 keypoints at 46 bytes; the trial's files were
      1.7 GB with the view positions);
    - matches: ~80 MB (96,813 pairs, 13.6 million matches, ~140 per pair, 6 bytes per match,
      against the trial's 236 MB with positions repeated).

    The database grows from 510 MB to about 2.2 GB, and so does each whole-database backup. The
    trial folders' 2.7 GB also held videos, the gallery and reports, which the pipeline doesn't
    need.
  - **Dropping a table doesn't shrink the file.** A schema change means dropping the table and
    re-running, and SQLite then keeps the freed space for reuse. Dropping `orb_features` and
    re-running reuses that space, so the file doesn't grow, but getting it back needs a `VACUUM`
    (an `inv` task), which needs as much free disk again while it runs.
- **Stamps.** `orb_features` records the zoom and base centre it used. `orb_links` records the
  base rotation and the correction it used.
- **The rotation fix carries over from the trial.**
  - The solve uses a strong pull toward the schedule to detect episodes and a weak one to measure
    their size.
  - Errors are smoothed within each filter, because the roll differs between the filters of a
    colour sequence.
  - A correction is applied only inside a detected episode.
  - New: an episode is applied only if it passes the ring-axis check (decision 2 below).
- **The solve carries over from the trial**, with the settings that were judged: links from
  frames 1, 2, 3, 5 and 8 apart, at least 8 inliers, pins at weight 10⁴, and a pull of 10⁻³ toward
  the centre of brightness. Its output per frame is the position correction, the number of good
  links, and which linked group the frame belongs to.

## Placement and pins

- **The new layer order** is `("base", "rotation", "orb", "override")`, still in
  `placement.LAYER_ORDER` and still applied by `placement.compose`.
- **The rotation layer** adds `rotation_fix`'s correction to the base rotation.
- **The ORB layer** is a position correction, like `register` today. The solve works in rotated
  canvas px, so it is rotated back to the unrotated frame once, when stored.
- **A pin's position** is still absolute.
- **A pin's rotation.** A pin that sets a rotation replaces the measured correction. A pin with no
  rotation change keeps the correction. This is the rule the rotation video already used.
- **The annotation tool** shows frames with the corrected rotation applied, so any rotation set
  there includes it.
- **Pins carry over to neighbours.** Pins go into the solve itself, so a pin pulls every frame
  linked to it. That is a pin's translation; its rotation and scale stay its own frame's
  (`KI-43` stays open for those).
- **Stale check.** `inv export` refuses a render while `orb_solve` is out of date, so a pin saved
  without a re-solve is caught.

## The pinning loop

1. **`inv orb-review`** writes the list of frames worth pinning:
   - **frames with 0, 1 or 2 good links** (a good link has at least 8 inliers and a final weight
     above 0.5);
   - **linked groups not joined to the main group.** Link count misses these: a group can be well
     linked internally and still sit off as a block. The list names each group with a suggested
     frame to pin, and one pin moves the whole group;
   - **pins that fight their links.** A pinned frame is listed when at least two of its usable
     links, and at least half, are off by more than 25 px in the final solve: the film breaks at
     the pin. That points to a bad pin or bad links nearby. (Changed while building: holding each
     pin out and re-solving flagged 78 of 109 pins, because a pin that corrects a drifting run
     lands far from where its frame would be without it. That measures how much a pin moves its
     frame, not whether it is wrong.)
2. **The annotation tool** gets a way to pick frames from that list, or by link count, in place of
   `register_jump`'s ranking. Its auto-register refinement stays as it is.
3. **Save a pin**, then run `inv orb-solve` (under a second), then `inv export --since … --until …`
   on that stretch, and look.

Pin one frame in a bad stretch, re-run and look before pinning its neighbours, since one pin can
fix a whole run.

## Checks

- **Unit tests** move over from `tests/test_orb_trial.py` and `tests/test_frame_checks.py` for
  the blurred view, the vote, the rotation solve and the position solve. New ones cover
  `compose` with the rotation layer and the pin rotation rule.
- **The pipeline must reproduce the trials.** The pipeline's placements must match the denoised
  trial's rotation-corrected solve with pins (`data/cache/frame_checks_denoise/`) to within about
  1 px. The exceptions are the episodes the ring-axis gate removes. This is the main acceptance
  test.
- **Check the rendered film, not just the tables.** Render 3:08–3:26 and 2:17–2:36 from
  `inv export`, and compare them by eye with the right side of `orb_plain_vs_denoise.mp4`.

## Decisions

Decided 2026-11-08:

1. **`register` and `register_jump`** stay runnable but unused by the export until the new path is
   trusted, then they are retired.
2. **Rotation episodes are gated on the ring-axis check.** An episode is applied only if correcting
   it cuts the rings' long-axis scatter by at least 25%. That keeps 4163–4252 (1.19° → 0.30°) and
   drops the 7 false episodes in 7817–8752, which all get worse or stay flat. The 25% is a
   judgement.
3. **The position solve uses pairs 1, 2, 3, 5 and 8 apart**, as judged. The extra stored pairs are
   used only for rotation.
4. **The five miss indicators and the gallery stay in `src/frame_checks/`** as off-to-the-side
   tools. The review list covers the pinning loop.
5. **All 109 existing pins are kept.** The bad-pin list shows any that fight their links.
6. **The rotation-before-matching test is skipped.** It would check whether matching on
   pre-rotated images finds more links in 4163–4252. The evidence says it wouldn't: correcting the
   rotation barely changed which pairs link, and neighbouring frames outside the episode differ by
   up to 2.5° in roll and link normally. Skipping it also means less code to read.
7. **Keypoints and matches live in the pipeline database** (see *Storage* above).

## Added while building (2026-11-08)

- **Backups first:** the database copied to `data/cache/voyager_cache_pre_turn40.sqlite`, and the
  pins exported to `data/cache/register_overrides_pre_turn40.json` (the checked-in pin file was
  left alone).
- **The review video is the real film:** `inv export --name saturn_stabilized --triage`, with a
  `links N` line and a red `REVIEW: <kind>` line burned into each frame.
- **An off-to-the-side comparison video** (requested): `inv register-vs-orb-video`, the film as
  `register` placed it next to the film as the rotation fix and ORB solve place it, at gamma 0.5,
  with how far apart they are and a list of the stretches that differ. It lives in
  `src/frame_checks/`, not in the pipeline.
- **The existing pinning tool** picks frames from a review-kind menu (all, no links, few links,
  loose groups, pins that fight their links) in film order, shows the new placement, stores the
  new placement it was made against (three stamp columns appended to the pin table, which is
  never dropped), and brings `orb_solve` up to date when it starts.
- **`inv run-all`** still runs `register` if it ever goes stale; `inv export` no longer needs it.

## Not in scope

- Tuning ORB, the blur or the solve beyond what was judged.
- The brightness map, filters, or anything else in the export.
- Making the annotation tool re-solve live as pins are saved. That's possible since the solve takes
  under a second, but it isn't needed for the loop.

## Docs at build time

- `SPEC.md`: the new stages, the layer order, the pin rotation rule and the new tasks.
- `KNOWN_ISSUES.md`:
  - close `KI-63`; note on `KI-43` that translation pins now carry to linked frames;
  - note on `KI-32` and `KI-35` that `register` is no longer what places the film;
  - add entries for whatever compromises the build makes.
