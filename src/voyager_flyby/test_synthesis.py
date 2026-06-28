import numpy as np
import cv2
import pickle
import sys

from voyager_flyby.synthesis import evaluate_synthesis_fit_3d, render_saturn_model, get_gradients

with open("../../data/cache/images/VGISS_6112_C3480725_GEOMED.pkl", "rb") as f:
    real_arr = pickle.load(f)

print(f"real_arr max: {np.max(real_arr)}, min: {np.min(real_arr)}, dtype: {real_arr.dtype}")

# Take a central crop 200x200
h, w = real_arr.shape
ymin, ymax = h//2 - 100, h//2 + 100
xmin, xmax = w//2 - 100, w//2 + 100

real_crop = real_arr[ymin:ymax, xmin:xmax]
real_gx, real_gy = get_gradients(real_crop)

# prior
R = 50.0
ring_inc = np.radians(15.0)
ring_roll = 0.0
t_left, t_right, t_top, t_bottom = 0.0, 200.0, 0.0, 200.0
illum_az, illum_ph = 0.0, np.radians(30.0)

params_shape = [R, ring_inc, ring_roll, t_left, t_right, t_top, t_bottom]
fixed_lighting = [illum_az, illum_ph]

loss_50 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=0.5)
loss_100 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=1.0)
loss_0 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=0.0)

print(f"loss_50: {loss_50}")
print(f"loss_100 (pixels only): {loss_100}")
print(f"loss_0 (edges only): {loss_0}")


params_center = [w/2.0, h/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(w), 0.0, float(h)]
synth_center = render_saturn_model(params_center, w, h)

(dx, dy), resp = cv2.phaseCorrelate(np.float32(synth_center), np.float32(real_crop))
print(f"phaseCorrelate: dx={dx}, dy={dy}, resp={resp}")

