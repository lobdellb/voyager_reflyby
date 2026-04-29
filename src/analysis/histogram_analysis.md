# histogram_analysis.py

This Marimo notebook explores the pixel intensity distributions of the raw images to help design the normalization strategy.

## Key Functionality

- **Histogram Retrieval**: Fetches the 256-bin histograms previously computed for both the "Saturn" region and the "Not Saturn" (background) region from the SQLite database.
- **Statistical Aggregation**: Normalizes these histograms and calculates the average and standard deviation across all valid images for both regions.
- **Visual Distributions**: Generates logarithmic plots showing the clear bimodality of the scene, where the background peaks sharply at low values and the Saturn region has a distinct, broader distribution at higher intensities.
- **Sampling**: Plots a grid of 20 randomly sampled individual image histograms to ensure the aggregate trends accurately reflect individual frame behavior.
