# Operating the system

How to do things once the film has been built: check the state, re-run what a
change affects, record hand decisions, render, review, and get out of trouble.
Building from scratch is in `docs/building-the-film.md`. What each tool's
controls do is in `docs/reference/tools.md`.

Every command runs from the repo root through uv: `uv run inv <task>`. Each
task's options are in its help: `uv run inv --help <task>`.

## Checking the state

`uv run inv status` is the one place to look. It is strictly read-only (it opens
the database with SQLite's read-only mode, so it can never change anything) and
reports:

- each stage's done and pending counts, and which stages are expensive;
- SPICE pointing coverage: fresh, near, borrowed and missing;
- **freshness**: every config change, stale stamp or pending piece of work that
  would make a render refuse, and how many hand pins need a look.

## Running stages

Each stage has a task (`inv ingest`, `inv qc`, … `inv orb-solve`,
`inv repair-mask`), and `inv run-all` runs them all in dependency order. A stage
task runs the stage's whole dependency chain first, so `inv orb-solve` also
brings everything upstream of it up to date.

**The expensive gate.** If the chain includes an expensive stage that has work
to do, the task starts nothing: it lists every such stage, why it has work and
roughly what it costs, and exits. Add `--yes` to go ahead. A cheap stage with
work to do just runs.

`--db PATH` runs any stage task against another database, such as a scratch copy.

## When something changes, what re-runs

| You changed | What happens | What to run |
|---|---|---|
| A value in `src/voyager_flyby/config.py` | The next stage task or `run-all` dirties every stage whose code can read that key, and everything downstream of it, and says so. `inv status` reports it; the renders refuse. | `inv run-all --yes` |
| Pins, in the annotation tool | `orb_solve` sees its inputs have changed; the renders refuse until it re-runs. | `inv orb-solve` (seconds) |
| `image_quality_labels.json` or `marked_bad.json` | Nothing, automatically: the contents of data files are not tracked. | `inv mark-dirty qc`, then `inv run-all --yes`. Dropping or adding frames changes the film's frame list, so the ORB stages re-run, much of it expensive. |
| A SPICE kernel file on disk | `spice` warns but does not dirty itself. | `inv mark-dirty spice --cascade`, then `inv run-all --yes` |
| The play list or the grey-still tuning | Nothing to re-run: the renders read both files directly. | Render again. |
| Code that changes a stage's output | See `CONTRIBUTING.md`: bump the stage's `VERSION`. | `inv run-all --yes` |

**`inv mark-dirty <stage> [--product <id>] [--cascade]`** forgets that work is
done, so it is redone: one product or all, and with `--cascade` everything
downstream too. It is for what the automatic checks cannot see.

**`inv reset-derived`** drops every table derived from QC's verdicts (the
normalize, CoG, SPICE, base and ORB tables) so the next `run-all` rebuilds them
from nothing. Use it when the set of frames in use has changed a lot: dirtying
re-runs the stages but leaves rows behind for frames no longer in use. Those
rows are harmless, since nothing selects them, but they make "one row per used
frame" untrue. It leaves the ingest, OPUS, Horizons and kernel tables alone.
Without `--yes` it only prints what it would drop.

## The hand-made decisions

Every hand-made decision in the film is in one of five checked-in files under
`data/inputs/`. Everything else is computed.

| File | What it holds | How it is changed |
|---|---|---|
| `image_quality_labels.json` | The hand review: for 264 frames, a verdict (159 good, 105 bad), a reason, a note, the measured triage class, and whether the frame is a dwell candidate (109 are). | By hand, using the review sheets from `inv bad-image-triage`. Then `inv mark-dirty qc`. |
| `marked_bad.json` | Frames marked bad in the annotation tool. | The tool's "mark bad" button (key `b`), or by hand. Then `inv mark-dirty qc`. |
| `register_overrides.json` | The backup of the hand pins. The pins themselves live in the database table `register_override`. | `inv export-overrides` writes it from the database; `inv import-overrides` loads it back. |
| `dwell_sequence.json` | The dwell section's play list: which stills, in what order, held how long. | By hand for colour stills, holds and order; `inv tune-dwell` selects and deselects grey stills. |
| `dwell_grey_tuning.json` | The menu of grey dwell stills, and each one's black point, white point and tone curve. | `inv tune-dwell`. |

A frame absent from the labels file is not flagged: absence means "nobody has
looked", not "it is fine". About 98.5% of frames have never been reviewed.

## Pinning a frame

Pins correct where a frame sits in the film. They are saved to the database
only, so back them up to the checked-in file at the end of a session.

1. Find the problem: watch a render and note the output frame number. The
   render's `frames.csv` maps it to the photograph (`product_id`). Or start from
   the solve's own list: `uv run inv orb-review` writes `output/orb_review.txt`.
2. `uv run inv annotate-jumps` and open `http://127.0.0.1:5057/`. It brings
   `orb_solve` up to date first; `--allow-stale` skips that and serves the tool
   over whatever the solve last produced.
3. Pick a review list in the top bar, go to the frame, line it up against the
   frame before it (arrow keys move, Shift+←/→ rotates, Shift+↑/↓ scales;
   "auto-register" refines the position), and save.
4. **Pin one frame of a bad stretch, then re-solve before touching its
   neighbours.** A pin moves every frame linked to it, and two pins that disagree
   with the links between them make the film jump at one place rather than drift.
5. `uv run inv orb-solve` (seconds), then render just that stretch and look:
   `uv run inv export-colour --since 1980-11-02 --until 1980-11-03`.
6. When the session is done: `uv run inv export-overrides` and commit
   `data/inputs/register_overrides.json`.

A pin is absolute: it says where its frame goes, not how it sits relative to the
frame before. If the frame before it moves later (because it was re-pinned, or a
re-solve moved it), the pin is listed as stale and should be checked and saved
again.

To remove a frame from the film instead, use "mark bad & next" (key `b`) in the
same tool, then `inv mark-dirty qc` and `inv run-all --yes`. The mark takes
effect only then. Once a frame has left the film the tool cannot open it, so to
undo a mark, edit `marked_bad.json` by hand.

## The dwell section

The stills played at closest approach are chosen and tuned by hand.

1. **See the candidates.** `uv run inv dwell-runs` writes `output/dwell-runs/`:
   the candidates grouped into runs of consecutive shots, each frame under five
   stretches, and a composed colour still for every set of colour frames taken
   together. `index.csv` lists every file and every set it skipped, with why.
   `inv dwell-options` renders every candidate, and `inv dwell-window-review`
   every frame the section cuts out.
2. **Add a colour still** by copying its frames (the `product_ids` column of
   `index.csv`) into `data/inputs/dwell_sequence.json` as a `colour` entry.
3. **Tune and select grey stills** with `uv run inv tune-dwell` at
   `http://127.0.0.1:5058/`: set each still's black and white points and curve,
   tick "selected", and save (Ctrl+S). Saving writes the tuning file and inserts or
   removes the still in the play list, in capture order.
4. **Arrange the section** by editing the play list: entries play in file order;
   `hold_seconds` sets a still's length (default 4 s); `"enabled": false`
   benches an entry without deleting it. Every frame an entry names must be a
   dwell candidate in the labels file.
5. Render. Both renders check the play list before they start and stop with the
   entry's position if something is wrong.

## Rendering

| Render | Command | Output |
|---|---|---|
| The colour film | `inv export-colour` | `output/export_colour_<timestamp>/` |
| The greyscale film | `inv export --name saturn_stabilized` | `output/export_saturn_stabilized_<timestamp>/` |

Both share these options:

- `--since YYYY-MM-DD`, `--until YYYY-MM-DD`, `--limit N`: render part of the
  film. The dwell section is included only if the range spans it.
- `--resume DIR`: finish an interrupted render, drawing only the missing frames.
  If the database has changed since, start a new render instead: frame numbers
  are positional.
- `--allow-stale`: render despite stale inputs. The problems are written to
  `stale.txt` and stamped on every frame.

The greyscale export also takes `--triage` (large captions with each frame's
links, pin and review status, and red flags for fallback placement and clipping),
`--no-annotate`, `--compare` (the `basic` and `saturn_centered` recipes side by
side) and `--no-overlay`. By default it writes, for every frame, an overlay image
with the previous frame in red and this one in green, so a misplacement shows as
coloured fringes.

## Reviewing a render

- **`frames.csv`** in the render folder maps every output frame to its
  photograph, time, camera and filter. It stays correct after the database
  changes, so always look frames up there rather than in the database.
- **`override_review.txt`** lists pins that need a look.
- **`inv excluded`** renders every frame the hand review rejected;
  **`inv bad-image-triage`** renders the review sheets the labels were made from;
  **`inv band-review`** sorts frames by telemetry dropout bands.
- The diagnostic notebooks (`inv notebook-ingest`, `-qc`, `-opus`, `-horizons`,
  `-normalize`, `-cog`, `-spice`) open in the browser.

## Database maintenance

- **`inv vacuum-db --yes`** gives back the space that dropped tables leave
  inside the database file. It needs as much free disk again while it runs.
- Before a risky experiment, copy `data/cache/voyager_cache.sqlite` and point
  stage tasks and renders at the copy with `--db PATH`.

## Troubleshooting

- **A render refuses with a list of stale inputs.** Run the stage each line
  names (or `inv run-all --yes`), then render again. A pin saved since the last
  solve shows as `orb_solve` pending: run `inv orb-solve`.
- **A task stops at the expensive gate.** Read what it would run; add `--yes`.
- **No video, but the PNGs are there.** ffmpeg was not found (`docs/setup.md`).
  Install it, then `--resume` the render folder to encode it.
- **A long render keeps dying.** Use `--resume` on its folder; it skips the
  frames already drawn.
- **The disk is full.** Old renders in `output/` and pytest's leftovers in
  `/tmp/pytest-of-$USER/` are the usual causes; `inv vacuum-db` recovers space
  after dropped tables.
- **A background job seems finished but isn't.** A job started with `nohup`
  outlives the shell that launched it, and a notice that the launcher returned
  does not mean the work is done. Check the output (frame count, `inv status`).

## All tasks

| Purpose | Tasks |
|---|---|
| Run stages | `ingest`, `qc`, `opus`, `horizons`, `normalize`, `cog`, `spice`, `saturn-centered-scaled`, `orb-features`, `orb-blemishes`, `orb-matches`, `rotation-fix`, `orb-links`, `orb-solve`, `repair-mask`, `run-all` |
| Inspect state | `status`, `orb-review` |
| Control re-runs | `mark-dirty`, `reset-derived` |
| Render | `export-colour`, `export` |
| Hand decisions | `annotate-jumps`, `tune-dwell`, `export-overrides`, `import-overrides` |
| Review renders | `bad-image-triage`, `excluded`, `band-review`, `dwell-runs`, `dwell-options`, `dwell-window-review`, `filter-compare` |
| Notebooks | `notebook-ingest`, `notebook-qc`, `notebook-opus`, `notebook-horizons`, `notebook-normalize`, `notebook-cog`, `notebook-spice` |
| Maintenance | `vacuum-db` |
| Development (`CONTRIBUTING.md`) | `test`, `lint`, `geometry-snapshot`, `geometry-diff` |
