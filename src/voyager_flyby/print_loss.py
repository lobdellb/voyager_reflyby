import numpy as np
import cv2
import pickle

from voyager_flyby.synthesis import evaluate_synthesis_fit_3d, get_gradients

with open("../../data/cache/images/VGISS_6112_C3480725_GEOMED.pkl", "rb") as f:
    real_arr = pickle.load(f)

h, w = real_arr.shape
ymin, ymax = 400 - 150, 400 + 150
xmin, xmax = 400 - 150, 400 + 150
real_crop = real_arr[ymin:ymax, xmin:xmax]
real_gx, real_gy = get_gradients(real_crop)

ring_inc = np.radians(15.0)
ring_roll = 0.0
t_left, t_right, t_top, t_bottom = 0.0, 300.0, 0.0, 300.0
illum_az, illum_ph = 0.0, np.radians(30.0)

fixed_lighting = [illum_az, illum_ph]

Rs = np.linspace(20, 100, 50)
losses_50 = []
for R in Rs:
    params_shape = [R, ring_inc, ring_roll, t_left, t_right, t_top, t_bottom]
    l_50 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=0.5)
    losses_50.append(l_50)

print(f"Variance of loss: {np.var(losses_50)}")
print(f"Differences: {np.diff(losses_50)}")
