# Voyager Saturn Flyby: Pipeline Architecture, Conventions, and Intentions 

This document captures the conventions, intentions, architecture of a Voyager Saturn Flyby image processing pipeline. The goal is to provide a clean, reproducible, and easily understandable codebase. 

The task isn't completely specified, ie., I don't know yet how to clean up the images.  I've taken a try a this several times now and it always gets tied up in knots and becomes difficult to work with, so I'm going to start fresh again.


## Intentions

I have downloaded a bunch of voyager imaging files which lives in source_files/. They need significant processing to be meaningful or beautiful to a human. My main interest here is in making something visually beautiful which carries with it some interesting implicit scientific and technical experiences.  My vision is that I take the images of Saturn taken by Voyager 1 as it flew toward then away from Saturn and stitch them into a timelapse video which gives a first-person view as if you were sitting in a chair on the spacecraft.  

The raw image setup has the following issues which need to be overcome:

1. They come in wide and narrow angle versions. We need to pick the narrow-angle photos when far away and the wide angle ones when close-up.
2. The images are taken with different spectral filters. For now I am going to pretend they're all the same, though some day I may try to stack them to make a full color images or select just one type of image. But we are not doing that until the other problems are sorted-out.
3. The images in the source dataset have many targets. We just want to use the images of Saturn.
4. Some of the images are fubar and just need to be eliminated. I have manually made a list of those and we'll get to where that is..
5. The images have widely varying brighteness distributions and many have artifacts which make it non-trivial to normalize the image brightness. In my past tries we did a simple 1%-99% are the min/max brightness scaling thing, and then tried something more sophisticated once we had figured out where Saturn was in the photo.
6. Voyager(s) were 3 axis stablized but the field of view of the narrow angle camera is very small so from frame-to-frame the location of Saturn in the frame will bounce around quite a lot, and as you get closer it will bounce off the frame somewhat. In order to make a watchable video, we need to do some combination of registration with previous frames and/or detect the location of the frames. I'll come back to discuss everything we tried.
7. When voyager was in the vicinity of Saturn, Saturn was very large in view, and the camera swiveled a lot in order to photograph Titan and other objects. So the image centering and processing near Saturn may need special handling, possibly hand-work in the vicinity of Saturn. I haven't even tried to deal with this problem yet.



I plan to use this same kit on other planetary data as well, which I think will be interesting and beautiful in the same way.



## The reason I'm doing this again

The number of files exploded and the number of pipeline steps became interconnected and difficult to reason about, difficult to debug. I'm trying to figure out how to build this in a way where I can understand how things work, debug, and innovate with you (agent) about how to fix the problems with the images. 

This isn't my final statement on how I want this to work but I think it will help as a guide for what we want to make:

- There will be a list of processing stages, eg.,
    - load the GEOMED .IMG and .LBL files from the .tar.gz archives, store the image metaddata in the .VAR files in a database (sqllite) table for that purpose.  Convert the .IMG files to numpy array and pickle so that they can be loaded quickly. I've done this before and could get out the old code if need by.
    - Mark the hand-labeled bad images bad. In the database. Easy. File name is data/saturn_bad_images.json. I'd prefer this be done on the metadata table in the database.
    - Mark images which are non-interest as non-interesting in the database, ie., those which are not of Saturn. I'd prefer this be done in the database so that any downstream process can simply filter for "is_getting_used" (or whatever name) rather than need to remember all the filtering logic.  Also, only use images from instrument ISS (ie., imaging science subsystem).
    - Pull public data about the location, velocity, geometry, distance of the spacecraft with respect to Saturn by date, which we can use to anticipate how big Saturn should be in the images. THis has been done before too. This time make sure there is a diagnostic notebook which I can use to view enough about the data to know whehter it is right/good.
    - Generate a simplified (1%-99%) histogram transformation so that the images can be displyed in a video or inspected by me. This is just what we'll use to render images until we get to the point where we cna do something better. Make sure it is labeled as such, and that the image export can select for whether this or something better is used. 
    - Possibly use Hough circle transform to identify the center of Saturn, though it worked kinda terribly and I'm not bent on using it again. Let's not implement this now.
    - Generate a reasonable image center of gravity which can be used as a starting point for better image centering. 
- The stages should be able to remember that they were completed unless marked dirty.
- Individual elements of a particular stage should be resumable as well, eg., if stage 1,2,3 have already run they should not run again unless marked dirty.  If stage 4 is half-way through and is stopped, restarting should insta-skip 1,2,3 and start at 4 where the process left off.
- I don't have any interest in cross-stage parallelism, too much complexity for too little benefit.
- Ideally each stage will store its data in a so-named table, which can join on some key (probably something unique from the image metadata). The intent of the separate database tables is to make it obvious to a reader which data came from where. Something about the stage name should be in the table name.
- It should be easy and obvious how to link the stages together in order.  And it should be easy to see their dependencies, ie., they should name which previous steps feed into them (from a data perspective) so if a prior step is altered, it is easy to figure out what downstream steps need to be marked as dirty. 





### Core Objectives
1. **Archive Ingestion**: Read tape archive files (`.tar.gz` volumes containing `.IMG` image binaries and `.LBL` text labels) and extract raw image data and PVL metadata.
2. **Quality Control**: Filter out corrupted, empty, or mis-targeted frames using manual lists and sanity thresholds.
3. **Geometry Aggregation**: Import observation geometry from the PDS Ring-Moon Systems Node OPUS database and spacecraft trajectory vectors from JPL Horizons.
4. **Display Export**: Generate contrast-stretched, annotated frames centered at image center, and compile them into a raw video flyby sequence using `ffmpeg`.

---

## 2. Directory & Module Architecture

### 2.1 File Layout
```text
voyager_flyby4/
├── source_files/               # Raw PDS archive volumes (VGISS_6101.tar.gz ... VGISS_6119.tar.gz)
├── data/
│   ├── cache/
│   │   ├── voyager_cache.sqlite # The centralized SQLite state database
│   │   ├── images/             # Pickled NumPy arrays (.pkl), one per successfully ingested image
│   ├── saturn_bad_images.json  # Curated list of known corrupt/empty frame filenames
│   ├── voyager_1_trajectory.csv# Spacecraft hourly state vectors (JPL Horizons)
│   ├── images.csv              # Manifest of all PDS product and observation time associations
│   └── image_geometry.csv      # CSV export of OPUS metadata and interpolated trajectory data
├── src/
│   ├── pipeline/          # Core pipeline package
│   ├── diagnostics/            # Diagnostics, all marimo notebooks and will likely need to import from src/pipeline 
│   └── tools/                  # Helper CLI utilities and data importers
├── retired/                    # Archive of retired features (Hough, COG, spring stabilization, 3D/2D synthesis). Do not read any of this unless explicitely told to do so.
│   ├── coarse_centering.md
│   ├── temporal_registration.md
│   ├── spring_stabilization.md
│   └── analysis_by_synthesis.md
├── tests/                      # pytest test suite
├── tasks.py                    # Invoke task runner entrypoint
├── pyproject.toml              # UV / Project dependency configuration
└── turns/                      # This is where we will store our discussions. Don't read outside the current turn dir, which I will specify.
```


## 3. Core Development Conventions

### 3.1 Task Execution (`tasks.py`)
All entrypoints are managed by `invoke` tasks. The pipeline is run using:
- `uv run inv <task>`

We will edit the task list as we go on. 


### 3.2 State Persistence (SQLite + Pickles)
- All metadata and processing states live in: `data/cache/voyager_cache.sqlite`.
- Image pixel data is saved as **pickled NumPy arrays** (`data/cache/images/{filename}.pkl`) to avoid costly decompression on subsequent steps.
- The pipeline stages are **resumable**. Each stage checks the database for completed status via `pipeline_checkpoints` and skips completed stages unless forced. SEe above for more detail.

---

## 4. Pipeline Stages & Data Flow

Here's the part I want to build (first):

### 4.1 Ingestion
Processes each tarball in two passes:
- **Pass 1**: Scans the text label files (`.LBL`), parses the Parameter Value Language (PVL) parameters, and populates `image_metadata`.
- **Pass 2**: Extracts the binary image files (`.IMG`), converts the VICAR format lines into a 2D float NumPy array, and writes a `.pkl` file.

### 4.2 Quality Control
Reads `data/saturn_bad_images.json` and and marks the specified files as not-to-be-used in the database. Also, mark non-Saturn images as not-to-be-used.

### 4.3 External Geometry
- Queries the PDS Ring-Moon Systems Node OPUS database and inserts trajectory vectors.
- Queries JPL Horizons for Voyager 1 trajectory state vectors, interpolates them onto local image timestamps. Write them to come database table. Make a diagnostic notebook to view them. THe notebook needs it's own task command.

### 4.4 Low-fi histogram normalizer.

- Read each images, compute a configured threshold for 1% and 99% and scale the images onto that range clipping at both ends. Store that data in the database. 

### 4.5 Image brightness center-of-gravity

- Read each image, store the imgae brightness center-of-gravity in the database. However this is done should be invariant to the pixel values because their histogram/range can be all over the map.  

### 4.4 Export & Compilation

There will be many versions/stages of this, as we add more stages.  I want to be able to run/export any particular stage. This task won't be tracked in the database and won't be restartable. It will output it's images to

output/export_{export name}_{yyyyMMdd}/images/image_00000.png
output/export_{export name}_{yyyyMMdd}/video/name.mp4

The images need to be numbered so that ffmeg can be used to create a video from them. 

I want a flag on the image export which will put the image sequence number, the datetime the image was captured, and the GEOMED file name/number in the upper-left in small bright blue text.

we'll call this export name "basic" and it should:

- Normalizes pixel values via 1st-to-99th percentile clipping.
- Put the voyager 1000x1000 image on a 2000x2000 canvas
- Centers frames on the image center of gravity from prior step 
- Annotates the frame index and observation time.
- Uses `ffmpeg` to stitch the JPG frames into a video
