# Building the film

From a set-up computer to `video.mp4`, and how to rebuild everything from
nothing. Setting up the computer is in `docs/setup.md`; what each step computes
is in `docs/how-it-works.md`.

## The build

With the archives in `source_files/`:

```bash
uv sync
uv run inv import-overrides   # load the hand pins from data/inputs/ into the database
uv run inv run-all --yes      # every stage, ingest through repair_mask
uv run inv status             # should report nothing pending and nothing stale
uv run inv export-colour      # render the colour film into output/
```

- **`import-overrides` comes first.** The hand pins live in the database, which
  is not checked in; their checked-in copy is
  `data/inputs/register_overrides.json`. Three stages read the pins as they run
  (`rotation_fix`, `orb_links` and `orb_solve`). Importing after `run-all` works
  too, but then `orb_solve` is stale and the render refuses until
  `inv orb-solve` has run again.
- **`run-all` runs all fifteen stages once each**, in dependency order. Without
  `--yes`, it lists every expensive stage that has work to do, with why and an
  estimate of the cost, and exits without running anything.
- **An interrupted build resumes.** Every stage skips work it has already done,
  so running the same command again picks up where it stopped.
- **`export-colour` writes a new folder**, `output/export_colour_<timestamp>/`,
  holding the frames, `frames.csv` and `video.mp4`. An interrupted render can be
  finished with `uv run inv export-colour --resume output/export_colour_<timestamp>`.

The greyscale film is a second render from the same tables:

```bash
uv run inv export --name saturn_stabilized
```

Without `--name`, `inv export` renders the `basic` recipe, which only centres
each source frame on the canvas. The recipes are in `docs/reference/film.md`.

## How long it takes

Stages run one at a time. The first full build takes several hours.

> **To be measured.** The figures below are placeholders until the next full
> build from an empty cache. The estimates printed by the expensive-stage gate
> and in `inv --list` are older and may not match.

| Step | Work | Time |
|---|---|---|
| `ingest` | streams every archive; decodes about 17,400 images | TBD |
| `qc` | metadata only | TBD |
| `opus` | about 17,400 network requests (none if `data/external/opus/` is already filled) | TBD |
| `horizons` | one network request | TBD |
| `normalize` | reads every used image | TBD |
| `cog` | reads every used image | TBD |
| `spice` | kernel lookups, no images | TBD |
| `saturn_centered_scaled` | every used image; reads pixels only where pointing must be checked | TBD |
| `orb_features` | every film frame, `ORB_WORKERS` processes | TBD |
| `orb_blemishes` | whole film, from stored keypoints | TBD |
| `orb_matches` | every film frame against 11 later ones, `ORB_WORKERS` processes | TBD |
| `rotation_fix` | whole film | TBD |
| `orb_links` | whole film | TBD |
| `orb_solve` | whole film | TBD |
| `repair_mask` | streams four archives | TBD |
| `inv export-colour` | the colour pass, then the sequence and encode | TBD |
| `inv export --name saturn_stabilized` | every film frame, resampled and rotated | TBD |

## Checking the result

After a build, `uv run inv status` should show:

- **no pending work** for any stage;
- **"no config or stamp mismatches"** in its freshness section;
- **"hand overrides listed for review: 0"**;
- SPICE pointing coverage of about 97% fresh, 0.1% near, 3.3% borrowed and 0%
  missing.

In the render folder, `frames.csv` has one row per frame of `video.mp4`, and the
run's summary (printed at the end) gives the frame count, any frames that fell
back to a plain placement, and the output size.

## Rebuilding from nothing

To prove the film can still be rebuilt from the archives and the checked-in
inputs, delete the derived cache and build again.

**Delete:**

| Path | What it is |
|---|---|
| `data/cache/voyager_cache.sqlite` | the pipeline database |
| `data/cache/images/` | the decoded images |
| `data/cache/repair_masks/` | the repair masks |

**Keep:**

| Path | Why |
|---|---|
| `source_files/` | the input. Often a symlink shared with other checkouts: never delete through it. |
| `data/inputs/` | every hand-made decision, checked in |
| `data/cache/golden/` | geometry snapshots of past states. They are records, not derived, and cannot be regenerated. |
| `data/external/` | the downloads. Deleting it re-fetches everything, about 17,400 requests to OPUS. Keep it unless the download itself is what you want to test. |
| `output/` | past renders. Nothing reads them. |

**Procedure:**

```bash
# 1. Save the pins first: the database is about to go, and the annotation tool
#    writes pins only to the database.
uv run inv export-overrides
git diff --stat data/inputs/register_overrides.json   # commit it if it changed

# 2. Make sure no stage or render is running. (Don't wait on `pgrep -f "inv ..."`:
#    it matches its own command line.)
ps aux | grep -i "inv " | grep -v grep

# 3. Delete the derived cache, and only that.
rm -rf data/cache/voyager_cache.sqlite data/cache/images data/cache/repair_masks

# 4. Build as above.
uv run inv import-overrides
uv run inv run-all --yes
uv run inv status
uv run inv export-colour
```

With `data/external/` kept, `opus` and `horizons` find their downloads on disk
and fetch nothing. If either starts downloading, stop and find out why: the
cache was expected to be complete.

A faithful rebuild reproduces the checks above, the same pin count as the file
(`inv import-overrides` prints it), and a `frames.csv` with the same number of
rows as the last render before the reset.
