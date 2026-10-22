"""Pure geometric helpers shared by diagnostics and the annotation tool.

No DB, no image I/O -- same shape as `register.py`'s own pure functions.
"""

import numpy as np


def limb_ellipse_points(
    col: float, row: float, eq_radius_px: float, polar_radius_px: float, pole_pa_deg: float, n=181
):
    """Points on the projected limb of the oblate planet, in (col, row) pixels.

    The short axis lies ALONG the projected spin axis (the planet is squashed
    pole-to-pole), the long axis perpendicular to it. `pole_pa_deg` is measured
    counter-clockwise from image-right with row increasing downward, so the pole
    direction in (col, row) is (cos, -sin). Moved here from
    `analysis.notebook_helpers` (turn 31) so the annotation tool's predicted
    limb ellipse and `notebook-spice`'s overlay are provably the same
    computation, not two copies that can drift (`KI-33`).
    """
    theta = np.radians(pole_pa_deg)
    ux, uy = np.cos(theta), -np.sin(theta)  # along the pole
    t = np.linspace(0.0, 2.0 * np.pi, n)
    along_major = eq_radius_px * np.cos(t)
    along_minor = polar_radius_px * np.sin(t)
    cols = col + along_major * -uy + along_minor * ux
    rows = row + along_major * ux + along_minor * uy
    return list(zip(cols, rows, strict=True))
