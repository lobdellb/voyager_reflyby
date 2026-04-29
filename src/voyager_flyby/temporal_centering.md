# temporal_centering.py

This script is responsible for temporally stabilizing the sequence of Saturn flyby images to eliminate frame-to-frame jitter.

## Key Functionality

- **Phase Correlation**: Implements an image registration approach using `cv2.phaseCorrelate` to compute translational shifts (dx, dy) between successive frames.
- **Rolling Buffer Stabilization**: Maintains a rolling buffer (`K=3`) of recent, stabilized images. New frames are registered against a weighted composite of this buffer to achieve stable centering.
- **Crop Extraction & Preprocessing**: `extract_crop` gets a localized window around the roughly predicted Saturn center. `preprocess_crop` robustly scales pixel intensities and `build_soft_mask` applies a Hanning-tapered circular mask to focus the phase correlation specifically on the planet and its rings, ignoring background noise.
- **`run_temporal_stabilization_stage`**: The main function that sequences target images, applies the stabilization logic iteratively, stores corrected coordinates (`refined_cx`, `refined_cy`) back to the database, and outputs diagnostic files (`temporal_trajectory.json`, `trajectory_plot.png`) for analysis.
