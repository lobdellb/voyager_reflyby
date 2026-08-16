# Voyager Saturn Flyby

This project turns Voyager 1 ISS imagery into a first-person Saturn flyby
timelapse. It ingests GEOMED products directly from PDS `.tar.gz` volumes,
records every processing stage in SQLite, and keeps large image arrays and raw
external responses in restartable caches.

## Setup

Python 3.12, `uv`, Invoke, pre-commit, and `ffmpeg` are required.

```console
uv sync
uv run inv --list
```

The default paths expect source volumes under `source_files/`. Runtime state is
written to `data/cache/` and `data/external/`; exports go to `output/`.

## Pipeline

The tracked stages are:

```text
ingest
├── qc
│   ├── normalize
│   └── cog
├── opus
└── horizons
```

Run an individual stage with `uv run inv <stage>`. Invoke runs declared
dependencies first, while completion rows make repeated work inexpensive.

```console
uv run inv ingest
uv run inv qc
uv run inv run-all
uv run inv status
```

Every per-product output is keyed by PDS `PRODUCT_ID`. Completion state lives in
`data/cache/voyager_cache.sqlite`; image arrays are protocol-5 float32 pickles
under `data/cache/images/`.

To force a rerun, remove completion markers:

```console
uv run inv mark-dirty normalize
uv run inv mark-dirty qc --product C3473306_GEOMED
uv run inv mark-dirty ingest --product C3473306_GEOMED --cascade
```

Dirtying does not delete cached output rows or raw service responses. Stages
upsert their output when rerun. Configuration changes do not automatically
dirty affected stages.

## Diagnostics and export

Each stage has a read-only Marimo dashboard:

```console
uv run inv notebook-ingest
uv run inv notebook-qc
uv run inv notebook-opus
uv run inv notebook-horizons
uv run inv notebook-normalize
uv run inv notebook-cog
```

The turn-2 export is the fixed `basic` recipe:

```console
uv run inv export --name basic
uv run inv export --name basic --annotate
```

It writes timestamped PNG frames and an H.264 `video.mp4` under `output/`.

## Tests

The default suite is offline and uses committed miniature PDS, VICAR, OPUS, and
Horizons fixtures.

```console
uv run pytest
uv run pytest --cov=voyager_flyby --cov-report=term-missing
uv run marimo check --strict src/analysis/notebook_*.py
pre-commit run --all-files
```

Live external-service checks are opt-in:

```console
uv run pytest -o addopts='' -m integration
```

The repository deliberately has no schema migration system. During
development, remove the cache database and rerun the stages after a schema
change. Do not commit generated caches or exports.
