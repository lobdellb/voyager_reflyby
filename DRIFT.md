# `SPEC.md` Drift Audit

Audited 2026-09-15 against the code, tests, task wiring, checked-in inputs, and
the existing cache database. `retired/` and prior turn documents were not read.
The cache was queried read-only. The default test suite passes: 393 passed and
34 integration tests were deselected.

The most consequential drift is in pipeline control, not image math. In
particular, `register` is not controlled by `pipeline_state`, two stages have
undeclared runtime dependencies, and per-product dirtying can give the scale
stage the wrong carried rotation. The rest is a mix of implemented behavior
that the spec still describes as future work, stale field mappings and counts,
and broad architectural claims that no longer hold.

## Behaviorally significant inconsistencies

### 1. `register` does not use the specified resumability mechanism

`SPEC.md:130-165` says every stage subtracts completed products from
`pipeline_state`, records a completion row with its output, and is dirtied by
deleting those rows. `register` instead decides completion from rows already in
its own output table (`src/voyager_flyby/stages/register.py:152-176`) and never
calls `db.mark_done` when it writes a result
(`src/voyager_flyby/stages/register.py:270-293`).

Consequences:

- `inv mark-dirty register` only deletes `pipeline_state` rows
  (`src/voyager_flyby/pipeline.py:108-123`), so it does not make any register
  row pending and is effectively a no-op.
- Cascading a dirty operation to `register` has the same problem.
- The architecture claim that every stage is per-product dirty-able
  (`SPEC.md:95-98`) is false for this stage.
- The existing cache confirms this is the active behavior: it has 8,808 rows in
  `register` and zero `pipeline_state` rows for `register`.

`reset-derived --yes` does rebuild registration because it drops the table;
that is currently the practical way to force a rerun.

### 2. The dependency graph omits inputs that stages actually require

The spec and class declarations say `register` depends on ingest, QC, SPICE,
and the scale stage (`SPEC.md:117`,
`src/voyager_flyby/stages/register.py:104-106`). The implementation also:

- queries `image_cog` directly (`stages/register.py:121-124`), and
- calls `export.select_frames` (`stages/register.py:138`), which unconditionally
  joins `histogram_norm` (`export.py:551-555`) and rejects selected rows without
  normalization.

Thus `register` also has runtime dependencies on `cog` and `normalize`.
`inv register` against a fresh database can fail even after all of its declared
dependencies have run. `inv run-all` masks this because its registry order has
already run those stages.

The same problem exists for `limb_fit`: it declares only ingest, QC, and SPICE
(`stages/limb_fit.py:114-116`) but calls `export.select_frames`
(`stages/limb_fit.py:140`), so it also requires `histogram_norm`/`normalize`.
Its tests create that table manually rather than testing the declared task path.

Separately, the stage table says `normalize` depends only on ingest and QC
(`SPEC.md:113`), while both its section and implementation correctly include
SPICE (`stages/normalize.py:46-50`).

### 3. Per-product dirtying can carry rotation backward in time

The spec says refused-pointing rows carry the last trusted rotation forward and
that resume state is seeded correctly (`SPEC.md:788-801`). On a partial rerun,
the implementation selects the latest trusted row in the entire table, without
restricting it to a time before the pending row
(`stages/saturn_centered_scaled.py:239-250`), then iterates only pending rows
(`:230`, `:254`).

This works for the tested prefix-resume case, but not for arbitrary per-product
dirtying. A three-row in-memory reproduction gave:

```text
fresh run (before, refused, after):  7.5, 7.5, -32.5 degrees
after dirtying only refused row:     7.5, -32.5, -32.5 degrees
```

The refused row acquired the future trusted rotation rather than the preceding
one. This directly conflicts with the repo-wide per-product dirtying guarantee.

### 4. Ingest does not have the specified failure or transaction behavior

`SPEC.md:290-304` says an unexpected shape fails the run, that there is no
partial ingest, and that metadata, pickle, and completion are recorded in the
same transaction. The implementation instead:

- treats a non-1000x1000 GEOMED product as a known variant, warns, deletes its
  metadata, commits, and continues (`stages/ingest.py:249-263`);
- commits all pass-1 metadata before pass 2 (`stages/ingest.py:157-175`); and
- commits each successful image independently (`stages/ingest.py:268-275`).

Therefore a later error does leave resumable partial results, and the metadata
upsert is not in the same database transaction as completion. The pickle rename
is a filesystem operation and is not transactionally coupled to SQLite either.
The code's behavior is sensible for resumability, but it is not the behavior the
spec promises.

### 5. The triage “pipeline” panel has drifted from normalization/export

The spec says the triage baseline is exactly what export does and cannot drift
because it calls the same function (`SPEC.md:1550-1553`). In code,
`triage.stretch_pipeline` calls only `stretch.percentile_thresholds`
(`triage.py:77-87`). The normalize stage then performs an additional
subject-aware `stretch.upper_threshold` step (`stages/normalize.py:89-97`).

For the small-subject frames that motivated the subject-aware white point, the
triage panel can therefore show the old whole-frame p99 result while export uses
the higher subject p99. The panel no longer supports the claim made for it.

### 6. SPICE kernel provenance is not immutable provenance of computed geometry

The spec says `spice_kernels` makes a result traceable to the exact kernel
inputs and that a changed kernel warns without auto-dirtying geometry
(`SPEC.md:592-598`). The stage does warn, but then immediately overwrites the
kernel row with the new hash and `datetime.now()` even when the file was not
downloaded (`stages/spice.py:352-379`).

If a kernel changes on disk, existing `spice_geometry` remains from the old
kernel while `spice_kernels` now records the new one. The old digest is lost,
so the geometry is specifically *not* traceable to the recorded inputs.
`fetched_at` also means “last stage check,” not “time fetched.”

### 7. Scaled/stabilized clipping diagnostics use the wrong source dimensions

The spec says `--triage` flags `CLIPPED` when the rendered source runs past the
canvas and that the export summary reports that condition (`SPEC.md:1260-1273`,
`:1340-1343`). The renderer computes the placement offset with `zoom` but calls
`is_clipped` with an unscaled 1000x1000 shape for every recipe
(`export.py:824-831`).

For zoom greater than one this under-reports clipping; for zoom below one it can
over-report it; rotation is also ignored. Consequently the `CLIPPED` overlay,
summary count, and the spec's cited 2,817-frame measurement do not reliably
describe the actual rendered footprint.

### 8. Administrative tasks do not report or reset all stages as described

- `inv status` is described as per-stage done/pending counts
  (`SPEC.md:1710-1712`), but omits `limb_fit`, treats every `is_used` row as a
  register input rather than the export-selected sequence, and reads register
  completion from its nonexistent `pipeline_state` rows
  (`tasks.py:428-442`). On the current cache it would report register as 0 done
  and 14,468 pending despite the 8,808 completed output rows.
- `reset-derived` says it drops every table derived from QC verdicts
  (`SPEC.md:1697-1706`; `tasks.py:126-142`), but omits `image_limb` and its
  `limb_fit` state even though that stage selects `is_used` images and declares
  a QC dependency.
- The blanket statement “Each task declares and runs its dependencies”
  (`SPEC.md:1688-1689`) does not apply to `limb-fit-diagnostic` or the notebook
  tasks; they directly read/launch and require the operator to have prepared
  their inputs.

### 9. `--resume` does more and validates less than specified

`SPEC.md:1212-1218` says resume renders only missing PNGs and produces the same
directory as an uninterrupted run. Video-source frames are skipped only when
all recipe PNGs exist (`export.py:807-809`), so if one compare-recipe PNG is
missing the others are overwritten too. More importantly, the dwell block is
rendered before that check and is always regenerated (`export.py:782-809`).

The code also does not verify that the resumed directory was created with the
same recipe, compare mode, annotation mode, date limits, dwell sequence, or
database frame mapping. The spec warns the operator about a changed database,
but the implementation cannot enforce the claimed equivalence.

## Direct documentation mismatches

### 10. The OPUS phase-angle field name is stale

The spec maps `phase_angle_deg` to `SURFACEGEOsaturn_phase1`
(`SPEC.md:377-384`). The implementation uses the fixed disc-center field
`SURFACEGEOsaturn_centerphaseangle1` (`stages/opus.py:33-48`), as required by
closed issue KI-1. `notebook_opus.py:18-22` repeats the stale mapping.

### 11. The “one notebook per stage” and package-layout claims are obsolete

`SPEC.md:102-103`, `:242`, and `:1474-1477` promise a Marimo notebook and invoke
task for each stage. There are notebooks/tasks for ingest, QC, OPUS, Horizons,
normalize, CoG, and SPICE, plus the cross-stage centering notebook. There are no
Marimo notebooks for `saturn_centered_scaled`, `register`, or `limb_fit`.
`limb-fit-diagnostic` is a PNG renderer, not a Marimo notebook.

The package tree also omits implemented modules including
`stages/register.py`, `stages/limb_fit.py`, `bands.py`, `limb_fit.py`, and
`limb_fit_diagnostic.py`. Conversely, the invoke-task inventory at
`SPEC.md:1720-1722` omits the implemented `inv notebook-centering` task
(`tasks.py:500-503`).

### 12. Not all tunables live in `config.py`

The categorical rule at `SPEC.md:194-199` says every tunable lives in
`config.py`. Material algorithm and presentation dials remain elsewhere. Clear
examples are dropout detector thresholds (`bands.py:61-86`) and limb-fit fit
thresholds (`limb_fit.py:60-62`). The dwell default stretch, triage sheet size,
diagnostic colors, retry counts, and progress/commit intervals are also defined
outside config. Either the rule needs narrowing or these values need moving.

### 13. Horizons may perform many requests, not the single fetch described

The Horizons section describes one query and one raw response
(`SPEC.md:395-408`). The implementation caps a request at 40,000 rows, issues
multiple adjacent requests as necessary, concatenates complete responses into
`state.txt`, and parses multiple `$$SOE` blocks
(`stages/horizons.py:28-31`, `:105-129`). The current cache has 100,760 state
rows, so this is active behavior rather than a theoretical branch.

## Stale current-state statements and internal contradictions

### 14. Checked-in input counts are inconsistent within the spec

The checked-in quality file contains 263 labels: 159 good, 104 bad, and 109
dwell candidates. `SPEC.md:339-341` has those current values, but the storage
section (`:179-183`), the QC rule explanation (`:323-325`), the triage count
(`:1535-1541`), and the current-known-issues list (`:1784-1785`) still say 245
reviewed / 86 bad. The live triage candidate union is 263, not 245.

### 15. Export counts and timestamps predate the camera-switch change

Using the implemented `export.select_frames` against the current cache gives:

| Measurement | Implemented/current | `SPEC.md` claim |
|---|---:|---:|
| Video source frames | 8,808 | 9,168 (`:1330`) |
| Dwell frames | 450 | 450 |
| Total output frames | 9,258 | 9,618 (`:1330-1332`) |
| Duration at 30 fps | 5:08.6 | 5:20 |
| Dwell insertion | after frame 5,059 | after frame 5,419 (`:1462-1463`) |
| Second camera cut, including dwell | about 04:07 | frame 7,774 / 04:19 (`:720-723`) |

The current filter counts are BLUE 1,642; VIOLET 1,608; GREEN 1,587; CLEAR
1,550; ORANGE 1,253; UV 1,168, rather than the six counts at
`SPEC.md:1403-1405`. The registration section already gives the newer 8,808
count (`SPEC.md:1051`), so the document contradicts itself.

The cited render cost, 9,636 PNGs, and 2,817 clipped frames
(`SPEC.md:1238-1243`, `:1335-1343`) are historical results presented as current;
the clipping count is additionally affected by finding 7.

### 16. The “current issues” and future-work prose describes behavior already changed

Several later sections lag the stage descriptions and code:

- The QC and known-issues prose says the 20 KI-16 images render blank
  (`SPEC.md:326-330`, `:1781-1782`). The scaled/stabilized path now detects 25
  contradicted frames and source-centers them; the spec's own scale section
  describes this. The raw `saturn_centered` recipe can still use the bad SPICE
  position, so the statement needs recipe-specific qualification.
- Future-work item 5 says the subject-size-aware upper percentile is “waiting,”
  and that SPICE geometry is “simply not consulted” (`SPEC.md:2012-2025`,
  `:2039-2041`). That feature is implemented in
  `stages/normalize.py:89-97` and described as current behavior earlier in the
  same spec.
- The “currently open and relevant” list omits later active compromises such as
  KI-32, KI-34, KI-35, and the still-partly-open KI-36, even though preceding
  sections discuss them. It also says issue status has one home outside the
  spec (`SPEC.md:1750-1755`) immediately before maintaining a stale second list.

These are not merely historical notes: they are written as statements of the
current system and would mislead a rebuild or the choice of next work.

## Overall assessment

The image-processing algorithms are generally described in substantial and
often accurate detail, and the default tests pass. Drift is concentrated in
the orchestration contract and in sections that retained old measurements after
later turns. The highest-priority corrections are findings 1-6: they affect
whether the documented commands actually rebuild the intended data and whether
stored provenance means what the spec says. Findings 14-16 are the largest
source of reader confusion because mutually incompatible “current” states now
coexist in the same document.
