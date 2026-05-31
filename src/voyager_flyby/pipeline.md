# pipeline.py

Core stage implementations for the Voyager flyby pipeline.

## Functions

- **`pass_1_metadata(archive_path)`**: Streams `.LBL` PVL files from a tar archive and inserts metadata into `image_metadata` via `cache.record_metadata`. Skips images already in the DB.
- **`pass_2_images(archive_path)`**: Streams `.IMG` VICAR files, decodes them with `rms-vicar`, and pickles the numpy arrays to `data/cache/images/`. Skips images whose pickle already exists.
- **`process_archive(archive_path)`**: Calls pass_1 then pass_2 for a single archive.
- **`find_archives(source_dir)`**: Returns all `.tar.gz` files in the given directory.
- **`should_skip_ingest(source_path)`**: Returns True if the DB already has all expected images and pickles, allowing the ingest stage to be skipped on subsequent runs.
- **`flag_bad_images()`**: Reads `data/saturn_bad_images.json` and sets `flagged_bad=1` in `image_analysis` for matching images.
- **`analyze_target_images_centering()`**: **Manual use only** — not called by `run-pipeline`. Runs an unconstrained Hough Circle Transform on all target images and writes `saturn_center_x/y/radius` to `image_analysis`. Intended for re-fitting the Saturn radius model.
- **`export_centered_normalized_images_for_display(filename_format)`**: For each valid target image in `START_TIME` order: loads pickle, applies percentile normalization, expands canvas by `EXPORT_PADDING_PX`, places Saturn at center using `saturn_center_x/y` if available (otherwise image center), annotates, and saves as `frame_NNNNN.jpg`. Resumable — skips frames whose output file already exists.
