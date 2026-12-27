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
beauty wins, and `SPEC.md` records each of those choices.

## What it produces

- **`inv export-colour`**: the colour film. Colour composites built from the
  ORANGE, GREEN, BLUE and VIOLET frames taken close together, grey frames where no
  colour was taken, and held stills where the timelapse pauses. 10 fps.
- **`inv export --name saturn_stabilized`**: the single-channel (grey) stabilized
  film. Without `--name`, `inv export` renders the `basic` recipe, which only
  centres each source frame on the canvas; `SPEC.md` lists the recipes.

Each run writes a new folder under `output/`, holding the PNG frames and `video.mp4`.

## Source data: `source_files/`

The pipeline reads the **Voyager Imaging Science Subsystem (ISS) archive volumes**,
published by the PDS Ring-Moon Systems Node. They are about 33 GB, so they are
**not in this repo**: you download them yourself and put them in `source_files/`
at the repo root, which you create. Git ignores that folder.

Put the `.tar.gz` files there as downloaded. Don't unpack them: the pipeline
streams what it needs straight out of each archive. `source_files/` can be a plain
directory or a symlink to wherever you keep the archives. If it is missing or
empty, `inv ingest` stops with an error naming the folder. To use archives kept
elsewhere: `ln -s /path/to/archives source_files`.

| Volumes | Contents | Size | Needed |
|---|---|---|---|
| `VGISS_6101` – `VGISS_6121` | Voyager 1 at Saturn, 1980-08-23 to 1980-12-15 | about 32 GB in all | Yes |
| `VGISS_5102` | Voyager 1 at Jupiter, January 1979 | 0.8 GB | No. It is ingested if present, but none of its frames reach the film. |

- Overview of the archive: <https://pds-rings.seti.org/voyager/iss/>
- Download directory: <https://pds-rings.seti.org/holdings/archives-volumes/VGISS_6xxx/>

To download the Saturn volumes:

```bash
mkdir -p source_files
for n in $(seq 6101 6121); do
  curl -fL -C - -o "source_files/VGISS_${n}.tar.gz" \
    "https://pds-rings.seti.org/holdings/archives-volumes/VGISS_6xxx/VGISS_${n}.tar.gz"
done
```

Every `.tar.gz` in `source_files/` is ingested, so keep other volumes out of it.

Inside each volume, the pipeline uses the **GEOMED** product of every narrow- and
wide-angle image: a geometrically corrected 1000×1000 VICAR image (`.IMG`) and
its PVL text label (`.LBL`). The `repair_mask` stage also reads the RAW, CLEANED,
RESLOC and GEOMA files of four products, to find where the archive's own
processing painted over the cameras' reseau marks.

### Data fetched automatically

These go to `data/external/`, which is gitignored, so a fresh clone downloads
them again on its first run. Copying `data/external/` over from another checkout
skips that. Each is downloaded only once:

- **OPUS metadata** (`https://opus.pds-rings.seti.org/opus/api/`): one request
  per image, about 17,000 in all, so this is slow (about 430 MB).
- **JPL Horizons** (`https://ssd.jpl.nasa.gov/api/horizons.api`): Voyager 1's
  trajectory relative to Saturn.
- **NAIF SPICE kernels** (`https://naif.jpl.nasa.gov/pub/naif`): the camera
  pointing, the one source that says where Saturn is in each frame (about 40 MB;
  the list is `SPICE_KERNELS` in `src/voyager_flyby/config.py`).

## Requirements

- Linux (the only platform it has been run on), Python 3.12 and
  [uv](https://docs.astral.sh/uv/). `uv sync` installs everything else, including
  [invoke](https://www.pyinvoke.org/), which serves as the task runner.
- ffmpeg: the one on `PATH`, or else the static build that the `imageio-ffmpeg`
  dependency provides.
- About **110 GB of disk**: 33 GB of archives, 65 GB of decoded images in
  `data/cache/images/`, a 2 GB SQLite database, and several GB for each render.
- Time: the first full run takes several hours. Stages run one at a time; the
  longest are `ingest`, `orb-matches` (about 80 minutes) and the network fetch in
  `opus`.

## Building the film

First download the archives into `source_files/` (see *Source data* above). Then:

```bash
uv sync
uv run inv import-overrides   # load the hand-placed alignment pins from data/inputs/
uv run inv run-all --yes      # every stage, ingest through repair-mask
uv run inv status             # per-stage progress; should report nothing stale
uv run inv export-colour      # render the colour film into output/
```

Without `--yes`, a task whose chain includes an expensive stage with work still
to do lists what it would run, with costs, and exits without running anything.
Every stage skips work it has already done, so an interrupted run picks up where
it stopped. `uv run inv --list` shows every task.

The hand-placed pins are kept in the database, which is not checked in, so a
fresh database needs `import-overrides`. Run it first: `rotation-fix`,
`orb-links` and `orb-solve` all read the pins as they run. After placing new
pins with `inv annotate-jumps`, run `inv export-overrides` to save them back to
`data/inputs/register_overrides.json`.

## Hand-curated inputs: `data/inputs/`

These five files hold every hand-made decision in the film. Everything else
is computed from the archives, the downloaded data and the settings in
`src/voyager_flyby/config.py`.

| File | What it holds |
|---|---|
| `image_quality_labels.json` | The hand review of 264 frames: good or bad, with a reason, and whether the frame is a candidate for a held still |
| `marked_bad.json` | Frames rejected in the pin annotation tool |
| `register_overrides.json` | Hand-placed alignment pins (backup of the database table) |
| `dwell_sequence.json` | Which held stills appear in the film, in what order and for how long |
| `dwell_grey_tuning.json` | Black point, white point and tone curve for each grey still |

## Repository layout

```
source_files/      PDS archive volumes: you create this and download into it (gitignored)
data/inputs/       hand-curated inputs (checked in)
data/cache/        SQLite database and decoded images (gitignored)
data/external/     OPUS, Horizons and SPICE downloads (gitignored)
output/            renders (gitignored)
src/voyager_flyby/ the pipeline: stages/, io/ (VICAR and PVL readers), export, tools
src/analysis/      marimo diagnostic notebooks (inv notebook-*)
tests/             pytest suite and small fixtures
studies/           one-off investigations, kept as a record
turns/             the brief and plan for each development iteration
tasks.py           invoke tasks
```

## Documentation

- **`SPEC.md`**: how the system works now, stage by stage. It is the main reference.
- **`KNOWN_ISSUES.md`**: defects, deliberate compromises and limitations, each
  with a stable `KI-N` id.
- **`AGENTS.md`**: working conventions for coding agents (`CLAUDE.md` links to it).
- **`turns/`**: the brief and plan for each development iteration ("turn"),
  kept as a record.
- **`studies/`**: one-off investigations, kept as a record; the pipeline never
  imports them.
- **`HISTORY.md`**: what was tried, what was dropped, and why. The code of
  replaced approaches is in git tag `retired-code-20261225`.
- **`BRANCHES_AND_TAGS.md`**: what each git branch and tag is.

## Tests

```bash
uv run inv test                 # the default suite: small fixtures, no archives or network
uv run inv test --integration   # adds tests that need the network or a populated cache
uv run inv lint                 # ruff
```

## Credits

Voyager images: NASA/JPL-Caltech. Archive volumes and the OPUS service: the PDS
Ring-Moon Systems Node at the SETI Institute. Trajectory: JPL Horizons. Camera
pointing: NASA's Navigation and Ancillary Information Facility (NAIF).

## License

Everything in this repo is released under the MIT License; see `LICENSE`. That
doesn't extend to the Voyager images, which you download separately.
