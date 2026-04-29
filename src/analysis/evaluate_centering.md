# evaluate_centering.py

This is a Marimo notebook designed to statistically analyze the stability and accuracy of the various centering stages.

## Key Functionality

- **Model Comparison**: Similar to `analyze_radius.py`, it fits the expected radius model but calculates the absolute error between the theoretically expected radius and the actual detected radius for every frame.
- **Smoothing & Error Analysis**: Computes a smoothed version of this absolute error using a 21-frame Hamming window to highlight systematic trends in detection accuracy over time.
- **Stability Metrics**: Computes the rolling standard deviation (jitter) of the X and Y center coordinates across three different centering stages:
  1. Raw Hough Transform Centers
  2. Revised Hough Transform Centers (using the constrained radius model)
  3. Temporally Stabilized Centers (after phase correlation)
- **Visual Diagnostics**: Produces interactive plots comparing these standard deviations, clearly visualizing how the temporal stabilization dramatically reduces high-frequency jitter compared to the raw circle detections.
