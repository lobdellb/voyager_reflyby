# Voyager Saturn Flyby

An image-processing pipeline that turns Voyager 1's raw Saturn flyby imagery
(PDS `.tar.gz` archives of `.IMG` binaries + `.LBL` PVL text labels) into a
first-person timelapse video — as if seated on the spacecraft. The same
toolkit is intended to work on other planetary datasets later.

The pipeline is organized as a list of resumable stages (ingest → quality
control → external geometry → brightness normalization → framing → export).
Each stage writes to its own SQLite table so that a reader can trace which
data came from where, and stages skip already-completed work unless marked
dirty. No cross-stage parallelism.


# When working on this codebase

- Python 3.12.
- Run everything through `uv` when it can be run through `uv` (e.g. `uv run pytest`, `uv run inv <task>`).
- `invoke` replaces Makefiles. Each time new functionality is created, add an entry to `tasks.py`.
- Tasks in `tasks.py` must declare and run their dependencies.
- `uv`, `invoke`, and `pre-commit` are installed system-wide.
- `pre-commit` runs `ruff`, `pytest` (full suite), `pytest-cov`, and standard sanity hooks (no big files, valid JSON/YAML, etc). If the full suite becomes too slow to run on every commit, we'll revisit.
- Marimo notebooks are used for diagnostics. Each diagnostic notebook gets its own `invoke` task to launch it.
- Write tests as a matter of course.
- **Never commit.** The user does all committing.


# File layout

```
├── source_files/           # Raw PDS archive volumes (read-only input)
├── data/
│   ├── inputs/             # Small hand-curated inputs, checked in (e.g. saturn_bad_images.json)
│   ├── cache/              # Large derived artifacts and resumable state (gitignored)
│   │   ├── voyager_cache.sqlite   # Central state DB; one table per pipeline stage
│   │   └── images/                # Pickled NumPy arrays, one per ingested image
│   └── external/           # Pulled data (OPUS, JPL Horizons) (gitignored)
├── output/                 # Export runs (gitignored)
│   └── export_{name}_{yyyyMMdd}/{images,video}/
├── src/
│   ├── voyager_flyby/      # Core pipeline package
│   └── analysis/           # Marimo diagnostic notebooks
├── tests/                  # pytest suite
├── scratch/                # AI scratchpad (gitignored)
├── retired/                # Do not read unless explicitly instructed
├── turns/                  # build.md / plan.md per iteration (see below)
├── tasks.py                # Invoke task runner
└── pyproject.toml
```

Rules of thumb:
- Heavy caches live under `data/cache/`. Each distinct kind of file gets its own subdirectory.
- Scratch/AI experimentation files go in `scratch/`.
- Do not read anything in `./retired/` unless told to.


# How we record what we're doing

Build attempts live in `./turns/{N}/`. Each turn directory contains at
least a `build.md` describing what I want to accomplish, and often
references the `build.md` of a prior turn so the trail of intent stays
visible. The goal is to gradually cook up a specification usable for a
full rebuild.

Workflow:

1. I write `turns/{N}/build.md` (possibly referencing a prior turn's `build.md`).
2. You read it and restate it lightly, plus list unresolved questions, under-specified behavior, and design problems.
3. I edit `build.md` to answer the questions. We iterate on steps 2–3 as a conversation until the specification is clear, sensible, and complete.
4. I ask you to write `turns/{N}/plan.md`, which we may also iterate on.
5. You build.
6. You run tests until everything works, and fix what doesn't.
