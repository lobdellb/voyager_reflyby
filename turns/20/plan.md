# Turn 20 — plan

Builds items 1 and 3 of `brief.md`. Item 2 is delivered as
`turns/20/anchor_options.md` and needs no code.

**No pipeline stage, schema, config or render changes.** Two read-only notebooks
and the shared helpers they need. That is deliberate: the turn exists to decide
what to change next, and changing something now would be deciding without looking.


## 1. Shared groundwork — `src/analysis/notebook_helpers.py`

Everything both notebooks need. Kept here rather than duplicated, and kept out of
`voyager_flyby/` because none of it is pipeline code.

### 1.1 `load_register_frames(conn) -> pandas.DataFrame`

One row per rendered frame, in render order, joining what is already stored:

| from | columns |
|---|---|
| `register` | `drow`, `dcol`, `canvas_drow`, `canvas_dcol`, `shift_drow`, `shift_dcol`, `agreement`, `candidate_rank`, `zoom_used`, `work_px`, `chain_id`, `status` |
| `saturn_centered_scaled` | `center_row`, `center_col`, `zoom`, `rotation_deg`, `centering`, `paste_row`, `paste_col` |
| `image_cog` | `cog_row`, `cog_col`, `cog_spread_px`, `cog_edge_dist_px` |
| `spice_geometry` | `saturn_row`, `saturn_col`, `saturn_eq_radius_px`, `distance_km`, `pointing_dt_s`, `has_pointing` |
| `image_metadata` | `image_time`, `instrument_name`, `filter_name` |
| `histogram_norm` | `p01`, `p99` |

**`center_row`/`center_col` must be read raw**, not through
`export.select_frames`, whose query adds `register.drow` back on — the same trap
`stages/register.py:frames` documents. Ordering is `image_time ASC, product_id
ASC`, matching `select_frames`.

Derived columns, computed once:

- `target_row`, `target_col` = `(cog - centre) * zoom` — the drag target in canvas px
- `e_row`, `e_col`, `e` = `canvas_d* - target_*` and its magnitude — the rendered
  distance between the anchor and the canvas centre (`brief.md` §3)
- `de` = frame-to-frame change in `e`; **`e_jump`** = `de` clipped at 0, the
  ranking statistic for notebook 2
- `shift_px` = `hypot(shift_drow, shift_dcol)`
- `dtarget_px` = frame-to-frame movement of the drag target — **the second term of
  the recurrence**, and the one `brief.md` §4.1 found the naive detector was
  silently conflating with the first
- `attribution` ∈ {`correlator`, `anchor`, `both`, `neither`} — per `brief.md`
  §4.1, from which of `shift_px` / `dtarget_px` accounts for the rise in `e`.
  Thresholded relative to the event's own size, not absolutely, so it stays
  meaningful across the 100–1,000 px range events actually span
- `chain_pos` = index within `chain_id`, so the first frame of a chain is visibly
  a seed rather than a mystery

### 1.2 `load_manifest(run_dir) -> DataFrame` and `newest_run()`

Reads `frames.csv` from an export run: `frame` (the sequence number),
`product_id`, `kind`, `hold_index`. `newest_run()` returns the most recent
`output/export_*/` that has a `frames.csv` (brief Q3).

Two mappings, both needed and neither invertible on its own:

- sequence -> product id: direct, and one-to-many inside a dwell hold;
- product id -> sequence: **not unique** (a dwell still occupies up to 90
  consecutive frames) and **not total** (a frame in the register table may not be
  in that run, if the run used `--limit`/`--since`). Return the first matching
  sequence number and `None` when absent, and say so in the UI rather than
  raising. A stale run directory must degrade to "no sequence number", never to
  a wrong one.

### 1.3 `remeasure_pair(prev_row, row, images_dir) -> PairMeasurement`

The one piece of real machinery (`brief.md` §6). Reproduces exactly what
`register.measure_chain_step` did for this pair, and keeps what the stage threw
away:

1. `work = register.work_size(prev_zoom, zoom)`
2. patch centres reconstructed the way the stage does it — the previous frame's
   *corrected* centre, `center + offset / zoom`, taking `offset` from the stored
   `canvas_d*` of the preceding row
3. `a, b = register.prepare_working(*register.working_patch(...))` for both
4. `surface = register.correlation_surface(a, b)`
5. `peaks = register.candidate_peaks(surface, REGISTER_CANDIDATE_PEAKS, REGISTER_PEAK_SEPARATION_PX)`
6. `agreement` at **every** peak, not just the winner, at both the downsampled
   scale the stage selected on and full resolution

Returns the two prepared patches, the surface, and a table of candidates:
`rank`, `drow`, `dcol` (canvas px), `peak_height`, `agreement_down`,
`agreement_full`, `chosen`, and the distance from that candidate to the drag
target. **This is the money view**: it separates "the correlator was wrong" from
"the correlator chose wrong from a shortlist that contained the right answer",
and those want different fixes.

Two properties to get right, both of which have bitten this project before:

- **It must reproduce the stored answer.** A test asserts that on a sample of
  frames the recomputed winning shift matches `shift_drow`/`shift_dcol` to
  within a small tolerance. If the notebook and the stage disagree, the notebook
  is lying about what happened and is worse than nothing. This is the `KI-10`
  lesson applied in advance: verify the artifact you actually claim.
- **It is expensive** — ~0.3 s at zoom <= 1, ~1.3 s above — so it runs on demand
  for the selected frame only, cached by product id, never over a range.

### 1.4 `render_canvas(row, images_dir, size=500) -> np.ndarray`

One frame as the export would render it, at reduced size: reuse
`export._place_saturn_stabilized`, `export.place_on_canvas` and `export.rescale`
rather than reimplementing placement. Reimplementing it is how the render and the
diagnostic drift apart.

### 1.5 `draw_vectors(img, vectors)`

Arrows from the canvas centre, with a legend. Used by notebook 1 (brief Q2).


## 2. Notebook 1 — `src/analysis/notebook_register.py`, `inv notebook-register`

The frame inspector.

**Selection row.** A product-id text box, a sequence-number number box, and
`<<` / `<` / `>` / `>>` buttons (1 and 10 frames). All three write to one
`mo.state` holding the render-order index, so any of them can drive and the other
two follow. A run-directory dropdown, defaulting to `newest_run()`.

**Top row — three panels**, frames `i-1`, `i`, `i+1`. A radio switches all three
between (Q1):

- **rendered canvas** (default) — what the eye sees, via `render_canvas`;
- **working patch** — what the correlator saw, via `remeasure_pair`. This is the
  view that explains a wrong correlation, because it shows the apodisation, the
  dropout mask and the frame boundary that the correlator is actually locking
  onto.

Each panel carries three arrows from its centre (Q2), with a legend and each
labelled with its magnitude in canvas px:

| arrow | quantity | what it means |
|---|---|---|
| step | `shift_drow/dcol` | how far this frame's content moved from its predecessor |
| accumulated | `canvas_drow/dcol` | total correction applied, relative to SPICE |
| anchor | `target_row/col` | where the drag is pulling |

The angle between *step* and *anchor* is the thing to look at on a suspect frame,
which is why all three are drawn together rather than in separate views.

**Middle row — three correlation surfaces**, each frame against its predecessor.
Displayed `fftshift`-ed with the origin marked, log-ish colour scale (the peak is
orders of magnitude above the floor), the chosen peak ringed and the other
candidates marked with their rank. Origin = "no motion relative to the previous
frame's corrected position", which the panel says in words, because reading a
phase-correlation surface without knowing where zero is is guesswork.

**Bottom — metrics.** Two tables:

1. *Per frame*, for all three: product id, sequence number, time, instrument,
   filter, status, `chain_id`/`chain_pos`, `centering`, zoom, `work_px`,
   `agreement`, `candidate_rank`, `|shift|`, `|e|`, change in `e`, displayed
   Saturn radius, `pointing_dt_s`.
2. *Candidate shortlist* for the centre frame — the §1.3 table. Highlight the
   chosen row, and flag when a rejected candidate scored within 0.05 of the
   winner (that is a coin toss, and a coin toss that lands 300 px away is a
   different problem from a confident wrong answer).

Plus a context strip: `|shift|` and `|e|` over ±200 frames with the current
position marked, so a frame is never inspected without knowing whether its
neighbourhood is quiet or a mess.


## 3. Notebook 2 — `src/analysis/notebook_register_decay.py`, `inv notebook-register-decay`

The detector.

**Detection** (brief Q4). Rank frames by `e_jump` — the rise in the rendered
anchor-to-centre distance. A threshold slider, defaulting to 150 canvas px, which
selects 155 events of the 9,168 frames as currently measured. Deliberately *not*
an exponential fit: `a` is known exactly, so fitting it would measure our own
arithmetic back out (`brief.md` §3). The decay is drawn, not fitted.

**Every event is attributed, not merely ranked** — `brief.md` §4.1, and the
substantive change from the first draft of this plan. A rise in `e` has two
possible causes and the naive detector cannot tell them apart: at a 150 px
threshold, 35% of events are the correlator and **34% are the anchor jumping with
the correlator innocent**. The recurrence separates them exactly, so each event
is labelled `correlator` / `anchor` / `both` and the label is a filter at the top
of the table. A `filter = anchor` view is a list of centre-of-gravity failures,
which is the direct input to `anchor_options.md`'s Stage 1 and worth having on
its own.

Events are collapsed so that one lurch is one row, not thirty: consecutive
flagged frames within one half-life merge, keeping the largest.

**Event table** — sequence number, product id, time, **attribution**, `e`
before/after, `|shift|`, `dtarget_px`, `agreement`, `candidate_rank`, zoom,
instrument, filter, `chain_id`, `centering`, and the angle between the shift and
the drag target. Sortable, filterable by attribution, and clicking a row drives
the detail view.

**Detail view for the selected event:**

- `e` against frame number over a window of ±120 frames, with **the predicted
  0.977-per-frame envelope drawn from the event frame** — so the eye can see
  directly whether the recovery is the drag doing its job or something else;
- the few frames before and after as a thumbnail strip (default ±3, adjustable),
  each captioned with sequence number and product id, exactly as asked;
- the same per-frame metrics table as notebook 1, over the strip.

**Summary panels**, for judging the population rather than an instance: `e_jump`
against `agreement`, against `candidate_rank`, and against displayed Saturn
radius; and the counts by attribution. If the `correlator` events cluster at high
`candidate_rank` or low `agreement`, `KI-32` has a cheap fix. If they do not, it
does not, and that is worth knowing before more is built.

A link line on each event gives the render-order index to paste into notebook 1,
since the two notebooks are separate marimo processes and cannot share state.


## 3a. The decisions file — `data/inputs/registration_labels.json`

Brief Q5 and §7.1. Written by **both** notebooks through a shared helper, since a
frame reached from either deserves the same verdict.

**Shape.** An object with a `description` naming what it is and what absence
means, and an `entries` array. Per entry: `product_id`, `verdict` (one of
`bad_correlation`, `real_motion`, `bad_anchor`, `unclear`), `note` (free text),
`labelled` (UTC date), and an `evidence` object holding the measured values *at
the time of labelling* — `shift_px`, `dtarget_px`, `agreement`, `candidate_rank`,
`e_before`, `e_after`, `attribution`, `zoom`, `instrument`.

**Why evidence is stored rather than recomputed.** `KI-17` is the standing lesson:
a file recording a verdict with no reason cost this project an unaudited exclusion
list for several turns, and its entries could not be re-examined when the thing
that caused them changed. Registration is re-measured every turn, so a verdict
without the numbers it was formed against becomes unreadable the first time a dial
moves. Storing them lets a later reader see that a frame was labelled
`bad_correlation` at `agreement = 0.11` and check whether that is still true.

**Write discipline**, which is where a file like this goes wrong:

- **Read, merge, write whole.** Re-reading before every write, so two open
  notebooks cannot clobber each other, and re-labelling a product replaces its
  entry rather than appending a second one.
- **Sorted by `product_id`** on write, so the diff of a labelling session is the
  entries that changed and the file stays reviewable in git.
- **Absence means nobody has looked** — never "it is fine". The `KI-21` rule, and
  the only rule that stays safe as the file grows. Stated in the file's own
  `description` field, because that is where a future reader will look.
- **Nothing reads it this turn.** It is an input to a later change, like
  `image_quality_labels.json` was before `qc` consumed it.

**UI.** In both notebooks, beneath the metrics: a verdict radio, a note text box,
and a save button acting on the currently-selected frame. Above them, the existing
verdict for that frame if it has one, so a labelled frame is obvious and
re-labelling is deliberate. A count of how many frames are labelled, and how many
flagged events remain unlabelled, so a session has a visible end.


## 4. `tasks.py`

Two entries beside the existing `notebook-*` tasks, both via `_notebook`:

```python
@task(name="notebook-register")        # -> src/analysis/notebook_register.py
@task(name="notebook-register-decay")  # -> src/analysis/notebook_register_decay.py
```

Per `CLAUDE.md`, a task declares and runs its dependencies. These follow the
existing notebook convention of *not* forcing a possibly hours-long pipeline run
(`tasks.py:6`); instead each notebook checks for the `register` table on load and
says which `inv` command to run if it is missing, rather than raising a traceback.


## 5. Tests — `tests/test_notebook_helpers.py`

Notebooks are not testable; the helpers are, and they hold all the logic.

1. **`remeasure_pair` reproduces the stage.** On a small synthetic pair, its
   winning shift equals what `register.measure_chain_step` returns. §1.3's
   correctness condition, and the reason this file exists.
2. **The `e` derivation matches the stage's arithmetic.** Drive
   `register.drag_alpha` and the offset recurrence forward on synthetic input,
   compute `e` by the helper, and assert it equals `(1-a)(e_prev - shift - dtarget)`
   — i.e. that `brief.md` §3's closed form is what the helper computes.
3. **`e` decays at exactly `1-a` when no shift arrives.** The property the
   notebook draws an envelope for.
4. **Manifest lookup is honest**: a product id absent from the run returns
   `None`, and a dwell product returns its first frame number rather than
   raising, against a small fixture `frames.csv`.
5. **`load_register_frames` does not double-count the correction** — the centre it
   returns differs from `export.select_frames`' centre by exactly `drow`/`dcol`.
   This is the specific bug the stage warns about, so it gets a test.
6. **`render_canvas` agrees with the export** on one frame, to a resize
   tolerance. Cheap, and it is the `KI-10` check: the diagnostic must show what
   the film shows.
7. **Attribution is correct on synthetic events.** Construct one event driven
   purely by `shift`, one purely by `Δtarget`, and one by both, and assert the
   labels. This is `brief.md` §4.1's whole claim, and an attribution that is
   quietly wrong is worse than no attribution — it would send the next turn after
   the wrong defect with apparent evidence.
8. **The label file round-trips and merges**: writing a verdict then re-writing a
   different one for the same product leaves **one** entry, entries stay sorted,
   and an unrelated existing entry survives untouched. The clobber and the
   duplicate are the two ways this file decays.

Run with `uv run pytest`; `inv lint` and `inv test` before finishing.


## 6. Documentation

- **`SPEC.md`** — add the two notebooks to the diagnostics section, in present
  tense, with what each is for. Also add the closed form of `e` from
  `brief.md` §3 to the registration section: it is a property of the design, not
  of this turn, and it belongs in the living spec.
- **`KNOWN_ISSUES.md`** —
  - `KI-32`: record that the discriminator it says does not exist is now
    partially available and inspectable, and that a rise in `e` has **two**
    causes which the stored columns separate (35% correlator, 34% anchor at a
    150 px threshold). **Status stays Open** — this turn builds the instrument,
    it does not close it.
  - `KI-6`: add §0.1's table. The entry currently records that the centroid is
    *biased*; the measurement says it is the **most accurate estimator available**
    — 58.6 canvas px from the content-tracked position against SPICE's 142.5 —
    and that its real weakness is variance, at 40.0 canvas px frame-to-frame
    against SPICE's 13.2. That is a meaningful correction to the entry's tone as
    well as its content, and it is why the drag's slowness is load-bearing rather
    than merely cautious. Point at `turns/20/anchor_options.md`.
  - **New entry** for the label file's existence and the fact that nothing reads
    it, so it does not become a second `saturn_bad_images.json` — a file whose
    purpose nobody recorded (`KI-17`).
  - **New entry** if the build turns any up. Nothing is expected — no pipeline
    code changes — but §1.3's reproduction check is exactly the kind of thing
    that finds a discrepancy, and if the notebook cannot reproduce the stage that
    is a defect in the stage, not in the notebook, and gets written down.


## 7. Order of work

1. `notebook_helpers.py` §1.1–§1.5 and the label-file helper, with the tests as
   they are written
2. `notebook_register.py`, then its `inv` task
3. `notebook_register_decay.py`, then its `inv` task
4. Run both, on real data, on a frame known to be bad — one of the 155 events,
   and one of each attribution class — and confirm the views actually explain
   something. A notebook that opens is not a notebook that works.
5. `SPEC.md`, `KNOWN_ISSUES.md`, `inv lint`, `inv test`


## 8. The likeliest bug in this plan

Named in advance, per the convention that turn 6 established and then failed to
follow.

**`remeasure_pair` reconstructing the wrong patch centre.** It has to rebuild
state the stage held in a local variable: the previous frame's *corrected* centre
is `center + offset/zoom` where `offset` is the previous row's `canvas_d*`, and
the current frame's patch is cut around *its* centre plus the same previous
offset. Get either wrong and the surface still looks plausible, the peaks are
still peaks, and every conclusion drawn from the notebook is quietly about a
different pair of patches than the stage measured.

It fails silently and it is the whole basis of both notebooks, which is why §5.1
is the first test and why it asserts against `measure_chain_step` rather than
against a hand-computed expectation.
