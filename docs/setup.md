# Setting up a computer

Everything needed before the first build: software, disk space, the source
archives, and the data the pipeline downloads by itself. Building the film is in
`docs/building-the-film.md`.

## Software

- **Linux.** It is the only platform the pipeline has been run on.
- **Python 3.12** and **[uv](https://docs.astral.sh/uv/)**. From the repo root,
  `uv sync` installs every other dependency into `.venv/`, including
  [invoke](https://www.pyinvoke.org/), the task runner. Run everything through
  uv: `uv run inv <task>`, `uv run pytest`.
- **ffmpeg**, to encode the videos. The one on `PATH` is used if there is one;
  otherwise the static build that the `imageio-ffmpeg` dependency provides. If
  neither exists, a render still completes and keeps its PNG frames; only the
  final encode fails.
- **pre-commit**, only if you will change the code: `pre-commit install` once,
  after which every commit runs the formatter, the linter and the full test
  suite (`CONTRIBUTING.md`).

## Disk space

About **110 GB** in all:

| What | Where | Size |
|---|---|---|
| Source archives | `source_files/` | about 33 GB |
| Decoded images | `data/cache/images/` | about 65 GB |
| Pipeline database | `data/cache/voyager_cache.sqlite` | about 2 GB |
| Downloaded data | `data/external/` | about 0.5 GB |
| Each render | `output/` | several GB |

Two further things take space you might not expect:

- **pytest keeps about 2 GB per run** under `/tmp/pytest-of-$USER/`. On a small
  system disk, clear it now and then.
- **`inv vacuum-db`** needs as much free space again as the database while it
  runs.

## The source archives

The pipeline reads the **Voyager Imaging Science Subsystem (ISS) archive
volumes** from the PDS Ring-Moon Systems Node. They are not in the repo. Download
them yourself into `source_files/` at the repo root, which you create; git
ignores it.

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

Keep the `.tar.gz` files as downloaded; do not unpack them. The pipeline streams
what it needs straight out of each archive. Every `.tar.gz` in `source_files/`
is ingested, so keep other volumes out of it.

`source_files/` can be a plain folder or a symlink to wherever the archives are
kept, which lets several checkouts share one copy:

```bash
ln -s /path/to/archives source_files
```

If it is a symlink, never delete through it: that removes the shared copy. If
`source_files/` is missing or empty, `inv ingest` stops with an error naming it.

Inside each volume the pipeline uses the **GEOMED** product of every narrow- and
wide-angle image (a geometrically corrected 1000 × 1000 VICAR image, `.IMG`, and
its PVL text label, `.LBL`). The `repair_mask` stage also reads the RAW,
CLEANED, RESLOC and GEOMA files of four products.

## Data the pipeline downloads

The first run downloads three more sources into `data/external/` (gitignored).
Each is fetched once and kept:

- **OPUS metadata** (`https://opus.pds-rings.seti.org/opus/api/`): one request
  per image, about 17,000 in all, about 430 MB. This is the slow one.
- **JPL Horizons** (`https://ssd.jpl.nasa.gov/api/horizons.api`): Voyager 1's
  trajectory relative to Saturn.
- **NAIF SPICE kernels** (`https://naif.jpl.nasa.gov/pub/naif`): the camera
  pointing and the planetary constants, about 40 MB. The list is `SPICE_KERNELS`
  in `src/voyager_flyby/config.py`.

To skip the downloads on a new checkout, copy `data/external/` over from an
existing one.

## Check the setup

```bash
uv sync
uv run inv --list     # every task
uv run inv test       # the default test suite: no archives or network needed
```

The default test suite uses only small fixtures in `tests/fixtures/`, so it
passes before any archive has been downloaded.
