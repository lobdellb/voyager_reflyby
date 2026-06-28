import numpy as np
import cv2
import pickle
import matplotlib.pyplot as plt

from voyager_flyby.synthesis import evaluate_synthesis_fit, get_gradients, render_saturn_model

with open("../../data/cache/images/VGISS_6112_C3480725_GEOMED.pkl", "rb") as f:
    real_arr = pickle.load(f)

h, w = real_arr.shape
ymin, ymax = 400 - 150, 400 + 150
xmin, xmax = 400 - 150, 400 + 150
real_crop = real_arr[ymin:ymax, xmin:xmax]
real_gx, real_gy = get_gradients(real_crop)
real_mag = np.float32(np.sqrt(real_gx**2 + real_gy**2))

ring_inc = np.radians(15.0)
ring_roll = 0.0
t_left, t_right, t_top, t_bottom = 0.0, 300.0, 0.0, 300.0
illum_az, illum_ph = 0.0, np.radians(30.0)

crop_h, crop_w = real_crop.shape

Rs = np.linspace(20, 100, 50)
losses_50 = []

for R in Rs:
    # 1. Gradient phase correlate
    params_center = [crop_w/2.0, crop_h/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(crop_w), 0.0, float(crop_h)]
    synth_center = render_saturn_model(params_center, crop_w, crop_h)
    
    sgx, sgy = get_gradients(synth_center)
    synth_mag = np.float32(np.sqrt(sgx**2 + sgy**2))
    (dx, dy), resp = cv2.phaseCorrelate(synth_mag, real_mag)
    
    # 2. Evaluate with mixed objective
    best_xc = (crop_w/2.0) + dx
    best_yc = (crop_h/2.0) + dy
    params_exact = [best_xc, best_yc, R, ring_inc, ring_roll, illum_az, illum_ph, t_left, t_right, t_top, t_bottom]
    
    l_50 = evaluate_synthesis_fit(params_exact, real_crop, real_gx, real_gy, zncc_weight=0.5)
    losses_50.append(l_50)

print(f"Variance of loss with gradient PhaseCorrelate: {np.var(losses_50)}")
print(f"Differences: {np.diff(losses_50)[:10]}")

