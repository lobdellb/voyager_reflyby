# Voyager Saturn Flyby

This project turns Voyager 1 ISS GEOMED images of Saturn into an inspectable,
resumable processing pipeline and a source-centered timelapse. It reads PDS
`.tar.gz` volumes directly from `source_files/`, records stage outputs in
SQLite, and keeps large derived artifacts out of Git.

The current pipeline is deliberately low-fi: all spectral filters are treated
the same, and the only export recipe is `basic`.

## Setup and safe discovery

Use Python 3.12 and run commands from the repository root. Install all runtime,
development, and notebook dependencies with:

```bash
uv sync --all-groups
```

List commands or inspect an individual command without running any stage:

```bash
uv run inv --list
uv run inv --help export
uv run inv --help mark-dirty
```

Runtime tunables and paths are centralized in
[config.py](src/voyager_flyby/config.py). Changing a tunable does not
automatically invalidate existing results; explicitly dirty the affected stage
afterward.

## Pipeline and storage

Tracked stages always execute synchronously and serially. Invoke runs declared
prerequisites first and deduplicates shared prerequisites.

| Stage command | Prerequisites | Database output | Other artifact |
| --- | --- | --- | --- |
| `uv run inv ingest` | none | `image_metadata` | `data/cache/images/{product_id}.pkl` |
| `uv run inv qc` | ingest | QC columns in `image_metadata` | none |
| `uv run inv opus` | ingest | `opus_geometry` | `data/external/opus/{product_id}.json` |
| `uv run inv horizons` | ingest | `horizons_state` | `data/external/horizons/state.txt` |
| `uv run inv normalize` | ingest, QC | `histogram_norm` | none |
| `uv run inv cog` | ingest, QC | `image_cog` | none |

Run an individual target with its prerequisites as follows. These commands do
real stage work; OPUS and Horizons use their live services if the corresponding
raw cache is missing.

```bash
uv run inv ingest
uv run inv qc
uv run inv opus
uv run inv horizons
uv run inv normalize
uv run inv cog
```

All tables, including the shared completion table `pipeline_state`, live in
`data/cache/voyager_cache.sqlite`. Ingested arrays live under
`data/cache/images/`; durable raw responses from external services live under
`data/external/`. These large cache locations are created as needed and are
gitignored. The hand-curated QC exclusions are the checked-in
[Saturn bad-image list](data/inputs/saturn_bad_images.json).

`product_id` is the join key and completion key for per-image stages. Horizons
is the exception: it is a single time-series fetch represented in
`pipeline_state` by an empty `product_id`.

Run all six tracked stages in the fixed order ingest, QC, OPUS, Horizons,
normalize, and CoG with:

```bash
uv run inv run-all
```

This is an operational command: against the full archive collection it reads
roughly 34 GB and OPUS/Horizons may make live network requests when their raw
caches are absent. It is not a setup or smoke-test command.

## Resuming, status, and dirtying

Successful tracked work writes a completion marker. A later run skips completed
eligible inputs, so rerunning a stage or `run-all` is the normal way to resume
after an interruption.

Inspect eligibility-based done and pending counts without running stages:

```bash
uv run inv status
```

Status checks required disk artifacts as well as markers. In particular, a
missing ingest pickle, OPUS JSON response, or Horizons text response is pending
even if a completion marker exists. Horizons appears as a singleton rather than
a per-product count.

Dirty one product, an entire stage, or a stage plus all transitive descendants:

```bash
uv run inv mark-dirty normalize --product C1636936_GEOMED
uv run inv mark-dirty normalize
uv run inv mark-dirty ingest --product C1636936_GEOMED --cascade
```

The command prints every marker it removed. Product-specific dirtying is not
valid for the stage-scoped Horizons stage. A product-specific cascade carries
that product through per-product descendants and clears the singleton Horizons
marker when Horizons is a descendant.

Dirtying deletes only `pipeline_state` markers. It does not delete database
output rows, image pickles, or raw external responses; reruns overwrite or
upsert output. Consequently, dirtying OPUS or Horizons normally reparses the
preserved raw cache without using the network. To deliberately refetch, remove
the exact raw file (`data/external/opus/{product_id}.json` or
`data/external/horizons/state.txt`) and rerun that stage. Removing a cache file
is therefore an explicit request for network access.

## Diagnostic notebooks

There is one Marimo diagnostic per tracked stage:

```bash
uv run inv notebook-ingest
uv run inv notebook-qc
uv run inv notebook-opus
uv run inv notebook-horizons
uv run inv notebook-normalize
uv run inv notebook-cog
```

Each command runs the corresponding stage and all of its prerequisites before
launching `marimo edit`. The OPUS and Horizons notebooks can therefore access
live services when their raw caches are missing; none of the notebook commands
is a read-only viewer.

## Basic export

The fixed `basic` recipe selects QC-approved narrow-angle images outside the
configured camera-switch window and wide-angle images inside it. It orders them
by timestamp and product ID, applies stored histogram thresholds, centers each
1000×1000 grayscale source on a black 2000×2000 RGB canvas, and compiles the
frames at 30 fps.

`ffmpeg` must be installed separately and available on `PATH`; it is not a
Python dependency. Annotated exports also require Pillow to find the configured
`DejaVuSansMono.ttf` font. Check the video dependency with:

```bash
ffmpeg -version
```

Create an export, optionally with frame/time/product annotations:

```bash
uv run inv export --name basic
uv run inv export --name basic --annotate
```

Export runs ingest, QC, and normalize first. It does not run OPUS, Horizons, or
CoG. Export itself is not tracked or resumable: each invocation creates
`output/export_basic_YYYYmmdd_HHMMSS/images/image_00000.png` and a sibling
`video.mp4`. It fails before invoking ffmpeg when no frames are selected. There
are no partial-pipeline flags or additional recipe names.

## Tests

The default suite is offline; the project configuration excludes tests marked
`integration`:

```bash
uv run pytest
uv run pytest -m "not integration"
```

Coverage uses the same offline selection:

```bash
uv run pytest --cov=voyager_flyby --cov=analysis --cov-report=term-missing -m "not integration"
```

The two live contract tests call the current OPUS and JPL Horizons services.
They are deliberately opt-in and require network access:

```bash
uv run pytest -m integration
```

Full-dataset stage runs, live-service tests, and video generation are
operational checks; they are not part of the default test run.

## Current scope

This turn does not implement image registration, Saturn-tracked/CoG-centered
framing, Hough-circle detection, color or multi-filter stacking, a derived CoG
confidence score, manual closest-approach corrections, parallel stage
execution, schema migrations, non-ISS processing, or configurable partial
export recipes. The `basic` export remains source-centered and passes all
filters through unchanged.
