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
- This is distinct from `SPEC.md`'s *Deliberately not implemented* section:
  that lists features we chose not to build; this lists things that are wrong,
  compromised, or constrained in what we *did* build.

**Categories:** `Defect` (it's wrong) · `Compromise` (knowingly simplified) ·
`Limitation` (imposed from outside; we can design around it but not fix it)

| ID | Title | Category | Status |
|----|-------|----------|--------|
| KI-1 | OPUS phase/lat/lon columns are footprint bounds, not disc-centre values | Defect | Open |
| KI-2 | `horizons_state.time` is TDB stored as UTC | Compromise | Open |
| KI-3 | `horizons_state` is relative to Saturn barycenter, not body centre | Compromise | Open |
| KI-4 | OPUS geometry covers only 56% of used images; December 1980 absent entirely | Limitation | Open |
| KI-5 | Reconstructed Voyager pointing carries ~40 px of SEDR error | Limitation | Open |
| KI-6 | CoG diagnostics are not comparable across the dataset | Limitation | Open |
| KI-7 | ~3.3% of images take pointing from a neighbouring observation | Limitation | Open |

---

## KI-1 — OPUS phase/lat/lon columns are footprint bounds, not disc-centre values

**Category:** Defect **Status:** Open **Found:** turn 3 planning
**Where:** `src/voyager_flyby/stages/opus.py:34-41`

OPUS reports most geometry as a *range over the image footprint*. The `1` and `2`
suffixes are the lower and upper bounds of that range — not a value and a spare.
`opus_geometry` currently stores the `…1` (minimum) for three columns:

| Column | Currently stores | Disc-centre equivalent |
|---|---|---|
| `phase_angle_deg` | `SURFACEGEOsaturn_phase1` | `SURFACEGEOsaturn_centerphaseangle1` (= `RINGGEOringcenterphase1`) |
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

**Fix:** map `phase_angle_deg` to `SURFACEGEOsaturn_centerphaseangle1`, then
`inv mark-dirty opus` and re-run the parse-and-load step. No re-fetch needed —
the full response is already stored in `opus_json`.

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

**Category:** Limitation **Status:** Open **Found:** turn 3 planning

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

Not fixable on our side — it's what the archive serves. It is the main reason to
prefer NAIF SPICE kernels (**96.7%** coverage over the same set, December
included) as the primary geometry source, with OPUS retained as a regression
check.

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

Also note this error is **common to OPUS and SPICE**: OPUS's VGISS geometry is
derived from the same SEDR. Measured boresight agreement between the two is
0.0000° at the median, which validates arithmetic but provides no independent
check on the pointing itself.

Consequence: geometry from kernels is a strong *prior*, not a final answer. Any
Saturn-centred framing will need an image-based refinement step on top.

---

## KI-6 — CoG diagnostics are not comparable across the dataset

**Category:** Limitation **Status:** Open **Found:** turn 2
**Where:** `SPEC.md` § Center of gravity → *Limitations*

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

---

## KI-7 — ~3.3% of images take pointing from a neighbouring observation

**Category:** Limitation **Status:** Open **Found:** turn 3 planning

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

**Decision (turn 3):** use a wide tolerance and record `pointing_dt_s` per row
rather than discarding these frames. Nothing is lost, the degraded rows are
identifiable, and the threshold can be tightened later by editing a query instead
of re-running the stage.

**Closes when** an image-based refinement stage can recover pointing for the
stale frames directly — the natural fallback, deferred to a later turn.

Related: `KI-5` is about pointing being inaccurate *even when fresh*; this entry
is about not having a fresh record at all.
