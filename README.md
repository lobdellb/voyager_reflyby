# Voyager 1 Saturn Flyby

A pipeline that turns Voyager 1's raw Saturn imagery from 1980 into a first-person
timelapse film: the view as if you were sitting on the spacecraft as it approached
Saturn, swept past it and flew away.

The images come from NASA's Planetary Data System as compressed archive volumes.
They need a lot of work before they make a film: they mix two cameras and many
colour filters, many show other targets, some are damaged, their brightness
varies wildly, and Saturn jumps around the frame from one shot to the next. This
repo does that work in a series of resumable stages, from ingesting the archives
to rendering the video.

The project aims for **art, not science**. Where accuracy and beauty conflict,
beauty wins, and `docs/design.md` records each of those choices.

## What it produces

- **The colour film** (`inv export-colour`): colour composites built from the
  ORANGE, GREEN, BLUE and VIOLET frames taken close together, grey frames where no
  colour was taken, and held stills at closest approach. 10 fps.
- **The greyscale film** (`inv export --name saturn_stabilized`): every frame in
  its own filter, placed the same way.

Each render writes a new folder under `output/` holding the frames and
`video.mp4`.

## Quick start

On Linux, with the software in `docs/setup.md` installed (chiefly
[uv](https://docs.astral.sh/uv/) and the DejaVu Sans Mono font) and the source
archives downloaded into `source_files/` (`docs/setup.md` says how):

```bash
uv sync
uv run inv import-overrides   # load the hand pins from data/inputs/
uv run inv run-all --yes      # every stage; several hours the first time
uv run inv export-colour      # render the colour film into output/
```

`docs/building-the-film.md` explains each step.

## Documentation

| To learn | Read |
|---|---|
| What the project is for, and the choices behind the look of the film | `docs/design.md` |
| How the whole system works, and how a raw frame becomes a film frame | `docs/how-it-works.md` |
| How to set up a computer | `docs/setup.md` |
| How to build the whole film, or rebuild it from nothing | `docs/building-the-film.md` |
| How to operate it: re-running, pinning, the dwell stills, rendering, troubleshooting | `docs/operating.md` |
| How the code is structured | `docs/code-structure.md` |
| Each stage, render and tool in detail | `docs/reference/` |
| How work is done: the spec and the turn workflow | `AGENTS.md` (`CLAUDE.md` links to it) |
| How to make changes: rules for code, checking a change, keeping the docs | `CONTRIBUTING.md` |
| What is wrong with it now | `KNOWN_ISSUES.md` |
| What was tried, and what became of it | `HISTORY.md` |
| What is planned | `FUTURE_WORK.md` |

## Repository layout

```
source_files/      PDS archive volumes: you create this and download into it (gitignored)
data/inputs/       hand-made decisions (checked in)
data/cache/        SQLite database and decoded images (gitignored)
data/external/     OPUS, Horizons and SPICE downloads (gitignored)
output/            renders (gitignored)
src/voyager_flyby/ the pipeline
src/analysis/      Marimo diagnostic notebooks
tests/             pytest suite and small fixtures
docs/              manuals and reference
studies/           one-off investigations, kept as a record
turns/             the brief and plan for each development iteration
tasks.py           invoke tasks: every way to run anything
```

## Credits

Voyager images: NASA/JPL-Caltech. Archive volumes and the OPUS service: the PDS
Ring-Moon Systems Node at the SETI Institute. Trajectory: JPL Horizons. Camera
pointing: NASA's Navigation and Ancillary Information Facility (NAIF).

## License

Everything in this repo is released under the MIT License; see `LICENSE`. That
doesn't extend to the Voyager images, which you download separately.
