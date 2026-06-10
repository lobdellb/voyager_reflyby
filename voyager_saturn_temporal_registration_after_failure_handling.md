# Voyager Saturn Temporal Registration: Failure Handling Candidate Strategies

This document discusses potential algorithmic strategies for addressing temporal tracking and registration failures identified during the Voyager 1 Saturn flyby image sequence. 

> [!IMPORTANT]
> The strategies detailed below are **candidates under discussion** and are **not currently being implemented or done**. They represent architectural options for a future failure-handling phase.

---

## Background & Problem Statement
Pairwise temporal registration diagnostics (using Loop Closure and Forward-Backward Agreement checks) have highlighted two distinct types of alignment failures:
1. **Isolated Dropouts (1–5 frames)**: Brief tracking losses due to image noise, lighting shifts, or cosmic ray hits.
2. **Systemic Closest-Approach Failures**: A dense block of failures (around frames 4800–5200) where Saturn fills the camera sensor, eliminating visible limbs/boundaries and rendering template matching ill-conditioned.

Below is a detailed analysis of candidate options to address these failures.

---

## Candidate Strategies

### Candidate 1: Gradual Drift Correction ("Dragging back to center")
* **Status**: *Candidate (Not being done)*
* **Concept**: When tracking becomes unreliable (e.g., high loop closure error), the pipeline gradually interpolates the offsets over several frames to smooth the path, or decays the center estimate back toward a coarse default center (such as the Center of Gravity).
* **Pros**:
  * Simple to implement.
  * Effectively dampens sudden, jarring pixel "jumps" or "pops" in the final stabilized sequence.
* **Cons**:
  * If tracking is lost for an extended sequence of frames, gradual decay will not recover the planet. It merely turns a sudden jump into a slow drift.

### Candidate 2: Explicit Geometric Saturn Modeling
* **Status**: *Candidate (Not being done)*
* **Concept**: Explicitly model the physical boundaries/appearance of Saturn using Hough circle detection, ellipse fitting on edge gradients, or active contour ("snake") models.
* **Pros**:
  * Highly robust to changes in lighting, exposure, and local image noise.
  * Utilizes the known spherical/ellipsoidal geometry of the planetary body.
* **Cons**:
  * Saturn's rings change geometry relative to the camera throughout the flyby (the ellipse parameters are dynamic).
  * Ring structures often obscure the planet's limb, which can throw off standard circle/ellipse fitting.

### Candidate 3: Temporal Trajectory Parameter Fitting
* **Status**: *Candidate (Not being done)*
* **Concept**: Since the spacecraft is on a continuous physical flyby trajectory with smooth camera slews, the actual center coordinates $(X(t), Y(t))$ and the apparent radius $R(t)$ of the planet are smooth, continuous functions of time. This candidate proposes identifying high-confidence "anchor" frames (using diagnostics) and fitting a robust cubic spline or low-degree polynomial across them to interpolate the coordinates of failed frames.
* **Pros**:
  * Physically grounded in orbital mechanics and pointing slew limits.
  * Extremely effective at correcting isolated dropouts (1-5 frames) by interpolating from surrounding successful frames.
* **Cons**:
  * Requires a robust set of anchor frames. If a consecutive block of 400 frames fails (like at closest approach), pure spline interpolation becomes less accurate near the middle of the gap.

### Candidate 4: CNN-Based Saturn Centering
* **Status**: *Candidate (Not being done)*
* **Concept**: Train a deep convolutional neural network (e.g., U-Net or a coordinate regression network) to predict Saturn's center and radius directly from raw or normalized frames.
* **Pros**:
  * Highly robust to zoom, cropping, and extreme exposure variation once properly trained.
* **Cons**:
  * High complexity and computationally heavy.
  * **Data constraint**: We do not have verified, labeled ground-truth coordinates across the sequence to train on, necessitating labor-intensive manual labeling.

### Candidate 5: Narrow-Window Template Refinement using Trajectory Prior
* **Status**: *Candidate (Not being done)*
* **Concept**: Use an approximate prior center (from COG or a smoothed spline estimate) to position the search template, and shrink the exhaustive search window from `+/- 200px` down to `+/- 15px`.
* **Pros**:
  * Prevents the matcher from snapping to distant false peaks (such as Saturn's rings or image borders) in noisy or ambiguous frames.
  * Preserves high-frequency precision where template matching is still viable but has been led astray.
* **Cons**:
  * Depends entirely on the quality of the coarse prior center. If the prior is bad, the search window won't contain the correct match.

---

## Candidate Hybrid Approach (Proposed for Future Phase)
If failure correction is authorized in a later phase, the most promising path is a **Predict-and-Refine Hybrid Pipeline**:

1. **Identify Anchors**: Filter the sequence for high-confidence frames passing all diagnostic limits (Loop error < 1.5px, FB error < 1.0px, Score Gap > 0.1).
2. **Predict Trajectory**: Fit a temporal cubic spline to the centers of the anchor frames to predict the position of the planet on failed frames.
3. **Constrained Refinement**: Re-run template matching on failed frames, centering the search window on the spline prediction with a narrow search radius (`+/- 15px`).
4. **Closest-Approach Fallback**: For the dense closest-approach block (where template matching is ill-conditioned due to sensor fill), bypass template matching entirely and fallback to a smoothed geometric radius model or pure spline interpolation.
