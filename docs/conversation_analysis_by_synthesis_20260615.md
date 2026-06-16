# Analysis by Synthesis: Summary, File Layout, and Brainstorming Notes

This document summarizes our work on refining the **Analysis by Synthesis** stage of the Voyager Saturn flyby pipeline, compiling the codebase layout, historical fixes, and future optimization ideas.

---

## 🪐 1. Project Goal
The ultimate goal of this pipeline stage is to align a synthetic 3D geometric model of Saturn and its rings with raw Voyager flyby images. By optimizing the 11 degrees of freedom (DOF) of the model relative to the image gradients, we achieve sub-pixel registration to generate stabilized, normalized flyby videos.

---

## 📂 2. Codebase & File Layout
* [synthesis.py](../src/voyager_flyby/synthesis.py): **Core Fitting Engine**. Contains the 3D ray-tracing model renderer (`render_saturn_model`), objective loss functions (`evaluate_synthesis_fit`), and the SciPy Powell minimizer loop (`fit_synthesis_to_frame`).
* [synthesis_interactive_debugger.py](../src/analysis/synthesis_interactive_debugger.py): **Interactive Dashboard (Marimo)**. Allows live frame-by-frame debugging, rendering raw crop side-by-sides with overlay outlines, convergence plots (loss, coordinates, radius, truncation), and grid-sweep heatmaps.
* [pipeline.py](../src/voyager_flyby/pipeline.py): **Production Runner**. Batches frames through the pipeline stages and handles final diagnostics and video export.
* [test_synthesis.py](../tests/test_synthesis.py): **Automated Tests**. Tests ray-tracing render, boundary penalties, grid sweeps, and optimizer convergence.

---

## 🛠️ 3. What We've Tried & Resolved

### A. The Truncation Loophole (Fixed)
* **The Problem**: The optimizer shrank the crop boundaries (`trunc_left`, `trunc_right`, etc.) to black out mismatching areas, falsely raising the similarity score.
* **The Solution**: Added a quadratic area-deviation penalty to the objective function, forcing the crop box to stay open unless overridden by high-contrast raw image boundaries.

### B. Coarse Grid Sweep for Initial Basin (Fixed)
* **The Problem**: Powell local minimizer got trapped in local minima if initialized with angles far from the true orientation.
* **The Solution**: Runs an initial 18-point coarse grid sweep over combinations of roll and inclination angles, selecting the lowest-loss coordinate to initialize the local search.

### C. Pillow Bounding Box Crashes (Fixed)
* **The Problem**: Perturbations or parameter inversions caused `ValueError: y1 must be greater than or equal to y0` in Pillow.
* **The Solution**: Corrected the parameter mapping order (`left, top, right, bottom`), implemented `None`/`NaN` guards, and sorted coordinates (`min`/`max`) before drawing rectangles in the debugger and pipeline exports.

### D. Geometry Bounds Mismatch (Fixed)
* **The Problem**: We initially limited inclination (`ring_inc`) to $[0^\circ, 40^\circ]$. However, because Voyager flew near the equator, the latitude was low, meaning the inclination relative to the line of sight was **high** ($50^\circ$ to $90^\circ$). The optimizer cheated by displacing the entire planet out of the crop window to align a giant circular ring edge with the real diagonal rings.
* **The Solution**: Relaxed `ring_inc` bounds to $[0^\circ, 80^\circ]$ and updated the grid search to test realistic inclinations `[30.0, 50.0, 70.0]` degrees, resolving the displacement cheat.

---

## 💡 4. Future Brainstorm: Decoupled Hierarchical Optimization (3D Search)
To eliminate local minima and increase speed, we discussed a decoupled approach to reduce the optimization space from 11D to a robust 3D problem:

### Step 1: Reduce Space to 5D
* **Truncation (4 DOF)**: Treat truncation boundaries as static. Detect them once from the raw image array, or fix them at the crop window bounds.
* **Lighting (2 DOF)**: Fix `illum_azimuth` and `illum_phase` to smooth physical priors or mission metadata, as the Sun's relative direction changes extremely slowly.
* *Active Parameters*: `x_c, y_c, R, ring_inc, ring_roll` (5D).

### Step 2: Decouple Translation using 2D FFT Phase Correlation (5D $\to$ 3D)
* For any candidate combination of radius and ring orientation:
  1. Render the model at the center of the crop window.
  2. Generate gradient magnitude (edge) maps of the real crop ($E_{\text{real}}$) and model ($E_{\text{model}}$).
  3. Compute 2D cross-correlation via Fast Fourier Transform (FFT).
  4. The maximum peak in the correlation surface provides the exact center shift $(\Delta x, \Delta y)$.
* This globally aligns the center in a single step, removing `x_c` and `y_c` from the iterative loop entirely.

### Step 3: Solve the 3D Problem
* Nelder-Mead or Powell optimizes only the 3 remaining non-linear shape parameters: Radius ($R$), Inclination ($i$), and Roll ($\alpha$).
* The 3D search space is tiny, extremely fast to evaluate, and highly resistant to local minima.
