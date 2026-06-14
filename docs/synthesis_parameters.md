# Voyager Saturn Flyby: Analysis by Synthesis Parameters & Ranges

This document details the **11 parameters** optimized during the `analyze_by_synthesis` pipeline stage. These parameters govern the 3D-to-2D orthographic ray-caster model of Saturn and its rings, lighting shading/shadowing, and rectangular truncation boundaries.

---

## Parameter Table

| # | Parameter | Symbol | Initial Value (Pass 1) | Search Range / Bounds | Units | Description |
|---|---|---|---|---|---|---|
| **1** | **Saturn Center X** | $X_c$ | Prior $X_{\text{prior}}$ (from Spring/Hough/COG) | $[X_{\text{prior}} - R_{\text{prior}}/2,\ X_{\text{prior}} + R_{\text{prior}}/2]$ | Pixels | Horizontal coordinate of Saturn's center in the crop window. |
| **2** | **Saturn Center Y** | $Y_c$ | Prior $Y_{\text{prior}}$ (from Spring/Hough/COG) | $[Y_{\text{prior}} - R_{\text{prior}}/2,\ Y_{\text{prior}} + R_{\text{prior}}/2]$ | Pixels | Vertical coordinate of Saturn's center in the crop window. |
| **3** | **Saturn Radius** | $R$ | Prior $R_{\text{prior}}$ (from Hough) | $[0.7 \times R_{\text{prior}},\ 1.3 \times R_{\text{prior}}]$ | Pixels | Physical radius of the Saturn sphere model. |
| **4** | **Ring Inclination** | $i$ | $15.0^\circ$ ($\approx 0.262$ rad) | $[0.0,\ \pi/2]$ (equivalent to $[0^\circ, 90^\circ]$) | Radians | Ring plane tilt from camera line-of-sight ($0$ is face-on, $90^\circ$ is edge-on). *Fixed in Pass 2.* |
| **5** | **Ring Roll** | $\alpha$ | $0.0^\circ$ ($0.0$ rad) | $[-\pi,\ \pi]$ (equivalent to $[-180^\circ, 180^\circ]$) | Radians | In-plane rotation angle of the ring's major axis. *Fixed in Pass 2.* |
| **6** | **Solar Azimuth** | $\phi$ | $0.0^\circ$ ($0.0$ rad) | $[-\pi,\ \pi]$ (equivalent to $[-180^\circ, 180^\circ]$) | Radians | Direction angle of solar rays in the image plane. *Fixed in Pass 2.* |
| **7** | **Solar Phase** | $\theta$ | $30.0^\circ$ ($\approx 0.524$ rad) | $[0.0,\ \pi/2]$ (equivalent to $[0^\circ, 90^\circ]$) | Radians | Sun phase angle relative to camera ($0$ is sun behind camera, $90^\circ$ is half-lit). *Fixed in Pass 2.* |
| **8** | **Truncation Left** | $L$ | $0.0$ (left crop border) | $[0.0,\ \text{crop\_width}]$ | Pixels | Left column mask boundary for edge crop limits. |
| **9** | **Truncation Right** | $R_t$ | $\text{crop\_width}$ (right crop border) | $[0.0,\ \text{crop\_width}]$ | Pixels | Right column mask boundary for edge crop limits. |
| **10**| **Truncation Top** | $T$ | $0.0$ (top crop border) | $[0.0,\ \text{crop\_height}]$ | Pixels | Top row mask boundary for edge crop limits. |
| **11**| **Truncation Bottom**| $B$ | $\text{crop\_height}$ (bottom crop border) | $[0.0,\ \text{crop\_height}]$ | Pixels | Bottom row mask boundary for edge crop limits. |

---

## Pass 1 vs. Pass 2 Fitting Strategy

The optimization uses a two-pass strategy to ensure physically smooth angles along the flyby trajectory:

### 1. Pass 1: Unconstrained 11-Parameter Fit
* **Optimizer**: SciPy's Powell solver.
* **Objective**: Maximizes Sobel gradient ZNCC correlation between the synthesized render and the raw crop.
* All 11 parameters are allowed to float freely within their respective search ranges.

### 2. Temporal Smoothing Filter
* A rolling median filter with a window size of 25 is applied to the Pass 1 estimates for **Ring Inclination** ($i$), **Ring Roll** ($\alpha$), **Solar Azimuth** ($\phi$), and **Solar Phase** ($\theta$).
* This filters out frame-to-frame noise and stabilizes the physical viewing geometry.

### 3. Pass 2: Refined 7-Parameter Fit
* **Ring Inclination**, **Ring Roll**, **Solar Azimuth**, and **Solar Phase** are **fixed** to their temporally-smoothed values.
* The remaining **7 parameters** ($X_c$, $Y_c$, $R$, $L$, $R_t$, $T$, $B$) are optimized to perform fine adjustments of coordinate positions and crop borders.
