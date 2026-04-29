# analyze_radius.py

This script models and plots the detected radius of Saturn over time.

## Key Functionality

- **Data Fetching**: Queries the `voyager_cache.sqlite` database for target images captured by the narrow-angle camera that have a successfully detected Saturn radius.
- **Trajectory Modeling**: Implements a theoretical function `R(t) = A / sqrt((t - t0)^2 + B) + C` to model the expected apparent size of Saturn in the camera frame as the spacecraft approaches.
- **Curve Fitting**: Uses `scipy.optimize.curve_fit` to fit the observed radii to the theoretical model. It filters out obvious outliers (e.g., failed radius detections that are too large) before fitting.
- **Visualization**: Generates a scatter plot (`radius_vs_time.png`) showing the raw observations (differentiating points used for the fit vs. excluded points) alongside the best-fit model curve, effectively demonstrating the consistency of the centering stage.
