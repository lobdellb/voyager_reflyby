# Analysis Module Summary

This directory contains standalone scripts and interactive Marimo notebooks designed to evaluate, diagnose, and visualize the performance of the core pipeline stages.

## Files

- **`analyze_radius.py`**: A script that fits a theoretical trajectory model to the detected Saturn radii over time. It helps prove that the radius detections are consistent with physical expectations and highlights outliers.
- **`evaluate_centering.py`**: A Marimo notebook that builds on the radius analysis, focusing on stability. It calculates errors against the trajectory model and compares the frame-to-frame jitter (standard deviation) of the raw Hough transforms versus the refined and temporally stabilized centers.
- **`histogram_analysis.py`**: A Marimo notebook for visualizing the pixel intensity distributions of the raw imagery, segmented by the detected Saturn region and the background. It justifies the decisions made in the `normalization.py` contrast stretching algorithm.
- **`quality_analysis.py`**: A Marimo notebook designed to diagnose the automated flaw detection system. It plots histograms of continuous quality metrics and visualizes the distribution of failure reasons across the dataset. It also compares manual "good" vs "bad" samples to tune detection thresholds.
- **`temporal_analysis.py`**: A Marimo notebook for visualizing the precise `dx` and `dy` sub-pixel corrections applied during temporal stabilization, alongside phase correlation confidence scores, to verify the registration algorithm's behavior.
