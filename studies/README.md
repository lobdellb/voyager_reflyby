# Studies

One-off investigations, kept as a record. The pipeline never imports anything
here, and nothing here has tests. A script may stop running as the pipeline
changes; that is accepted. Approaches that were replaced are written up in
`HISTORY.md`, with their code in git tag `retired-code-20261225`.

Code only. Each study's inputs and outputs stay where it put them: gitignored
`scratch/` (for example, the RAW extracts in `scratch/flicker/raw/`) and
`output/`. Run scripts from the repo root with `uv run python studies/...`.

## `flicker/`: why the film flickers, and the colour composites it led to (turn 41)

The write-up is `turns/41/build.md`.

| Script | Question |
|---|---|
| `measure.py`, `analyze.py` | Per-frame brightness of a render; how much of the step between frames comes at a filter change |
| `waterfall.py` | Histogram waterfall of a render: every frame's brightness distribution, overall and per filter |
| `filter_videos.py`, `combo_scores.py` | Does any subset of filters avoid flickering? Re-encodes a render as subsets and scores them |
| `pick_raw.py`, `extract_raw.py`, `clear_saturation.py`, `dep_saturation.py` | Is CLEAR saturated by the sensor or by our stretch? Reads `_RAW` products |
| `mask_demo.py` | Finding Saturn and its rings from the pixels (now `voyager_flyby.saturn_mask`) |
| `color/coverage.py` | Coverage chart of the colour series: frames per day and the gaps between them |

## `flicker/color/spots/`: the blurry spots in the colour frames (2026-11-19)

The write-up is the 2026-11-19 update to `KI-18` in `KNOWN_ISSUES.md`.

| Script | Question |
|---|---|
| `find_spots.py`, `disc_spots.py` | Where are the off-colour blobs, and how many are there? |
| `channels.py`, `to_detector.py` | Which filter frame does a spot come from, and where is it on the detector? |
| `before_after.py`, `refill_debug.py`, `mask_overlay.py` | Did the repair (`colour.refill`) fix a spot, and which channel's patch was it? |
