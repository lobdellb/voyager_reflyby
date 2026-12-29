# Turn 14 — implementation plan

Delta: `turns/14/brief.md`. Closes the export half of `KI-16`.


## 1. The test

A frame's pointing **contradicts its pixels** when all three hold:

1. **SPICE claims no part of Saturn is in the frame.** The predicted disc
   (centre `saturn_row/col`, radius `saturn_eq_radius_px`) does not intersect
   the 1000×1000 frame. Equatorial radius, not polar — the larger one, so the
   gate is conservative in the direction of *not* firing.
2. **The frame nonetheless contains a substantial bright subject.** More than
   `POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION` of the ROI sits above
   `POINTING_CONTRADICTION_BRIGHT_SIGMA` robust deviations from the ROI median.
3. **That subject cannot be Saturn.** Its centroid lies at least
   `POINTING_CONTRADICTION_MIN_RADII` predicted radii from the predicted centre.

Read as a sentence: *the prediction says Saturn is not here, the picture says
something big and bright is here, and it is too far from where Saturn is
predicted to be to be Saturn or its rings.*

Gate 1 is what makes this cheap and safe. It is pure arithmetic on columns
already stored, it excludes 14,421 of 14,486 frames before any pixel is read,
and it is the case the test can actually *prove*: when the prediction says the
disc is in frame, a disagreement is a matter of degree (`KI-5`) and this test
declines to have an opinion.

### Thresholds, and why these values

| constant | value | why |
|---|---|---|
| `POINTING_CONTRADICTION_BRIGHT_SIGMA` | `20.0` | robust (median/MAD) so a dropout band or a bright limb cannot move the baseline — the mistake `bands.py` documents |
| `POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION` | `0.01` | a 103 px-radius disc is 3.7% of the ROI; the legitimately-empty frames measure 0.000–0.143% |
| `POINTING_CONTRADICTION_MIN_RADII` | `5.0` | Saturn's A-ring outer edge is **2.27 equatorial radii**, so nothing beyond ~3 radii can be the planet or its main rings. 5.0 doubles that margin |

Measured over the 36 `saturn`-centred frames that pass gate 1:

```
fires:        offset  9.32 – 66.23 radii,  bright 4.12 – 7.47%
does not:     offset  1.20 –  2.93 radii,  bright 0.000 – 11.92%
```

A 3.2× gap between 2.93 and 9.32, with 5.0 sitting 1.7× above the highest
legitimate frame and 1.9× below the lowest broken one. The thresholds are read
off that gap, not tuned to a target list.

**Gate 2 is not what separates the classes** — every frame that passes gate 3
also passes gate 2 on today's data. It is in the rule for two other reasons,
stated so nobody later deletes it as dead weight: it makes the undefined case
defined (three frames have *no* bright mass at all, so gate 3's centroid does
not exist), and it is what stops an empty frame's noise centroid — which sits
near the frame centre by construction — from being read as a contradiction on
data we have not seen yet.


## 2. Where it goes

**New module `src/voyager_flyby/pointing_check.py`** — numpy only, no DB, no
Pillow, no SPICE, so it unit-tests without fixtures. Same shape as
`spice_geom`, `scale_schedule` and `stretch`.

```python
def disc_misses_frame(saturn_row, saturn_col, radius_px, size=None) -> bool
def bright_subject(image) -> tuple[float, float | None, float | None]
def contradicts_pixels(image, saturn_row, saturn_col, radius_px) -> Verdict
```

`Verdict` is a NamedTuple carrying the boolean *and* the two measurements, so
the stage can store what it decided on rather than just what it decided.

**`saturn_centered_scaled` applies it.** That stage already owns the "where is
this frame centred, and is the pointing trusted" decision and already has a
`centering` column with the two values `saturn` and `source`. This adds a third,
`contradicted`. Everything downstream reads `center_row`/`center_col` — one
point, no centring-mode branch — so **the export needs no change at all**.

That last property is what `KI-16` asked for: *"membership [of
`DEGRADED_POINTING_WINDOWS`] also forces `DEGRADED_POINTING_CAMERA` … separating
the centring rule from the camera rule is the minimum change."*
`export.select_camera` keys on the time window and never reads `centering`
(verified), so a new centring value cannot disturb camera selection.

### `scale_schedule` changes

Three functions currently derive the centring mode from `image_time` alone and
must instead be told it, because this verdict is per-frame and not a function of
time:

- `centering_for(image_time, contradicted=False)` → `"source"` inside a degraded
  window, else `"contradicted"` if the flag is set, else `"saturn"`.
- `center_point(..., centering=None)` → the frame centre whenever `centering` is
  **not** `"saturn"`.
- `rotation_for(image_time, pole_pos_angle_deg, centering)` → `0.0` whenever
  `centering` is **not** `"saturn"`.

The last two switch from testing `== "source"` to testing `!= "saturn"`. That is
the load-bearing edit: the rule becomes *"if we are not trusting the prediction,
neither centre nor rotate by it"*, which is the argument `SPEC.md` already
makes, rather than a list of mode names that the next mode has to be added to.


## 3. Schema

Two columns on `saturn_centered_scaled`, NULL unless gate 1 fired:

```
pointing_bright_fraction  REAL
pointing_offset_radii     REAL
```

So the verdict is auditable in SQL — *"show me every frame the guard fired on
and by how much"* — in the same spirit as storing `pointing_dt_s` rather than a
`pointing_is_fresh` boolean. A schema change means dropping the table and
re-running (no migrations); the stage is arithmetic over 14,486 rows plus ~65
pickle loads, so it costs seconds, not a re-ingest.


## 4. Build steps

1. `pointing_check.py` — new.
2. `config.py` — the three constants, with the ring-geometry reasoning.
3. `scale_schedule.py` — the three signature changes above.
4. `stages/saturn_centered_scaled.py` — accept `images_dir` like
   `NormalizeStage` does; run the check for rows passing gate 1; write the two
   new columns; report the count in `summary()`.
5. `tests/test_pointing_check.py` — new, §5.
6. `tests/test_scale_schedule.py` — the `!= "saturn"` behaviour for the new mode.
7. Drop `saturn_centered_scaled`, re-run the stage.
8. Verify against the real archive, §5.
9. `SPEC.md`, `KNOWN_ISSUES.md` — §6.


## 5. Verification

The user asked for no full render, so the pixel evidence comes from a narrow
one. The standing lesson applies unchanged: `KI-10` and `KI-22` both shipped
because stored values were checked and rendered pixels were not.

**Unit** (`tests/test_pointing_check.py`), synthetic frames:

- disc fully in frame → gate 1 false, whatever the pixels say;
- disc partly overlapping the frame edge → gate 1 false (the near-closest-
  approach case, and the one a naive "centre is off-frame" test gets wrong);
- disc far off-frame + a bright disc at frame centre → **contradiction**;
- disc far off-frame + empty sky → no contradiction;
- disc far off-frame + a bright subject *near the predicted centre* → no
  contradiction (the legitimate ring-corner case);
- a frame whose bright mass is a full-width dropout band, not a subject → the
  robust baseline must not be moved by it;
- no bright pixels at all → no crash, no contradiction.

**Against the real archive**, which is where the thresholds came from and so
where a regression would show:

- the guard fires on exactly the 25 expected products and nothing else;
- all 11 legitimately-off-frame frames keep `centering = 'saturn'`, checked by
  name, `C3494104` (`KI-12`) among them;
- the 29 already inside degraded-pointing windows are unchanged;
- the total `centering` census before and after.

**Rendered pixels**, the claim itself:

- render `--since 1980-09-17 --until 1980-10-01`, which spans both the new clump
  and the three known ones;
- assert **zero uniform frames** in that span, against 20 in the turn-13 render;
- eyeball a contact sheet of the 25.


## 6. Documentation

- `SPEC.md`: *Scale continuity* — `centering` now takes three values; describe
  the test, its thresholds and the ring-geometry argument. Sub-package layout
  gains `pointing_check.py`. Testing section gains the new file.
- `KNOWN_ISSUES.md`: `KI-16` — the export half is fixed; record that the sweep
  found a fourth clump and that the products are no longer listed in
  `triage.KNOWN_BAD_POINTING` as the only record of them. The issue **stays
  open**: the pointing is still wrong, we have only stopped acting on it.
- `KI-6` is worth a note: this is a use of a pixel-measured centroid that its
  "not comparable across the dataset" warning does *not* invalidate, because the
  test needs hundreds of pixels of accuracy where `KI-6` warns about tens.


## 7. Risks

- **Threshold drift on data we have not seen.** The gap is 3.2× wide, but it is
  measured on 36 frames. Storing both statistics per frame is the mitigation:
  if the guard ever misbehaves, the evidence is already in the table.
- **`triage.KNOWN_BAD_POINTING` becomes stale.** It lists the original 20 and is
  used to group review sheets. It should stay (the sheets are still useful) but
  must no longer read as the authoritative list, since the stage now finds 25.
- **The five new frames change the film.** They currently render mis-centred but
  visible; after this they render source-centred. That is a visible change to
  five frames nobody has complained about, and it is deliberate.
