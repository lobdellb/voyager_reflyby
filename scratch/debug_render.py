import numpy as np
from voyager_flyby.synthesis import render_saturn_model

width, height = 100, 100
R = 20.0
xc, yc = 50.0, 50.0

params = [
    xc, yc, R,
    0.0, 0.0,
    0.0, 0.0,
    0.0, 100.0, 0.0, 100.0
]

# Run renderer and trace center pixel
x = np.arange(width)
y = np.arange(height)
X, Y = np.meshgrid(x, y)
dx = X - xc
dy = Y - yc

# 2. Sphere intersection (Saturn body)
d2 = dx**2 + dy**2
mask_sph = (d2 <= R**2)

z_sph = np.zeros_like(dx)
z_sph[mask_sph] = -np.sqrt(R**2 - d2[mask_sph])

# 3. Ring intersection
# Normal to the ring plane (pointing toward positive Z)
n_ring = np.array([0.0, 0.0, 1.0])
n_ring_z = n_ring[2]
z_ring = -(dx * n_ring[0] + dy * n_ring[1]) / n_ring_z
d_ring_3d_sq = dx**2 + dy**2 + z_ring**2

R_in = 1.11 * R
R_out = 2.27 * R

mask_ring = (d_ring_3d_sq >= R_in**2) & (d_ring_3d_sq <= R_out**2)

z_buffer = np.full_like(dx, np.inf)
visible_obj = np.zeros_like(dx, dtype=int)  # 0=bg, 1=sphere, 2=ring

z_buffer[mask_sph] = z_sph[mask_sph]
visible_obj[mask_sph] = 1

ring_closer = mask_ring & (z_ring < z_buffer)
z_buffer[ring_closer] = z_ring[ring_closer]
visible_obj[ring_closer] = 2

# Illumination
L = np.array([0.0, 0.0, 1.0]) # phase=0, azimuth=0 -> sin(0)*cos(0)=0, sin(0)*sin(0)=0, cos(0)=1
# Wait!
# np.sin(illum_phase) * np.cos(illum_azimuth) = sin(0)*cos(0) = 0
# np.sin(illum_phase) * np.sin(illum_azimuth) = sin(0)*sin(0) = 0
# np.cos(illum_phase) = cos(0) = 1.0
# So L = [0.0, 0.0, 1.0]

print("Center pixel state:")
print(f"  dx={dx[50, 50]}, dy={dy[50, 50]}")
print(f"  mask_sph={mask_sph[50, 50]}, z_sph={z_sph[50, 50]}")
print(f"  mask_ring={mask_ring[50, 50]}, z_ring={z_ring[50, 50]}")
print(f"  visible_obj={visible_obj[50, 50]}")

# Shading:
sph_vis = (visible_obj == 1)
nx_s = dx[sph_vis] / R
ny_s = dy[sph_vis] / R
nz_s = z_sph[sph_vis] / R

I_sph = nx_s * L[0] + ny_s * L[1] + nz_s * L[2]
# Center pixel:
# nx_s = 0, ny_s = 0, nz_s = -20 / 20 = -1.0
# I_sph = 0*0 + 0*0 + (-1.0)*1.0 = -1.0
# np.clip(I_sph, 0.0, 1.0) -> 0.0
# ambient + (1.0 - ambient) * I_sph = 0.05 + 0.95 * 0.0 = 0.05!
print(f"  Center pixel nz_s={nz_s[sph_vis][0] if np.any(sph_vis) else 'N/A'}")
print(f"  I_sph before clip={I_sph[0] if len(I_sph) > 0 else 'N/A'}")
