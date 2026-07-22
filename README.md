# Voyager Saturn Flyby

A resumable Python 3.12 pipeline for turning Voyager ISS PDS archives into a
source-centered Saturn flyby timelapse. Each tracked stage stores its output in
SQLite at `data/cache/voyager_cache.sqlite`; decoded float32 image arrays live in
`data/cache/images/`.

## Setup

```bash
uv sync
uv run inv --list
```

`ffmpeg` must be available on `PATH` for video export. OPUS and Horizons stages
require network access; their raw responses are retained under `data/external/`.

## Pipeline

The fixed stage graph is:

```text
ingest
├── qc
│   ├── normalize
│   └── cog
├── opus
└── horizons
```

Run individual stages with `uv run inv ingest`, `uv run inv normalize`, and the
other named tasks. Each task runs its declared dependencies first. Run the complete
graph with:

```bash
uv run inv run-all
```

Completion is recorded per product in `pipeline_state`. A completion row with a
missing required pickle or raw external response is treated as pending. Explicitly
re-run work with:

```bash
uv run inv mark-dirty normalize
uv run inv mark-dirty ingest --product C3252321_GEOMED.IMG --cascade
uv run inv status
```

Dirtying removes completion state, not output rows or retained raw responses.

Known source products that violate the ingest contract are listed with reasons in
`data/inputs/ingest_exclusions.json`. Ingest warns and skips those product IDs;
unlisted malformed products remain fatal.

## Export and diagnostics

```bash
uv run inv export --name basic
uv run inv export --name basic --annotate
uv run inv notebook-ingest
```

There is one `notebook-<stage>` task for each tracked stage. Export creates a new
UTC-timestamped directory under `output/` and is deliberately not resumable.

## Verification

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run pytest --cov
pre-commit run --all-files
```

Live external-service tests are separate:

```bash
uv run pytest -m integration --no-cov
```

The ordinary suite uses synthetic PDS archives, recorded response fixtures, mocked
HTTP, and mocked `ffmpeg`; it does not process the full source archive collection.
