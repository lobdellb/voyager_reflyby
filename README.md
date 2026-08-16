# Voyager Saturn Flyby

This project turns Voyager 1 ISS GEOMED images into a source-centered Saturn
flyby timelapse. It is intentionally built as a small set of sequential,
resumable stages whose facts and decisions can be inspected in one SQLite
database.

## Setup

Python 3.12, `uv`, Invoke, pre-commit, and `ffmpeg` are required.

```bash
uv sync
uv run inv --list
```

Raw PDS `.tar.gz` volumes belong under `source_files/`. Derived files are
written beneath `data/cache/`, `data/external/`, and `output/`; they are not
tracked by Git.

## Pipeline

| Stage | Invoke task | Output | Dependencies |
| --- | --- | --- | --- |
| ingest | `inv ingest` | `image_metadata`, image pickles | — |
| qc | `inv qc` | QC columns on `image_metadata` | ingest |
| opus | `inv opus` | `opus_geometry`, raw OPUS JSON | ingest |
| horizons | `inv horizons` | `horizons_state`, raw response | ingest |
| normalize | `inv normalize` | `histogram_norm` | ingest, qc |
| cog | `inv cog` | `image_cog` | ingest, qc |

Run the complete tracked pipeline sequentially:

```bash
uv run inv run-all
```

The central database is `data/cache/voyager_cache.sqlite`. A row in
`pipeline_state` marks one product complete for one stage; Horizons uses an
empty product ID because its fetch is stage-scoped. Re-running a stage skips
completed inputs. Missing image pickles and missing cached external responses
override completion state and are rebuilt.

Inspect or invalidate state with:

```bash
uv run inv status
uv run inv mark-dirty normalize
uv run inv mark-dirty qc --product C3473306_GEOMED.IMG --cascade
```

Configuration changes do not automatically invalidate data. After editing a
tunable in `src/voyager_flyby/config.py`, explicitly dirty every affected
stage. Cached OPUS JSON and the cached Horizons text response are not
re-downloaded merely because stage state is dirtied; delete the corresponding
raw cache when a fresh request is intended.

## Export

The fixed recipe applies QC, camera-by-date selection, and stored histogram
thresholds, then centers each 1000x1000 source frame on a 2000x2000 black
canvas:

```bash
uv run inv export --name basic
uv run inv export --name basic --annotate
```

Each run creates
`output/export_basic_YYYYmmdd_HHMMSS/{images,video.mp4}`. Export is deliberately
untracked and invokes `ffmpeg` after rendering the PNG sequence.

## Diagnostics

Each stage has a Marimo notebook whose Invoke task first runs its declared
pipeline dependency:

```bash
uv run inv notebook-ingest
uv run inv notebook-qc
uv run inv notebook-opus
uv run inv notebook-horizons
uv run inv notebook-normalize
uv run inv notebook-cog
```

## Development checks

```bash
uv run ruff format --check .
uv run ruff check .
uv run pytest
uv run pytest --cov
pre-commit run --all-files
```

Normal tests use synthetic archive and external-response fixtures. Live
service checks are opt-in:

```bash
uv run pytest -m integration
```

Never commit from an automated agent; the user owns commits.
