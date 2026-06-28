import numpy as np
import cv2
import pickle

from voyager_flyby.synthesis import evaluate_synthesis_fit_3d, get_gradients, render_saturn_model

with open("../../data/cache/images/VGISS_6112_C3480725_GEOMED.pkl", "rb") as f:
    real_arr = pickle.load(f)

h, w = real_arr.shape
ymin, ymax = 400 - 150, 400 + 150
xmin, xmax = 400 - 150, 400 + 150
real_crop = real_arr[ymin:ymax, xmin:xmax]

ring_inc = np.radians(15.0)
ring_roll = 0.0
t_left, t_right, t_top, t_bottom = 0.0, 300.0, 0.0, 300.0
illum_az, illum_ph = 0.0, np.radians(30.0)

Rs = np.linspace(20, 100, 10)
crop_h, crop_w = real_crop.shape

for R in Rs:
    params_center = [crop_w/2.0, crop_h/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(crop_w), 0.0, float(crop_h)]
    synth_center = render_saturn_model(params_center, crop_w, crop_h)
    
    (dx, dy), resp = cv2.phaseCorrelate(np.float32(synth_center), np.float32(real_crop))
    print(f"R={R:.2f} -> dx={dx:.2f}, dy={dy:.2f}")

