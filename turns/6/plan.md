# Turn 6 Plan: Degraded-pointing windows

Implementation plan for the decision in
`turns/6/options_for_fixing_missing_centering_data.md` §3.

Inside a configured window where the C-kernel pointing is unusable, select the
wide-angle camera and place frames source-centred rather than Saturn-centred.
Everything else — the scale schedule, the recipes, the export — is unchanged.

Small turn: one config block, one new concept (`centering`), and a schema
refactor that simplifies the existing code rather than adding to it.


## 0. Ground truth, already measured

1. **The gap is 1980-10-29 → 11-01**, affecting **87% of narrow-angle and 97% of
   wide-angle** frames in it. It is a hole in the platform pointing record, not
   one camera's kernel, so camera choice cannot dodge the *error*.
2. **Wide angle helps by framing, not accuracy.** Canvas error is `e / σ`,
   identical for both cameras. But the wide-angle source covers 253% of the
   canvas versus narrow angle's 34%, so Saturn stays whole and the frame stays
   filled.
3. **Source-centring is a better estimator than the kernel here.** Saturn's mean
   position in those wide-angle frames is (481, 482) against a frame centre of
   (499.5, 499.5), median 49 px away, and **100% of frames** have Saturn inside
   the visible window when source-centred.
4. **Swapping cameras mid-regime introduces no size pop**, because displayed
   diameter is `θ / σ` and σ has no camera term. Changing a frame's camera
   changes its zoom, not its apparent size.
5. **Costs:** 390 → 122 frames in the window; 20% of native resolution; two
   centring transitions at the window edges (~250 canvas px step each).


## 1. Decisions taken (gaps resolved here)

- **Store the centre point, not a mode flag.** The stage currently stores a
  paste offset derived from Saturn's position. Replace that with an explicit
  `center_row` / `center_col`: *the source pixel that should land at the canvas
  centre*. Saturn-centred frames store Saturn's predicted position; source-centred
  frames store (499.5, 499.5). Everything downstream — paste offset, crop
  window, the export's `crop_resize` call — then reads one pair of numbers and
  needs no branching at all. This removes a conditional rather than adding one.
- **`centering` is stored as TEXT** (`saturn` | `source`) alongside it. It is
  technically derivable from `image_time`, which brushes against the project's
  "no derived flags" rule, but it records *what was actually done* rather than
  re-deriving a policy in two places. The export must not re-implement the
  window logic.
- **Windows are a config list**, not a single range, so a second one can be
  added without code. Only one is populated; the Dec 9 cluster (2 frames) is not
  worth a window.
- **The window forces the camera by date**, not per-frame by staleness.
  Per-frame selection would interleave narrow- and wide-angle frames of visibly
  different sharpness, which would look worse than the problem being fixed.
- **The scale schedule is untouched.** Regimes stay keyed to their existing
  epochs; a wide-angle frame inside regime A simply gets `z = s_WA / σ ≈ 5.07`.


## 2. `config.py` additions

```python
# Degraded-pointing windows (turn 6). Inside these the C-kernel has no usable
# record -- see turns/6/options_for_fixing_missing_centering_data.md. We take the
# wide-angle camera (its field contains Saturn plus the error, so the planet
# stays whole) and place frames source-centred, trusting the mission's own aim
# rather than a pointing record borrowed from an unrelated observation.
DEGRADED_POINTING_WINDOWS = (
    (datetime(1980, 10, 29, tzinfo=UTC), datetime(1980, 11, 1, tzinfo=UTC)),
)
DEGRADED_POINTING_CAMERA = INSTRUMENT_WA
```


## 3. `scale_schedule.py`

```python
def in_degraded_window(image_time) -> bool
def centering_for(image_time) -> str            # "source" | "saturn"
def center_point(image_time, saturn_row, saturn_col) -> tuple[float, float]
```

`center_point` returns `(499.5, 499.5)` inside a window and Saturn's predicted
position outside it. Pure, no DB — unit-testable with no fixtures, like the rest
of the module.

`scaled_paste_offset` keeps its signature; it is already "the offset that puts
this point at the canvas centre", which is exactly the generalisation needed. Its
argument names change from `saturn_row/col` to `center_row/col`.


## 4. Stage `saturn_centered_scaled`

Schema gains three columns:

```sql
centering   TEXT,     -- 'saturn' | 'source'
center_row  REAL,     -- source pixel that lands at the canvas centre
center_col  REAL
```

`compute_row` sets `center_row/col` from `center_point(...)`, then derives
`paste_row/col` and `crop_window_px` from that instead of from Saturn's position.
`scaled_saturn_row/col` stay as they are — they still record where Saturn is
predicted to be, which is what makes "how far off was the un-centred frame?"
answerable later.

Schema change means dropping the table and re-running (per the project's
no-migrations rule): `inv mark-dirty saturn-centered-scaled` after a manual
`DROP TABLE`. The stage takes ~4 minutes.

The summary gains a line: frames per centring mode, and the window(s) in force.


## 5. `export.py`

**Camera selection.** `select_camera(image_time, instrument_name)` gains the
window check, before the existing date rule:

```python
if in_degraded_window(image_time):
    return instrument_name == config.DEGRADED_POINTING_CAMERA
```

**Placement.** `_place_saturn_centered_scaled` is unchanged — it already reads
the stored `zoom` and paste offset, both of which now carry the source-centred
values automatically.

**`crop_resize` call site** changes from `row["saturn_row"], row["saturn_col"]`
to `row["center_row"], row["center_col"]`. This is the one line that would
silently produce a wrong crop if missed: the frame would be cropped around
Saturn's (bogus) predicted position while being pasted source-centred, so the
visible window and the paste offset would disagree.

`saturn_centered` (turn 4) keeps centring on Saturn everywhere, unchanged, so
the two recipes remain a clean A/B on this decision.


## 6. Tests

**`tests/test_scale_schedule.py`** — no fixtures:

- `in_degraded_window` at both edges (start-inclusive, end-exclusive) and outside.
- `centering_for` returns `source` inside, `saturn` outside.
- `center_point` returns the frame centre inside the window and Saturn's
  position outside it.
- `scaled_paste_offset` on a source-centred frame puts (499.5, 499.5) at the
  canvas centre — the same marked-pixel check, with a different centre.

**`tests/test_saturn_centered_scaled.py`** — integration:

- Every row in the window has `centering = 'source'` and `center_row/col` at the
  frame centre; every row outside has `centering = 'saturn'`.
- The stored paste offset puts `center_row/col` at the canvas centre, for both
  modes.
- Displayed diameter stays monotonic across the window edges — the camera swap
  must not perturb it, since σ is unchanged.

**`tests/test_export.py`**:

- `select_camera` prefers wide angle inside the window and follows the date rule
  outside it.
- A frame list spanning the window contains only wide-angle frames within it.


## 7. Order of work

1. `config.py`, `scale_schedule.py` helpers + their unit tests.
2. Stage schema and `compute_row`; drop the table, re-run, check the summary:
   the window should report ~122 wide-angle frames, all `centering = 'source'`.
3. `export.py` — `select_camera` and the `crop_resize` call site.
4. **Slice render, Oct 27 – Nov 3**, `saturn_centered_scaled`. This straddles
   both window edges and the old problem area; about 3 minutes at 2.1 frame/s.
   Look at it. This is the acceptance test.
5. If it holds up, full re-render (~77 min).
6. `SPEC.md`, `KNOWN_ISSUES.md` (`KI-7` → mitigated further; note the residual
   and that image-based refinement remains the real fix), `pytest`, `ruff`.


## 8. Risks

- **Cropping around the wrong centre** (§5) is the likeliest bug and would be
  subtle: the frame would look mis-framed rather than obviously broken. Covered
  by the stored-offset test and visible immediately in the slice.
- **The window edges** will show a step as centring changes mode. Expected,
  quantified (~250 canvas px), and worth judging on the slice — if it is
  objectionable, a short cross-fade or a few frames of blended centring is the
  fallback, but that is complexity we should only buy if the plain version fails.
- **Frame-rate discontinuity**: those three days pass ~3× faster. Only visible as
  pacing, and the timescale is already arbitrary.
- **The window is hard-coded from one measurement.** If the frame set changes,
  the window will not follow. Acceptable — it is config, and the diagnostic in
  `notebook_spice` shows staleness against time so drift would be visible.
