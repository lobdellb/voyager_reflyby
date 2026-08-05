# Voyager Saturn Flyby

This project turns Voyager 1 PDS image archives into a traceable, resumable
Saturn-flyby image pipeline and, ultimately, a first-person timelapse video.
Pipeline stages run serially and record completion in a central SQLite
database.

## Setup

Python 3.12 and [`uv`](https://docs.astral.sh/uv/) are required.

```bash
uv sync
uv run inv check
```

The source archives are read from `source_files/`. Derived state and image
pickles belong in `data/cache/`, downloaded OPUS and Horizons responses in
`data/external/`, and export runs in `output/`. These runtime locations are
ignored by Git; small curated inputs under `data/inputs/` remain tracked.

## Workflow

The tracked stages are `ingest`, `qc`, `opus`, `horizons`, `normalize`, and
`cog`. Their Invoke commands, along with `run-all`, `status`, `mark-dirty`,
`export`, and the diagnostic notebook commands, are added with their owning
pipeline features. Use `uv run inv --list` to see commands available in the
current checkout.

Bootstrap verification commands are available now:

```bash
uv run inv test
uv run inv coverage
uv run inv lint
uv run inv check
```
