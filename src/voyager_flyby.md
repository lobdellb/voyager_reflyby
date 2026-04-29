# Voyager Flyby Codebase Documentation

This document provides a comprehensive overview of the Voyager Flyby image processing toolkit, explaining how all the constituent files and directories work together to ingest, stabilize, analyze, and render raw imagery from the Voyager Saturn flybys.

## Architecture Overview

The codebase is logically split into two main areas:
1. **`src/voyager_flyby/`**: The core production pipeline responsible for data ingestion, processing, and output generation.
2. **`src/analysis/`**: A suite of diagnostic tools and notebooks used to evaluate and tune the algorithms used in the core pipeline.

---

## 1. Core Pipeline (`src/voyager_flyby/`)

This directory houses the engine of the project, taking raw `.tar.gz` tape archives and turning them into centered, normalized `.jpg` frame sequences.

- **`pipeline.py`**: The master orchestrator. It executes the multi-pass pipeline: ingesting metadata, extracting `.IMG` records to `.pkl` cache files, running centering and histogram analyses, applying temporal stabilization, and finally rendering the images to an expanded canvas.
- **`schema.py`**: Central source of truth for the SQLite database schemas, tracking metadata, analysis results, and histograms. It includes a `sync_schema` utility for non-destructive updates.
- **`cache.py`**: The database interaction layer. It abstracts away raw SQL, providing structured functions for the pipeline to record metadata, update processing states, and fetch specific queues of unprocessed frames.
- **`temporal_centering.py`**: Fixes frame-to-frame jitter. It maintains a rolling buffer of stabilized frames and uses OpenCV's phase correlation to align newly processed frames, saving the refined `dx`/`dy` shifts back to the database.
- **`flaw_detection.py`**: Identifies bad images (e.g., flat frames, missing lines, noise). It calibrates robust statistical baselines from known-good frames and evaluates the rest of the dataset against those tolerances, labeling anomalies.
- **`normalization.py`**: Handles contrast stretching. By masking the image into "Saturn" and "Background" regions based on the detected geometry, it computes robust black and white clipping percentiles to maximize visual contrast despite the native low light levels.
- **`cli.py`**: Exposes a command-line interface for the toolkit, allowing users to trigger the `ingest` command.
- **`test_pc.py`**: A small standalone script to verify the basic translation mathematics of OpenCV's phase correlation.
- **`__init__.py`**: Basic package initialization.

---

## 2. Analysis & Diagnostics (`src/analysis/`)

This directory contains scripts and interactive Marimo notebooks built to peer into the "black box" of the pipeline and prove that the algorithms are behaving correctly.

- **`analyze_radius.py`**: Validates the Hough Circle Transform detections by fitting the extracted Saturn radii against a physical trajectory model `R(t) = A / sqrt((t - t0)^2 + B) + C`.
- **`evaluate_centering.py`**: A Marimo notebook that compares the jitter (standard deviation) of the Saturn center coordinates across the three stages of processing: raw Hough detections, revised model-constrained detections, and temporally stabilized coordinates.
- **`histogram_analysis.py`**: A Marimo notebook that visualizes the distribution of pixel intensities, proving the bimodality of the scene (dark space vs bright planet) and validating the percentile-based approach used in `normalization.py`.
- **`quality_analysis.py`**: Evaluates the `flaw_detection.py` logic. It visualizes the frequencies of different failure flags across the dataset and compares density histograms of metrics for manually curated "good" vs "bad" images to help tune thresholds.
- **`temporal_analysis.py`**: Reads the output JSON from the temporal stabilization stage, graphing the `dx` and `dy` sub-pixel corrections and the phase correlation confidence scores over the image sequence.
