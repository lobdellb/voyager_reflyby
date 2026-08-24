# Turn 11 — plan

The investigation and the dwell machinery are already built (`brief.md`, *What was
built this round*). What is left is the part the brief repeatedly defers: **the
answer is sitting in a file nothing reads.** This plan wires it in, retires the
two lists it supersedes, rebuilds every derived table from scratch, and re-renders
everything.

Order is forced. `qc` has to change before anything downstream can be rebuilt,
and the rebuild has to finish before the dwell section has geometry for the
frames it re-admits. Item 1 cannot be built before item 2, even though they look
independent.


## 1. `qc` reads `image_quality_labels.json`

`src/voyager_flyby/stages/qc.py`:

- `load_labels(path) -> dict[str, dict]` replaces `load_bad_list`. Reads the
  file's `labels` object; raises `ValueError` if the document is not a dict with
  a `labels` key (the old loader's non-list guard, moved).
- `is_hand_flagged_bad = 1 if labels.get(pid, {}).get("verdict") == "bad" else 0`.
- **A product absent from the file is not flagged.** Absence keeps meaning
  "nothing known against it"; the alternative erases the ~14,200 frames nobody
  has ever looked at.
- `is_saturn_target` and `is_used` are unchanged.
- The constructor argument becomes `labels_json`.
- The run prints how many rows it flagged and how many labelled products it
  matched, so a mis-keyed file is visible in the log rather than silent.

**`verdict` describes the source, not renderability.** The 20 `KI-16` frames are
labelled `good` and render blank because their pointing is wrong. They stay
`is_used = 1` and stay in the export (brief issue 7). One field, one meaning —
that is the whole lesson of `KI-17`, and re-using `verdict` to mean "renders
badly" would recreate the defect being closed.

Side effect, recorded so it is not later mistaken for an accident: `C3492654`,
`C3492658` and `C3492707` are in `saturn_bad_images.json` and labelled
`good` + `dwell_candidate`. Switching inputs reconciles them with no edit; the
labels file wins by design.

## 2. Delete `saturn_bad_images.json`

- Remove the file and `config.SATURN_BAD_IMAGES_JSON`.
- `triage.candidate_ids()` is its other consumer. It becomes: **every labelled
  product** ∪ `KNOWN_BAD_POINTING` ∪ `EXTRA_CANDIDATES` ∪
  `dwell_window_ids(conn)`, intersected with what is actually in
  `image_metadata`. That is the "triage all of it" decision — the whole labelled
  set plus every frame inside the dwell window — and including the window
  explicitly (rather than relying on the 93 already being labelled) keeps the
  sheet set correct if the window moves.

Justification for deleting rather than keeping both is brief issue 5: this is a
list of verdicts, every one re-derived by hand and absorbed into the labels file
with its reason, note and measurements. It is not an independent source, so the
*all data sources stay available* principle does not apply. Git keeps it.

## 3. Delete `passthrough_images.json` and the passthrough mechanism

All 70 entries fall strictly inside the dwell window, and everything strictly
inside the window is cut from the video, so not one is reachable.

- Remove the file and `config.PASSTHROUGH_IMAGES_JSON`.
- Remove `scale_schedule.passthrough_products()` / `is_passthrough()`.
- Remove the passthrough branch and `passthrough_placement()` from
  `stages/saturn_centered_scaled.py`. `centering` drops to two values,
  `saturn` and `source`; `summary()` loses the third line.
- `tests/test_saturn_centered_scaled.py`: drop the `centering != 'passthrough'`
  clause from the `selected` fixture, change the mode assertion to
  `{"saturn", "source"}`, and restore the displayed-diameter ceiling — with the
  peak frames back on the schedule the max returns to ~11,000 px rather than
  ~5,168.

This closes `KI-13` outright rather than mitigating it.

## 4. `frames.csv` beside every export run

The brief's proposal 4. Every frame number in `brief.md` is about to become
unresolvable, which is the argument for it: a render should carry its own index.

`run_export` writes `out_dir/frames.csv` — one row **per output frame**, so a
frame number resolves by lookup with no arithmetic:

```
frame,product_id,image_time,instrument,filter_name,kind,centering,stretch,hold_index
```

- `kind` is `video` or `dwell`.
- `stretch` is `pipeline` for video frames, the entry's named stretch for stills.
- `hold_index` is 0 for video frames and counts within a held still, so the
  repeated PNGs of one dwell frame are distinguishable.
- One file per run, not per recipe: frame numbering is identical across recipes
  in a `--compare` run, which is the property that makes the comparison honest.
- Written incrementally as frames are emitted and flushed, so a run that dies
  part-way still leaves a usable index of what it did write.

## 5. `inv reset-derived` — erase anything that could be stale

A `--cascade` dirty leaves the old rows in place; they are overwritten per
product but orphans from previously-excluded frames survive, which is exactly the
`CLAUDE.md` trap about `rows == is_used` failing. Since this run flips 49 frames
into use and 3 out, the honest thing is to drop and rebuild.

New task `inv reset-derived [--yes]`. Without `--yes` it prints what it would
drop and exits. With it:

- `DROP TABLE` on `histogram_norm`, `image_cog`, `spice_geometry`,
  `saturn_centered_scaled`.
- Delete `pipeline_state` rows for `qc`, `normalize`, `cog`, `spice`,
  `saturn_centered_scaled`.

Deliberately **not** touched: `image_metadata` and the pickles (ingest is
expensive and unaffected by the labels — the QC columns are simply recomputed),
`opus_geometry`, `horizons_state` and `spice_kernels` (functions of the cached
external responses and the kernels on disk, not of `is_used`).

Also fix a stale docstring found on the way: `inv run-all` iterates the whole
registry, so it runs `spice` and `saturn_centered_scaled` too — "everything
through cog" is wrong in both `tasks.py` and `SPEC.md`.

## 6. Tests

- `tests/test_qc.py` rewritten against a labels-shaped fixture: the truth table,
  `good` not flagged, **absent not flagged**, a `bad` verdict flagged, malformed
  document rejected, resume/dirty behaviour unchanged.
- A test that the checked-in labels file and `dwell_sequence.json` agree — every
  sequence entry is a `dwell_candidate` — extending what `test_dwell.py` already
  checks, now that `qc` depends on the same file.
- `tests/test_export.py`: `frames.csv` exists, has one row per PNG, and its
  `product_id` column matches the frame list.
- `tests/test_saturn_centered_scaled.py`: the passthrough edits above.
- `inv lint && inv test` clean before the long run starts.

## 7. Rebuild

```
inv reset-derived --yes
inv run-all              # qc, normalize, cog, spice, saturn_centered_scaled
inv status
```

Expected: `saturn_centered_scaled` rows exactly equal to `is_used` (no orphans,
for the first time), and `is_used` up by ~46 net.

## 8. Re-render everything

```
inv bad-image-triage      # now the full labelled set + the dwell window
inv excluded              # the 86 rejections
inv dwell-options         # the 109 candidates, selected and not
inv dwell-window-review   # the 93 inside the window
inv export --name saturn_stabilized    # frames + video.mp4
```

The export is the deliverable: a finished `video.mp4`, not just PNGs. `ffmpeg`
availability is checked before the long render rather than discovered after it.

Verification is against the artifact, not the log (`KI-10`): PNG count equals the
`frames.csv` row count, the video exists and is non-empty, and its duration
matches `frames / 30`.

## 9. Documentation

`SPEC.md` — *Storage* (both files gone, labels file now consumed), *QC* (new
input and rule), *Scale continuity* (passthrough section removed, `centering`
counts), *Export & compilation* (`frames.csv`, the passthrough sentence),
*Invoke tasks* (`reset-derived`, the `run-all` correction), *Deliberately not
implemented* (the "two hand-curated lists" bullet), *Future work* (items 1 and 2
done), and every count the rebuild changes.

`KNOWN_ISSUES.md` — close `KI-13` (passthrough mechanism deleted) and `KI-17`
(one list, with reasons, consumed by `qc`). `KI-16` stays open, and its 20 frames
now render as blank frames in the film, which is a new consequence worth stating
in that entry.

New entries for what this turn accepts rather than fixes:

- The dwell section plays stills captured outside the window it occupies, so the
  film jumps back in time when it starts (brief issue 1, option (a)).
- The five enabled stills are a seeded-random sample of 109, not a curated cut.
- `image_quality_labels.json` covers 245 of ~14,700 products; the unreviewed
  remainder is unflagged by construction.


## Risks

- **`inv spice` over ~14,500 images is the long pole.** If it is slower than
  expected the render still has to follow it, so it runs unattended and gets
  checked by artifact, not by a completion notification.
- **The video changes everywhere**, not just at the dwell section: 49 re-admitted
  frames are scattered across the whole encounter (brief issue 6, accepted).
- **The displayed-diameter ceiling moves back to ~11,000 px** now that the
  closest-approach frames are no longer passthrough — but those frames are inside
  the dwell window and cut from the video, so the schedule's peak is still not
  rendered. Worth checking the assertion actually reflects that.


---

## What actually happened

The plan held. Four things came up during the build that it did not anticipate,
recorded here because they change how long a rebuild takes.

**1. `inv run-all` ran `ingest` seven times.** It called `run_with_deps` once per
stage, so every upstream stage re-ran for every downstream one. A completed stage
is cheap but not free — ingest still verifies all 22 archives against the
database — so the redundant passes dominated the run. `run-all` now computes one
deduplicated dependency order and runs each stage exactly once.

**2. `image_metadata` had no index on `source_archive`.** The per-archive
completeness check queried by that column, so each of the 22 checks full-scanned
the fattest table in the database (`pvl_json` holds every label). Combined with
(1) that was ~11 GB of reads and roughly twenty minutes before any stage did
real work. `idx_image_metadata_source_archive` takes 0.1 s to build and drops the
lookup from seconds to 17 ms. An index changes no stored value, so it needed
neither a drop nor a dirty.

**3. Rendering is much slower than `SPEC.md` claimed.** The ~16 min figure was
for an unrotated recipe; `saturn_stabilized` does a second full-canvas resampling
pass per frame and runs at ~1.2 source/s — 123 minutes for the frames, then ~40
minutes for ffmpeg to encode 9,636 frames of 2000×2000 h264. Both numbers are now
in `SPEC.md` so the next person budgets for two and a half hours, not twenty
minutes.

**4. Long runs need to outlive the tool that starts them.** The first rebuild was
killed at a ten-minute cap mid-`cog`; nothing was lost, because stages are
resumable, but the relaunch was detached and monitored by polling the database
rather than by waiting on a process. Consistent with the standing rule in
`AGENTS.md`: check the artifact, not the notification.

### Verified, against the artifact rather than the log

- Every derived table holds **exactly 14,486 rows**, equal to `is_used`. No
  orphans — the first time `rows == is_used` has been true, which is what
  `reset-derived` bought.
- **9,636 PNGs = 9,636 `frames.csv` rows = 9,636 encoded video frames**, and the
  video's duration is 321.2 s = 9,636 / 30 exactly.
- A dwell hold is **90 byte-identical PNGs** with `hold_index` 0…89, resolving to
  one `product_id` in the manifest.
- `C3355241_GEOMED`, a `KI-16` product, renders **uniform** (min = max = 4) at
  frame 02407 — the documented consequence, confirmed in pixels rather than
  assumed.
- 292 tests pass, including the integration suite against the rebuilt database.
