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
- **Verify that an edit actually applied.** Prefer the editing tool that fails on
  a non-match. Scripted string replacement (`s.replace(old, new)`) silently does
  nothing when `old` is absent — and `ruff format` rewrites line breaks between
  edits, so a pattern written earlier may no longer exist. This has produced a
  silent no-op that shipped: the export kept centring on the wrong point for a
  whole render because the call-site edit never landed. If replacing by script,
  `assert old in s` first.
- **Test the path, not just the data.** The same bug survived because the stage's
  output was verified in the database while the renderer that consumed it was
  never checked against pixels. Verify the artifact you actually claim, at the
  level you claim it.
- `inv lint` and `inv test` run the same checks pre-commit does, on demand.
- **Never commit.** The user does all committing.

Environment traps that have already cost time:

- **ffmpeg** is resolved from `PATH`, falling back to a pip-provided
  `imageio_ffmpeg` build. If neither exists the render still completes and the
  PNGs are kept — only the encode fails.
- **`pgrep -f "inv export"` matches its own command line**, so a wait loop built
  on it never terminates. Poll a file count, or match on a PID.
- **`tar ... | head -n` kills tar with SIGPIPE** and will silently truncate a
  multi-archive extraction loop after the first archive.
- **Background `nohup` jobs outlive the task that launched them.** A "task
  completed" notification usually means the *launcher* returned, not that the
  work finished. Check the artifact, not the notification.
- **A schema change means dropping the table and re-running** (no migrations).
  Stages that only change a value need `inv mark-dirty <stage>` instead.
- **Flagging a product bad in QC leaves orphan rows** in downstream stage tables.
  They are never selected, so they are harmless — but queries that assert
  `rows == is_used` will fail. Assert coverage, not equality.


# File layout

```
├── source_files/           # Raw PDS archive volumes (read-only input)
├── data/
│   ├── inputs/             # Small hand-curated inputs, checked in (e.g. image_quality_labels.json)
│   ├── cache/              # Large derived artifacts and resumable state (gitignored)
│   │   ├── voyager_cache.sqlite   # Central state DB; one table per pipeline stage
│   │   └── images/                # Pickled NumPy arrays, one per ingested image
│   └── external/           # Pulled data (OPUS, JPL Horizons, SPICE kernels) (gitignored)
├── output/                 # Export runs (gitignored)
│   └── export_{name}_{yyyyMMdd_hhmmss}/   # images/, video.mp4, frames.csv, …
├── src/
│   ├── voyager_flyby/      # Core pipeline package
│   └── analysis/           # Marimo diagnostic notebooks
├── tests/                  # pytest suite
├── scratch/                # AI scratchpad (gitignored)
├── studies/                # Investigations kept as a record; never imported by the pipeline
├── turns/                  # brief.md / plan.md per iteration (see below)
├── SPEC.md                 # Living description of how the system works now
├── KNOWN_ISSUES.md         # Living catalog of defects/compromises/limitations (KI-N)
├── HISTORY.md              # What was tried, what was dropped, and why
├── BRANCHES_AND_TAGS.md    # What each git branch and tag is
├── tasks.py                # Invoke task runner
└── pyproject.toml
```

Rules of thumb:
- Heavy caches live under `data/cache/`. Each distinct kind of file gets its own subdirectory.
- Scratch/AI experimentation files go in `scratch/`.
- Replaced code is deleted, not kept in the tree. `HISTORY.md` says what it
  was and why it went; git tag `retired-code-20261225` holds the code removed
  on 2026-12-25 (the old `retired/` folder included).


# How we record what we're doing

Three kinds of document, with three different jobs:

- **`SPEC.md`** (repo root) — a *living* description of how the system works
  **now**. Present tense, descriptive, no history and no "this turn". This is
  the specification usable for a full rebuild, maintained continuously rather
  than reconstructed later.
- **`turns/{N}/brief.md`** — a *delta*: what I want to be different this turn,
  and why. Frozen once the turn is done. Small — it does not restate the parts
  of the system that aren't changing.
- **`turns/{N}/plan.md`** — the implementation plan for that delta. Also frozen.
- **`KNOWN_ISSUES.md`** (repo root) — a *living* catalog of defects, deliberate
  compromises, and external limitations, each with a stable `KI-N` id. Briefs
  cite these ids when a turn fixes one. Also not frozen per-turn: it is carried
  forward, and closed entries stay in place with their status updated.
- **`HISTORY.md`** (repo root) — what was tried and what became of it: each
  approach that was adopted, dropped, declined or parked, with the evidence and
  where its code went. **Read it before proposing an approach to a problem it
  covers**, so a dropped idea is not suggested again without new evidence.
  Entries are added, not rewritten.

Earlier turns used a `build.md` that was copied forward and grown; `turns/1`,
`turns/2` and `turns/starting_state` are preserved in that older form. Turns 5,
7, 8 and 40–42 also have a `build.md`.

Workflow:

1. I write `turns/{N}/brief.md`.
2. You read it, restate it lightly, and list unresolved questions,
   under-specified behavior, and design problems. Read the `SPEC.md` sections
   the brief touches; read the code for anything else you need. Don't read
   prior turns' files unless the brief points you at them.
3. I edit `brief.md` to answer the questions. We iterate on steps 2–3 as a
   conversation until the specification is clear, sensible, and complete.
4. I ask you to write `turns/{N}/plan.md`, which we may also iterate on.
5. You build.
6. You run tests until everything works, and fix what doesn't.
7. **You update `SPEC.md` and `KNOWN_ISSUES.md`** as part of the build — not as a
   follow-up chore. This applies to turn builds and to any other change that
   alters stages, schemas, config, tasks, or documented behavior; it does not
   apply to trivial edits that change nothing a reader of `SPEC.md` would care
   about.
   - `SPEC.md`: describe the new behavior in present tense.
   - `KNOWN_ISSUES.md`: set the status of any issue the turn closed, and **add
     new entries** for compromises made or limitations discovered along the way.
     Record them rather than quietly papering over them — a compromise nobody
     wrote down is indistinguishable from a bug six months later.
   - `HISTORY.md`: when an approach is dropped, declined or replaced, add an
     entry — what it was, what was measured or decided, and where its code
     went (a tag or the last commit that had it).
