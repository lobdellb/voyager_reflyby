import numpy as np
import cv2
import pickle
import sys

from voyager_flyby.synthesis import render_saturn_model

with open("../../data/cache/images/VGISS_6112_C3480725_GEOMED.pkl", "rb") as f:
    real_arr = pickle.load(f)

h, w = real_arr.shape
ymin, ymax = h//2 - 100, h//2 + 100
xmin, xmax = w//2 - 100, w//2 + 100
real_crop = real_arr[ymin:ymax, xmin:xmax]

crop_h, crop_w = real_crop.shape

params_center = [crop_w/2.0, crop_h/2.0, 50.0, 0.0, 0.0, 0.0, 0.0, 0.0, float(crop_w), 0.0, float(crop_h)]
synth_center = render_saturn_model(params_center, crop_w, crop_h)

print(f"real_crop shape: {real_crop.shape}")
print(f"synth_center shape: {synth_center.shape}")

try:
    (dx, dy), resp = cv2.phaseCorrelate(np.float32(synth_center), np.float32(real_crop))
    print(f"phaseCorrelate dx={dx}, dy={dy}, resp={resp}")
except Exception as e:
    print(f"Error: {e}")

