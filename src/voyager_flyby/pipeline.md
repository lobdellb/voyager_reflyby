# pipeline.py

This is the main orchestrator for the Voyager image processing toolkit. It sequentially executes the entire data ingestion, analysis, and export pipeline.

## Pipeline Stages

1. **Pass 1 - Metadata Ingestion** (`pass_1_metadata`): Scans raw `.tar.gz` tape archives to extract `.LBL` PVL metadata and stores it into the SQLite database.
2. **Pass 2 - Image Extraction** (`pass_2_images`): Re-scans the archives to extract the `.IMG` raw image data (using the `vicar` module) for images identified as targets, saving them locally as `.pkl` files.
3. **Centering Analysis** (`analyze_target_images_centering`, `analyze_target_images_centering_revised`): Applies Hough Circle Transforms on blurred images to detect Saturn and estimate its center and radius. The revised version constrains the expected radius based on a learned model of Voyager's trajectory.
4. **Histograms** (`analyze_target_image_histograms`): Calculates separate 256-bin histograms for the Saturn region and the background.
5. **Normalization** (`analyze_image_normalization`): Computes robust black/white clipping points for each image to standardize contrast.
6. **Temporal Stabilization**: Delegates to `temporal_centering.py` to fix jitter.
7. **Quality Control**: Functions to load bad image lists (`flag_bad_images`) and potentially calculate flaw detection baselines and flags.
8. **Export Stages** (`export_centered_normalized_images_for_display`): Renders the processed `.pkl` files into visual `.jpg` frames, aligning Saturn to the center of an expanded canvas, applying computed contrast normalization.
9. **`run_pipeline`**: The primary entry point tying all these steps together conditionally based on database state.
