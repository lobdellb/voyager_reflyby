# normalization.py

This utility handles calculating parameters for contrast stretching raw imagery.

## Key Functionality

- **`normalize_saturn_image`**: Calculates robust black and white clipping points to maximize contrast of Saturn while hiding background noise. It takes the image array and Saturn's detected geometry (cx, cy, radius). It creates a spatial mask separating the "Saturn Region" (inner pixels) from the "Background Region" (outer pixels).
- The "black point" is determined as a high percentile of the background pixels (e.g., 98th percentile).
- The "white point" is determined as a high percentile of the Saturn pixels (e.g., 99.5th percentile).
- It returns these calculated points, the normalized image, and the count of valid pixels evaluated.
