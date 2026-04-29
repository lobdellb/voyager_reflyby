# quality_analysis.py

This Marimo notebook is built to diagnose and evaluate the performance of the automated flaw detection pipeline.

## Key Functionality

- **Failure Modes**: Queries the database to parse the `quality_reasons` JSON column, aggregating and plotting the most common reasons images are flagged (e.g., horizontal jump, flat frame).
- **Distribution Analysis**: Plots histograms for 10 continuous quality metrics (e.g., `quality_row_structure_z`, `quality_bright_frac`) across the entire dataset to visualize their distributions.
- **Good vs. Bad Comparison**: Manually loads and analyzes images from known "good" and "bad" test directories. It re-extracts the metrics and plots overlapping density histograms (Good vs. Bad) to help empirically identify optimal threshold values for the automated detection system.
