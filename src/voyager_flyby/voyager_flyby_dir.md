# Voyager Flyby Module Summary

This directory contains the core implementation of the Voyager image processing pipeline.

## Files

- **`pipeline.py`**: The main orchestration script. Handles ingesting raw PDS tape archives, extracting images, managing the sequence of analysis steps (centering, normalization, histograms, stabilization), and exporting the final visual frames.
- **`cache.py`**: Provides the data persistence layer using SQLite. Exposes structured functions to retrieve records, track processing stage completion, and insert computed metadata without touching raw SQL elsewhere.
- **`schema.py`**: A centralized definition for all database tables and columns. Contains a non-destructive schema synchronization utility to easily evolve the database as new features are added.
- **`temporal_centering.py`**: Implements frame-to-frame stabilization using a rolling window of recent images and OpenCV's phase correlation to eliminate jitter from the raw spacecraft imagery.
- **`flaw_detection.py`**: Evaluates individual images against a calibrated baseline to detect artifacts such as horizontal row jumps, flat frames, and brightness noise. It labels images and generates diagnostic visuals.
- **`normalization.py`**: Provides the mathematical logic for linear contrast stretching. It uses geometry-based masking to compute robust black and white clipping points from the Saturn region versus the dark background.
- **`cli.py`**: A lightweight command-line interface using `argparse` to trigger the `ingest` command and execute the pipeline.
- **`test_pc.py`**: A standalone test script validating the basic translation behavior of `cv2.phaseCorrelate`.
- **`__init__.py`**: Standard Python package initialization, defining the module version.
