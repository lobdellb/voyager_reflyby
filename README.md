# Voyager Saturn Flyby

A resumable image-processing pipeline for turning Voyager 1's PDS Saturn
encounter archives into a first-person timelapse.

The tracked stages run serially:

```text
ingest ─┬─> qc ─┬─> normalize
        │       └─> cog
        ├─> opus
        └─> horizons
```

Each stage records completion in
`data/cache/voyager_cache.sqlite`; per-product work can be dirtied and rerun
without discarding the rest of the cache.

## Setup and commands

```bash
uv sync
uv run inv --list
uv run inv run-all
uv run inv export --name basic
```

Useful operator commands include:

```bash
uv run inv status
uv run inv mark-dirty normalize
uv run inv mark-dirty ingest --product C3473306_GEOMED.IMG --cascade
uv run inv notebook-qc
```

Run deterministic checks with:

```bash
uv run pytest
uv run ruff check .
pre-commit run --all-files
```

Live OPUS and Horizons tests are opt-in:

```bash
uv run pytest -o addopts='' -m integration
```

Raw archives under `source_files/` are read-only. Derived arrays and state live
under `data/cache/`, external responses under `data/external/`, and timestamped
exports under `output/`.
