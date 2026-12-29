# Known Issues

A living catalog of defects, deliberate compromises, and external limitations in
the built system. Carried forward across turns; **not** frozen per-turn.

- Each issue has a stable ID (`KI-N`). IDs are never reused or renumbered.
- A `turns/{N}/brief.md` fixing an issue cites it by ID and says how
  (e.g. *"Fixes KI-2 by storing a `time_scale` column and converting TDB→UTC on
  read"*).
- When a turn closes an issue, set **Status** to `Fixed in turn N` and leave the
  entry in place. The catalog is a record, not a queue — deleting closed entries
  loses the reason a thing is the way it is.
- This is distinct from `docs/design.md`'s *Deliberately not done* section:
  that lists features we chose not to build; this lists things that are wrong,
  compromised, or constrained in what we *did* build.

- Entries written before 2026-12-27 cite `SPEC.md`, which was split that day
  into `docs/` (`HISTORY.md`, *The documentation*); the last commit holding it
  is `073bcda`. Entries marked *Rechecked 2026-12-27* were checked against the
  code and the database that day.
- Paths under `retired/` (for example `retired/turn42/`) name code that was
  deleted on 2026-12-25; it is in git tag `retired-code-20261225` at those
  paths, and `HISTORY.md` says what it was.

**Categories:** `Defect` (it's wrong) · `Compromise` (knowingly simplified) ·
`Limitation` (imposed from outside; we can design around it but not fix it)

| ID | Title | Category | Status |
|----|-------|----------|--------|
| KI-1 | OPUS phase/lat/lon columns are footprint bounds, not disc-centre values | Defect | **Fixed in turn 3** |
| KI-2 | `horizons_state.time` is TDB stored as UTC | Compromise | Open |
| KI-3 | `horizons_state` is relative to Saturn barycenter, not body centre | Compromise | Open |
| KI-4 | OPUS geometry covers only 56% of used images; December 1980 absent entirely | Limitation | Superseded in turn 3 |
| KI-5 | Reconstructed Voyager pointing carries ~40 px of SEDR error | Limitation | Open — frame-to-frame part corrected by the ORB alignment since turn 40; absolute error uncorrected (rechecked 2026-12-27) |
| KI-6 | CoG diagnostics are not comparable across the dataset | Limitation | Open — the ORB solve's weak pull target since turn 40 (rechecked 2026-12-27) |
| KI-7 | ~3.3% of images take pointing from a neighbouring observation | Limitation | Mitigated in turns 3, 6, and by the ORB alignment and rotation fix since turn 40 (rechecked 2026-12-27) |
| KI-8 | Position angles are not exactly perpendicular far off the optical axis | Limitation | Open (benign) |
| KI-9 | Camera transitions pop Saturn's apparent size by 7.5x | Defect | **Fixed in turn 5** |
| KI-10 | A silent no-op edit shipped a render that did not match its spec | Defect | **Fixed in turn 6** |
| KI-11 | Second-moment ring-angle estimation is unreliable across most regimes | Limitation | Open (measurement tool; rechecked 2026-12-27) |
| KI-12 | C3494104 is a valid faint ring frame that normalization destroys | Defect | Open — small-subject clipping fixed in turn 16 |
| KI-13 | Passthrough frames interleave with placed ones; the scaled peak never renders | Compromise | **Fixed in turn 11** |
| KI-14 | The second camera cut trades resolution for framing over 785 frames | Compromise | Open (deliberate) |
| KI-15 | Excluding the rare filters thins the wide-angle cadence | Compromise | Open (deliberate) |
| KI-16 | Some C-kernel records are fresh but wrong, putting Saturn thousands of px off-frame | Defect | Open — export half fixed in turn 14; film placement by the ORB solve since turn 40 (rechecked 2026-12-27) |
| KI-17 | `saturn_bad_images.json` records a verdict with no reason and no alternative to exclusion | Compromise | **Fixed in turn 11** |
| KI-18 | GEOMED carries a fixed grid of reseau-removal patches, which smear on sharp edges | Limitation | Open (external) — correlator warning corrected in turn 17; repaired in the colour film (turn 42) except on CLEAR frames; parked (turn 43) |
| KI-19 | The dwell section may play stills captured outside the window it occupies | Compromise | Open (deliberate; on screen since 2026-12-17 — the section opens with a 11-09 still, accepted for now) |
| KI-20 | The enabled dwell stills are a seeded-random sample, not a curated cut | Compromise | Fixed in turn 45 |
| KI-21 | The hand review covers 264 of 17,364 products; the rest is unreviewed | Limitation | Open (count corrected 2026-12-27) |
| KI-22 | The uncovered canvas rendered as a flickering grey, not black | Defect | **Fixed in turn 12** |
| KI-23 | `--limit` / `--since` / `--until` dropped or misplaced the dwell section | Defect | **Fixed in turn 12** |
| KI-24 | An unnormalized frame was silently dropped from the film | Defect | **Fixed in turn 12** |
| KI-25 | Telemetry dropout bands blacken ~3% of frames and relevel the rest of each one | Limitation | Open (external) — relevelling fixed in turn 13 |
| KI-26 | The dropout-band detector misclassifies in both directions; classification is unfinished | Defect | Open — hand sort chosen instead; no longer blocking |
| KI-27 | Vidicon read-out editing blanks 40–50% of 1,108 frames and relevels the rest of each one | Limitation | Open (external) — relevelling fixed in turn 13 |
| KI-28 | `EDIT_MODE_ID` is wrong on at least three frames | Limitation | Open (external) — designed around in turn 13 |
| KI-29 | Some telemetry arrives as random bytes, giving bright noise bands | Limitation | Open (external) — documented in turn 15 |
| KI-30 | The archive's `_CALIB` product renders 18 frames at half scale | Defect | Open (external) — excluded in turn 15; a 19th frame found and excluded in turn 43 |
| KI-31 | Registration's confidence measure was evaluated at the negated shift | Defect | **Fixed in turn 19** |
| KI-32 | Large frame-to-frame shifts near closest approach are applied with nothing to gate them | Compromise | **Retired (turn 42)** — concerned the frame-to-frame `register` stage, which no longer exists |
| KI-33 | `notebook-centering`'s correlation-surface panel assumes its `df` ordering matches `register`'s chain, unverified per-frame | Compromise | **Retired (turn 42)** — `notebook-centering` was retired with `register` |
| KI-34 | Registration whitening is now γ=0.25 (was full PHAT); a real improvement on one pair, a real regression on the closing-WA tail | Compromise | **Retired (turn 42)** for the film — the retired `register` stage; the annotation tool's auto-register still uses γ=0.25 |
| KI-35 | Closing-WA loss of lock (KI-32): an offset clamp and a CoG-proximity prior, measured — unmatched 43%→2.5% on the bad segment, but not a cure | Compromise | **Retired (turn 42)** — concerned the retired `register` stage |
| KI-36 | Rotation zeroed during untrusted pointing (turn 7) read as a visible tilt snap/wobble; now carries the last trusted value forward instead | Compromise | Fixed in turn 23 for KI-16 clusters; degraded window corrected by `rotation_fix` since turn 40, not re-judged by eye (rechecked 2026-12-27) |
| KI-37 | The filter-comparison video (`inv filter-compare`) reuses per-image `histogram_norm` normalization, which can mask the absolute brightness differences it exists to show | Compromise | Open, by design (turn 24); item 6 superseded (rechecked 2026-12-27) |
| KI-38 | CLEAR frames from 1980-08-23..11-08 (approach) are genuinely overexposed at source — ~4x the passband width of a color filter, shot at longer exposure, not shorter; median disk DN sits at the frame's own 99th percentile | Limitation | Open — measured, not fixed |
| KI-39 | The synthetic Saturn renderer (`inv synth-compare`) has no fine ring structure beyond the Cassini division, no cloud-band texture, and uses untuned photometry — stated simplifications, not oversights | Compromise | **Retired (turn 42)** — the synthetic renderer was retired (`retired/turn42/`) |
| KI-40 | `register.prepare_working`'s robust scale estimate is exactly 0 (reporting "no usable pixels") on a synthetic render whose background is >50% exactly-flat black — real frames never trigger this, since sensor noise means "empty" sky always has some variance | Limitation | **Retired (turn 42)** — found by the retired synthetic-Saturn experiments; `register.py` is now used only by auto-register |
| KI-41 | `register.select_shift`'s `ok`/`agreement` gate isn't a reliable confidence signal on low-texture synthetic frames: 8.2% of `ok=True` results in the full turn 29 run have >20px recovery error, some as bad as 486px, concentrated at large `distance_frac` and large offsets where the frame is mostly flat ring edge/limb with little texture | Limitation | **Retired (turn 42)** — found by the retired synthetic-Saturn experiments |
| KI-42 | `register_jump`'s correlator/anchor `attribution` is a heuristic ratio split, not an exact decomposition of the drag recurrence, and does not separately account for the offset clamp | Compromise | **Retired (turn 42)** — `register_jump` was retired |
| KI-43 | the annotation tool's rotation/scale corrections (`register_override.rotation_delta_deg`/`scale_factor`) are independent per frame, not propagated down the chain the way translation is; whether bad-rotation/scale frames cluster into runs the way bad-position frames do (`KI-32`) is unknown | Limitation | Open (by design, turn 31) — since turn 40 a pin's translation carries to every linked frame through `orb_solve`; rotation and scale still do not |
| KI-44 | `register_override` lives only in the gitignored cache DB; hours of hand-correction work has no checked-in backup yet | Compromise | Mitigated (turn 34): `data/inputs/register_overrides.json` via `inv export-overrides`; manual step. Format 2 (pins + authored-against stamps) since turn 35; format 1 refused since 2026-12-25 |
| KI-45 | `register` (and so `register_jump`) was computed at the pre-turn-21 zoom on 4,983 frames: turn 21 moved `CAMERA_SWITCH_START` (= the `cut1` scale anchor), and turn 23 recomputed the schedule without rebuilding `register`, which sat outside `pipeline_state` | Defect | **Fixed in turn 36** (`register` and `register_jump` re-run; the adapter reads `canvas_*`). Prevention shipped in turn 35 (stamps, fingerprints, the gate, export refusal) |
| KI-46 | A config edit dirties a stage and all its dependents stage-wide: any `saturn_centered_scaled` key (even rotation-only `TILT_*`) or `normalize` key forces a full ~46-min `register` re-run although its stamps would not change | Compromise | Open (turn 35) — accepted over-dirtying |
| KI-47 | Fingerprints cover config values only, never data-file contents: `qc`'s is `__VERSION__` alone, so editing `image_quality_labels.json` still needs `inv mark-dirty qc`; likewise any file a stage reads | Limitation | Open (turn 35) — by design; no content hashing |
| KI-48 | Derived config key sets are wider than necessary (`register` reaches `TILT_*` via `placement` → `scale_schedule`; `register_jump` reaches every correlator key) | Compromise | Open (turn 35) — over-dirtying, accepted |
| KI-49 | The static config-key scan cannot see dynamic access (`getattr(config, …)`) | Limitation | Open (turn 35) — none in stage-reachable code today |
| KI-50 | A stage's `VERSION` only changes when someone remembers to bump it | Compromise | Open (turn 35) — geometry diff is the backstop for the geometry layers |
| KI-51 | Stale stamps are re-dirtied and re-printed on every stage-task call until the stage re-runs, and the dirt is written even when the gate then refuses | Compromise | Open (turn 35) — idempotent but noisy; nothing stale (rechecked 2026-12-27) |
| KI-52 | `export.select_frames` survives as a compatibility wrapper for parked code | Compromise | **Fixed in turn 42** — the wrapper was removed with its parked callers |
| KI-53 | `annotate-jumps` has no `--db`; `register-jump-triage` and `attribution-eval` have no `--allow-stale`, so they are blocked whenever `register` is stale (not the case today) | Compromise | Open — `annotate-jumps` still has no `--db`; the two triage tasks were retired in turn 42 |
| KI-54 | `scratch/geometry_snapshot.py` is obsolete since the override migration; `inv geometry-snapshot` replaces it | Compromise | **Fixed (2026-12-25)** — the script is deleted |
| KI-55 | Consumed-input stamps exist only on the geometry layers (`register`, `register_jump`, overrides); a non-cascading recompute of `spice`, `normalize`, `cog` or the base is not detected downstream | Limitation | Open (turn 35) — by scope (rechecked 2026-12-27) |
| KI-56 | Turn 35 brief Q4's read-only view unioning the layers, and a standard column set across layer tables, were never built; the plan dropped them without saying so | Compromise | Open (turn 36) — recorded, not scheduled |
| KI-57 | `filter_compare.candidate_frames` places frames by its own SQL rather than the composer, so its frames ignore the rotation fix, the ORB position and hand pins | Compromise | Open (turn 36) — diagnostic tool only; base placement only since 2026-12-25 |
| KI-58 | The film's frame-to-frame alignment is measurably off where ORB links disagree with it | Limitation | **Retired (rechecked 2026-12-27)** — measured the film as the retired `register` placed it |
| KI-59 | Hand pins are imprecise relative to each other and are biased toward `register` | Limitation | Open (turn 37; rechecked 2026-12-27) |
| KI-60 | The ORB trial solves translation only and loses most links in frames 5000–6000 | Compromise | **Retired (turn 42)** — the trial was retired; its denoised ORB run became the turn 40 stages |
| KI-61 | The feature trials' renders differ from the film, their blemish filter does almost nothing, and SIFT locks onto a pattern fixed to the camera | Compromise | **Retired (turn 42)** — the trials were retired |
| KI-62 | The frame checks' thresholds are untuned, their indicators cannot see a linked group off-centre, and rotation drift needed a second, stronger solve to rule out | Compromise | **Retired (turn 42)** — the frame checks were retired |
| KI-63 | The ORB trial's plain preparation lets sky noise take every keypoint on colour-filter frames, and mistakes exact-zero sky pixels for padding | Defect | Fixed in turn 40 — the blurred preparation is the pipeline's (`orb_features`) |
| KI-64 | A pin's rotation counts as set only beyond 0.01°: a hand rotation that cancels the correction to within that, or a pin rotation under it, is treated as not set | Compromise | Open (turn 40; rechecked 2026-12-27: no current pin sets a rotation) |
| KI-65 | The six ORB stages have no diagnostic notebooks, re-hash their inputs on every status check, and keep `register` running though the film no longer reads it | Compromise | Open (turn 40) — `register` retired in turn 42; no notebooks, and the re-hashing remains (rechecked 2026-12-27) |
| KI-66 | 48 of the 109 pins break the new film against their own ORB links; they were placed against `register`'s neighbours | Limitation | Open (turn 40; 40 `pin_conflict` frames on 2026-12-27) |
| KI-67 | Frames marked bad in the annotation tool are recorded but not removed from the film | Compromise | **Fixed (turn 40)** — `qc` reads `marked_bad.json` |
| KI-68 | A frame marked bad leaves the film only after `inv mark-dirty qc`, and once it has left, the tool can no longer open it to clear the mark | Limitation | Open (turn 40) |
| KI-69 | Pins saved before the stale-pin record existed are checked by save times only: one whose unpinned frame-before moved in a re-solve is not flagged | Limitation | Open (turn 40; 69 pins without the record on 2026-12-27) |
| KI-70 | Saturn jumps ~75–110 px at the Dec 1 camera switch: the wide- and narrow-angle sides are separate linked groups with no ORB link between them | Defect | Open (found 2026-11-18) — not a priority (turn 43) |
| KI-71 | In the colour film, moons show every filter's colour | Compromise | Open (turn 42) — accepted; fixes declined (turn 43) |
| KI-72 | The colour film's white point is set per group, so its brightness can breathe | Compromise | Open (turn 42) |
| KI-73 | The colour path trusts `EDIT_MODE_ID`, so `KI-28`'s mislabelled frames keep their fill columns | Limitation | Open (turn 42) — unchecked in the colour film |
| KI-74 | Moving the camera switch dates would likely flag most pins as stale | Compromise | Open (turn 42) — unverified; not fixed |
| KI-75 | The commit hook's ruff (0.8.4) and the project's ruff (0.15) format some `assert` messages differently | Compromise | **Fixed (2026-12-22)** — both pinned to 0.15.21 |
| KI-76 | The late-departure leg is shortened by dropping every other real frame, not by a general pacing mechanism | Compromise | Open (deliberate, turn 43) |
| KI-77 | Dwell colour stills align channels by translation only, and some sets cannot be aligned | Limitation | Open (turn 44; accepted for the three in the film, turn 45) |
| KI-78 | The grey film shows a colour dwell still as one grey channel | Compromise | Open (deliberate, turn 45; stand-in drawn with its tuning or linear 1%/99% since turn 46) |
| KI-79 | Two stills on the grey tuning menu are guesses at mistyped IDs | Compromise | Open (turn 46) |
| KI-80 | The tuning page's interaction has no automated tests | Limitation | Open (turn 46; one bug found in use and fixed, turn 47) |
| KI-81 | `inv tune-dwell` rewrites `dwell_sequence.json` in its own layout | Compromise | Open (deliberate, turn 46) |

---

## KI-1 — OPUS phase/lat/lon columns are footprint bounds, not disc-centre values

**Category:** Defect **Status:** **Fixed in turn 3** **Found:** turn 3 planning
**Where:** `src/voyager_flyby/stages/opus.py`

OPUS reports most geometry as a *range over the image footprint*. The `1` and `2`
suffixes are the lower and upper bounds of that range — not a value and a spare.
Before the turn-3 fix, `opus_geometry` stored the `…1` (minimum) for three
columns:

| Column | Currently stores | Disc-centre equivalent |
|---|---|---|
| `phase_angle_deg` | `SURFACEGEOsaturn_phase1` *(now `…centerphaseangle1`)* | `SURFACEGEOsaturn_centerphaseangle1` (= `RINGGEOringcenterphase1`) |
| `sub_spacecraft_latitude_deg` | `SURFACEGEOsaturn_subobserverplanetographiclatitude1` | same slug — this one is genuinely a single value, min == max |
| `sub_spacecraft_longitude_deg` | `SURFACEGEOsaturn_subobserverIAUlongitude1` | same slug — single value |

So only `phase_angle_deg` is actually wrong; the two sub-spacecraft columns are
genuinely scalars (verified: `…1 == …2` in 100% of 848 sampled images, whereas
`phase1 != phase2` in 100% of them).

Measured over the 8,061 used images where both slugs are present, the phase error
(centre − minimum) is:

| median | p90 | p99 | max |
|---|---|---|---|
| 0.09° | 0.55° | 1.31° | 4.56° |

Small in the common case, but systematically biased low, and largest on
wide-footprint frames near closest approach.

**Correction to an earlier figure:** this was first reported as a 29° maximum.
That came from differencing two lists of unequal length (8,061 vs 8,102) by
index, which misaligns them. Paired per image, the true maximum is 4.56°.

**Fixed in turn 3.** `phase_angle_deg` now maps to
`SURFACEGEOsaturn_centerphaseangle1`; `inv mark-dirty opus && inv opus`
re-parsed all 17,364 responses from disk in ~1.5 minutes with no re-fetch.
Verified on `C3485544_GEOMED`: 13.652 (footprint minimum) -> 14.457 (disc
centre). `tests/test_opus.py` now asserts the stored value lies strictly
between `phase1` and `phase2`, so a regression to a bound would fail.

---

## KI-2 — `horizons_state.time` is TDB stored as UTC

**Category:** Compromise **Status:** Open **Found:** turn 2 (documented in code at the time)
**Where:** `src/voyager_flyby/stages/horizons.py:12-14, 65`

Horizons vector-table epochs are TDB. The parser stamps `tzinfo=UTC` on them
without correcting the offset, which was ~52 s in 1980. This was a deliberate
choice, documented in the module docstring.

The stated rationale — *"negligible against the 10-minute cadence"* — does not
hold on inspection. Linear interpolation between 10-minute samples reproduces the
smooth trajectory accurately, so a 52 s **label** error becomes a real 52 s
**position** error: roughly 800 km at cruise speed, and ~1,300 km near closest
approach where Voyager is moving at 25 km/s.

Harmless today because nothing calls `db.horizons_state_at()`. It stops being
harmless the moment this table is used for pointing, framing, or predicting
Saturn's apparent size.

**Fix:** either convert TDB→UTC on parse, or store the time scale explicitly and
convert on read. Prefer whichever keeps `horizons_state` honest about what its
`time` column means. Requires `inv mark-dirty horizons` and a re-parse; no
re-fetch (raw response is on disk).

---

## KI-3 — `horizons_state` is relative to Saturn barycenter, not body centre

**Category:** Compromise **Status:** Open **Found:** turn 3 planning
**Where:** `src/voyager_flyby/config.py` (`HORIZONS_CENTER_ID = 6`)

The fetch uses Saturn **barycenter** (NAIF id 6) rather than Saturn **body
centre** (id 699). The offset is ~300 km, dominated by Titan.

Negligible at approach distances (~10⁸ km). At closest approach (~1.9×10⁵ km) it
is ~0.09°, which is roughly 200 narrow-angle pixels — no longer negligible if
this table is used to predict where Saturn falls in the frame.

**Fix:** either re-fetch against 699, or apply a barycenter→body-centre
correction on read. Re-fetching means deleting
`data/external/horizons/state.txt` and re-running the stage.

---

## KI-4 — OPUS geometry covers only 56% of used images; December 1980 absent entirely

**Category:** Limitation **Status:** Superseded in turn 3 **Found:** turn 3 planning

Of 14,453 `is_used` images, only 8,102 (56%) have ring/Saturn-surface geometry
populated. Breakdown by month of missing rows:

| Month | Missing | Total |
|---|---|---|
| 1980-08 | 0 | 490 |
| 1980-09 | 0 | 2,106 |
| 1980-10 | 392 | 2,550 |
| 1980-11 | 2,025 | 5,373 |
| 1980-12 | **3,934** | **3,934** |

The entire departure leg has no OPUS geometry. The mission/instrument metadata
sections are present for 100% of images; it is specifically the `RINGGEO*` and
`SURFACEGEO*` blocks that are absent, along with the `rightasc`/`declination`
footprint.

Not fixable on our side — it's what the archive serves.

**Superseded in turn 3.** The `spice` stage now computes geometry from NAIF
kernels for **100% of `is_used` images** (96.7% from their own shutter-close
pointing record, the rest from a neighbouring one — see KI-7), December
included. OPUS is retained as a regression check: on the 56% overlap, SPICE and
OPUS agree on phase angle to a p90 of 0.015 deg and on ring opening angle to
0.0007 deg. Note this validates arithmetic, not pointing — both derive from the
same SEDR.

*Coverage figure corrected:* earlier stated as 99.3%. That was measured with a
4-minute C-kernel lookup tolerance, which silently accepts a neighbouring
image's pointing. At a tolerance tight enough to guarantee the record belongs to
the image in question (~10 s), the honest figure is 96.7%. See `about_spice.md`
§6 for the coverage-vs-tolerance table.

---

## KI-5 — Reconstructed Voyager pointing carries ~40 px of SEDR error

**Category:** Limitation **Status:** Open **Found:** turn 3 planning

The NAIF C-kernels (`vg1_sat_qmw_na.bc` / `_wa.bc`) state plainly in their
comment area: *"No additional image navigation has been included. Any pointing
errors contained in the original SEDR are retained in this file."*

Measured by cross-correlating predicted Saturn disc masks against the actual
images (234 frames, disc fully in frame):

| | median | p90 |
|---|---|---|
| Position error | 38 px | 82 px |

In a 1000 px narrow-angle frame that is ~4–8% of frame width. It is **not** a
constant offset that can be calibrated away — per-month medians swing from −8 px
to +35 px in x, so it is genuine per-frame error.

**The frame-to-frame component is a distribution, not the single number this
entry used to quote.** "~11 px frame to frame" was carried in `SPEC.md` and in
this file's turn-17 section, and it is a *median*. Measured over 120 consecutive
narrow-angle pairs, unfiltered, with a wide search:

| median | p75 | p90 | p99 | max |
|---|---|---|---|---|
| 9.6 px | 15.9 px | 40.6 px | 72.0 px | 80.9 px |

**One pair in five disagrees by more than 20 px and one in twelve by more than
50 px.** On a 205 px Saturn that tail is a fifth to a quarter of the planet, and
near closest approach the scale schedule multiplies it by up to 5.6×.

This correction is worth the space because the missing tail **cost two turns**.
Turn 17 designed around "~11 px" — it bounded the correction it would accept to a
prior it believed was good to a dozen pixels, and refused 416 corrections as
"detector failures" that were mostly real motion. Turn 19 removed the bound.
A median quoted as though it were a range is not a small documentation error.

Also note this error is **common to OPUS and SPICE**: OPUS's VGISS geometry is
derived from the same SEDR. Measured boresight agreement between the two is
0.0000° at the median, which validates arithmetic but provides no independent
check on the pointing itself.

Consequence: geometry from kernels is a strong *prior*, not a final answer. Any
Saturn-centred framing will need an image-based refinement step on top.

**Turn 17 update: the frame-to-frame half is now corrected.** (Moved here from a per-turn section of this file on 2026-12-27; build: `turns/17/plan.md`.)

The ~11 px frame-to-frame component of the SEDR error is measured per frame by
the `register` stage and removed by the export. **10,645 of 14,468 frames
(73.6%)** carry a correction, median 4.2 px.

**The ~30 px absolute error is untouched and this issue stays open.**
Registration deliberately leaves the slow component with SPICE — it corrects
around the prior rather than replacing it — so the film's overall placement is
still SEDR's. Only the shake is gone.

**Turns 18 and 19 update: what is corrected, and what is not.** (Moved here likewise; builds: `turns/18/plan.md`, `turns/19/plan.md`.)

Turn 17's claim in this file — 10,645 frames corrected across 1,956 runs — no
longer describes anything. That design was replaced in turn 18 by a chain, and
the run-based figures went with it.

The frame-to-frame component is now removed by aligning each frame to its
predecessor. **The ~38 px absolute SEDR error is untouched and this issue stays
open**: the chain's absolute placement is set by the centre-of-gravity drag, not
by SPICE and not by anything better-founded than SPICE.

The entry's own headline number was also wrong; see the correction above.

**Rechecked 2026-12-27.** `register` is retired. The frame-to-frame part of the error is now
removed by the ORB alignment (turn 40): keypoint matches between neighbouring
frames and one solve over all of them. That is the image-based refinement the
*Consequence* paragraph above asks for. The absolute error is still uncorrected:
where the film sits overall is set by `orb_solve`'s weak pull toward each frame's
centre of brightness. Stays open for that.

---

## KI-6 — CoG diagnostics are not comparable across the dataset

**Category:** Limitation **Status:** Open **Found:** turn 2
**Where:** `docs/reference/stages.md` § Center of gravity → *Limitations*

`cog_spread_px` and `cog_edge_dist_px` cannot be interpreted without Saturn's
predicted apparent size:

- A small `cog_edge_dist_px` is not a red flag — many good close-approach frames
  have Saturn legitimately partly off-frame.
- A large `cog_spread_px` is normal near closest approach and diagnostic of
  diffuseness only when far away.

Both become interpretable once a predicted Saturn radius in pixels exists per
frame. At that point the derivation is a single `UPDATE` — the raw diagnostics
are already stored, so no image re-scan is needed.

Separately, note that the intensity-weighted centroid is a poor estimator of
Saturn's *centre*: it is pulled by the rings, by the lit limb at high phase, and
by background. Measured against SPICE-predicted positions its direction is
essentially uncorrelated on far-away frames. It should not be treated as a
Saturn-position measurement without a better estimator.

**Turn 17 update: no longer blocks item 4.** (Moved here from a per-turn section of this file on 2026-12-27; build: `turns/17/plan.md`.)

`SPEC.md`'s item 4 said `KI-6` "has to be resolved for the CoG half to work".
There is no CoG half: with SPICE as an absolute anchor there is no chained
drift for a centroid to correct, so the intensity-weighted centroid — which
`KI-6` shows is a poor estimator of Saturn's centre — is not used at all. The
issue remains open as a statement about the `cog` stage's diagnostics; it simply
is not on this path.

**Turns 18 and 19 update: no longer a blocker, now a load-bearing dependency.** (Moved here likewise; builds: `turns/18/plan.md`, `turns/19/plan.md`.)

Turn 17's note here said the centre of gravity "is not used at all". That is no
longer true and the reversal is deliberate. Turn 18 chains frames, which drifts,
and the drift is bled off by pulling the centre point toward the centre of
gravity with a ~1 s half-life.

So `KI-6`'s warning — that the intensity-weighted centroid is pulled by the rings
and by the lit limb — is **accepted rather than resolved**. What makes a biased
estimator usable is the slowness: a consistent bias places Saturn slightly off
centre, which is invisible, where a fast drag would turn the same bias into
visible motion. The residual risk is that the bias is not consistent — the target
moves as the filter changes — and that has not been measured.

**Rechecked 2026-12-27.** The centre of brightness is still in use: `orb_solve` pulls every frame
weakly toward it (weight 10⁻³), and `rotation_fix` centres frames on it for its
ring-axis gate. The warning above stands.

---

## KI-7 — ~3.3% of images take pointing from a neighbouring observation

**Category:** Limitation **Status:** Mitigated in turn 3 **Found:** turn 3 planning

The Voyager C-kernels hold **discrete** pointing records — one per shutter event,
with no interpolation (a 0.5 s lookup tolerance returns 0% coverage, which
proves it). Coverage therefore depends entirely on the lookup tolerance:

| tolerance | coverage of `is_used` |
|---|---|
| 2 s | 96.69% |
| 240 s | 99.27% |
| ~800 s | ~100% |

Only the ~96.7% inside the 2–15 s plateau get a record from *their own* shutter
close. (The 2 s floor is PVL `STOP_TIME` being rounded to whole seconds, not
staleness.) The remaining ~3.3% are handed pointing from a nearby observation,
by as much as 13 minutes.

Measured cost, on 1980-10-29/31:

| staleness of record | n | median position error |
|---|---|---|
| 0–2 s | 4 | 13 px |
| 60–300 s | 88 | 82 px |

About 6× worse, but not useless — Saturn stays findable at 82 px where its radius
is ~200 px. The 300–800 s band is unmeasured. Affected images cluster on
1980-10-29/30/31 and 1980-12-09.

**Mitigated in turn 3** as planned: `SPICE_CK_TOLERANCE_SEC = 800` with the
signed `pointing_dt_s` stored per row. Shipped result over 14,453 images —
96.7% fresh (|dt| <= 2 s), 0.1% within 60 s, 3.2% borrowed, 0% with no pointing
at all. Use a wide tolerance and record staleness rather than discarding
frames. Nothing is lost, the degraded rows are
identifiable, and the threshold can be tightened later by editing a query instead
of re-running the stage.

**Further mitigated in turn 6.** Watching the turn-5 video showed the damage is
not spread evenly: 343 of the 345 stale frames in the export set fall in one
20-second stretch (video 02:20–02:40), where the C-kernel has a three-day hole
over 1980-10-29..31. There the borrowed pointing is *unrelated* to where the
camera looked, and it looks worst because Saturn fills 66–104% of the
narrow-angle frame, so a truncated slice sloshes around behind moving black
borders.

Turn 6 declares that span a **degraded-pointing window** and, inside it:

* selects the **wide-angle** camera — not for accuracy (canvas error is `e / σ`,
  identical for both cameras once the zoom cancels the plate-scale advantage)
  but for framing: its field covers 253% of the canvas against narrow angle's
  34%, so Saturn stays whole; and
* stops re-centring, putting the **frame centre** at the canvas centre. The scan
  platform was aimed at Saturn, so this is a *better estimator* than the kernel:
  Saturn sits a median 49 px from the frame centre and is inside the visible
  window on 100% of the 122 frames.

Cost: 390 → 122 frames in the window (those three days pass ~3× faster), 20% of
native resolution, and two centring-mode transitions at the window edges.

Rejected on measurement: interpolating pointing across the gap is *worse*
(median error 2264 px vs 471 px for the borrowed record, better on only 27% of
frames) — the platform genuinely was slewing, so interpolation invents a motion
that did not happen.

**Closes when** an image-based refinement stage can recover pointing for the
stale frames directly — still the real fix, still deferred. Turn 22's
limb-fit design is the current candidate for that; see `KI-36` for what turn
23 found still wrong in this exact window (rotation, not just position) while
investigating a related but separate defect.

Related: `KI-5` is about pointing being inaccurate *even when fresh*; this entry
is about not having a fresh record at all.

**Turn 17 update: partially addressed, still open.** (Moved here from a per-turn section of this file on 2026-12-27; build: `turns/17/plan.md`.)

`KI-7` says it "closes when an image-based refinement stage can recover pointing
for the stale frames directly". That stage now exists, and **329 frames inside
the degraded-pointing windows are corrected** by it: with no prediction to
correct, the patch is cut about the frame centre and the search is widened.

Not closed. It covers 329 of the 521 frames in those windows, the corrections
there are smoothed within short runs rather than anchored to anything absolute,
and none of it has been judged on screen yet.

**Turns 18 and 19 update: the degraded-pointing window is now a deliberate break.** (Moved here likewise; builds: `turns/18/plan.md`, `turns/19/plan.md`.)

Turn 17 tried to rescue the degraded window by widening the search there and
reported 329 frames corrected. Turn 19 stops trying, on measurement: the chain
now **breaks** wherever `centering` changes, which includes both edges of the
window.

The reason is that the schedule places frames inside the window at the *frame
centre* and frames outside it on SPICE's prediction. Two frames either side are
positioned by different rules, so their content does not correspond by
construction. Measured at that boundary — which is also the October camera cut —
the correlation scores **−0.04** and demands a 625 canvas px shift. There is
nothing there to recover.

`KI-7` therefore stays open, and the sentence in it about closing "when an
image-based refinement stage can recover pointing for the stale frames directly"
should be read as still outstanding.

**Rechecked 2026-12-27.** The limb fit named above as the candidate fix was rejected (turn 22;
`HISTORY.md`, *Limb fitting*). Inside the degraded window the film no longer
depends on the borrowed records: all 91 film frames there are placed by the ORB
solve, each with good links, and their rotation comes from an accepted
`rotation_fix` episode covering 1980-10-29 to 10-31 (checked in the database).
The pointing records themselves are still borrowed, so this stays mitigated
rather than closed.

---

## KI-8 — Position angles are not exactly perpendicular far off the optical axis

**Category:** Limitation **Status:** Open (benign) **Found:** turn 3 build

`ring_pos_angle_deg` and `pole_pos_angle_deg` describe directions that are
perpendicular **on the sky**, so they "should" differ by exactly 90 deg. In the
stored values they differ by up to 1.94 deg.

This is correct behaviour, not a defect. Position angles are measured in *image*
coordinates, and the image is a gnomonic (tangent-plane) projection about the
boresight. Such a projection does not preserve angles away from its tangent
point, so two sky-perpendicular directions genuinely are not perpendicular in
image coordinates when the target is far off-axis. Measured:

| Saturn centre off-axis | n | median deviation from 90 deg |
|---|---|---|
| 0.00–0.25 deg | 12,540 | 0.00003 |
| 0.25–1.00 deg | 1,629 | 0.00077 |
| 1.00–4.00 deg | 220 | 0.014 |
| 4.00–16.0 deg | 60 | 0.31 |
| > 16 deg | 4 | 1.09 |

Correlation with off-axis distance is 0.87. For the 87% of frames where Saturn
sits within a quarter degree of the axis the deviation is 3e-5 deg — far below
anything that matters.

A related effect was a real bug and *was* fixed during the build: position
angles were originally measured with an arm one Saturn radius long, which
subtends tens of degrees near closest approach where the projection is no longer
locally linear. The arm now scales with range (always ~0.006 deg), which removed
the apparent-size dependence and cut the worst deviation from 3.03 to 1.94 deg.

**Consequence for callers:** do not assume exact perpendicularity. Use whichever
angle you actually mean. `tests/test_spice_stage.py` asserts the 90 deg relation
only for frames within 0.25 deg of the optical axis.


---

## KI-9 — Camera transitions pop Saturn's apparent size by 7.5x

**Category:** Defect **Status:** **Fixed in turn 5** **Found:** turn 5 planning
**Where:** `src/voyager_flyby/export.py` (recipe placement), now
`src/voyager_flyby/scale_schedule.py` + the `saturn_centered_scaled` stage

The export selected cameras by a hard date window (`CAMERA_SWITCH_START/END`)
while the two ISS cameras' plate scales differ by `R = s_WA / s_NA = 7.4956`,
with no scale compensation. Measured on the turn-4 output:

| boundary | before | after | jump |
|---|---|---|---|
| Nov 1 (NA → WA) | 471 px radius | 63 px radius | **7.5× shrink** |
| Nov 25 (WA → NA) | 63 px radius | 453 px radius | **7.1× growth** |

Saturn swelled through October, abruptly collapsed at the moment of closest
approach, grew again, then abruptly exploded. It was the largest measured defect
in the rendered video.

The switch *dates* were never the problem — Saturn's angular diameter at the two
boundaries is 0.4238° and 0.4245°, against a narrow-angle field of 0.4496°, so
they already land almost exactly where the planet stops fitting. Only the
rescaling was missing.

**Fixed in turn 5** by scheduling the output scale `σ` (deg per canvas pixel)
continuously across four regimes and deriving each frame's zoom as
`z = plate_scale / σ`. Displayed diameter `D = θ / σ` has no camera term, so the
pop is now structurally impossible rather than merely arranged away. Verified:
`σ` continuous at every regime boundary to machine precision (0.00e+00), and
displayed diameter monotonic over all 9,802 export frames.

**Residual, by design:** the approach is compressed ~1.5× (θ grows 6.9×,
displayed size 4.6×), and the wide-angle period bottoms out at 20% of native
resolution. Both are unavoidable consequences of matching scale across a 7.5×
plate-scale gap; `SCALE_Z_NA_CUT` trades one against the other.

**Watch item:** enlarging the wide-angle frame by `z_WA` also enlarges the
`KI-5` pointing error by the same factor — up to ~150 px at cut 1, more on the
outliers. Visible as increased centring scatter through regime B/C.

---

## KI-10 — A silent no-op edit shipped a render that did not match its spec

**Category:** Defect **Status:** **Fixed in turn 6** **Found:** turn 6, by A/B comparison
**Where:** `src/voyager_flyby/export.py` (the `crop_resize` call site)

Turn 6 added degraded-pointing windows: inside them the export selects the
wide-angle camera *and* places frames source-centred. The camera swap worked.
**The source-centring never took effect**, and a full 9,534-frame video was
delivered and described as source-centred when it was not.

The stage computed and stored `centering`, `center_row` and `center_col`
correctly. The renderer ignored them — its `crop_resize` call still passed
`saturn_row` / `saturn_col`. The edit that should have changed it was a scripted
`str.replace`, whose pattern spanned three lines; `ruff format` had since
collapsed the call onto one. `str.replace` does nothing silently when the
pattern is absent, so the edit vanished without a trace.

**Three failures stacked, and any one of them alone would have caught it:**

1. **The edit was not verified.** Scripted replacement was used where a tool
   that errors on a non-match was available. `assert old in s` would have failed
   immediately — when finally added, the fix landed first time.
2. **The wrong artifact was verified.** The stage's output was checked in the
   database and found correct. The renderer that consumed it was never checked
   against pixels, so "stored correctly" was mistaken for "rendered correctly".
   This was named as the single likeliest bug in `turns/6/plan.md` §8, and then
   not checked.
3. **No test covered the path.** Tests asserted the stored values, not that the
   render honoured them.

It surfaced only because a comparison of the two centring modes produced
**byte-identical PNGs** — a result that is impossible if the mode has any effect.

**A second instance, same shape, same session:** deleting the
`DEGRADED_POINTING_SOURCE_CENTRED` switch left two stale reads of it in the
stage's `summary()`. Ruff cannot catch that (attribute access on a live module,
not an undefined name) and no test called the function, so it would have raised
`AttributeError` on the next `inv saturn-centered-scaled` or `inv status`.

**Fixed by:**

- correcting the call site to pass `center_row` / `center_col`;
- a regression test that renders one frame in each centring mode and asserts
  they differ when the centre points differ — it fails against the old code;
- a smoke test that renders the stage summary, covering the previously
  unexercised function;
- two working conventions in `AGENTS.md`: verify that an edit applied, and test
  the artifact you actually claim rather than the intermediate data.

**Generalisable:** a formatter rewriting line breaks makes any stored text
pattern unreliable across time. Edits must fail loudly, and a claim about
rendered output has to be checked against rendered output.


---

## KI-11 — Second-moment ring-angle estimation is unreliable across most regimes

**Category:** Limitation **Status:** Open (affects measurement, not the pipeline)
**Found:** turn 7

Turn 7 needed to check whether the predicted roll (`pole_pos_angle_deg`) matches
the images. The obvious estimator — the principal axis of the bright pixels'
second-moment matrix — **does not work**, and produced two contradictory answers
before that became clear.

Where it fails:

| regime | why |
|---|---|
| Saturn overflows the frame | the visible shape is truncated, so its major axis is not the ring plane |
| Saturn very small (< 80 px) | too few pixels; the axis estimate is noise |
| frame-aligned banding artifacts | the axis pins near 96° in **frame** coordinates regardless of the true geometry |
| near-circular blobs | no well-defined major axis at all |

The tell: over a sample whose true pole angle spans 341°, the *measured* angles
spanned only 11–30°, and the residual after subtracting the prediction was no
smaller than the raw spread. An estimator that cannot see the signal cannot
validate a prediction of it.

**What was used instead:** projecting the predicted ring ellipse onto the frames
and looking (the turn-3 overlay). Across pole angles of 30°, 47.5°, 62.1°, 91.1°
and 248.3°, the predicted ellipses align with the real rings. That validated the
roll, and de-rotated output then measured level at −1.3° ± 4.7°.

**Consequence:** do not trust second-moment angle measurements in this dataset
without checking the elongation and the artifact content first. A ring-ellipse
cross-correlation would be the right tool if a numeric estimate is ever needed —
and is roughly the same machinery that image-based refinement (`KI-5`) will want.

**Rechecked 2026-12-27.** `rotation_fix`'s ring-axis gate (turn 40) does use a second-moment axis,
with the guards this entry asks for: frames touching the pane edge, or less
elongated than 1.5, are not used, and the gate compares scatter within an episode
rather than trusting any one angle.

---

## KI-12 — C3494104 is a valid faint ring frame that normalization destroys

**Category:** Defect **Status:** Open — **must be handled by the normalization turn**
**Found:** turn 7, hand review of `output/pathologicals/`

`C3494104_GEOMED` renders as grey mush and was caught by the `p99 < 50` screen
alongside genuinely broken frames — **but it is not broken**. It is a wide-angle
frame taken 0.25 Mkm from Saturn, looking *down at the rings* from a ring opening
angle of −30.7°, near closest approach. It is real, wanted imagery.

Why the current normalizer wrecks it:

| | |
|---|---|
| raw median / p99.9 / max | −3 / 18 / **150** DN |
| stored `p01` / `p99` | −18 / **9** |
| pixels above 50 DN | **0.003%** |
| Saturn's predicted centre | (544, **5234**) — far off frame; radius 4087 px |

The subject is faint *and* covers a tiny fraction of the frame, so a whole-frame
99th percentile lands on **background**, not on the rings. The normalizer then
stretches ~27 DN of noise across the full output range. The signal is genuinely
there — it is just three orders of magnitude narrower than the percentile window
being used.

**This is the sharpest available test case for the normalization work.** A
normalizer that handles this frame correctly is doing the right thing in
general:

- a fixed high percentile fails, because the subject occupies ~0.003% of pixels;
- an area-driven percentile (option B in `turns/7/options.md`) also needs care,
  since Saturn's *predicted* area is mostly off-frame here — the visible subject
  is the rings, not the disc;
- so it likely needs the ring geometry, not just the disc, to define where the
  signal is.

**Do not add this frame to the bad list.** It is kept deliberately. Three other
frames caught by the same screen — `C3520520`, `C3520527`, `C3530003` — were also
reviewed and are fine; the remaining twelve were confirmed broken and added to
`data/inputs/saturn_bad_images.json` (119 → 131 entries).


---

## KI-13 — Passthrough frames interleave with placed ones; the scaled peak never renders

**Category:** Compromise **Status:** **Fixed in turn 11** **Found:** documenting `turns/9_missing`
**Where:** `data/inputs/passthrough_images.json`,
`src/voyager_flyby/stages/saturn_centered_scaled.py` (`passthrough_placement`)
— both deleted

73 hand-listed wide-angle frames spanning **1980-11-12 10:04:34 →
1980-11-14 03:47:47** render exactly as captured — no scale, no centring, no
rotation — so their raw content can be judged. That much is deliberate, and is
the diagnostic half of the closest-approach handling `turns/8/discussion.md`
deferred. Three consequences are not:

1. **The treatment alternates.** The span covers export frame indices 5,407 –
   5,492 — 86 slots — but only 68 of them are passthrough, so **18 frames inside
   it are still fully placed**: centred, magnified ~1.8× and tilted. Adjacent
   frames therefore switch between two completely different treatments. The
   window was curated as a *list of products*; `turns/8/discussion.md` had
   already defined it as a *time range*, which would not have left holes.
   (Turn 10 dropped the CH4_JS filter from the export, so five of the 73 listed
   products no longer render at all; the list itself is unchanged.)
2. **Both edges jump**, as that discussion predicted: 3,903 px displayed
   entering against 2,189 px raw, and 1,145 px raw against 1,548 px displayed
   leaving. The 5-frame dwell that was meant to make this read as deliberate is
   not built.
3. **The peak is never rendered scaled.** Saturn's scheduled displayed diameter
   at closest approach is ~11,345 px; every frame near it is passthrough, so the
   largest that reaches the video is 5,168 px. Displayed size is still monotonic
   on the placed frames (5,667/5,667 approach, 3,781/3,781 departure) but now
   climbs to a gap rather than a peak.

Passthrough frames are also **not centred**, so Saturn's predicted centre sits a
median 1,042 px (max 5,470 px) from the frame centre — many render largely
black. That is exactly what makes them useful for judging, and exactly what
makes them wrong to ship.

**Closed by the dwell section (turn 11).** The closest-approach window is now
decided, and decided by *time*: between `DWELL_WINDOW_START` and
`DWELL_WINDOW_END` the timelapse is cut entirely and hand-picked stills play
instead. All 70 remaining passthrough entries fell strictly inside that window,
so not one of them was reachable any more; the file, `PASSTHROUGH_IMAGES_JSON`,
`scale_schedule.is_passthrough` and the `centering = 'passthrough'` branch were
all deleted, and `centering` now takes two values rather than three.

Each of the three consequences goes away for its own reason, which is worth
separating:

1. **The alternating treatment** is gone because the window is a time range, as
   `turns/8/discussion.md` originally specified. There are no holes to fall
   through: every frame inside it is cut, and every frame outside it is placed.
2. **Both edges still cut hard**, but deliberately and in one place — the video
   stops, the stills play, the video resumes. That is the intended shape rather
   than an artifact of a list.
3. **The peak is still never rendered.** The schedule's ~11,345 px displayed
   diameter at closest approach is back *on* the schedule — the largest frames
   are no longer excluded from it — but those frames are inside the dwell
   window, so the video never shows them and the stills that replace them are
   placed by identity at zoom 2.0. Recorded plainly: this consequence was not
   fixed, it was made intentional.

A held still is scaled to fill the canvas and never rotated, so the "not centred,
often largely black" problem does not carry over: a dwell still is chosen by
hand, from a review sheet, precisely because it is worth looking at.


---

## KI-14 — The second camera cut trades resolution for framing over 785 frames

**Category:** Compromise **Status:** Open (deliberate) **Found:** documenting `turns/9_missing`
**Where:** `src/voyager_flyby/config.py` (`CAMERA_SWITCH_END`)

`CAMERA_SWITCH_END` moved from 1980-11-25 to **1980-12-01 21:00**, which also
moves the scale schedule's cut-2 anchor since `SCALE_REGIME_C_END` is defined as
the same constant. At the new cut Saturn is 0.273° across against the
narrow-angle field of 0.4496° (61%), where at Nov 25 it was 0.400° (89%) — so
the first narrow-angle frames of the departure now have real margin instead of
being nearly edge to edge, and the transition lands at video 04:15.

The cost: **785 wide-angle frames** over Nov 25 → the cut are used where
narrow-angle frames of the same span exist in the archive, magnified a mean
4.62× and up to 4.95× — roughly 20–22% of native resolution.

Stretching regime C also lowers σ throughout it, so wide-angle frames *before*
Nov 25 are slightly **less** enlarged than they were. The softness did not get
worse; it moved later and covers more frames.

σ continuity is unaffected — re-verified against the new anchors at Δσ =
0.00e+00 at both cuts and 4.34e-19 at closest approach — because displayed
diameter is θ/σ and σ carries no camera term (`KI-9`).

Related: `KI-9`'s residual, which is the same trade at the other cut.


---

## KI-15 — Excluding the rare filters thins the wide-angle cadence

**Category:** Compromise **Status:** Open (deliberate) **Found:** turn 10
**Where:** `src/voyager_flyby/config.py` (`EXPORT_EXCLUDED_FILTERS`)

Turn 10 drops SODIUM, CH4_U and CH4_JS from every export recipe: 263 frames,
all wide-angle, spanning 1980-10-29 → 1980-11-16. The export goes from 9,523
frames to 9,260.

It costs cadence, not continuity. Measured across the sequence before and after:

| | before | after |
|---|---|---|
| median frame-to-frame gap | 5.6 min | 5.6 min |
| p90 | 24.0 min | **39.2 min** |
| p99 | 116.8 min | 116.8 min |
| max | 4,277.6 min | 4,277.6 min |
| five largest gaps | — | unchanged |

No new hole competes with the holes the dataset already has, but the wide-angle
stretch thins out. The largest gap the exclusion widens is **7.7 hours** on
1980-11-07 00:06 → 07:45, where CH4_JS frames had been the only coverage.

**Almost all of the cost is CH4_JS** — 221 of the 263 frames. The two 21-frame
campaign filters cost nothing measurable, because their frames alternate ten
minutes apart inside a stretch that has other coverage. **Re-including CH4_JS
alone is a one-tuple edit**, which is why this lives in config rather than in
code.

Interacts with `KI-13`: five of the 73 passthrough products are CH4_JS, so 68
now render.

The real fix for uneven cadence is temporal re-spacing, which is its own piece
of work (`where_to_go_next.md`) and would subsume this.


---

## KI-16 — Some C-kernel records are fresh but wrong, putting Saturn thousands of px off-frame

**Category:** Defect **Status:** Open **Found:** turn 11
**Where:** `spice_geometry.saturn_row` / `saturn_col`, consumed by
`saturn_centered_scaled` and the export's placement

Distinct from `KI-7`, and not covered by it. `KI-7` is about *borrowed* pointing:
a record from a neighbouring observation, flagged by a large `|pointing_dt_s|`.
These records have `has_pointing = 1` and `pointing_dt_s ≈ -1.3 s` — the C-kernel
has a record at the image's own shutter close — and the answer is still wrong by
thousands of pixels.

Three contiguous sequences found so far, each internally consistent, all
narrow-angle, all at 58-62 Mkm where Saturn is ~250 px across and sits visibly
near the frame centre:

| date | products | predicted Saturn centre |
|---|---|---|
| 1980-09-27 | `C3355241` `C3355459` `C3355505` `C3355511` `C3355517` `C3355523` `C3355733` `C3355739` `C3355745` `C3355751` | row 3230-3340 |
| 1980-09-28 | `C3357305` `C3357307` `C3357309` `C3357311` `C3357313` | col 8810-9010 |
| 1980-09-30 | `C3363949` `C3363951` `C3363953` `C3363955` `C3363957` | row 6140-6210 |

The error being constant across a whole observation sequence points at a
mis-attributed scan-platform record rather than a degraded solution.

**Consequence.** The renderer crops to `canvas / zoom` source pixels around the
predicted centre. When that centre is off the frame, the crop is empty and the
output PNG is a single uniform value — `max == mean` across all 4,000,000 canvas
pixels. The source images are pristine.

**Why it is not fixed here.** There is no correct list to put these on:
`saturn_bad_images.json` would set `is_used = 0` and discard 20 good images, and
`DEGRADED_POINTING_WINDOWS` cannot be reused as-is because membership also forces
`DEGRADED_POINTING_CAMERA` (wide angle) in `export.select_camera`, and these are
narrow-angle frames with no wide-angle counterpart — selecting WA would drop them
rather than fix them. Separating the centring rule from the camera rule is the
minimum change.

**The better fix is detection, not a list.** The condition is mechanically
checkable: fresh pointing, yet a predicted centre far outside the frame while the
frame is far from closest approach and the CoG reports a bright compact object
near the middle. That belongs to future-work item 4 ("a pointing solution that
contradicts the pixels"). Until then the twenty products are listed in
`triage.KNOWN_BAD_POINTING` so the triage tool can group them, and they remain
`is_used = 1` and broken in the export.

**Unknown:** whether these three are all of them. They were found by watching a
render, not by a sweep.

**Where they stand after turn 11.** The hand review labelled all twenty `good`
with `triage_class: "pointing"`, so the condition is now recorded per product in
`image_quality_labels.json` as well as here. They remain `is_used` and remain
broken: about 0.7 s of uniform blank frames at 30 fps, in three clumps on
1980-09-27, 09-28 and 09-30. Suppressing them was considered and rejected —
leaving them in forgets nothing, and a blank frame in the film is a standing
reminder of an open defect.

**Confirmed exhaustively after turn 13**, when the blank frames were noticed on
watching. Every one of the 9,636 PNGs in
`output/export_saturn_stabilized_20260825_125156` was scanned for a uniform
canvas: **exactly 20, and exactly these 20 products.** Nothing else in the film
is blank, and no dwell still is. The same 20 fall out analytically from the
geometry, which is the cheaper check and agrees frame for frame.

The mechanism, now traced through the renderer rather than inferred:
`_crop_and_scale` clamps its window to the source bounds, and for these frames
the window is entirely outside the 1000×1000 frame — e.g. `C3357307` wants
columns 7723..9995 of a 1000-column image — so `r_hi <= r_lo` or
`c_hi <= c_lo`, it returns an empty array, and `place_on_canvas` returns the
`fill` canvas untouched.

That the source is fine is measurable, not just visible: `image_cog` puts the
bright mass at row 511 / col 547 for `C3355517` while `spice_geometry` claims
row 3256 / col 812, on a frame where Saturn's predicted radius is 125 px. **A
2,700 px disagreement between the prediction and the pixels, on a 1000 px
frame** — which is precisely the detector future work item 4 needs, already
computable from two existing tables with no new measurement.

**Turn 13 changed how they look but not that they are blank.** They were uniform
*grey* in the pre-`KI-22` render (values 2, 43 and 33 of 255 — a visible flash
against dark neighbours) because the fill was `0.0` and `p01` was negative.
They are now uniform **0**, a true black. That is `KI-22`'s fix, not the
pedestal floor; the floor cannot affect a frame in which no source pixel is
ever pasted.

**Rechecked 2026-12-27.** "Future-work item 4" above was delivered by the ORB alignment (turn 40).
All 25 contradicted frames are film frames placed by the ORB solve, each with good
links, so in the film they sit where their neighbours put them rather than at the
frame centre (checked in the database). The pointing records themselves are still
wrong, which keeps this open, but the film no longer shows it.

---

**The export half is fixed in turn 14** (`turns/14/brief.md`, `plan.md`). The
pipeline no longer acts on a solution it can show is wrong: it tests the
*disagreement* — SPICE claims no part of Saturn is in the frame, yet the frame
holds a bright subject too far from the prediction to be Saturn or its rings —
and where that holds, sets `centering = 'contradicted'`, places the frame centre
at the canvas centre and applies no rotation. The maths is in
`voyager_flyby.pointing_check`; the thresholds and the measured gap are in
`docs/reference/stages.md` under *Scale continuity*.

Verified: 25 rows changed and **only** those 25; all 11 frames whose Saturn is
legitimately off-frame keep `centering = 'saturn'`, `C3494104` (`KI-12`)
included; and a render of 1980-09-17 → 10-01 contains **0 uniform frames**
against 20 in the turn-13 render of the same span.

**The sweep found a fourth clump, which answers the "unknown" above.** Five more
products carry the same defect — `C3324941`, `C3324943`, `C3324945`, `C3324947`,
`C3324949`, all 1980-09-17, all narrow angle, `dt = −1.3 s`, the record placing
Saturn ~490 px off the right edge while the picture shows it centred at 103 px
radius. They were never noticed because they render badly *centred* rather than
blank: the predicted centre is only ~970 px from the subject, so the crop still
overlaps the frame. Watching a render finds the blank ones; only a sweep finds
these. So no, the three clumps were not all of them, and there may be more of
this shape below the guard's threshold — the guard catches contradictions of 9.3
radii and up, not smaller pointing errors, which are `KI-5` and registration's
problem.

**Why this leaves the issue open.** The pointing is still wrong. Nothing here
recovers where the camera was actually looking — the frames are placed by
falling back to the frame centre, which is a better estimator than a broken
record but is not a measurement. Recovering the true pointing is image-based
refinement, future work item 4 proper.

**`triage.KNOWN_BAD_POINTING` is no longer the record of which frames these
are.** It lists the original 20 and is still useful for grouping review sheets,
but the stage now finds 25 and stores the evidence per row, so
`saturn_centered_scaled.centering = 'contradicted'` is the authoritative answer.

**A note on `KI-6`.** This is a use of a pixel-measured centroid that `KI-6`'s
"not comparable across the dataset" warning does not invalidate: it needs
hundreds of pixels of accuracy where `KI-6` warns about tens. The guard also
uses the centroid of the *bright mask* rather than `image_cog`'s
intensity-weighted centroid, which sidesteps the pull from rings and background
that `KI-6` describes.


---

## KI-17 — `saturn_bad_images.json` records a verdict with no reason and no alternative to exclusion

**Category:** Compromise **Status:** **Fixed in turn 11** **Found:** turn 11
**Where:** `data/inputs/saturn_bad_images.json` (deleted),
`src/voyager_flyby/stages/qc.py`

The list is a flat array of product ids. Membership means `is_used = 0`, which
removes a frame from every downstream stage. Two things are missing.

**No reason is attached.** None of the 135 entries records why it is there, so no
verdict can be re-examined when the thing that caused it changes. A frame excluded
because the normalizer destroyed it should come back when the normalizer improves,
and nothing in the repo can identify which of the 135 those are.

**Exclusion is the only verdict available.** Triage of 156 candidates (the list
plus the `KI-16` products) found at least six distinct conditions, of which only
one is "the source is bad":

| class | n | what it means |
|---|---|---|
| `banded` | 57 | a step crossing the full width: dropped or mis-levelled scan lines |
| `looks_ok` | 32 | nothing anomalous measured — likely mis-flagged |
| `blank` | 21 | no structure above the noise floor |
| `pointing` | 20 | source fine, geometry wrong (`KI-16`) |
| `saturated` | 11 | a large fraction of pixels at the frame maximum |
| `low_signal` | 8 | structure barely above the noise floor |
| `dc_offset` | 7 | large negative pedestal, which breaks a percentile stretch |

`looks_ok` is the load-bearing number: roughly a fifth of the flagged set shows
nothing measurably wrong, and spot checks found frames excluded from the video
that are simply good pictures. The list is treated as authoritative and has never
been audited against the pixels.

`inv bad-image-triage` renders the evidence for a hand audit; it deliberately
writes nothing back.

**All 86 rejections have since been re-examined** through `inv excluded`, which
regroups them by measured class, and every one was confirmed — no good photo
among them, including the nine that measure `looks_ok`. They carry
`rejection_confirmed` in the labels file. Separately, `inv dwell-window-review`
rendered the 93 frames the dwell section cuts out; all 93 were kept, taking the
labels to 245 products, 159 good and 86 bad.

**The audit has now been done.** All 156 sheets were labelled by hand and the
result structured into `data/inputs/image_quality_labels.json` — 86 bad, 69 good,
1 unlabelled, 18 flagged as dwell-section candidates — with the note, its scope,
and an independent model review per product. `turns/11/label_verification.md`
records the process.

**Fixed in turn 11: `qc` reads the labels file and the list is deleted.**
`is_hand_flagged_bad = 1` iff `verdict == "bad"`. A product absent from the file
is **not** flagged — absence has to keep meaning "nothing known against it", or
the 17,000-odd frames nobody has reviewed would all disappear (`KI-21`).

Two properties of the fix are load-bearing and easy to erode later:

- **One file, not two.** The labels are a strict superset of the old list — every
  one of its 135 entries was rendered, reviewed and given a verdict, a reason, a
  note and the measured statistics — so keeping both would only let them drift,
  which they already had. The disagreement about `C3492654`, `C3492658` and
  `C3492707` resolved itself the moment the input changed: the hand review calls
  all three good and dwell-worthy, and the hand review wins.
- **`verdict` describes the source, not renderability.** The 20 `KI-16` frames
  have pristine sources and broken pointing. They are labelled `good`, they stay
  `is_used`, and they render blank. Marking them bad would hide a geometry defect
  inside a quality field and recreate exactly the "one verdict for six different
  conditions" problem this issue is about.


---

## KI-18 — GEOMED carries a fixed grid of reseau-removal patches, which smear on sharp edges

**Category:** Limitation **Status:** Open (external) — correlator warning corrected in turn 17; repaired in the colour film (turn 42) **Found:** turn 11
**Where:** every `data/cache/images/*.pkl`; inherited from the PDS archive

The reseau markings *are* removed before GEOMED — the archive's
`DOCUMENT/PROCESSING.TXT` describes `RESSAR77` replacing them "with the average
of the nearest pixels", and `GEOMA` then reprojecting so they fall at nominal
positions. What is left behind is the interpolation: a fixed grid of small
patches whose texture differs from their surroundings.

Measured on the close-approach frames, where a bright near-uniform disc makes
them visible: **~100 px pitch, roughly 10 × 10 across the 1000 px frame,
amplitude 2–5% of the local signal**, surviving a median stack of seven frames
from different times and filters — fixed in detector coordinates, as a faceplate
feature must be. (An unremoved opaque mark would obscure essentially all of the
signal, not 2% of it; that is how the two hypotheses were separated.)

**Why it matters.** `PROCESSING.TXT` warns that "artifacts can arise when a
reseau marking lands atop a sharp brightness transition, such as a limb or ring
boundary. The reseau marking remains visible as a blurry spot atop the sharp
edge." So the patches are invisible on smooth terrain and smear on limbs and ring
edges — exactly where the eye goes. They are also a fixed-pattern feature, which
means frame-to-frame cross-correlation (future-work item 4) has a stationary
signal to lock onto that has nothing to do with Saturn's motion; a correlator
that is not high-passed above ~100 px will find it.

**Not fixable here.** Undoing it would mean reprocessing from `RAW` with the
archived `RESLOC.DAT` tables, which the volumes do supply. That is a much larger
change than the video needs, and the patches are 2% features. Recorded so the
grid is not rediscovered as a bug, and so item 4 knows to filter it out.

**Turn 17 update: the correlator warning was wrong, and is corrected.** (Moved here from a per-turn section of this file on 2026-12-27; build: `turns/17/plan.md`.)

`KI-18` warns that "frame-to-frame cross-correlation (future-work item 4) has a
stationary signal to lock onto ... a correlator that is not high-passed above
~100 px will find it". That was written from the reseau grid's properties, not
from a correlation, and **measurement does not support it**.

The zero-shift lock is real — on one measured pair the strongest peak sat at
exactly (0, 0) with twice the strength of the true shift — but the cause is
**GEOMA's barrel-shaped zero padding at the frame boundary**, a 100%-contrast
edge at identical coordinates in every frame. Tested one fix at a time:

| preprocessing | reported shift |
|---|---|
| raw, mean removed | **(0, 0)** — wrong |
| + crop 120 px border | **(0, 0)** — still wrong |
| + Hann window | (+20, +36) — correct |
| + Hann window + 9 px smoothing | (+20, +36) — no further change |

Smoothing at 9 px would suppress a 2–5% grid at 100 px pitch and changes nothing,
so the grid is not what dominates. The reseau residue may still matter for
sub-pixel accuracy; it is not what makes a correlator report no motion.

`register.prepare` windows rather than high-passes, and
`test_a_stationary_frame_boundary_does_not_capture_the_answer` is the regression.

**Turns 18 and 19 update: the reseau warning is now unconfirmed twice over.** (Moved here likewise; builds: `turns/18/plan.md`, `turns/19/plan.md`.)

Turn 17 showed the correlator's zero-lock is GEOMA's padding, not the reseau
grid, but did so at 4:1 downsampling — which would itself suppress a 100 px-pitch
grid, so the test was not clean. Turn 19 correlates at **1:1**, where nothing
suppresses it, and the result is the same: a 5 px box blur changed the selected
shift on **0 of 24 real pairs**.

The grid may still matter for sub-pixel accuracy. It is not what makes a
correlator report no motion, at either scale.

**Update (2026-11-19, colour composites).**
- **In colour the patches are coloured spots.** In a colour composite each
  filter frame is pointed differently, so a patch on an edge is usually in one
  channel only. It shows as a blue, yellow, red or green blob 20–45 px across in
  the film (a ~3–4 px mark; the CLEANED step repaints ~9 RAW px around it;
  ×1.25 in GEOMED; then the film's zoom).
- **Camera blemishes are repainted too.** CLEANED also repaints ~5×5 RAW px
  blemishes at fixed spots per camera: 11 on the wide angle, 12 on the narrow.
  They make the same kind of coloured spot.
- **The archive's own positions are usable.** GEOMA's output positions are
  already in GEOMED pixels, despite the label (the centre mark maps to 500,
  500), and they are identical in every frame of a camera. So the patches sit
  at fixed GEOMED pixels.
- **Status of a fix.** The off-pipeline colour prototype
  (`scratch/flicker/color/`) masks both kinds and rebuilds each channel there
  from the other channels. `reseau_mask.py` builds the masks; `common.refill`
  does the rebuild. Not in the pipeline; the greyscale film is unchanged.

**Update (turn 42).** The repair is in the pipeline for the colour film: the
`repair_mask` stage builds the two cameras' masks from the archives (identical to
the prototype's), and `inv export-colour` rebuilds each channel under them
(`colour.refill`; `docs/reference/stages.md` *Repair mask*, `docs/reference/film.md` *The colour film*). Still not repaired:
the greyscale film, and the colour film's grey CLEAR gap frames, which have only
one channel to draw on. Where every channel's patches overlap, the archive's
repaint is kept (uncoloured).

**Parked (turn 43).** Bryce still saw salient spots and asked whether the
diagnosis held. Checked on pixels: on a departure CLEAR frame (`C3517203`,
1980-11-20) the repair-mask discs were drawn over the rendered preview, and the
visible smudges (one on the crescent's inner edge, one on the rings) sit inside
discs. So the remaining spots are the archive's reseau repaints on the
single-channel CLEAR frames, which `colour.refill` cannot rebuild. Bryce chose
to give up on them. A fix would need a temporal neighbour (the same patch,
clean, in another CLEAR frame) rather than a spectral one; not designed.

---

## KI-19 — The dwell section may play stills captured outside the window it occupies

**Category:** Compromise **Status:** Open (deliberate; on screen since 2026-12-17 — the section opens with a 11-09 still, accepted for now) **Found:** turn 11
**Where:** `data/inputs/dwell_sequence.json`, `src/voyager_flyby/dwell.py`

The dwell section replaces the timelapse between 1980-11-12 09:55:46 and
1980-11-15 08:19:47, and its stills are drawn from the 109 frames the hand review
flagged `dwell_candidate`. Ninety-three of those come from inside the window, but
sixteen do not: twelve were captured up to a week *before* it (1980-11-05 23:02
onward) and four *after* it (1980-11-16 02:27 onward).

Since turn 45 the section plays in the order the sequence file lists its stills,
not sorted by `image_time`, so it is chronological within itself only if the
file is. Either way it is not chronological with respect to the film around it
once one of the sixteen is listed: the video then jumps backwards (or forwards)
in time at the cut, by up to seven days.

**Why it is accepted.** This is option (a) of three, taken knowingly:

- **(a)** play them anyway, out of time with their surroundings — chosen;
- **(b)** move the window boundaries out to 11-05 → 11-16, which would cut
  several more days of usable video to hold a handful of stills;
- **(c)** several dwell blocks, each at its own true time, which is the only
  fully monotonic answer and needs the timeline to carry more than one dwell
  segment.

The timeline structure supports (b) and (c) unchanged; neither is foreclosed.
Nothing is lost by deferring the decision until the section has been watched,
which is the point of shipping it plainly first.

**Latent until 2026-12-17:** the three stills in the sequence (turn 45: colour
stills from 1980-11-12 11:22, 11-12 18:02 and 11-14 00:11) all lie inside the
window, so the defect is latent rather than on screen. Listing any of the
sixteen makes it visible immediately — e.g. the grey picks from 1980-11-09 and
11-10 in the Nov 24 contrast trial.

Since turn 46 five of those sixteen are on the grey tuning menu
(`data/inputs/dwell_grey_tuning.json`, captured 1980-11-09 and 11-10), each with
a note saying so; selecting one in `inv tune-dwell` makes this visible. The tool
inserts it in capture order, i.e. at the start of the section.

**On screen since 2026-12-17.** Bryce selected one of them, `C3483201` (1980-11-09
06:10, narrow-angle CLEAR), so the dwell section now opens with a frame from three
days before the cut, then plays on in capture order from 11-12 10:04. Told so, he
accepted it for now and reserved the right to change his mind (turn 48).


---

## KI-20 — The enabled dwell stills are a seeded-random sample, not a curated cut

**Category:** Compromise **Status:** Fixed in turn 45 — the sequence now holds
three colour stills Bryce picked by hand from `inv dwell-runs`; the random five
are gone, along with the 104 disabled entries (the file is now only the play
list) **Found:** turn 11
**Where:** `data/inputs/dwell_sequence.json`

All 109 dwell candidates are listed; five carry `enabled: true`. Those five were
**sampled with a fixed seed (11)**, not chosen — nothing about the current
selection carries any judgement about which frames are worth holding for three
seconds. The file's own `description` says so, so a later reader cannot mistake
it for a curated cut.

This is deliberate scaffolding: the mechanism is what turn 11 built, and picking
the actual stills is a viewing decision that wants the rendered sheets
(`inv dwell-options`) and a watched film in front of it. At 3 s each, enabling
all 109 would be 5.5 minutes of held stills against a ~5 minute video, which is
why the answer is not "enable everything".

**Closes when** the section has been watched and the stills are chosen by hand.
Enabling or benching a frame is a one-word edit per entry; no code changes.


---

## KI-21 — The hand review covers 264 of 17,364 products; the rest is unreviewed

**Category:** Limitation **Status:** Open **Found:** turn 11
**Where:** `data/inputs/image_quality_labels.json`, `src/voyager_flyby/stages/qc.py`

`qc` flags a frame bad iff the labels file gives it `verdict: "bad"`. A product
absent from the file is not flagged, so **absence means "nobody has looked",
not "it is fine"** — and that covers 98.5% of the archive.

This is the only safe rule (the alternative empties the film), but it means the
quality of the export rests on a review set that was assembled by two biased
routes: frames that were already on a hand-flagged bad list, and frames inside
the dwell window. A bad frame that was never flagged and never sat at closest
approach has never been looked at by anyone, and nothing in the pipeline will
catch it.

The measured triage classes (`banded`, `blank`, `saturated`, …) are computed on
demand by `inv bad-image-triage` and are **not** stored per product for the
unreviewed bulk, so there is currently no way to ask "how many frames across the
whole archive measure as blank?" without a full sweep. That sweep is cheap — the
statistics are pure numpy over an already-cached pickle — and is the obvious
next step if the film shows frames nobody has reviewed.

**Rechecked 2026-12-27.** The title and the figure below said 245 products; the labels file has
264 (159 good, 105 bad), so 98.5% of the archive is unreviewed. Title corrected.

---

## KI-22 — The uncovered canvas rendered as a flickering grey, not black

**Category:** Defect **Status:** **Fixed in turn 12** **Found:** turn 12
**Where:** `src/voyager_flyby/export.py` — `run_export`, `place_on_canvas`, `paste_on_canvas`

The render path forked on zoom, and the two branches disagreed about the canvas
area the source does not cover:

```python
if placement.zoom == 1.0 and not placement.rotation_deg:
    canvas = paste_on_canvas(rescale(image, p01, p99), offset)   # quantize -> paste
else:
    canvas = rescale(place_on_canvas(image, ...), p01, p99)      # paste -> quantize
```

The second branch built a float32 canvas of zeros, pasted the resampled source
into it, and rescaled the whole thing afterwards. So the uncovered area was the
raw value `0.0`, which the rescale maps to `clip((0 - p01) / (p99 - p01), 0, 1) *
255`.

**`p01` is negative on 12,915 of the 14,486 `is_used` frames (89%)** — GEOMED
products carry a negative DC pedestal, which is why `triage` has a `dc_offset`
class at all. So `0.0` sat in the middle of the range and the margins came out
grey. And because `p01`/`p99` are per-frame, the grey level changed every frame.

Measured over the 6,382 rendered frames in regimes A and D (zoom < 1, where ~85%
of the canvas is margin):

```
margin grey level (0-255):   median 5.3   p95 58.5   max 180.3
frame-to-frame step:         median 2.6   p95 32.6   max 174.9
frames with a non-black margin: 5,895 (92.4%)
```

Confirmed in the delivered artifact, not merely in theory — corner pixel (0,0) of
shipped frames 100..129 of `output/export_saturn_stabilized_20260824_062848/`:

```
6, 10, 27, 11, 3, 7, 5, 103, 3, 3, 5, 4, 2, 3, 4, 6, 4, 2, 4, 32, 5, 19, 14, ...
```

Frame 107 flashes to 103/255 across ~85% of the screen while its neighbours sit
near 5.

**Why it matters beyond being wrong.** `SPEC.md` calls the moving black margins a
wanted aesthetic; they were not black. And future work item 6 attributes the
film's blinkiness to the spectral filters — but a full-screen border stepping by
up to 175 grey levels between adjacent frames is a far larger signal than a
passband difference, and it came from the renderer rather than the data. Item 6
must not be tuned until the film has been re-watched without this.

**Fix (turn 12).** `paste_on_canvas` and `place_on_canvas` take a `fill`, and the
un-rescaled float path passes `fill = p01`, which rescales to exactly 0. The
unzoomed path still passes nothing, because its input is already `uint8` and its
0 is already black.

**This is the structural fix's placeholder, not the structural fix.** The real
answer is to quantize before pasting on every path, so "uncovered" is 0 by
construction and the fork cannot disagree with itself. That is
`turns/12/design_review.md` §3.3, deferred to the `render.py` extraction.

**How it hid.** Every test in `test_export.py` exercised a placement *function*;
none rendered a frame through `run_export` and asserted a pixel. The regression
test added with the fix (`test_uncovered_canvas_is_black_on_every_render_path`)
asserts on the PNG. Same lesson as `KI-10`: test the path, not just the data.

---

## KI-23 — `--limit` / `--since` / `--until` dropped or misplaced the dwell section

**Category:** Defect **Status:** **Fixed in turn 12** **Found:** turn 12
**Where:** `src/voyager_flyby/export.py` — `split_at_dwell`, `run_export`

The dwell section was spliced by position into the **already-truncated** frame
list, and emitted only when the render loop happened to hit that exact index:

```python
frames  = select_frames(conn, limit=limit, since=since, until=until)
dwell_at = split_at_dwell(frames)          # count of frames at/before the window start
for position, row in enumerate(frames):
    if position == dwell_at: ...
```

- `inv export --limit 100` — every frame precedes the window, so `dwell_at = 100`,
  `position` only reached 99, and the section was **silently omitted**. The run
  summary announced it anyway, because that print happened before the loop.
- `inv export --since 1980-11-20` — no frame precedes the window, so `dwell_at =
  0` and 15 s of closest-approach stills were spliced onto the **front** of a
  departure-only clip.

`SPEC.md` claimed these flags "[don't] reshape a pipeline", which was the
justification for allowing them under the *named recipes only* rule. They did.

**Fix (turn 12).** `dwell_insertion_point` returns `None` unless the frame list
actually **straddles** the window — at least one frame at or before the start and
one at or after the end. When it does not, the section is skipped and the reason
is printed. Straddling also makes the returned index provably reachable, since
`select_frames` has already removed everything strictly inside the window.

The underlying shape problem remains: the output timeline is two hand-maintained
counters inside a render loop rather than a list of segments. That is
`turns/12/design_review.md` §3.1–3.2, and it is what future work item 7 needs.

---

## KI-24 — An unnormalized frame was silently dropped from the film

**Category:** Defect **Status:** **Fixed in turn 12** **Found:** turn 12
**Where:** `src/voyager_flyby/export.py` — `select_frames`

`select_frames` joined `spice_geometry` and `saturn_centered_scaled` with LEFT
joins, with a docstring explaining exactly why — *"so a missing geometry row never
silently drops a frame"* — and then inner-joined `histogram_norm`. An `is_used`
frame that `normalize` had not processed vanished from the video with no message.

Never observed: `histogram_norm` has a row for all 14,486 `is_used` images. It
would have fired on the first interrupted `inv normalize`, or on a `mark-dirty
normalize --product X` that was never followed by a re-run. The existing
`RuntimeError("nothing to export…")` only triggers when *zero* rows survive.

**Fix (turn 12).** LEFT join, and a hard failure naming the count and the first
few product ids — checked *after* every selection rule, so an unnormalized frame
that the camera or filter rule drops anyway cannot block the export.

---

## KI-25 — Telemetry dropout bands blacken ~3% of frames and relevel the rest of each one

**Category:** Limitation **Status:** Open (external) **Found:** turn 12
**Where:** the source data; surfaces in `export` via the `p1/p99` stretch

Runs of image lines that never arrived. Voyager's downlink dropped whole
16-line telemetry blocks; MIPL wrote the missing lines as DN 0; calibration then
subtracted a dark-current frame from those zeros, turning a data gap into a
constant negative pedestal of 50–250 DN. The archive's own repair pass
(`VGRFILLIN`) is documented as having "generally no effect on Saturn images", so
the zeros reach `_GEOMED` untouched.

Real, external, and unfixable at source. The full evidence chain — the raw
line-prefix samples-per-line field reading 0, the 16-line quantization, the
archive's own wording — is in `turns/12/artifact_catalog.md` §1.

**Two harms, and the larger one is not the bar.** The band is ~10% of the frame
and the darkest thing in it, so the export's `p1/p99` threshold lands *inside
it* and the sky renders at 53–106/255 instead of 4–14/255. One bad region
relevels every other pixel in the frame, and since affected frames interleave
with clean ones, it flickers. The visible black bar is the lesser problem.

**Not fixed.** Three treatments are worked out but unbuilt (mask the band out of
the percentiles; fill it to sky level; exclude only the frames where it crosses
Saturn, which the geometry stage can decide). Masking belongs with future work
item 5, which is replacing the percentile stretch anyway — building it before
then risks building it twice.

**The relevelling half is fixed in turn 13; the bar is not.** `normalize` now
drops ROI pixels at or below `NORMALIZE_PEDESTAL_FLOOR_DN = -40.0` before taking
the percentiles, so the band no longer captures `p01`. It needs no detector, no
classification and no label — the pedestal is excluded without being located —
which is why `KI-26` was never actually on the critical path. Measured across
every artifact class, the sky goes from 44–243/255 to 0.7–11/255; on 400 healthy
frames the median change is zero on every statistic and the correction is
one-sided, so it can darken a frame and never brighten one. `turns/13/plan.md`
is the build; `turns/12/artifact_catalog.md` §5 is the evidence.

**What remains open is the bar itself.** It now renders black against a black
sky, so it nearly vanishes in empty sky — but where it crosses Saturn it is
still a black slice out of the planet. Treatments (2) and (3) above are
untouched, and (3) is what still wants a trustworthy detector.

**Two claims here were over-general and are corrected in
`artifact_catalog.md` §4.2**, which characterises this artifact across its full
size range rather than in the middle of it: losses are **not** always quantized
to 16 lines (`C3442004` loses runs of 1–7), and §1.2's line-prefix decode did
not reproduce on four other products. The zero-data test in `_RAW` is the
reliable one. The 3.0% prevalence figure describes the block-loss flavour;
see §4.4 for the range.

---

## KI-26 — The dropout-band detector misclassifies in both directions; classification is unfinished

**Category:** Defect **Status:** Open — hand sort chosen instead **Found:** turn 12
**Where:** `src/voyager_flyby/bands.py`, `inv band-review`

`find_dropout_bands` is a candidate generator, not a classifier, and must not be
used as one. On review of `output/horizontal_band/` the user found false
positives on both sides and elected to hand-sort rather than keep tuning.

Known specific failures:

- Frame-wide negative pedestals leak through as huge "bands" — `C3502104_GEOMED`
  reports 786 rows at −71 DN, containing the planet. That is `triage`'s
  `dc_offset` class. The `MAX_FOOTPRINT_FRACTION = 0.85` guard missed it at 83%.
- 34 detected bands contain real scene content (>2% of pixels above 50 DN),
  worst `C3467705` at 20.5%. A true dropout is uniformly the pedestal, so these
  are something else — plausibly the archive's *incomplete lines*, a partial-line
  loss this detector was not designed for.
- Multi-dropout frames are under-reported: `C3343201_GEOMED` is threaded with
  ~8 thin dark lines and reports one 20-row band.
- False negatives exist, not yet characterised.

Two bugs were found and fixed along the way, both recorded in
`turns/12/artifact_catalog.md` §1.6 because both are easy to reintroduce. The
first is worth restating here: taking the threshold relative to the **frame's
own median** flags the *sky* on any frame where Saturn covers more than half the
width, because the planet becomes the baseline. That put ~2,100 false positives
into the first review render. The unit test that should have caught it used a
disc too small to move the median — it encoded the assumption rather than
challenging it.

**Prevalence figures are therefore provisional.** Current best: 439 frames
(3.0%) of 14,486. Superseded and wrong: 16.7%, 13.4% (both counted GEOMA's zero
padding), 17.5% (the baseline bug).

**How much this still blocks, after turn 12's second artifact batch.** Less than
it looks. The detector was on the critical path for `KI-25` because masking the
band out of the percentiles was assumed to need the band located first. It does
not — `turns/12/artifact_catalog.md` §5. What still needs a trustworthy
classifier is only the *cosmetic* half: filling the lost lines, and deciding
which frames lose enough of Saturn to drop. Both are optional and neither
affects the other 93% of the film.

Two of the specific weaknesses above are now partly explained. The 34 "bands
containing real scene content" and the under-reported multi-dropout frames are
both consistent with §4.1: line loss occurs at two granularities, whole
telemetry blocks and individual lines, and a detector tuned for the first will
mis-handle the second. `C3343201`'s ~8 thin dark lines are the fine-grained
flavour, not a failure to find one band.

---

## KI-27 — Vidicon read-out editing blanks 40–50% of 1,108 frames and relevels the rest of each one

**Category:** Limitation **Status:** Open (external) **Found:** turn 12, second artifact batch
**Where:** the source data; surfaces in `export` via the `p1/p99` stretch.
Full write-up: `turns/12/artifact_catalog.md` §3.

Saturn appears boxed in by a dark bar against each side of the frame. It is not
damage and not data lost in transit: **the spacecraft only ever read that part
of the vidicon.** To fit an image into a real-time downlink the Flight Data
Subsystem read out a centred window of each vidicon line and discarded the rest.
The label declares it — `EDIT_MODE_ID` — so unlike `KI-25` this artifact needs
no detector.

Measured in `_RAW`, before any processing, and matching the ratio in the label
exactly:

| `EDIT_MODE_ID` | n | raw samples read | GEOMED kept columns |
|---|---|---|---|
| `1:2` | 188 | 200–599 (400 of 800) | 263–732 |
| `3:5` | 920 | 160–639 (480 of 800) | 216–780 |

**1,108 of 14,486 `is_used` frames (7.65%)**; 592 of the 9,186 rendered video
sources (6.4%), in 28 stretches, the longest 208 consecutive frames — **6.9 s**
of screen time in one run.

The archive documents both the keyword ("the amount of data read from an
imaging instrument's vidicon", `DOCUMENT/PDSDD.TXT`) and the flight modes
("centered frame, 480 pix/line", `CATALOG/VG1NINST.CAT`). Every edited mode is
`REALTIME`; the full-frame mode is `RECORDED DATA PLAYBACK`. Confirmed against
our own data — not one edited frame is a tape playback.

**Two harms, and the larger one is not the bar** — same shape as `KI-25`. The
unread region is the darkest thing in the frame, so `p1` lands inside it and the
sky renders at 40–243/255 instead of 0–10/255. `C3559025` renders as near-white
sky. Edited and unedited frames interleave, so it flickers.

**The boxes are not placed to avoid Saturn.** The read window is always
geometrically centred on the vidicon; the scan platform was aimed at Saturn.
Recorded because the apparent intentionality makes this look like a pipeline
bug.

**Half fixed in turn 13.** Two separable treatments:

1. *Stop it setting the brightness.* **Built.** `normalize` excludes ROI pixels
   at or below `NORMALIZE_PEDESTAL_FLOOR_DN` from the percentiles, so the unread
   flanks no longer capture `p01`. Deliberately keyed on the pixel values rather
   than on `EDIT_MODE_ID`, which is what makes it right for the three frames of
   `KI-28` as well. Same change fixes `KI-25`'s relevelling. See
   `turns/13/plan.md`.
2. *Stop the bars being visible.* **Not built.** Crop the source to its read
   window and let the export's existing fill-with-`p01` path render the rest
   black. The crop is centred, so `center_row`/`center_col`, the SPICE geometry
   and the scale schedule are untouched, and the bars become the moving black
   margin `SPEC.md` already calls wanted. Deferred until the turn-13 render has
   been watched: with the sky now black the bars are much less obtrusive, and
   whether the crop is worth building is a viewing judgement.

No frame needs discarding: all 1,108 are good pictures transmitted narrow.

Related: `KI-28` (the label is not always right, so a treatment keyed on
`EDIT_MODE_ID` alone misses three frames).

---

## KI-28 — `EDIT_MODE_ID` is wrong on at least three frames

**Category:** Limitation **Status:** Open (external) **Found:** turn 12
**Where:** `image_metadata.edit_mode_id`, inherited from the PDS label

Three frames carry `EDIT_MODE_ID = "1:1"` and visibly carry the `3:5` side bars
of `KI-27`, with a kept window matching the `3:5` geometry to the pixel:

| product | time | left / centre / right DN |
|---|---|---|
| `C3517259` | 1980-11-20 14:54:11 | −164 / −4 / −171 |
| `C3517303` | 1980-11-20 14:59:47 | −178 / −1 / −146 |
| `C3535304` | 1980-11-26 15:00:35 | −177 / −5 / −146 |

Found by sweeping for a column-direction pedestal on frames the label called
unedited. **There may be more**: the test is masked on any frame whose
row-direction dropout already drags the column profile down, so this is a floor,
not a count.

**Consequence.** Any treatment keyed purely on `EDIT_MODE_ID` — including
`KI-27`'s crop — is right for 1,105 of 1,108 and silently wrong for these.

**Designed around in turn 13.** The brightness fix reads the pixels, not the
label, so these three are corrected like any other frame. This was a reason to
prefer that design, not merely a convenience of it.

Not fixable at source. If the crop is ever built, seed the window from the label
and **verify it against the pixels** rather than trusting it.

---

## KI-29 — Some telemetry arrives as random bytes, giving bright noise bands

**Category:** Limitation **Status:** Open (external) **Found:** turn 15
**Where:** the source data; surfaces in `export` via the `p1/p99` stretch.
Full write-up: `turns/15/artifact_catalog.md` §7.

A bright, visibly speckled band crossing the full width of the frame — sometimes
a thin bar straight through Saturn, sometimes a block over the lower third. It
is present in `_RAW`, so it is not introduced here.

**It is decoded noise, not a faint scene and not a pedestal.** Comparing a band
against clean sky in the same frame:

| | mean | std | adjacent-sample correlation |
|---|---|---|---|
| band | 123.7 | 75.3 | **+0.07** |
| clean sky, same frame | 11.4 | 2.7 | **+0.93** |

A uniform distribution over 0–255 has mean 127.5 and std 73.9; the bands match
both to within a percent and fill all eight octiles evenly. The receiver emitted
random bytes for those lines.

**This is the mirror image of `KI-25`,** and the pair should be read together:

| | in `_RAW` | after calibration | on screen | breaks the stretch by |
|---|---|---|---|---|
| `KI-25` dropout | exactly 0 | negative pedestal | black bar | dragging `p01` down |
| `KI-29` noise | uniform random 0–255 | positive level | white speckled bar | pushing `p99` up |

Turn 13's pedestal floor fixes the first and does nothing for the second.

**Prevalence not measured; six confirmed by watching** (`C3312248`, `C3314230`,
`C3361927`, `C3397333`, `C3430151`, `C3430157`). A census needs a `_RAW` sweep,
because **`GEOMA` destroys the signature**: interpolation manufactures
correlation, taking the same band from +0.07 in `_RAW` to +0.93 in `_GEOMED`. A
GEOMED-side substitute was tried and does not separate bright noise from a
bright planet.

**Not fixed, by decision (2026-08-26): document only.** Revisit with future work
item 5, which is where a list would be used — the symmetric treatment is to
exclude the band from the percentiles exactly as the floor does at the other end.

---

## KI-30 — The archive's `_CALIB` product renders 18 frames at half scale

**Category:** Defect **Status:** Open (external) — **excluded in turn 15**
**Found:** turn 15 **Where:** the PDS archive, `VG1/VG2-S-ISS-2/3/4/6-PROCESSED-V1.1`.
Full write-up: `turns/15/artifact_catalog.md` §10.

**This is a defect in the delivered archive, not in the spacecraft data and not
in this pipeline** — the only such finding in either artifact catalogue.

Within a run of otherwise identical wide-angle frames, one or two show Saturn at
half size, offset toward the upper-left. Adjacent frames are identical in every
label field — camera, filter, exposure, gain, scan mode, edit mode, plate scale
— 5.6 minutes apart, at the same distance, with the same SPICE-predicted radius
(86.1 vs 86.0 px). Saturn's angular size cannot change by 2× in 5.6 minutes.

Traced through the archive's own chain on `C3520513` (normal) vs `C3520520`
(affected), measured over the same sky area:

| stage | ratio affected/normal |
|---|---|
| `_RAW`, as received from the spacecraft | **1.007** — the same picture |
| `_CALIB` | **0.472** |
| `_GEOMED`, what we ingest | inherits it |

Calibration is a per-pixel operation and cannot resize an image, yet the `_CALIB`
product is geometrically shrunk. `GEOMA` then faithfully reprojected the wrong
picture. The `GEOMA.TAB` reseau tables are **not** the cause — they differ only
in the fourth decimal place. The photometry is affected too: peak DN drops to
0.75× on the affected frames.

**18 frames, all wide angle, 1980-10-31 to 1980-11-26** (17 of them between
11-21 and 11-26). Identified by a peak-DN cluster at 751–758 against 960–1000
for their neighbours, with nothing in between; each confirmed against same-day
same-configuration neighbours and by eye.

**Excluded in turn 15** rather than recovered: added to
`image_quality_labels.json` with `triage_class: "archive_half_scale"`, taking
`is_used` from 14,486 to 14,468. Recovery is *possible* — the `_RAW` data is
intact — but means writing our own calibration and geometric-correction path,
which is disproportionate for 18 frames and duplicates what the archive exists
to do. Recorded so the option stays open.

**Two detector failures on the way here, both worth not repeating:**

1. **Bounding-box extent flagged 389 frames, almost all false.** A single stray
   bright pixel corrupts a bounding box. The proof it was broken: it scored two
   *hand-confirmed* half-scale frames as **larger** than their neighbours. This
   is `KI-26`'s failure mode reached by a different route — the third time in
   this project that a plausible detector has been wrong in both directions.
2. **The `_CALIB` product was first read big-endian and one record late.** The
   label says `SAMPLE_TYPE = LSB_INTEGER`, image at record 2 of 802×1600. The
   byte-swapped read produced *plausible-looking* images — faint solarised
   banding was the only tell — and would have supported the same conclusion for
   the wrong reason. Read the label before trusting a binary product; a
   plausible image is weak evidence that the read is right.

**Worth reporting upstream.** Reproducible from the volume's own `_RAW` and
`_CALIB` products; the PDS Ring-Moon Systems Node would plausibly want to know.

**A 19th frame (turn 43): `C3517259_GEOMED`**, wide angle CLEAR, 1980-11-20
14:54:11, 2.88 s. Bryce saw Saturn halve in size for one frame of the colour
film (CLEAR gap fill, video ~2:30). Measured in the GEOMED pixels: lit area
(DN > 300) 4,093 px against 18,414–18,875 for the same-configuration frames
either side, an area ratio of 0.22, i.e. 0.47× linear — the same 0.472 as the
original 18. Its placement zoom (3.720) matches its neighbours' (3.715, 3.722),
so the pipeline drew it correctly; the source is half-scale. The turn-15
detector missed it because its peak DN is 997, not ~750: the frame clips, so
the 0.75× photometry drop that identified the others does not show. A lit-area
dip against neighbours (below 0.5× the median of ±4 frames) across the whole
colour film flagged 22 other frames; by eye none is half-scale (they are
composites whose channels share only a sliver of canvas, Saturn cut by the
frame edge, and the `KI-70` switch). So the lit-area test finds this class on
clipped frames where peak DN cannot, but it is not a detector to trust alone.
Excluded in turn 43 like the others: a `verdict: "bad"`, `triage_class:
"archive_half_scale"` entry in `image_quality_labels.json`, then `inv
mark-dirty qc` and the `orb_matches` re-run it forces (`KI-68`).

---

## KI-31 — Registration's confidence measure was evaluated at the negated shift

**Category:** Defect **Status:** **Fixed in turn 19** **Found:** turn 19
**Where:** `src/voyager_flyby/register.py` → `agreement`

`agreement` is the correlation coefficient between two patches once one has been
shifted onto the other, and it is the only thing registration uses to decide
whether a measurement is real. It rolled the patch **the wrong way**.

`correlate` returns the *negative* of b's content shift, so undoing that shift
means rolling b **by** the returned value; the code rolled it by the negation, so
every pair was scored at twice the wrong offset. Measured on a pure 40 px shift
of a noise field:

| | correlation coefficient |
|---|---|
| at the true peak | **0.0023** |
| at its negation | **0.9972** |

**Why it survived a full turn and a render.** The chain's steps are usually
small, and at a small shift a patch correlates nearly as well at `+d` as at `−d`
— so the score looked healthy (median 0.841 on accepted pairs) and the bug was
invisible on exactly the frames it did not matter for. What it actually did was
**reject the pairs with large real motion**, because those are the ones where
`+d` and `−d` are far apart. Turn 18 held 686 frames, 647 of them for "weak
agreement" at a median score of 0.058; re-measuring a sample of them with the
sign corrected gives a median of **0.94**, and every pair sampled clears the
threshold. Most of that population was never weak.

This is the third time in this project that a plausible-looking number has been
wrong in a way that only showed up on the cases it was meant to catch — after
`KI-26`'s band detector and `KI-30`'s half-scale scorer. The pattern is the same
each time: the measure was validated where it agreed with expectation and never
against a case with a known answer. The regression is
`test_agreement_is_evaluated_at_the_shift_it_was_given`, which uses a 40 px shift
precisely because a small one would pass either way.

---

## KI-32 — Large frame-to-frame shifts near closest approach are applied with nothing to gate them

**Category:** Compromise **Status:** **Retired (turn 42)** — concerned the frame-to-frame `register` stage, which no longer exists **Found:** turn 19
**Where:** `SPEC.md` § Frame-to-frame registration

Turn 19 removed both of registration's defences at the user's instruction: the
bounded search (which was truncating real motion of 230–260 canvas px) and the
agreement gate (which was refusing 7.5% of frames and leaving them showing their
full original jitter). Agreement now *selects* among candidate peaks instead of
vetoing them, and that recovers most of what the gate was costing — but selection
cannot decline. Whatever wins is applied.

Measured over the 9,096 chained frames:

| | |
|---|---|
| steps over 200 canvas px | **256 (2.8%)**, median agreement 0.78 |
| where | regime B near closest approach — 111, plus 141 in regime A |
| relative to the subject | median **0.59 × Saturn's displayed diameter** |
| effect on the applied correction | p99 step **443 canvas px**, against turn 18's 101 |

**It shows on screen, and only where predicted.** Measuring Saturn's movement
between consecutive output frames on the rendered film, against the previous
render over the same seeded sample:

| segment | median | p90 | p99 | max |
|---|---|---|---|---|
| approach NA | 3.17 → 2.45 | 103.96 → 31.16 | 408 → 139 | 409 → 162 |
| **closing WA** | 21.97 → 11.64 | 178.86 → 135.98 | **543 → 772** | **731 → 1219** |
| receding WA | 3.30 → 3.31 | 6.79 → 6.34 | 111 → 12.4 | 121 → 28.3 |
| departure NA | 3.09 → 3.07 | 6.68 → 6.48 | 77 → 62 | 83 → 76 |

Three regimes improve on every statistic. The closing wide-angle segment improves
at the median and p90 — it is half as shaky most of the time — while its **worst
frames get worse**, to a single-frame jump of 1,219 canvas px. That is this issue
and nothing else: regime B is where the ungated large shifts are.

**The obvious explanation is not supported.** A shift of 0.59 diameters is
exactly the scale at which one ring could match another, which would be a
textbook self-similarity failure. But a spurious ring match has to lie *along*
the ring plane, and these do not: median 36.5° away from it, against 45° for
uniformly random directions and 28% within 25° either way. Whatever is producing
them, it is not simply the rings aligning with themselves.

They may also be real. Near closest approach the geometry changes fastest and the
scan platform slewed most, and `KI-5`'s error is a distribution whose tail was
underestimated once already. What is certain is only that nothing distinguishes
the two cases at present.

**Why it is accepted rather than fixed.** Every mechanism that would catch it is
one the user removed on purpose, and the alternative — refusing the frame — is
what turn 18 did, at a cost of 7.5% of frames showing raw jitter. The materials
to investigate are stored per frame (`shift_drow`, `shift_dcol`, `agreement`,
`candidate_rank`), so the population is a query rather than a re-measurement. A
physically-motivated bound derived from `KI-5`'s *measured* error distribution
would be a different thing from the arbitrary one that was removed, and is the
obvious next move if the film shows this.

**It did, and it is worse than "one bad frame."** Turn 21 localized a
user-reported failure to frames 05143–05419 of a subsequent render and found
this segment's worst frames are not isolated large jumps that the drag then
bleeds off — the applied offset balloons early in the segment and **stays
elevated for all 276 remaining frames** rather than decaying back to baseline,
consistent with a self-sustaining loss of lock rather than independent bad
correlations. See `KI-34` for the full writeup (real data gaps up to 13h were
checked and ruled out as the sole cause).

---

## KI-33 — `notebook-centering`'s correlation-surface panel assumes its `df` ordering matches `register`'s chain, unverified per-frame

**Category:** Compromise **Status:** **Retired (turn 42)** — `notebook-centering` was retired with `register` **Found:** this session
**Where:** `src/analysis/notebook_centering.py` (panel 6)

The panel reconstructs the exact working-scale patches `register.py` compared
for a selected frame, by taking `df.iloc[frame_number - 1]` as "the previous
frame in the chain" and pulling that row's accumulated offset
(`register.canvas_drow/canvas_dcol`) as the search's starting point. That is
only correct if `df`'s row order — time-ordered, restricted to
`export.select_frames` frames that also have a computed CoG — exactly matches
`RegisterStage.frames()`'s own traversal, which runs over *all* of
`export.select_frames` regardless of whether CoG is null.

It happens to hold today: every one of the 9,168 `export.select_frames` rows
also has a non-null `image_cog` row, verified by direct count while building
the panel. If a future re-run ever left some export-selected frame without a
CoG (a failed load, a zero-mass frame), that frame would silently drop out of
`df` while staying in `register`'s chain, and the panel would reconstruct the
*wrong* pair for whichever frame lands at its old position — with no error, just
a mismatched surface. The panel does not check `chain_id` or otherwise verify
adjacency before assuming it.

**Why left open.** Fixing it properly means resolving "previous chain frame" by
querying `register` for adjacency (or storing an explicit predecessor id) rather
than by position, which is more machinery than a diagnostic notebook panel
warrants unless the assumption actually breaks. Recorded here so that if panel 6
ever shows an inexplicable surface, the coverage assumption is the first thing
to check.


## KI-34 — Registration whitening is now γ=0.25 (was full PHAT); a real improvement on one pair, a real regression on the closing-WA tail

**Category:** Compromise **Status:** **Retired (turn 42)** for the film — the retired `register` stage; the annotation tool's auto-register still uses γ=0.25 **Found/adopted:** turn 21
**Where:** `register.correlation_surface`, `config.REGISTER_WHITENING_GAMMA`

`correlation_surface` divides the cross-power spectrum by its own magnitude at
every frequency (`R / |R|`) — classic phase correlation, sometimes called
"PHAT". Every spatial frequency ends up weighted equally, however strong or
weak (however noisy) its real content was. That is what gives sharp, sub-pixel
peaks on a normal pair, and it is also a known, named weakness: a frame with a
lot of weak, uncorrelated high-frequency content (sensor noise, cosmic-ray
hits, faint fixed-pattern texture) gets amplified to compete on equal footing
with the real, larger, correlated feature — here, Saturn's disk.

**One measured case, not a survey.** Frames 02135→02136 of the
`export_saturn_stabilized_20260902_042312` render
(`C3341127_GEOMED`→`C3341133_GEOMED`, a GREEN→UV filter change 4m48s apart) is
the one pair actually measured wrong end to end in turn 21. On it, full
whitening (γ=0 below) never puts the correct answer anywhere near the top of
the surface — it ranks **1,142nd of 1,048,576** surface pixels, outside even
the top 200 separated local maxima — so the pipeline's 12-candidate shortlist
never contains it, and the frame it picked instead scores 0.11 real-pixel
agreement (`register.agreement`), against **0.92** at the true offset. This is
a *different* failure from `KI-32`'s: not a shift picked wrong from a shortlist
that had the right answer, but a shortlist that never had it, and it happens
51 days before closest approach (`KI-32`'s tail is concentrated near it), so
faint/filter-changed frames are a distinct source of bad correlations from
large real slews.

**What was tried, informally, and not adopted.** Generalizing the whitening to
`R_γ = R * |R|^(γ-1)` — γ=0 is today's full whitening, γ=1 is ordinary
(unwhitened) cross-correlation, γ in between interpolates — is the standard
"Generalized Cross-Correlation" family (Knapp & Carter 1976). On this one pair,
γ=0.25 alone moves the top peak from 0.00 to 0.92 real-pixel agreement, landing
almost exactly on the offset a brute-force ±15px search independently confirms
is best.

**Adopted as the default anyway, on more than one pair but still less than a
real validation.** `config.REGISTER_WHITENING_GAMMA = 0.25` as of turn 21
(`register.correlation_surface(a, b, gamma=...)` reads it when `gamma` isn't
given explicitly). Before adopting, the *whole archive* was re-registered at
γ=0.25 in a separate DB copy and compared against the live γ=0.0 table:

| | γ=0.0 | γ=0.25 |
|---|---|---|
| unmatched frames | 59 (0.6%) | 144 (1.6%) |
| median applied offset | 142.5 px | 126.0 px |
| p99 applied offset | 1,132.6 px | 2,124.9 px |
| max applied offset | 2,022.8 px | 2,941.1 px |
| agreement (median) | 0.990 | 0.990 |

That is a real archive-wide comparison, not the single pair that motivated the
idea — but it is still not the labeled good/bad-pair validation set described
below as what closing this properly needs, and the table itself shows the
adoption is **not a strict improvement**: the bulk of the distribution is
essentially unchanged (median offset actually improves slightly), but the tail
is worse on both measures that matter — more frames match nothing at all, and
the worst applied offsets are worse than before, some by close to 1,000 px.
Adopted anyway, on the user's judgment after watching the full rendered video,
with this table and the finding below in front of them.

**Confirmed regressing `KI-32`'s already-known "closing WA" tail by name.**
Investigating a user-reported failure at frames 05143–05419 of the γ=0.25
render (`export_saturn_stabilized_20260909_042232_gamma025`) found it is
exactly the "closing WA" segment `turns/19/brief.md` §4.4's table already
flagged as the one segment turn 19's design made worse, not better (p99
543→772, max 731→1219 canvas px, at γ=0.0). At γ=0.25 it is worse again: the
accumulated offset from SPICE balloons from ~90 canvas px to 800–2,900 canvas
px starting at frame 05143 and **never recovers** for the remaining 276 frames
(43% unmatched) up to the dwell cut. Two things ruled out, two things found:

- *Not* an artifact of the camera-by-date rule starving this stretch of
  frames — narrow-angle images exist throughout this window (125
  `is_used=1` in it) but including them would not have closed any of the
  large real-time gaps: the same ~15 gaps over 1,000s (up to 47,040s / 13h)
  appear whether or not NA is included. The gaps are real, external, and
  outside anything this pipeline controls.
- *Is* a period of fast-changing real geometry: distance drops from 4.5M km
  to under 1M km and Saturn's canvas-space apparent radius grows from ~700 to
  over 1,300 px across this stretch — real frame-to-frame motion here is
  large by construction, gaps or no gaps.
- The failure looks like a **self-sustaining loss of lock**, not a string of
  independent bad frames: the first degraded correlation (frame 05143,
  agreement 0.59, a low-ranked candidate) follows a 69-minute real-time gap,
  but the very next frame — at ordinary ~5-minute cadence — already shows a
  362 px shift. Once the chain's corrected centre drifts off Saturn's true
  position, the next search starts from that bad position and is itself more
  likely to fail, with nothing but the slow (α≈0.023/frame) CoG drag pulling
  back — and new large perturbations arrive faster than 277 frames of drag can
  bleed off a few-thousand-pixel error.
- Not yet determined whether γ=0.25 specifically *causes* more of these
  self-sustaining episodes, or just fails to help once one starts, the way it
  helped the motivating GREEN/UV pair. Diagnostics only; no fix attempted.

Other directions discussed, further off and also not attempted:

- **Smooth the magnitude before dividing** (the SCOT variant) rather than
  exponentiating it — divide `R` by a locally-averaged `|A|·|B|` instead of the
  instantaneous per-pixel value, so an individual frequency bin that happens to
  have near-zero power in both spectra doesn't get divided up to full unit
  weight. This targets the specific instability more precisely than a flat γ,
  which softens everywhere, including frequencies where full whitening's
  precision is actually earning its keep.
- **Coherence-weighted (maximum-likelihood) weighting** — down-rank frequencies
  where the two spectra don't actually agree, estimated via local coherence
  (itself needing the same neighborhood-smoothing as SCOT, since a single
  complex sample has trivial coherence 1). More powerful, more machinery.
- **A spatial-frequency bandpass** keyed to Saturn's known apparent radius
  (already in `spice_geometry`), suppressing frequencies finer than the
  disk/limb scale — which is mostly where sensor noise and cosmic-ray hits
  live — before whitening at all. Complementary to any of the above, not a
  replacement.

**What closing this properly needs.** Rebuild a labeled pair set (good and bad,
including both this entry's motivating pair and the closing-WA episode above
as regression cases — the turn-20 `notebook-register` plan's
`remeasure_pair`/candidate-shortlist view is the natural place to do this
from), sweep γ (and ideally SCOT) against it, and check which one actually
reduces `KI-32`'s closing-WA tail rather than deepening it. The sustained-loss-
of-lock mechanism above is arguably the more important half of that work: it
suggests the real fix may not be in the whitening exponent at all, but in
giving the chain a way to recover once it starts drifting — a velocity-aware
prediction instead of pure previous-frame, a faster drag or an outright reset
when agreement stays low for several consecutive frames, or falling back to an
uncorrected SPICE placement rather than carrying a bad offset forward. None of
that is designed or attempted here.


## KI-35 — Closing-WA loss of lock: a clamp and a CoG-proximity prior, measured — a real improvement, not a cure

**Category:** Compromise **Status:** **Retired (turn 42)** — concerned the retired `register` stage
**Where:** `stages/register.py` (the clamp), `register.select_shift`/
`measure_chain_step` (the prior), `config.REGISTER_MAX_OFFSET_PX`/
`REGISTER_ANCHOR_PRIOR_SIGMA`/`REGISTER_ANCHOR_PRIOR_WEIGHT`

Turn 21 built two mitigations for `KI-32`'s self-sustaining loss of lock
(§ the entry above), both specified directly by the user rather than derived
from a validation set — recorded as such, not dressed up as measured
conclusions.

**The clamp.** The chain's cumulative offset from SPICE is radially capped at
`REGISTER_MAX_OFFSET_PX = 1,000` canvas px, applied after the chain step and
the drag both run, direction preserved. 1,000px is half the 2,000px canvas —
past that point a "centred" placement's centre has left the canvas outright —
and is far above any *legitimate* correction's scale (`KI-5`: SPICE's own
error is tens of px; turn 19's largest confirmed-real single-step motion was
230–260px), so it costs nothing on a frame that's actually working. It is a
safety net, not a fix: a clamped frame is still wrong for as long as the
underlying error persists, just bounded rather than unbounded. It also
backstops a bad CoG jump, not only a bad correlation, since it runs
unconditionally (`seeded`/`chained`/`unmatched` alike), same as the drag.

**The CoG-proximity prior.** `select_shift`'s candidate ranking (previously
pure real-pixel agreement) now adds a soft, continuous bonus for peaks closer
to the CoG-based drag target:

```
candidate_score = agreement + REGISTER_ANCHOR_PRIOR_WEIGHT
                               * exp(-(distance_to_anchor / REGISTER_ANCHOR_PRIOR_SIGMA) ** 2)
```

Deliberately *not* the same idea as `KI-34`'s temptation to smooth the CoG
target first. That was proposed, then rejected by the user with a specific,
checked reasoning: CoG drifting gradually as Saturn's orientation to the
spacecraft changes is real signal, not noise, and smoothing would fight that;
CoG's two actual failure modes are noisy images (fine unless Saturn's disk is
*small*) and truncation (Saturn *large* in frame — this segment's regime) —
and there's no reason to think CoG itself degrades in the second case.
Checked directly against frames 05100–05440: raw CoG's own frame-to-frame step
is *smaller* in the large-Saturn "bad" stretch than in the clean stretch
before it (median 62.5px vs 111.3px), and only weakly correlates with Saturn's
canvas-space size (r=0.24) — CoG stays comparatively stable exactly where the
correlator doesn't. So the prior reads raw, already-computed
`image_cog.cog_row`/`cog_col` directly; no new precompute step, table, or
column.

`SIGMA = 1000/sqrt(ln 10) ≈ 659.0` solves `exp(-(1000/sigma)**2) = 0.1`
exactly — gentle at ordinary distances (0.977× retained at 100px) and fades
hard past a few hundred px. `WEIGHT = 0.5`, read as 0.25× the correlation
coefficient's true range (`[-1, 1]` → range 2; if the user meant the
practically-observed range instead, `WEIGHT` would be 0.25 — flagged, not yet
resolved either way). The *reported* `agreement` — also
`REGISTER_MIN_AGREEMENT`'s threshold and the diagnostic column the rest of
this file relies on — is never touched by the prior; only the ranking that
picks which candidate wins uses the combined score.

**Not a subtle nudge, and said so before building it.** At `distance=0` the
prior adds a full `+0.5` to a candidate's score — a spurious, low-confidence
candidate landing near the anchor (agreement ~0.05) would score 0.55,
comfortably beating a real match at modest distance and middling agreement
(agreement 0.4 at 700px scores ≈0.56, barely ahead). This is a real,
first-order effect on selection near the anchor, called out in
`turns/21/brief.md` §3.2 as something to check against the archive, not
assumed benign because the arithmetic is tidy.

**Validation status: real improvement, not a cure.** Checked with unit tests
(the prior never overrides a decisively better real match — turn 19's lesson
applied to it; the clamp preserves direction and fires unconditionally), then
with a full archive rebuild (also carrying the moved camera cutover, so frame
counts differ from earlier entries — 8,808 rendered frames, not 9,168):

| | γ=0.0, original | γ=0.25 alone | turn 21 (γ=0.25 + clamp + prior) |
|---|---|---|---|
| unmatched | 59 (0.6%) | 144 (1.6%) | **7 (0.08%)** |
| p10 agreement | 0.832 | 0.830 | **0.890** |
| max applied offset | 2,022.8px | 2,941.1px | **1,000.0px** (clamp exact) |
| frames >1,000px | 111 (1.2%) | 213 (2.3%) | **2** (rounding at the boundary) |

The specific frames 05143–05419-equivalent segment (same product ids/time
window, now at different frame numbers after the cutover move): unmatched fell
from 120/277 (43%) to **7/277 (2.5%)**, and the offset never exceeds 1,000px.
**Not a clean recovery, though**: the offset still runs elevated (>300 canvas
px) for 188 of 277 frames, and the longest unbroken elevated run is 42 frames
— down from 276 straight before, but the segment does not settle back to the
~100px archive baseline the way a healthy chain does. Visual spot check (two
consecutive frames inside the old failure window, `C3485602`→`C3485608`)
confirms it plainly: a real ~370px measured step, but Saturn's screen position
stays continuous between the two frames rather than jumping.

So: genuinely large, measured improvement — the loss-of-lock mechanism
`KI-32`/`KI-35` describe is now bounded and far less frequent, not just
theoretically mitigated — but the underlying tendency to drift under
sustained real motion is still there, contained rather than fixed. Rendered
into `output/export_saturn_stabilized_20260912_155048/video.mp4` (9,258
frames, annotated by default per turn 21 §0).

**Pushing the prior harder makes it worse, not better — measured, not
assumed.** Tried weight×1.33, sigma×0.67 (0.665, 441.5) on a DB copy, same
archive rebuild method as above. Regressed on every measure, both
archive-wide and on the closing-WA segment specifically:

| | weight=0.5, σ=659 (adopted) | weight=0.665, σ=441.5 |
|---|---|---|
| archive unmatched | 7 | 9 |
| archive p99 offset | 571.0px | 797.2px |
| archive frames >1,000px | 2 | 4 |
| segment median offset | 419.7px | 573.7px |
| segment frames >300px | 188 (67.9%) | 216 (78.0%) |
| segment longest run >300px | 42 | 58 |

So leaning harder on the same lever backfires — and not just observed, the
mechanism is checkable directly. The two Gaussians (weight=0.5/σ=659 vs.
weight=0.665/σ=441.5) cross at **318 canvas px**: below that distance the
stronger/narrower prior gives *more* credit than before to a candidate near
the anchor; beyond it, it gives *less* credit than before to a candidate far
from the anchor — narrowing is not "stronger everywhere," it is a trade that
depends on where the true answer actually sits relative to the anchor.
Reconstructed directly from stored columns (no correlation recompute needed:
`anchor = previous_offset - target`, compared against the stored winning
`shift_drow/dcol`) for the 268 chained frames in the closing-WA segment: the
**winning candidate sits a median 360px from the anchor**, and **57% of the
time it is beyond the 318px crossover** — only 8% sit under 100px, where a
tighter prior would actually have helped. Near closest approach, real Saturn
motion routinely puts the true answer several hundred canvas px from wherever
the raw per-frame CoG happens to be at that instant, so a prior that trusts
the anchor *more* and penalizes distance *harder* is backwards for the
majority of frames in exactly this regime. This is the concrete evidence that
motivated turn 22 to pursue a fundamentally more accurate anchor (a geometric
limb fit, replacing or supplementing CoG) rather than continuing to tune
`WEIGHT`/`SIGMA` — the anchor's *per-frame precision* is the limiting factor,
not how hard the prior leans on it — see `turns/22/brief.md`. Not adopted; the
DB copy (`scratch/voyager_cache_strong_prior.sqlite`) was not promoted to the
main cache, and no video was rendered from it.

**What closing this properly needs.** The `WEIGHT` range ambiguity (§ above)
is still open — resolving it wants a labeled pair set, not another
single-segment read. `KI-32`'s own list (a velocity-aware prediction, a faster
drag, an outright reset after sustained low agreement) is still the deeper
fix; the clamp and the prior are measured, working damage control around the
same unaddressed mechanism, not a replacement for it.


## KI-36 — Rotation zeroed during untrusted pointing read as a tilt snap/wobble; now carries the last trusted value forward

**Category:** Compromise **Status:** Fixed in turn 23 for `KI-16` clusters; the
degraded window is improved, not closed **Found:** turn 7 (as a disliked
side effect, never formalized); revisited turn 22, fixed turn 23

Turn 7's `rotation_for` returns exactly `0.0` whenever `centering != "saturn"`
(a `KI-16` pixel-contradicted frame, or a `KI-7` degraded-pointing window),
reasoning that a record too untrusted to centre on is too untrusted to rotate
by — sound, but the visible result is a snap from the held target angle down
to 0° and back. Turn 7's own commit message already said "I don't like the 0
angle tilt, we need to fix that"; it was never formalized as an issue or
revisited until a user-provided list of specific frame ranges in turn 22
("tilted to the right", "wobbles") gave something concrete to check against.

**The fix (turn 23): carry the last trusted rotation forward instead of
resetting it** — `config.SCALE_ROTATION_CARRY_FORWARD`, on by default.
`rotation_for` itself is untouched (still pure, still tested at exactly
`0.0` for any non-`"saturn"` centering); the override lives in
`SaturnCenteredScaledStage`'s own sequential loop, the same "don't reset what
was already trusted" pattern `register` already uses for `unmatched` frames.
It runs over *every* `is_used` image in true time order, both cameras,
whether or not the export selects them — Saturn's true tilt does not depend
on which camera happened to observe it — and seeds correctly from the
database on a resumed run rather than starting blind.

**Verified against the user's own list, four frame ranges, one render each
side of the change:**

- Three short `KI-16` `contradicted` clusters (5–10 frames each, ordinary
  dates) — **fully fixed**, confirmed by the user, no further remediation
  needed.
- The three-day degraded window (1980-10-29..31, ~90 rendered frames) —
  **improved, not fixed**. The held level is now roughly right (matches the
  ~17–20° trusted values at the window's edges) instead of snapping to 0°,
  but a real, visible residual wobble remains within the window.

**Why the residual wobble resists this fix, checked rather than assumed.**
Two things are wrong in this window, not one:

- Position is confirmed badly wrong, directly: `register`'s translation
  correlator (which does not gate on `centering`) applies corrections of
  **300–430 canvas px** between consecutive frames here, at **0.97–0.99
  agreement** — high-confidence evidence that real image content is moving
  by a huge amount, which "source-centered" placement does nothing about.
- Rotation is *also* wrong, and not merely noisy: the raw (untrusted)
  `pole_pos_angle_deg` sits at **~27–28°** throughout the window, while the
  trusted values immediately either side of it are **~17–20°** — a ~9°
  baseline offset. The borrowed C-matrix isn't a degraded version of the
  right twist, it's tracking a different, wrong one, smoothly.

So a single frozen value can hold the right *ballpark* but cannot track
whatever the real physical tilt is doing frame to frame during the window,
because nothing here measures it directly — the same shape of gap `KI-7`
already describes for position, now confirmed for rotation too.

**Not fixed further, on purpose — the fix is parked on `KI-7`/turn 22, not
built standalone.** The natural analogue exists already: `register` doesn't
trust SPICE's position here either, it measures the real frame-to-frame shift
from image content. The same idea works for rotation (log-polar phase
correlation is the standard technique — it turns rotation into a translation
problem the existing FFT machinery already solves), and turn 22's limb-fit
would need to locate the ring/limb edge per frame anyway for its own reasons;
a full ellipse fit recovers orientation close to a free byproduct of that,
rather than requiring a bespoke rotation-registration system. `register`'s
0.97–0.99 agreement in this exact window is a good sign the underlying image
content is fine and well-correlated — not a noise problem, just a missing
measurement.

**Measured in turn 39** (`src/frame_checks/`, off to the side). The residual wobble in this window
is a per-filter pattern. Outside the window the twist differs between the filters of a colour
sequence (around frame 4150: blue 19.6°, violet 17.1°, orange 18.4°), and the single carried-forward
value, 19.83°, erases that. Rotation measured from image content gives about −2.2° for violet,
−0.4° for orange and +0.6° for blue, in line with the seven violet pins set by hand (−2.0 to
−3.0°), and cuts the ring long-axis scatter from 1.18° to 0.32°. Not applied to the film. See
`turns/39/results.md`.

Standalone, this is not worth building: the residual affects ~90 of 9,258
frames (~1% of the film, ~3 seconds). Bundled into turn 22, the marginal cost
is low. Decision: **wait and see whether turn 22's center-only limb fit works
well; if so, extend it to report orientation and apply it here, rather than
building a dedicated fix now.**


## KI-37 — The filter-comparison video reuses per-image normalization, which can mask the brightness differences it exists to show

**Category:** Compromise **Status:** Open, by design (turn 24) **Found:** turn 24 build

`inv filter-compare` (`voyager_flyby.filter_compare`) renders a six-pane grid
video comparing how BLUE/VIOLET/GREEN/CLEAR/ORANGE/UV actually look, to
inform the photometric design of the analysis-by-synthesis renderer discussed
in `SPEC.md` *Not built* (limb-fit entry) and future-work item 6 ("Reconcile
the spectral filters"). Each pane is stretched by its own frame's `(p01,
p99)` from `histogram_norm` — the same per-image percentile stretch every
other render in this project uses.

That consistency was a deliberate, explicit call (`turns/24/brief.md` Q4: the
user chose it over a global or raw-DN alternative). Its cost: a per-image
percentile stretch normalizes away much of the *absolute* brightness
difference between filters — exactly the signal item 6 wants measured. What
survives the stretch is still informative (contrast, relative disk/ring/sky
balance, artifacts visible per filter), just not an absolute-DN comparison.

There is also no staleness cutoff on the nearest-frame match per filter
(`turns/24/brief.md` Q3, also deliberate) — a pane can be drawn from a frame
hours, or in a sparse stretch of the mission, more than a day away from the
nominal instant. Acceptable for this tool's purpose (comparing filters to
each other, not reconstructing one moment), but worth remembering when
reading a specific grid frame: the six panes are not necessarily simultaneous.

**Closes when** item 6's actual measurement/reconciliation work happens and
needs raw or globally-stretched panes instead of this tool's default. No
measurement or ROI extraction was built this turn (`turns/24/brief.md` Q6,
explicitly deferred) — this entry covers the video only.


## KI-38 — CLEAR frames from the approach phase are genuinely overexposed at source, not a normalization bug

**Category:** Limitation **Status:** Open — measured, not fixed **Found:** turn 24, via `inv filter-compare`

Watching the turn-24 filter-comparison video, the user spotted CLEAR panes
that render washed out — Saturn's disk flat white with the banding other
filters show gone — and asked whether it's real saturation or an
under-scaled stretch. Measured, not guessed: it is real, it is source-side,
and this pipeline's normalizer cannot fix it because there is very little
contrast left in the calibrated data by the time it arrives.

**Measured on one instant** (six filters, images minutes apart,
1980-08-23 ~21:00): the fraction of *disk* pixels (inner 80% of the
SPICE-predicted disk radius, so rings/limb/background are excluded) sitting
within 10% of that frame's own `histogram_norm` ceiling —

| filter | frac. of disk within 90–100% of its own ceiling |
|---|---:|
| CLEAR  | 93.5% |
| GREEN  | 47.1% |
| ORANGE | 46.6% |
| VIOLET | 39.1% |
| UV     | 12.7% |

CLEAR's disk median DN (3233) sits almost exactly at its own frame's 99th
percentile (3250, from `histogram_norm`) — there is essentially no headroom
for any percentile stretch, subject-aware or otherwise, to recover.

**Root cause, traced to the exposure/scan-mode table, not to filter
throughput alone.** Grouping every `is_used` CLEAR frame by
`(exposure_duration, scan_mode_id)` splits the mission cleanly in two:

- **1980-08-23 → 1980-11-08** (approach, 141 frames): `exposure=5.76s,
  scan=5:1`, consistently.
- **1980-11-19 → 1980-12-15** (departure, 3,073 of 3,589 CLEAR frames — most
  of the archive): `exposure=2.88s/3.84s, scan=3:1` — shorter and faster.

The washed-out frame the user flagged (frame 2 of the comparison video,
1980-08-23) is from the first population. Frame 7, which the user correctly
judged to look fine, is not evidence the problem was already fixed — its
source is a one-off `exposure=1.44s, scan=1:1` frame (2 of 3,589 CLEAR
frames use that setting at all), not representative of either population.
Sampling 15 frames from the 141-frame approach population directly: **11 of
15 show 70–99% of the disk within 90% of ceiling**; a few don't (0.24–0.41)
— matching the user's own "often, not always."

**Why CLEAR specifically, and why the approach-phase table makes it worse
rather than better.** The CLEAR filter's passband is 0.28–0.64 µm — roughly
**4x the bandwidth of any single color filter** (each ~0.08–0.11 µm), per
the Voyager 1 Narrow Angle Camera instrument catalog
(<https://pds-rings.seti.org/voyager/iss/inst_cat_na1.html>, PDS Ring-Moon
Systems Node, citing Danielson et al., *Radiometric Performance of the
Voyager Cameras*, JGR 1981). For a broadly-reflecting sunlit target like
Saturn, CLEAR collects roughly 4x the photons per second any one color
filter does. The approach-phase table gives CLEAR *more* exposure than
VIOLET/GREEN (5.76s vs 1.92s) in the same repeating sequence, not less —
compounding the throughput difference instead of compensating for it. The
departure-phase table's shorter, faster-scan setting does not show the same
washout in a 40-frame random sample of that population (max measured
fraction 0.543, most well under that).

**Documented outside this project, not just inferred here.** Vidicon tubes
(Voyager's sensor, not a CCD) are documented to compress/bloom near
saturation rather than clip cleanly, and NASA's own photojournal caption for
a Voyager 1 Clear-filter image of Iapetus taken **1980-11-15** — days after
this dataset's closest approach, same mission, same filter — states plainly:
*"Even with the bright side overexposed, the dark surface is still not
visible."* (<https://science.nasa.gov/photojournal/iapetus-2/>)

**What was not found.** No literal digital-clip marker: `GEOMED` products are
already radiometrically calibrated floats (with a negative dark-current
pedestal), not raw 0–255 telemetry, and the PVL label carries no
`SATURATED`/`OVERFLOW`/`CLIP` field for the checked product. So this entry
can show the calibrated signal is compressed almost to nothing near the top
of its range, consistent with documented vidicon saturation behaviour — it
cannot point to a bit-for-bit "this pixel was clipped" flag, because the
data this project has access to doesn't carry one.

**Not this pipeline's normalizer's fault**, and not the same issue as
`KI-37`: `KI-37` is about a uniform *method* (per-image percentile stretch)
applied identically across filters, which can mask a real difference that
still has dynamic range to show. This entry is about there being very little
real dynamic range left in the source data itself for a large, identifiable
subset of CLEAR frames — no stretch, subject-aware or otherwise, recovers
detail that the vidicon's response already compressed away at acquisition.

**Relevant to the analysis-by-synthesis renderer** (the direction from this
session's earlier discussion, ahead of its own brief/turn): CLEAR is not a
uniformly-scaled version of the signal the other five filters carry. For
roughly two-thirds of the mission's calendar span (though a minority of
frame *count*, since imaging cadence sped up approaching closest approach)
it is a genuinely compressed, near-ceiling signal on the disk. If CLEAR is
used for training or matching at all, it likely needs separate photometric
treatment — a different response model, or exclusion during the
approach-phase window — rather than one shared brightness parameter across
all six filters.

**Closes when** — not attempted this turn (measurement only, per the
conversation that produced it). Candidates for a real fix, none built:
excluding or specially modeling the 141-frame approach-phase CLEAR
population in any brightness-sensitive downstream use; or, if the
renderer's photometric design needs it, a physically-motivated per-filter
response curve (not just a scale factor) that accounts for near-saturation
compression rather than assuming linearity end to end.


## KI-39 — The synthetic Saturn renderer has stated simplifications, not silently-accepted gaps

**Category:** Compromise **Status:** **Retired (turn 42)** — the synthetic renderer was retired (`retired/turn42/`)
**Found:** turn 25 build; revisited turns 26, 28

`inv synth-compare` (`voyager_flyby.experiments.synth_render`) renders a synthetic
Saturn from `spice_geometry`'s raw columns, side by side with the real
frame, across the whole mission. It is Phase 1 of the analysis-by-synthesis
direction (this session's earlier discussion; see `SPEC.md`'s *Not built*,
limb-fit entry): validate the model by eye before anything gets built to
search or fit against it.

**Closed in turn 26**, after the user watched turn 25's output and flagged
three things (no ring shadow, ring shape "a little off", no shading) — each
checked concretely before building anything, not assumed:

- ~~Terminator and disk oblateness computed independently~~ — closed. The
  disk is now genuinely ray-traced: every canvas pixel's camera ray is
  intersected with Saturn's real oblate spheroid
  (`spice_geom.ray_ellipsoid_intersection`), giving a true 3D hit point and
  normal. Shading is Lambertian against the real sun direction
  (`state_json.sun_from_saturn_km`), which produces the terminator directly
  — one model, not a 2D proxy clipped to a separately-computed oblate mask.
- ~~No ring shadow on the disk, no disk shadow on the rings~~ — closed, both
  directions. A ray from each lit disk point toward the sun, tested against
  the ring plane, casts the rings' shadow on the disk; the symmetric ray
  from each visible ring point toward the sun, tested against the spheroid,
  casts the disk's shadow on the rings. Both are opaque/binary in v1 — no
  partial attenuation, no penumbra from the sun's finite angular size.
- ~~Ring "shape" was actually a missing Cassini division~~ — closed, and
  worth recording precisely: the ring's *radial scale* was never wrong
  (measured against the real km ratios, matched to 3 decimal places before
  turn 26 started); what was missing was a real gap between the two bands,
  which touched directly at the middle boundary radius. `SYNTH_RING_BANDS`
  now carries the division's real inner/outer radii (117580/122170 km) as
  its own interval, and nothing is rasterized there.

**Closed in turn 28**, after the user asked directly whether the rings were
shaded and, correctly, whether shading would even be visible on something
flat — checked before answering: the rings were rendered as one flat
constant per band, always, regardless of illumination geometry. The
"no spatial gradient on a flat surface" intuition was right; it was hiding
two effects that don't need a gradient to be visible:

- ~~Ring brightness didn't scale with illumination angle~~ — closed.
  `synth_render.ring_illumination_and_face` computes
  `|dot(pole, sun_dir)|` (`= |sin(sun elevation above the ring plane)|`), a
  single frame-level scalar — a ring lit edge-on now renders far dimmer
  than one lit face-on, same Lambertian physics the disk already used, just
  without a spatial gradient since a flat ring's normal doesn't vary across
  its face.
- ~~Which face of the ring the camera sees was ignored entirely~~ — closed.
  If the camera and the sun are on the same side of the ring plane
  (`sign(dot(pole, camera_dir)) == sign(dot(pole, sun_dir))`), the rendered
  ring uses its lit-face brightness; otherwise it's scaled by
  `SYNTH_RING_BACKLIT_FRACTION` (0.2, untuned). About half of turn 27's
  5,184-image sweep (any `inclination`/`sun_elevation` combination with
  opposite sign) was actually in this backlit regime and had been rendered
  identically to the lit case.

**Still open, by design — the user's own explicit call in turn 28, not an
oversight:**

- **Real ring photometry.** `SYNTH_RING_BACKLIT_FRACTION` is a flat,
  untuned constant, not a measured translucency; there is no opposition
  surge (particles brightening sharply near zero phase angle from mutual
  shadow-hiding) and no genuine forward/backward scattering asymmetry.
  Turn 28's two fixes make the rings *qualitatively* more correct, not
  photometrically accurate.
- **Rings are two flat, infinitely-thin bands**, with a real gap at the
  Cassini division but still not the ring system's fine structure (the
  actual C/B boundary, the F ring, etc) — the same simplification
  `notebook-spice`'s wireframe overlay already accepts.
- **No latitude-dependent cloud-band texture on the disk.** Raised and
  explicitly deferred in `turns/26/brief.md` Q3 as a possible second reading
  of "no shading" — there is no SPICE field this could be derived from; it
  would need a fabricated or measured brightness-by-latitude profile.
- **`SYNTH_DISK_BASE` and each ring band's albedo remain untuned
  placeholders**, not fit to any real photometry — deliberate, per this
  session's "don't chase photometric realism yet" call, not an oversight.
  `KI-37`/`KI-38` are exactly why: cross-filter brightness isn't reconciled
  and at least one filter is genuinely overexposed for part of the mission,
  so tuning synthetic photometry against any one filter now would be tuning
  against a moving, partly-broken target.

Occlusion and ring shape were never actually on this list, in any turn —
occlusion is resolved exactly (ray/ring-plane intersection, not sampled),
and ring shape is exact projected points, not a fitted ellipse (turn 25's
own Q1, reaffirmed by measurement rather than revisited later).

**Turn 28 regenerated turn 27's 5,184-image sweep** with the fix, into a
new sibling directory (`output/synthetic_configurations_ring_shading/`) —
the pre-fix directory was left in place for comparison rather than
overwritten. It did **not** re-render `synth-compare`'s mission video,
which shares the same renderer and is affected by the same fix; that's
flagged as an open follow-up, not assumed.

**Closes when** — the remaining items matter once Phase 2 (matching a
synthetic render against a real frame, still not attempted) starts caring
about fine ring detail, disk texture, or calibrated brightness specifically,
or if cloud-band texture turns out to be what "no shading" meant and gets
its own turn.


## KI-40 — `register`'s degenerate-patch guard fires on a synthetic render's too-clean background

**Category:** Limitation **Status:** **Retired (turn 42)** — found by the retired synthetic-Saturn experiments; `register.py` is now used only by auto-register
**Found:** turn 29 build

`inv synth-translation-detect` (turn 29) is the first thing to actually feed
`register.prepare_working`/`select_shift` a synthetic render rather than a
real frame — and every well-framed, generously-sized configuration in the
turn 27 grid initially came back `ok=False, reason="no usable pixels"`,
regardless of how much real Saturn content was in the frame (checked
directly: one such failing case had 44.7% of its canvas covered by real,
bright disk content and still failed).

**Root cause, checked, not guessed:** `prepare_working`'s robust scale
estimate is a median absolute deviation:
`scale = median(|patch - median(patch)|)`. Whenever more than half a
patch's pixels equal the median exactly, that median-of-deviations is
itself exactly 0, and `prepare_working` treats a zero scale as a degenerate
patch, returning an all-zero array unconditionally — regardless of how much
real signal the *other* half of the frame carries. A synthetic render's
background is *exactly* 0.0 everywhere outside the disk/rings (no sensor
noise, no texture — genuinely, bit-for-bit, zero variance), so any
well-framed configuration with more sky than Saturn (the common case) hits
this exactly. A real Voyager frame never does: sensor read noise means even
"empty" sky has some pixel-to-pixel variance, so its MAD is essentially
never exactly 0.

**Mitigated, not fixed at the source:** `synth_translation_detect.add_noise_floor`
adds `NOISE_STD_DN = 1.0` of Gaussian noise to each rendered image before
handing it to `register` — the smallest amount found to reliably break the
degeneracy (`tests/experiments/test_synth_translation_detect.py`'s
`test_noise_floor_fixes_the_flat_background_degeneracy` reproduces the bug
and confirms the fix flips it). This is explicitly *not* a calibrated
sensor-noise model — just enough noise for `prepare_working`'s existing math
to see a nonzero scale, nothing more. `register.py` itself is untouched, by
this turn's own scope (`turns/29/brief.md`).

**Consequence, checked against the actual run:** before this fix, essentially
every generously-framed synthetic configuration failed trivially. After it,
a 30-configuration spot check (before the full run) showed 53% `ok=True`
with a **median recovery error under half a pixel** among those, and the
remaining failures were genuine `"no shift matches"` (agreement below
`REGISTER_MIN_AGREEMENT`) rather than the degenerate-background artifact —
a real, informative result instead of a uniformly trivial one.

**Closes when** — this is a real interaction between `register.py`'s
existing code and an idealized synthetic image, not specific to this one
experiment. Any future use of `register`'s correlator against a synthetic
render (e.g. a Phase 2 matcher, per this session's strategic discussion)
will hit the same thing and needs the same or a better mitigation.
Fixing it at the source (e.g. a small epsilon floor on the MAD scale
estimate, or a different robust-scale estimator) would be a `register.py`
change affecting the real pipeline, not attempted here.


## KI-41 — `select_shift`'s confidence gate lets through some large, confidently-wrong matches on low-texture frames

**Category:** Limitation **Status:** **Retired (turn 42)** — found by the retired synthetic-Saturn experiments
**Found:** turn 29 build, in the full 5,184-configuration `synth-translation-detect` run (not visible in the earlier 30-config smoke test)

Across the full run, 65.2% of configurations came back `ok=True`, and among
those the *typical* result is excellent (median error 0.27px, 76.9% under
1px). But 276 of the 3,379 `ok=True` rows (8.2%) have recovery error over
20px, up to 486px — `select_shift` reported a confident match
(`agreement` as low as 0.16-0.53, still above whatever gate `ok` uses) that
was simply the wrong peak.

**Pattern, checked against the annotated images, not just the numbers:**
these concentrate heavily at `distance_frac=2.0` (124/276) and
`distance_frac=1.367` (98/276), and are spread across both zero and
large offsets. Spot-checking the worst case
(`d2.00_i-60_az000_r45_or50_oc00_e15.png`, error 486px, agreement 0.41)
by eye: both predicted and true panes are almost entirely a shallow,
nearly-textureless brightness gradient (a ring edge sliding across most of
the frame at a large distance) with no sharp, unambiguous feature for phase
correlation to lock onto — a different failure mode than KI-40's exact-zero
background degeneracy. The genuine `ok=False` cases inspected the same way
look correctly identified: little to no true overlap between predicted and
true content (e.g. a bare limb sliver in one corner), and `select_shift`
correctly refuses rather than guessing.

**Not fixed:** turn 29's scope was validating the matcher against ground
truth, not improving it. This is exactly the kind of finding that scoping
was meant to surface before spending effort elsewhere.

**Closes when** — a future turn tightens the confidence gate (e.g. a
higher `agreement` threshold, or a secondary check using the geometry
`register` is also handed) or adds a texture/entropy pre-check that
declines to trust a match in a near-flat region regardless of `agreement`.
Until then, any consumer of `select_shift`'s `ok=True` output on a
low-texture frame (large `distance_frac`, ring-edge-dominated framing)
should not treat `ok=True` alone as sufficient confidence.

**Rechecked 2026-12-27.** The residual wobble in the degraded window was parked above on the turn 22
limb fit, which was rejected. It was addressed another way: `rotation_fix` (turn
40) measures rotation from the matches between frames, and an accepted episode
covers the window (film frames 4134–4223, 1980-10-29 to 10-31, peak −3.2°). Not
re-judged by eye since.

**Rechecked 2026-12-27.** Item 6 was superseded by the colour film (`FUTURE_WORK.md`), so no
reconciliation work is planned. This remains a limitation of the diagnostic
tool.

---

## KI-42 — `register_jump`'s correlator/anchor attribution is a heuristic, not an exact decomposition

**Category:** Compromise **Status:** **Retired (turn 42)** — `register_jump` was retired
**Found:** turn 30 build **Where:** `src/voyager_flyby/stages/register_jump.py`

Turn 20 (`turns/20/brief.md` §4.1) derived the drag's exact recurrence,
`e(t) = (1 - alpha) * (e(t-1) - shift(t) - Δtarget(t))`, and noted the rise
in `e` has two separable causes. `register_jump` classifies `attribution`
by the **relative share** of `shift_px` vs `dtarget_px`
(`shift_px / (shift_px + dtarget_px)` against
`REGISTER_JUMP_CORRELATOR_RATIO`/`_ANCHOR_RATIO`, 2/3 and 1/3) rather than
solving the recurrence exactly for each frame's true pre-drag contribution.
Chosen deliberately — turn 20 found a *fixed, absolute* px threshold does
not generalise across the 100–1,000+ canvas px range these events span, and
a relative ratio was the fix — but a ratio of the two raw magnitudes is
still an approximation to the recurrence's actual algebra, not a solution
of it.

**Also not accounted for separately: the offset clamp (`KI-32`/`KI-35`).**
`e`/`delta_e` are computed from `register`'s **stored, already-clamped**
`canvas_drow`/`canvas_dcol` — correct as a measurement of what the film
actually shows, but when the clamp fires (only at offsets exceeding
`REGISTER_MAX_OFFSET_PX` = 1,000 canvas px, rare in the post-`KI-35`
archive) the clamp's own contribution to `delta_e` is folded into whichever
of `shift_px`/`dtarget_px` the frame happens to classify under, not labelled
separately.

**Update (turn 33): the heuristic does not work.** `inv attribution-eval`
rendered the worst frames of each attribution class plus a `good` control
and the user reviewed them by eye: the labels were wrong and bore no
apparent relationship to what the frames show. The "reasonable first cut"
framing below was therefore too generous -- do not use `attribution` to
sort or prioritise frames. Cause not yet investigated (the ratio, the
clamp, or the premise that the two causes are separable).

**Consequence (original, turn 30 -- superseded by the update above).** `attribution` is a reasonable first cut for sorting
`worst_10pct`/`next_10pct` by eye (turn 30's whole point), not a certified
decomposition. A frame labelled `anchor` when the clamp actually did most of
the work would not be visibly wrong to a reviewer — the clamp only ever
*reduces* an already-large offset, so it cannot manufacture a jump that
was not there, only mask which stored term explains one that was — but the
label's reasoning should not be trusted past "which raw number was bigger."

**Closes when** a later turn either re-derives attribution from the
pre-clamp vector (recoverable, since the clamp is a simple radial scaling,
but not currently stored) or decides the heuristic is good enough and this
entry is marked accepted rather than open.


---

## KI-43 — the annotation tool's rotation/scale corrections don't propagate down the chain

**Category:** Limitation **Status:** Open (by design, turn 31) — since turn 40 a pin's translation carries to every linked frame through `orb_solve`; rotation and scale still do not
**Found:** turn 31 build **Where:** `src/voyager_flyby/annotate.py`, `register_override`

**Turn 40.** The film's position now comes from `orb_solve`, which has the pins inside its fit, so
a translation pin moves every frame linked to it and the "walk the fix forward" below no longer
applies to translation. A pin's rotation and scale are still its own frame's. `rotation_fix` now
corrects runs of wrong rotation automatically, and a pin that sets a rotation replaces that
correction for its frame only (`KI-64`).

`register`'s translation correction is **chained**: frame N+1 is measured
relative to frame N's already-corrected position, so a hand fix to one
frame is expected to need the same fix walked forward through the rest of
a bad run (`turns/31/brief.md` §B, resolved as: fix each affected frame by
hand, no change to `register.py`). `register_override`'s
`rotation_delta_deg`/`scale_factor` are **not** treated the same way —
each frame's correction is independent, since `saturn_centered_scaled`
derives `rotation_deg`/`zoom` per frame from an ephemeris-driven schedule
rather than by chaining one frame off the last.

Whether a bad rotation/scale actually clusters into a run the way bad
positions do — e.g. across a `KI-36` degraded-pointing episode — is an
empirical question nobody has looked at yet; this entry exists so "fixed
this frame's rotation" isn't mistaken for "fixed this whole stretch's
rotation" the way a translation fix in a contiguous run would be.

**Closes when** the tool has been used on a real degraded-rotation stretch
and either confirms single-frame corrections are sufficient, or the
clustering is real and the tool (or `register.py`) is extended to walk a
rotation/scale fix forward too.


---

## KI-44 — `register_override` has no checked-in backup

**Category:** Compromise **Status:** Mitigated (turn 34): `data/inputs/register_overrides.json`, written by `inv export-overrides` and restored by `inv import-overrides`. Re-run the export and commit after each annotation session; it is a manual step, not automatic. Since turn 35 the file is **format 2**: each override's absolute pin (`pin_center_row/col`), its rotation/scale deltas and its authored-against stamps (`authored_base_*`, `authored_register_*`), plus a read-only `context` block that import ignores. Format 1 (the old delta form) was accepted and converted until 2026-12-25; it is now refused (the checked-in file has been format 2 since turn 35).
**Found:** turn 31 build **Where:** `src/voyager_flyby/annotate.py`, `data/cache/voyager_cache.sqlite`

Every hand correction the annotation tool saves lands in
`register_override`, a table in the gitignored cache DB — the same place
every *derived, recomputable* pipeline table lives, but unlike those,
`register_override` cannot be recomputed by re-running anything: it is
hours of human judgement, one frame at a time. It is deliberately absent
from `tasks.py`'s `DERIVED`/`reset-derived` list for exactly this reason,
but that only protects against `inv reset-derived`, not against the cache
DB itself being lost, rebuilt, or checked out on another machine.

**Closes when** a future turn adds an export/import round-trip between
`register_override` and a checked-in file under `data/inputs/` (e.g. JSON
keyed by `product_id`), so the correction work survives independently of
`data/cache/`.


---

## KI-45 — `register` rows were computed at a different zoom than the current schedule

**Category:** Defect (cause confirmed) **Status:** Fixed in turn 36. Prevention shipped in turn 35.
**Found:** turn 35 preparation **Where:** `register.zoom_used` vs `saturn_centered_scaled.zoom`

For 4,983 of 8,808 film frames `register.zoom_used` differs from the current
`saturn_centered_scaled.zoom` by more than 0.1%; 2,029 differ by more than 5%, up to
14%. (At the stamp tolerance of 1e-9 that turn 35 checks with, the count is
**5,059** film frames; the 4,983 are the subset beyond 0.1%.) The disagreement grows through the approach (1.00 in August to ~1.12 by
1980-10-30) and is zero again after 1980-11-12's dwell window. So the stored
`canvas_drow/dcol` (canvas px at the *old* zoom) no longer equal
`drow/dcol × current zoom`. The export uses the source-px `drow/dcol`, so the film
renders the chain's offsets scaled by the *current* zoom — consistent frame to frame,
but not what the chain measured.

Rendered effect: the chain's offset reaches the screen short by a median 1.6
canvas px over the affected frames (p90 12, p99 62, max 87). The shortfall varies
smoothly from frame to frame, so it reads as a slightly weaker correction, not as
jitter.

**Cause (confirmed exactly).** Recomputing the schedule with the pre-turn-21
`CAMERA_SWITCH_START` (1980-11-01) reproduces all 8,808 `register.zoom_used`
values with zero error. Today's code reproduces today's `saturn_centered_scaled.zoom`
with zero error. The sequence:

1. **Turn 21** (`ce42d13`, 2026-09-12) moved `CAMERA_SWITCH_START` to 1980-10-25.
   That constant is also `SCALE_REGIME_B_START`, so it moves the `cut1` theta
   anchor (0.424° → 0.283°) and with it every regime-A/B zoom. Nothing dirtied
   `saturn_centered_scaled`, because config edits did not auto-dirty then. The
   frame list *did* change at once, because `export.select_frames` reads the config
   live. `register` was then rebuilt (`DELETE FROM register` + full run) on the new
   frame list but against the stale table's old zooms.
2. **Turn 23** (same day) recomputed `saturn_centered_scaled` for the rotation
   carry-forward and judged that it "needed no `register` rebuild", because
   `register` never reads rotation. That was true of rotation, but the recompute also
   picked up turn 21's zoom change, which `register` *does* read.
3. The pipeline could not catch either step. `register` keeps no `pipeline_state`
   rows (it resumes from its own `status IS NOT NULL`), so `mark-dirty --cascade`
   cannot reach it, and nothing compares the `zoom_used` it stores against the
   current upstream value. Confirmed against
   `data/cache/voyager_cache_pre_rotation_carry_forward.sqlite`, the backup taken
   just before turn 23: all 8,808 `register.zoom_used` values equal that backup's
   `saturn_centered_scaled.zoom`. Turn 23's recompute changed `zoom` on 7,452 rows
   while it was meant to change only `rotation_deg` (546 rows), and it left the
   stage's `pipeline_state` timestamps at 2026-08-26 in both databases, so it
   bypassed `mark_done`.

**Second casualty: `register_jump`.** It computes `e` as
`canvas_drow/dcol` (old zoom) minus `drag_target(...)` (current zoom), so its
ranking mixes the two scales on the affected frames. That ranking chose the queue
the hand corrections were made from.

Unrelated leftover: `pipeline_state` still carries rows for a `limb_fit` stage
that no longer exists.

**Consequence for hand corrections:** the 109 `register_override` deltas were
authored against the film as it rendered, i.e. with this inconsistency in place.
Re-running `register` changes the layer under them.

**Update (turn 35): prevention shipped; repair not yet done.** Every step of
the sequence above is now caught (`docs/code-structure.md`, *Stale inputs*):

- `register` keeps `pipeline_state` rows and resumes from them, so
  `mark-dirty --cascade` reaches it; it declares `normalize` and `cog`, which it
  read but did not declare before. `inv backfill-register-state` gave the
  existing rows completion rows and deleted the `limb_fit` leftovers.
- **Config fingerprints**: an edit like turn 21's dirties
  `saturn_centered_scaled` with cascade to `register` and `register_jump`, naming
  the key.
- **Consumed-input stamps**: `register` stamps `zoom_used` and the base centre
  (`in_base_center_row/col`); `register_jump` stamps the `register` offset and
  base zoom it combined. A recompute like turn 23's makes those rows stale at
  1e-9.
- **The expensive gate**: `register` (~46 min) never starts without `--yes`.
- **Export refusal**: `inv export` refuses stale or incomplete inputs unless
  `--allow-stale` (which writes `stale.txt` and banners every frame).
- The **overrides are now pins** (absolute source-px centres), so the re-run
  cannot move a hand-placed frame; the 109 deltas were migrated to the pins they
  rendered at, verified to 1e-9.
- The composer reads `register`'s source-px `drow * base.zoom` rather than
  `canvas_*`, so the film's geometry did not change in turn 35.

On today's database the checks fail, as intended: `inv status` reports
`register` stale by stamp on all 8,808 film frames (`zoom_used` ≠
`saturn_centered_scaled.zoom` on 5,059; the two `in_base_center_*` columns not
added yet, so no stamp on any) and `register_jump` likewise (no stamps). The
completion rows the backfill inserted have since been cleared by the stamp
dirtying of a gated `inv register` call (`KI-51`), so both stages show every
film frame pending. **Until the repair:**

- `inv export` (any scaled or stabilized recipe) and `inv annotate-jumps` need
  `--allow-stale`;
- `inv register-jump`, `inv register-jump-triage` and `inv attribution-eval` are
  blocked at the gate; the last two have no `--allow-stale` (`KI-53`).

**Closes when** `register` (`inv register --yes`) and then `register_jump`
(`inv register-jump`) are re-run against the current schedule, a new golden
geometry snapshot is taken and its diff reviewed, the register adapter is
switched to `canvas_*` (expected diff: none), and the overrides' review list is
checked.

**Update (turn 36): repaired.** Bryce re-ran `register` (2026-10-31, about 82
minutes) and `register_jump` (2026-11-01), then rendered the full film, with no
stale-input problems (`turns/36/brief.md`). `inv status` now reports no mismatches,
and the override review list is empty. The adapter reads `canvas_*`, and the
geometry diff across that switch is none. `data/cache/golden/geometry_post_rerun.json`
is the new baseline; the earlier snapshots predate the re-run.

The re-run moved far more than the "rendered effect" estimate above, which covered
only the zoom shortfall. It re-measured the chain, and chained errors can carry
forward; why individual frames moved was not investigated. Against
`pre_refactor`, 4,958 of the 8,699 unpinned frames moved, in canvas px: median 0.84,
p90 26, p99 499, max 1,348. 248 frames moved more than 100 px, all between
1980-10-08 and 1980-11-12. Frames with `delta_e` over 200 fell from 64 to 51, while
the maximum rose from 1,357 to 1,496.

The 109 pins did not move, but 55 of them now have an adjacent unpinned frame that
moved more than 100 px, so those frames' alignment with their neighbours has changed.
This was accepted on Bryce's viewing of the whole film, which looked the same as
before; the pinned stretches were not reviewed frame by frame.


---

## KI-46 — A config edit dirties every dependent stage-wide, however little it touches them

**Category:** Compromise **Status:** Open (turn 35) — accepted over-dirtying
**Found:** turn 35 build **Where:** `pipeline.reconcile_config`

A config fingerprint is per stage, and a difference deletes **every**
`pipeline_state` row of the stage and of every stage that transitively depends
on it. It does not ask which of the dependents' inputs the key actually reaches.
So:

- any `saturn_centered_scaled` key — including rotation-only ones such as
  `TILT_INBOUND_TARGET_PA_DEG`, `TILT_OUTBOUND_TARGET_PA_DEG` or
  `SCALE_ROTATION_CARRY_FORWARD`, which change `rotation_deg` and nothing
  `register` reads — dirties `register` and forces a full ~46-minute re-run (it
  is `chained`, so there is no partial one), plus the ~15-minute base;
- any `normalize` key (`NORMALIZE_PERCENTILES`, say) does the same, because
  `register` declares `normalize` only for the presence of `histogram_norm` rows
  in the film's frame list, not for the threshold values.

This is exactly turn 23's case: a rotation-only recompute of the base that
"needed no `register` rebuild". Under turn 35 it would cost the rebuild anyway.
The expensive gate makes the cost visible before it is paid, but does not avoid
it.

**Closes when** the cascade is made finer-grained using the stamps: after a
config-dirtied upstream re-runs, a downstream row whose stamps still match could
keep its completion row (for `register`, from the first frame whose base zoom or
centre actually changed), with stamp-less dependencies kept stage-wide.

**Update (turn 42).** `register` is retired, so the cost is now the ORB stages':
a base or `normalize` key change re-runs `orb_features` (~15 min) and
`orb_matches` (~80 min), plus the base itself. Moving `CAMERA_SWITCH_START` or
`CAMERA_SWITCH_END` is such a change (see also `KI-74`).


---

## KI-47 — Fingerprints cover config values, never the contents of data files

**Category:** Limitation **Status:** Open (turn 35) — by design; no content hashing
**Found:** turn 35 build **Where:** `stages/qc.py` `config_exclude`, `pipeline.LOCATION_REASON`

A stage's fingerprint is the `repr` of config values. File-system path keys are
excluded (`LOCATION_REASON`: an absolute path would dirty and cascade whenever
the repo moved), and nothing hashes what is at the path. `qc`'s only real input
is `image_quality_labels.json`, whose path is excluded and which reads no other
key, so **`qc`'s fingerprint is `__VERSION__` alone**: editing the labels file
is not detected, and still needs `inv mark-dirty qc` (as before turn 35). The
same holds for any data file a stage reads — `dwell_sequence.json` (read by the
export, which is untracked anyway), a SPICE kernel replaced on disk (`spice`
warns from its recorded sha256 but does not dirty), the pickles and raw
responses (whose *presence* is tracked by `pending`, not their contents).

**Closes when** a stage can declare the data files it reads and their content
hash joins its fingerprint (e.g. a `data_files` attribute hashed alongside
`__VERSION__`).


---

## KI-48 — Derived config key sets are wider than necessary

**Category:** Compromise **Status:** Open (turn 35) — over-dirtying, accepted
**Found:** turn 35 build **Where:** `configscan.py`

`configscan` collects every `config.NAME` in every `voyager_flyby` module a
stage transitively imports, whether or not the code path the stage runs reads
it. Examples: `register` reaches `TILT_*` (and the other rotation-schedule
keys) through `placement` → `scale_schedule`, which it imports for frame
selection; `register_jump` reaches every correlator key (`REGISTER_WHITENING_GAMMA`,
`REGISTER_CANDIDATE_PEAKS`, …) through `stages.register` → `register`, though it
loads no image and correlates nothing. Editing such a key dirties a stage whose
output cannot change. Accepted deliberately: the rule is "when in doubt,
include", and the alternative — a declared list — drifts silently the first
time someone reads a new key, which is the `KI-45` failure one level up. Its
cost compounds with `KI-46`.

**Closes when** the scan can be narrowed without becoming a declared list (e.g.
per-function reachability), or the over-dirtying measurably costs a re-run that
mattered.

**Update (2026-12-25).** Both examples are retired stages, and
`REGISTER_CANDIDATE_PEAKS` no longer exists. The rule is unchanged: the ORB stages'
key sets include the `TILT_*` and `DWELL_WINDOW_*` keys by the same route
(`placement` → `scale_schedule`). Whether each stage actually reads them has not
been checked.


---

## KI-49 — The static config-key scan cannot see dynamic access

**Category:** Limitation **Status:** Open (turn 35) — none in stage-reachable code today
**Found:** turn 35 build **Where:** `configscan.py`

The scan reads attribute loads (`config.NAME`) and `from voyager_flyby.config
import NAME`. A key read as `getattr(config, name)` with a computed name, or
through a dict built from `config.__dict__`, is invisible to it, so a stage
reading config that way would not be dirtied by a change to that key. No code a
stage can reach does this today: the one use, `annotate.export_overrides`'s
`pipeline` block, is not imported by any stage (and `pipeline.config_fingerprint`'s
own `getattr` is the fingerprint itself).

**Closes when** a test asserts that no stage-reachable module calls `getattr` on
the config module, or the scan learns to flag it.


---

## KI-50 — `VERSION` relies on someone remembering to bump it

**Category:** Compromise **Status:** Open (turn 35) — the geometry diff is the backstop
**Found:** turn 35 build **Where:** `Stage.VERSION` in every `stages/*.py`

A code change that alters a stage's output dirties it only if its hand-kept
`VERSION` is bumped in the same change; nothing detects a forgotten bump. Every
stage is at the default, 1. For the geometry layers the backstop is the turn
step `inv geometry-snapshot` before and after plus `inv geometry-diff` against
the plan's stated expectation, which shows an unexplained change even when no
stage was dirtied. Non-geometry stages (`normalize`, `cog`, `spice`'s non-placement
columns) have no such backstop.

**Closes when** a code fingerprint (e.g. a hash of the stage's reachable
modules' source) replaces or supplements the hand bump — at the cost of
dirtying on every comment edit.


---

## KI-51 — Stale stamps are re-dirtied on every stage-task call, before the gate

**Category:** Compromise **Status:** Open (turn 35) — idempotent but noisy; nothing is stale today (turn 36)
**Found:** turn 35 build **Where:** `pipeline.run_stages`, `pipeline.dirty_stale_stamps`

Stamps are compared on every `run_stages` call, and a stale row stays stale
until its stage re-runs. So every stage-task call whose chain contains a stale
stage — today every task that reaches `register` — deletes the same (already
absent) completion rows again and prints the same `[pipeline] register: 8808
row(s) have stale stamps …` line — once before the gate, and again just before
the stage runs when the gate is passed. It is idempotent: nothing is lost by
repeating it.

The dirtying happens **before** the expensive gate, so a call that the gate then
refuses has still written: on the real database the completion rows that
`inv backfill-register-state` inserted were cleared by the first gated
`inv register`, and `register`/`register_jump` now show every film frame
pending. That is the intended order — the gate message can then say what is
pending and why — but it means a refused call is not side-effect-free.

The `KI-45` repair cleared the stale rows described here, so the noise is gone for
now. The behaviour returns the next time a row goes stale.

**Closes when** the message is printed once per stale state rather than once per
call, and a refused call no longer writes.

**Rechecked 2026-12-27.** Nothing is stale today (`inv status`). The behaviour is unchanged, and
stamps now exist only on `orb_features`, so it would show as `orb_features` rows
the next time the base changes behind the pipeline's back.

---

## KI-52 — `export.select_frames` survives as a compatibility wrapper

**Category:** Compromise **Status:** **Fixed in turn 42** — the wrapper was removed with its parked callers
**Found:** turn 35 build **Where:** `export.select_frames`

Frame selection moved into `placement.FrameSequence`; `select_frames` is kept
only for parked callers that were deliberately not edited:
`experiments/synth_render.py` (`inv synth-compare`) and
`src/analysis/notebook_centering.py`. (`filter_compare.py` is a separate case,
`KI-57`.) It returns `FrameSequence` rows composed
`upto="register"` as dicts, which give the same centre as the old SQL fold on
rows with current stamps. It is a second entry point to the same
frame list, so it costs little, but new code must not use it.

**Closes when** those callers are moved to `FrameSequence` (or retired) and the
wrapper is deleted.


---

## KI-53 — Missing `--db` and `--allow-stale` options on three diagnostic tasks

**Category:** Compromise **Status:** Open — `annotate-jumps` still has no `--db`; the two triage tasks were retired in turn 42
**Found:** turn 35 build **Where:** `tasks.py`

- `inv annotate-jumps` has no `--db PATH`: the tool always serves the real cache
  DB, so it cannot be tried against a scratch copy.
- `inv register-jump-triage` and `inv attribution-eval` have no
  `--allow-stale`. Both bring `register_jump` up to date through the pipeline
  first, so whenever `register` is stale they stop at the expensive gate
  and cannot be run at all, even to look at the existing ranking. Nothing is stale
  today, so neither is blocked (turn 36).

Both are small task-layer additions.

**Closes when** the options are added.


---

## KI-54 — `scratch/geometry_snapshot.py` is obsolete

**Category:** Compromise **Status:** **Fixed (2026-12-25)** — the script is no longer in `scratch/`; `placement.snapshot`'s docstring no longer cites it
**Found:** turn 35 build **Where:** `scratch/geometry_snapshot.py`

The script wrote the pre-refactor golden snapshot
(`data/cache/golden/geometry_pre_refactor.json`) and was promoted to
`inv geometry-snapshot` (`placement.snapshot`). It copies `register_override`'s
old delta columns (`canvas_drow/dcol`) into each record, and since the migration
to pins those columns no longer exist on the real database, so it fails there.
It also overwrites an existing snapshot without asking, which the task refuses
to do without `--force`. It is gitignored
scratch, kept only because nothing deletes scratch automatically.

**Closes when** it is deleted.


---

## KI-55 — Consumed-input stamps exist only on the geometry layers

**Category:** Limitation **Status:** Open (turn 35) — by scope
**Found:** turn 35 build **Where:** `Stage.stamps`

Only `register` and `register_jump` stamp the upstream values they consumed
(and the hand override its authored-against geometry). The other derived stages
— `normalize`, `cog`, `spice`, `saturn_centered_scaled` — consume `spice_geometry`
or `image_metadata` without recording what they saw, so they are protected only
by config fingerprints and the `mark-dirty --cascade` graph. A non-cascading
`inv mark-dirty spice --product X` followed by `inv spice`, or anything that
rewrote `spice_geometry` behind the pipeline's back, would leave
`saturn_centered_scaled` and `normalize` rows computed against the old values,
and no check would notice. The "no side doors" rule (`CONTRIBUTING.md`) is what stands in
the way; for these stages the stamps cannot catch a violation after the fact.

**Closes when** the base and the other `spice`-consuming stages stamp the
`spice_geometry` columns they read (e.g. `saturn_row/col`, the radii,
`pole_pos_angle_deg`), or a turn decides the remaining exposure is not worth it.

**Rechecked 2026-12-27.** `register` and `register_jump` are retired. Stamps are now on
`orb_features` (against `saturn_centered_scaled`) and on the hand pins; the
whole-film stages record a digest of their inputs (`stage_inputs`) instead. The
exposure described above for `normalize`, `cog`, `spice` and the base is
unchanged.

---

## KI-56 — The layer view and standard column set from turn 35 were never built

**Category:** Compromise **Status:** Open (turn 36) — recorded, not scheduled
**Found:** turn 36 review **Where:** `turns/35/brief.md` Q4, the `register` and `saturn_centered_scaled` schemas

Turn 35's brief (Q4) said to keep the stage tables, give them a standard column
set, and add a read-only view unioning the layers. `plan.md` included neither, the
build followed the plan, and nothing recorded the omission. The layer tables keep
their own column names and units, and comparing layers in SQL means writing the
joins by hand. `placement.snapshot` and `FrameSequence` cover this from Python.

**Closes when** the view is built, or a turn decides `FrameSequence` is enough.


---

## KI-57 — `filter_compare` places frames by its own SQL

**Category:** Compromise **Status:** Open (turn 36) — diagnostic tool only; base placement only since 2026-12-25
**Found:** turn 36 review **Where:** `filter_compare.candidate_frames`

Turn 35 made `placement.compose` the one formula for film geometry, but
`filter_compare.candidate_frames` still computes `center + COALESCE(r.drow, 0)` in
SQL. It deliberately selects frames the film would not, so it can't simply use
`FrameSequence`'s frame list. As a result its frames ignore hand overrides and
would not follow a change to the composer. The comparison video is not part of the
film, and `inv export` is unaffected. Since turn 42 the `register` table it
folded in was no longer updated (the stage is retired), so its offsets were
frozen at the last `register` run.

**2026-12-25:** the `register` join was removed, so each frame now sits at its
`saturn_centered_scaled` base: the SPICE prediction, so each pane carries SPICE's
own pointing error (`KI-5`) uncorrected. Not re-rendered since the change.

**Closes when** it composes through `placement.compose` over its own frame list.


---

## KI-58 — The film's frame-to-frame alignment is measurably off where ORB links disagree with it

**Category:** Limitation **Status:** **Retired (rechecked 2026-12-27)** — was open (turn 37), cause not established
**Found:** turn 37 **Where:** `register`, measured by `orb_trial.step7_report.head_to_head`

Most usable ORB links agree with the film (median difference 3.5 px). Where one differs by at
least 5 px, placing the second frame by the link lines up edges better than the film's placement
in 75–97% of sampled pairs, depending on zoom and link length. The disagreement grows with link length (median 1.7 px at offset 1, 6.9 px at offset 8).

`register`'s drag explains little of it: on offset-1 links the slope against the CoG gap is 0.015
(0.023 expected), but removing the term only moves the median from 1.67 to 1.52 px. Edge
correlation is a proxy with no independent ground truth, and only 60 pairs per group were sampled.

**Closes when** the cause is known, or the film's links are replaced.

**Rechecked 2026-12-27.** Retired. It measured the film as `register` placed it. The film has been
placed by the ORB solve since turn 40, and `register` was retired in turn 42.

---

## KI-59 — Hand pins are imprecise relative to each other and are biased toward `register`

**Category:** Limitation **Status:** Open (turn 37)
**Found:** turn 37 **Where:** `register_override`

On all 20 usable ORB links joining two pinned frames, the link lines the frames up better than the
pins do (median edge correlation 0.328 vs. 0.108), with a median gap of 68 canvas px. Frames
4075 → 4078 show visible fringes under their pins, with the link's inliers on the rings. Pins were
placed by eye to look right frame by frame, which doesn't require them to agree closely with
each other.

Pins also appear to start from `register`'s position, and some have a `register` error near zero.
So they should not be used as ground truth for scoring a placement method. Errors of tens of px
against a pin may not be errors at all, and agreement with a pin partly reflects `register`.

**Closes when** there is a reference with known accuracy, or pin noise has been measured directly.

**Rechecked 2026-12-27.** There are 256 pins; 254 still carry the stamps of the retired `register`
stage they were first placed against. Whether re-checking them against the ORB
film removed the bias has not been measured. Still open.

---

## KI-60 — The ORB trial solves translation only and loses most links in frames 5000–6000

**Category:** Compromise **Status:** **Retired (turn 42)** — the trial was retired; its denoised ORB run became the turn 40 stages
**Found:** turn 37 **Where:** `src/orb_trial/`

The trial takes rotation and zoom from the schedule. 22% of links are usable where the scheduled
rotation changes by more than 5°, against 89% under 1°. In frames 5000–5500, 52% of frames have no
accepted link, and median edge correlation with the previous frame is 0.210 against the film's
0.659. Whether rotation or lack of shared content is responsible has not been tested. Hand pins are
hard anchors in the trial's solve, which bends good links given `KI-59`. Pin rotation and scale
deltas are ignored by the solve (8 pins carry them), and are applied only when rendering.

**Closes when** the trial is dropped, or a follow-up adopts it and addresses these.

By eye, the main problem is frames 4710–5060 rather than all of 5000–6000. See `KI-61`.

---

## KI-61 — The feature trials' renders differ from the film, their blemish filter does almost nothing, and SIFT locks onto a pattern fixed to the camera

**Category:** Compromise **Status:** **Retired (turn 42)** — the trials were retired
**Found:** turns 37–38 **Where:** `src/orb_trial/`

**Renders.** The trial's videos use gamma 0.5, which the film does not, so lit pixels are about 2.6
times brighter on the 67 frames compared (40 vs. 15). They also leave out the 5 dwell stills, 450
film frames, that follow frame 5059, so at 2:48.7 the zoom jumps from 1.72 to 2.59 with no pause.
This was kept for turn 38 because the scores are computed on these renders and SIFT had to stay
comparable with ORB.

**Blemish filter.** On 9,431 ORB pairs, turning it off changed almost nothing: in frames 4710–5060,
12 usable links were lost and 23 gained, and 12 of 5,453 links moved more than 3 px, none over 25 px.
It was kept for SIFT so that the two runs differ only in the detector. It also does not catch SIFT's
fixed-to-camera links, below.

**SIFT settings.** OpenCV's defaults find almost nothing usable here, 6 links on 60 random pairs, and
its `nfeatures` cap is applied before the mask, which can starve the frame. The trial uses its own
thresholds and caps by response after detecting.

**SIFT and fixed patterns.** SIFT has 298 usable links whose inliers stayed still in source pixels,
against ORB's 128. In frames 5500–6000 they account for 96 of the 112 links that disagree with ORB by
at least 5 px, and ORB's shift lines frames up better in 92% of the sampled disagreements. The robust
fit rejects 63% of the 244 where the film says the scene moved over 8 px, and the rest stay in the
solve. Filtering such matches before the vote is untried.

**SIFT's overall weakness.** It gets 62% of links usable against ORB's 86%, and 51% against 96% after
frame 6000, with similar keypoint counts. The cause is not established.

**Edge correlation against Bryce's eye.** Frames 5070–6000 score poorly under both detectors (for
example 0.246 ORB against 0.669 film in 5060–5500), yet he did not call them out. That is unexplained,
so edge correlation alone should not be used to call a stretch failed.

**Closes when** the trial is dropped, or a follow-up adopts it and addresses these.

---

## KI-62 — The frame checks' thresholds are untuned, their indicators cannot see a linked group off-centre, and rotation drift needed a second, stronger solve to rule out

**Category:** Compromise **Status:** **Retired (turn 42)** — the frame checks were retired
**Found:** turn 39 **Where:** `src/frame_checks/`

**Thresholds.** Every flag threshold (15 px for instability and the error bar, 15 px and 30% for
inconsistency, 5 matches for "no image evidence", 0.75° for rotation) is a judgement. Planted errors
measure sensitivity, not hit rates on real misses; labels from the gallery would.

**Blind spot.** All five indicators compare a frame with its neighbours or with the fit. A linked group
that is consistent but sits off-centre as a block raises none of them.

**"Images point elsewhere" names a disagreement, not a culprit.** A well-placed frame between two
misplaced neighbours is flagged too (frames 4084–4088).

**"Unstable" mixes two things.** Its re-solves drop pins as well as links, so it flags frames that
depend on one pin as well as frames with fragile links. Over 1,000 frames carry it alone.
On the denoised links it rises in 5060–6000 (291 → 700 frames) as the other flags there fall:
that stretch is now one long chain held by few pins, so dropping pins moves it.

**Rotation drift.** With a weak pull toward the schedule, small biases in the similarity fits added
up into 10 slow "episodes" of 0.8–1.7° after frame 5200 that the ring long-axis check did not
confirm. Detection now uses a 100× stronger pull, which leaves only frames 4163–4252; the size is
measured with the weak pull. Real errors smaller than the strong pull can see are not ruled out.
On the denoised trial's links (`KI-63`) even the strong pull finds 7 more "episodes" in frames
7817–8752 (0.8–1.6°), and correcting them makes the ring long-axis scatter worse (e.g. 0.51° →
0.92°), so they are false. Detection needs the axis check as a gate, or a stronger pull, before it
is trusted on those links; meanwhile the rotation flag there (163 frames) is noise.
On 2026-11-08 the user watched the 4163–4252 episode (`rotation/episode_4163_4252.mp4`, plain
links) and judged the correction to work pretty well; the decision is to build it into the pipeline.

**Closes when** the indicators are tuned against labels and moved into the pipeline, or dropped.

## KI-63 — The ORB trial's plain preparation lets sky noise take every keypoint on colour-filter frames, and mistakes exact-zero sky pixels for padding

**Category:** Defect **Status:** Fixed in turn 40 — the blurred preparation is the pipeline's (`orb_features`)
**Found:** turn 39 follow-up **Where:** `src/orb_trial/frames.py` (`build_view`, `valid_mask`)

**Symptom.** Frames 5250–5725 (Nov 17–18, wide-angle, alternating colour filters) have no usable ORB
links, so the solve places them by the weak centre-of-brightness pull, which shifts between filters:
the frames jiggle. Links return at frame 5726, where the camera switches to the clear filter and the
film's sky turns from grey to black. The few links in the stretch mostly match fixed noise
(source shift under 2 px in 82%), which pulls a frame toward "did not move".

**Cause.** Two things. (1) On those frames the sky sits at −20 to −35 DN with about twice the noise of
the clear frames, and ORB's 4,000 keypoints all land on sky noise (frame 5400: none on Saturn).
(2) `valid_mask` treats any exact-zero pixel as padding. A clear-filter sky sits at 0 DN, so 4–8% of
its pixels are exactly 0, and the 15 px erosion around each shuts out nearly the whole sky: only
4–16% of a clear frame is eligible, almost all planet and rings. The colour frames' sky is never
exactly 0, so 45–61% of the frame is eligible. The second explains where the keypoints go, but
keeping them off the sky by itself recovered only 6 of 60 sample pairs: noise on the faint real
structure matters too. The film's grey sky on those frames is a symptom of the same offset and
noise, not a cause. Detecting at native resolution instead of the enlarged view did not help.

**Fix under test.** `ORB_TRIAL_PREP=denoise`: padding is only zeros joined to the border, dropouts
are only runs of 9+ px, and the image is clamped to the floor and blurred by 1 source px before the
stretch. On 30 sample pairs per stretch, links within 10 px of the film: 5255–5715 2 → 30;
4710–5060 4 → 7; unchanged on two narrow-angle stretches, 5730–6030 and 6100–8700. Whole-film
results are in `data/cache/frame_checks/video/orb_plain_vs_denoise.txt`.

**Judged.** On 2026-11-08 the user watched `orb_plain_vs_denoise.mp4` and judged the denoised
preparation vastly better, fixing the 5250–5725 stretch. The decision is to build it into the
pipeline rather than make it the trial's default.

**Closes when** the denoised preparation is the pipeline's ORB preparation.

**Fixed in turn 40.** `orb_features` uses it (`orb.build_view`); the trial's `plain` preparation was
not carried over. The pipeline's keypoints were checked against the denoised trial's on five frames
(identical counts and descriptors, positions within 0.0001 px), and its matches, fits and votes on
five pairs (identical).

## KI-64 — A pin's rotation counts as set only beyond 0.01°

**Category:** Compromise **Status:** Open (turn 40)
**Found:** turn 40 build **Where:** `placement.compose`, `placement.pin_sets_rotation`, `annotate.save_from_delta`

Since turn 40 a pin's `rotation_delta_deg` either **sets** the frame's rotation (base + delta,
replacing `rotation_fix`'s correction) or, if it is within `PIN_ROTATION_TOL_DEG` (0.01°) of 0,
counts as **not set** (the correction applies). The rule is what keeps the seven hand-rotated pins
inside the 4163–4252 episode from having the correction added on top of them. Two consequences:

- The tool stores the rotation it shows (correction + edit) relative to the base. A hand edit that
  exactly cancels the correction, leaving a total within 0.01° of 0, is read as "not set" and the
  correction comes back. With the tool's rotation steps this needs an edit equal to minus the
  correction to 0.01°, so it is unlikely, but nothing prevents it.
- A pin rotation between 0 and 0.01° used to be added and is now ignored, a change of under 0.01°.
  No current pin has one (102 are exactly 0, 7 are −2 to −3°).

**Closes when** a pin stores whether its rotation was set, rather than inferring it from the value.

## KI-65 — The ORB stages have no notebooks, re-hash their inputs, and `register` still runs

**Category:** Compromise **Status:** Open (turn 40) — `register` retired in turn 42; no notebooks, and the re-hashing remains
**Found:** turn 40 build **Where:** `src/voyager_flyby/stages/orb_*.py`, `rotation_fix.py`, `pipeline.WholeFilmStage`

- **No diagnostic notebooks.** The architecture gives every stage a Marimo notebook. The six ORB
  stages have none; `inv orb-review`, `inv export --triage` (good links and review kind on every
  frame) and `inv register-vs-orb-video` stand in, at less code to read.
- **Digests on every check.** A whole-film stage's `pending` hashes what it consumes: about 100,000
  `orb_matches` rows for `rotation_fix`, the 44,000 links for `orb_solve`, and the film's frames for
  all four. `inv status` and `inv export` therefore spend a second or two on it.
- **`register` and `register_jump` still run** (`inv run-all`, `inv register-vs-orb-video`) though
  nothing the export renders reads them, so a schedule change still costs `register`'s 46 minutes.
  Kept, by decision, until the ORB placement is trusted; then they are to be retired.
- **`orb_links` holds every frame's keypoint positions in memory** (about 300 MB) while it votes.

**Closes when** `register` is retired and either notebooks are written or the stand-ins are judged
enough.

## KI-66 — 48 pins break the new film against their own links

**Category:** Limitation **Status:** Open (turn 40)
**Found:** turn 40 build **Where:** `orb_solve` (`review_kind = 'pin_conflict'`), `data/inputs` pins

The 109 pins were placed by eye against the film as `register` placed it. In the ORB solve a pin
weighs 10⁴, so it always holds; where its links disagree, the robust fit lets those links go and the
neighbours stay where their other links put them. The film then breaks at the pin. In the first
full run, 48 pinned frames have at least two usable links, and at least half of them, off by more
than 25 px (`pin_conflict`), and most sit in 4783–4884, the known hard stretch. Whether the pin or
the links around it are wrong is not known; the film shows which.

Two measures were tried for this and dropped: holding each pin out with the link weights fixed
(86 flagged; a downweighted link stays downweighted, so the frame falls back to the CoG pull) and
holding it out with a full re-solve (78 flagged at 25 px, 46 s). Both measure how far a pin moves
its frame, which is large for a good pin that corrects a drifting run.

**Closes when** each flagged pin has been re-checked in the annotation tool against the new film,
and re-saved or deleted.

## KI-67 — Frames marked bad in the tool are not removed yet

**Category:** Compromise **Status:** **Fixed in turn 40**
**Found:** turn 40 build **Where:** `data/inputs/marked_bad.json`, `annotate.set_marked_bad`

The annotation tool's "mark bad" button records frames in `data/inputs/marked_bad.json`, and
nothing reads that file except the tool. Removal was deferred until the marking pass is done.
The way frames leave the film today is a `verdict: "bad"` entry in
`image_quality_labels.json`, which `qc` reads after `inv mark-dirty qc`. Removing a frame also
changes the film's frame pairs, so `orb_matches` must match the new pairs across each gap, and
every whole-film stage after it re-runs.

**Closes when** marked frames are removed from the film by the pipeline.

**Fixed.** `qc` reads the marks file (`qc.load_marked_bad`, which the tool reuses) and sets
`is_hand_flagged_bad` for every marked frame. Applied to the first 32 marks, `orb_matches`
re-matched 7,473 of the 8,776 frames (70 min), not just the 432 whose pairs changed: before the
re-run it counted 432 pending, so the rest were most likely re-dirtied by `orb_blemishes`, whose
per-camera map is rebuilt over the new frame list and can change which keypoints every frame keeps
(not confirmed). What remains is `KI-68`.

**Rechecked 2026-12-27.** None of the 256 current pins sets a rotation (every rotation delta is
exactly 0), so the seven hand-rotated pins described above are gone. The rule is
unchanged.

**Rechecked 2026-12-27.** `register` and `register_jump` were retired in turn 42, and
`inv register-vs-orb-video` no longer exists. What remains: no notebooks for the
ORB stages (`inv orb-review` and `inv export --triage` stand in), the re-hashing
on every status check, and `orb_links`' memory use. Closes when notebooks are
written or the stand-ins are judged enough.

**Rechecked 2026-12-27.** The current solve lists 40 `pin_conflict` frames, all pinned, and nothing
under the other review kinds. 22 pins were dropped on 2026-12-19 (turn 50,
`HISTORY.md`).

---

## KI-68 — Marks apply only after `inv mark-dirty qc`, and a removed frame cannot be unmarked in the tool

**Category:** Limitation **Status:** Open (turn 40)
**Found:** turn 40 build **Where:** `stages/qc.py`, `annotate_server.py` (`POST /api/frame/<id>/bad`)

QC does not notice that the marks file changed (`KI-47`: data-file contents are not
fingerprinted), so a new mark does nothing to the film until `inv mark-dirty qc` and a re-run;
until then the frame stays in the film and in the review, hidden by "hide annotated". Once a
marked frame has left the film the tool cannot open it (the route answers 404 outside the film),
so it cannot clear the mark: delete the entry from `data/inputs/marked_bad.json` by hand, then
`inv mark-dirty qc`. Applying marks costs close to a full `orb_matches` run (about 70 min for the
first 32), so batch them. A mark's `frame` is the frame number when it was marked; removals shift
later numbers.

**Closes when** the tool can list and clear marks on frames outside the film, and QC picks up a
changed marks file without a hand dirty.

---

## KI-69 — Older pins are checked for staleness by save times only

**Category:** Limitation **Status:** Open (turn 40)
**Found:** turn 40 build **Where:** `annotate.stale_pins`

A pin goes stale when the frame before it, which it was lined up against, moves. Since the
stale-pin check was added, each save records that frame's placement (`authored_prior_*`), so any
move is caught. The 272 pins saved before have no record. For them the check falls back to two
rules: the frame before was re-pinned later, or the pin predates the ORB solve (no
`authored_position_*` stamp). A pin saved after the ORB solve whose frame-before was *not*
pinned, and moved when a later `inv orb-solve` ran, is not flagged. In 4900–5030, where nearly
every frame is pinned, the save-time rule covers it.

**Closes when** every pin has been saved since the record existed (re-saving a pin records it).

**Rechecked 2026-12-27.** 69 of the 256 pins have no record of the frame before them.

---

## KI-70 — Saturn jumps at the Dec 1 camera switch: no ORB link crosses it

**Category:** Defect **Status:** Open (found 2026-11-18, after turn 41)
**Found:** colour + CLEAR-fill prototype (`scratch/flicker/color/clear_fill.py`)
**Where:** `orb_solve`, around `CAMERA_SWITCH_END` (1980-12-01 21:00)

Wide-angle frames up to 20:55 and narrow-angle frames from 21:00 are two separate linked groups
(907 and 1,857 frames). No ORB link joins them, so where they meet is set only by pins inside
each group and the weak centre-of-brightness pull. In the run of 2026-11-18 the position
correction (`canvas_drow`, `canvas_dcol`) is about (−80, −86) on the last wide-angle frames and
(−157 to −190, −108) on the first narrow-angle ones. That is a jump of roughly 75–110 px down and
20–25 px across on the 2000 px canvas, visible in the film between frames 7359 and 7364. The
first narrow-angle frames also alternate by about 30 px in row from one frame to the next. The
colour video used to hide this, because it went straight from Nov 19 to Dec 1. With CLEAR frames
filling that gap, the jump shows. Which side is off has not been checked.

**Closes when** the frames either side of the switch line up in the rendered film, e.g. by a pin
on the first narrow-angle frame lined up against the last wide-angle one.

**Turn 43:** Bryce said this one doesn't concern him. Left open, not scheduled; still closeable by
the one pin described above whenever it does.

---

## KI-71 — In the colour film, moons show every filter's colour

**Category:** Compromise **Status:** Open (turn 42) — accepted
**Found:** turn 41 **Where:** `colour.compose_group`

A colour frame stacks filter frames taken minutes apart. Saturn barely moves
between them once placed, but a moon does, so each channel shows the moon in a
different place: a red, a green and a blue moon side by side. Bryce's call
(2026-11-21): it has to be lived with. Turn 41's alternative, taking only the
reference channel outside the Saturn mask (moons come out white), was not built.
A moon passing exactly under a repair-mask disc in one channel is also filled in
from the other channels for that frame (`colour.refill`); this is rare and a few
pixels.

**Closes when** moons are drawn from one channel, or masked individually.

**Turn 43:** both sketched fixes were judged not worth the effort for the result (losing a moon's
colour entirely, or a per-moon detect-and-recombine step with its own failure modes) and declined.
Not scheduled.


---

## KI-72 — The colour film's white point is set per group, so its brightness can breathe

**Category:** Compromise **Status:** Open (turn 42)
**Found:** turn 41 **Where:** `colour.to_rgb`

Each colour frame's white is the 99.7th percentile of its own brightest channel,
so it follows Saturn's size and phase but also each group's own content (a moon,
a bright ring edge, a bad line that survived the sky test). Neighbouring frames
can differ in brightness for no reason in the scene. The CLEAR gap frames
interpolate the whites of the colour frames either side, so they inherit it.

**Closes when** the white point follows a slowly varying target across the film.

**Measured (turn 43)**, on the 500 px preview: every colour frame's brightest
pixel is 255 and every clipped CLEAR frame's is 204 (`CLEAR_FILL_TOP` 0.8),
approach and departure alike, while the median lit pixel falls from 163 on
approach to 22–31 on departure. So the top of the range is pinned per frame,
which is why departure looks as bright as approach. In calibrated reflectance
(GEOMED DN × `REFLECTANCE_SCALING_FACTOR`, the reference channel's 99.7th
percentile, every 8th colour frame) the brightest pixels are 0.60 on approach
and 0.50 on departure: the crescent's surface really is only ~17% dimmer per
pixel; what shrinks is the lit area. A film-wide fixed white would put
departure's top at about 0.83^0.6 × 255 ≈ 228, a modest change. CLEAR frames
clip at source, so their true top is unknown.


---

## KI-73 — The colour path trusts `EDIT_MODE_ID`, so `KI-28`'s mislabelled frames keep their fill columns

**Category:** Limitation **Status:** Open (turn 42) — unchecked in the colour film
**Found:** turn 41 **Where:** `colour.placed`, `COLOUR_TRANSMITTED_COLS`

The colour film drops the untransmitted columns of partial-readout frames
(`KI-27`) by their `EDIT_MODE_ID`. `KI-28` records at least three frames whose
`EDIT_MODE_ID` is wrong; on those, the ~-200 DN fill would be treated as data and
show as a dark strip, if any of them is in a colour group or the CLEAR fill. Not
checked.

**Closes when** the transmitted columns are measured from the pixels, or the
three frames are checked against the colour film.


---

## KI-74 — Moving the camera switch dates would likely flag most pins as stale

**Category:** Compromise **Status:** Open (turn 42) — unverified; not fixed
**Found:** turn 42 discussion **Where:** `annotate.stale_pins`, `scale_schedule`

The scale schedule interpolates between the switch dates (`CAMERA_SWITCH_START`,
`CAMERA_SWITCH_END`), so moving either changes most frames' zoom slightly. The
stale-pin check measures how far the frame before a pin has moved, counting a
zoom change as a stretch at half a canvas from the centre: a 0.2% zoom change is
already 2 px (`ANNOTATE_STALE_PIN_PX`). So most pins would be listed for review,
although pins are absolute centres plus a scale factor and a change that rescales
neighbouring frames alike leaves them aligned. Bryce may simply not move the
switch; nothing was changed. The re-run itself is `KI-46`.

**Closes when** the check compares the pinned frame against the frame before it
(a relative test), or the switch dates are settled.


---

## KI-75 — The commit hook's ruff (0.8.4) and the project's ruff (0.15) format some `assert` messages differently

**Category:** Compromise **Status:** **Fixed (2026-12-22)** — the hook's `rev` and the
`dev` group's `ruff` are both pinned to 0.15.21, and the two files reformatted
**Found:** turn 42 **Where:** `.pre-commit-config.yaml` (`ruff-pre-commit` `rev: v0.8.4`), the venv's `ruff`

A long `assert x, "message"` is wrapped as `assert (x), "message"` by 0.8.4 and as
`assert x, ("message")` by 0.15. The hook formats only the files being committed,
so a file is left in whichever style last touched it, and `inv lint` (the venv's
ruff) reports "would reformat" for files the hook has just formatted. After turn
42 that is `tests/test_freshness.py` and `tests/test_register.py`. Harmless to
the code; noisy in `inv lint`.

**Closes when** the hook's `rev` and the venv's ruff are the same version.

**Fix (2026-12-22):** `rev: v0.15.21` in `.pre-commit-config.yaml` and
`ruff==0.15.21` (exact) in `pyproject.toml`'s `dev` group, each with a comment
naming the other; the hook id `ruff` became `ruff-check`, its current name.
`tests/test_freshness.py` and `tests/test_register.py` were reformatted, and the
hook's ruff and `inv lint` both pass on every file. Upgrading ruff means
changing both pins together.

---

## KI-76 — The late-departure leg is shortened by dropping every other real frame, not by a general pacing mechanism

**Category:** Compromise **Status:** Open (deliberate, turn 43)
**Found:** turn 43 **Where:** `export_colour.decimate_range`, `config.COLOUR_DECIMATE_START/END`

The late-departure leg (video ~2:40–3:40 in the turn-42 render, 1980-11-26
16:35 → 1980-12-15 13:27) recedes slowly at full cadence and was judged
boring. Turn 43's fix is the simplest possible one: within that fixed time
window, keep every other colour/CLEAR frame and drop the rest — about 300 of
the ~600 frames there. This is a real, lossy cut, not pacing: it does not
look at how similar neighbouring frames are, does not preserve even visual
spacing where the native cadence was already uneven, and the window's
boundaries are hand-picked from one render rather than derived from anything
(e.g. recession rate, or a boredom measure).

`FUTURE_WORK.md` item 7 ("warp the time scale to the experience of the
flyby") is the general version of this — an ordered list of segments, each
with its own pacing — and was deferred in favour of this one-off. Building
item 7 properly would subsume this constant pair and let the stretch (and
others like it) be re-paced without picking new frames to literally discard.

**Closes when** item 7's general timeline exists and this stretch is
expressed through it instead of a dedicated drop rule.

---

## KI-77 — Dwell colour stills align channels by translation only, and some sets cannot be aligned

**Category:** Limitation **Status:** Open (turn 44)
**Found:** turn 44 build **Where:** `dwell_runs.compose_still`, `dwell_runs.align_ecc`, `config.DWELL_COLOUR_*`

The dwell frames are not in the ORB solve, so a colour still places each
channel by its SPICE aim shift and corrects that by an ECC translation. The
pointing alone is off by 2–56 px between channels. Three compromises follow:

- **Translation only.** No twist or scale change between channels is fitted. Within a set
  (at most 20 min, aim within 250 px) both are small, but a fringe that grows towards one
  corner would be this.
- **Thresholds, not a proof.** A channel is accepted when ECC's correlation is ≥ 0.94 and
  the correction ≤ 60 px. 0.94 was set by eye on the 17 sets. At 0.98, set D's violet
  (cc 0.945, a 5 px correction that looks right) was lost. At 0.94, every accepted still
  looked aligned. A wrong fit that passes both tests would show as a coloured limb.
- **Sets left out.** 6 of the 17 candidate sets make no still. Five sets have too few
  channels that can be aligned (run 09 G-O-B on the dim night side, cc 0.70–0.78; run 10
  B-V-O; two G-V sets in run 12; V-G in run 13). In run 18 the blue frame is mostly
  missing. These are mostly sets where the camera stepped across the limb or terminator,
  so the channels share little structure.

Also: a set's 20-minute limit is measured from its first frame, not from a reference
frame as film groups are. So the run-21 set from 17:58 to 18:15 (B-V-G) misses the
orange frame at 18:21, which a film group anchored on the green frame would include.
Line dropouts in one channel (`KI-25`) show as coloured streaks when the sky test
doesn't catch them (run 22, the 00:34 still).

**Turn 45:** colour stills went into the film, and the decision was made: the three
chosen sets (run 09 V-G-O, run 11 V-G, run 22 B-V-O) were picked by eye from the
rendered stills, so translation-only alignment is accepted for them. The colour film
stops rather than show one of them with a channel left out, so a later change in
the inputs cannot quietly degrade them. The entry stays open for the sets that make
no still, and for any set chosen later.

**Closes when** a chosen set needs a channel this cannot align — then fit a similarity
transform per channel — or the remaining sets are dropped from consideration.


---

## KI-78 — The grey film shows a colour dwell still as one grey channel

**Category:** Compromise **Status:** Open (deliberate, turn 45)
**Found:** turn 45 design **Where:** `dwell.check`, `export.run_export`

Both films read `data/inputs/dwell_sequence.json`. A colour entry names a colour
set, which only the colour film can composite. The grey film (`inv export`) has no
colour work, so it shows the set's reference channel (GREEN, else ORANGE) in grey,
where the colour film shows the colour still. Since turn 46 it is drawn with that
frame's tuning from `dwell_grey_tuning.json` if it has one, else linear between
the film's 1%/99% points (before, the `equalized` stretch). The two films keep the same dwell section — same stills, order and length —
and `inv export` keeps working, at almost no code.

What is on screen in the grey film is therefore a frame nobody chose as a grey
still, usually drawn with a look nobody chose for it; its `frames.csv` rows name
the reference channel with its tuning's slug (`default` when untuned) and do not
say it is a stand-in.
Accepted because the colour film is the film; Bryce does not expect to use the grey
one.

**Closes when** the planned generic reshape decides whether the grey film is kept
(then give it a real rule) or retired.


---

## KI-79 — Two stills on the grey tuning menu are guesses at mistyped IDs

**Category:** Compromise **Status:** Open (turn 46)
**Found:** turn 46 **Where:** `data/inputs/dwell_grey_tuning.json`

The menu is the 38 grey stills Bryce picked from the Nov 24 contrast trial. Two of
the IDs he gave, `C3493940` and `C3495926`, are not in the archive. The menu holds
`C3493910` and `C3495626` instead — the nearest real dwell candidates by ID, one
digit apart — each with a note saying the ID is a guess. Kept on Bryce's call
rather than dropped.

**Closes when** Bryce confirms or replaces the two (look at them in the tool; edit
the file's `product_id` if wrong).

---

## KI-80 — The tuning page's interaction has no automated tests

**Category:** Limitation **Status:** Open (turn 46; one bug found in use and fixed, turn 47)
**Found:** turn 46 **Where:** `src/voyager_flyby/tune_dwell_static/app.js`

Everything behind the page is tested — the curves, the tuning file, the save and
selection logic, every route, and that the PNG the page shows is what the film
places — but the page itself (keys, sliders, debounce, blink, synced zoom, the
unsaved-changes guards, histogram drawing) is not: the project has no browser test
harness, as with the jump tool's page. At build time it was only checked that
`app.js` parses and that the real server serves the page, its files and the menu.

It cost what it predicted. On first use Bryce saw a third picture under the tuned
one: the original, kept hidden for the Space blink, was always shown, because the
stylesheet's `display: block` for pane images overrode the `hidden` attribute, so
Space did nothing visible either. Turn 47 fixed it and drove the page once in
headless Chromium (`scratch/turn47_page_check.py`, Playwright's cached browser,
temp copies of both input files): load, blink, ←/→, the new "show only
selected" filter and counter, deselect-and-save while filtered, and the refusal
with nothing selected — all as intended. That check is not in the suite: it
needs Playwright and a browser, which `pre-commit` does not have.

**Closes when** a browser test harness exists (e.g. that script as an
`integration`-marked test), or never if the page stays small enough to check
by hand.

---

## KI-81 — `inv tune-dwell` rewrites `dwell_sequence.json` in its own layout

**Category:** Compromise **Status:** Open (deliberate, turn 46)
**Found:** turn 46 design **Where:** `tune_dwell.play_list_text`, `tune_dwell.save`

Saving a selection change writes the whole play list back: two-space indent, the
description first, one entry per line, keys in the order they were read. That is
the file's checked-in layout (a test pins the round trip byte for byte), and the
file is re-read on every save, so hand edits survive — but only their content: a
hand-formatted entry spread over several lines comes back on one line, and
non-ASCII text comes back `\u`-escaped. A top-level key other than `description`
and `sequence` could not be kept, so a save refuses such a file (400, nothing
written). JSON has no comments, so nothing else can be lost.

**Closes when** it causes trouble; the remedy would be editing the text in place
rather than re-serialising.
