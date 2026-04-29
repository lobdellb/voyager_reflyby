# flaw_detection.py

This module contains functions for detecting flaws or low-quality anomalies in the raw Voyager images (e.g., flat frames, horizontal striping from row jumps, or global brightness noise).

## Key Components

- **Metric Extraction** (`extract_frame_metrics`): Calculates various robust statistics for an image, including row-by-row intensity changes (`row_jump_max`), global clipping fractions (`high_clip_frac`, `low_clip_frac`), and region-specific contrast ranges using Saturn's geometric mask.
- **Baseline Calibration** (`calibrate_baseline`): Takes a set of known "good" reference images and computes robust median/MAD statistics to define dynamic thresholds for what constitutes a healthy frame.
- **Flaw Detection** (`detect_flaws`): Evaluates an individual image against the calibrated baseline thresholds. Generates a list of reasons (e.g., "horizontal_jump", "flat_frame", "background_bright_noise") if the image metrics fall outside acceptable tolerances.
- **Visualization** (`render_labeled_frame`): Takes an image array and applies an 8-bit visual rendering overlaid with a colored banner classifying the image as "GOOD" or "BAD" with its associated failure reasons.
