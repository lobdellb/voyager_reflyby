import numpy as np
import cv2
import pickle
import matplotlib.pyplot as plt

from voyager_flyby.synthesis import evaluate_synthesis_fit_3d, get_gradients

with open("../../data/cache/images/VGISS_6112_C3480725_GEOMED.pkl", "rb") as f:
    real_arr = pickle.load(f)

h, w = real_arr.shape
# The real center is near (400, 400).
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
losses_0 = []
losses_100 = []

for R in Rs:
    params_shape = [R, ring_inc, ring_roll, t_left, t_right, t_top, t_bottom]
    l_50 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=0.5)
    l_0 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=0.0)
    l_100 = evaluate_synthesis_fit_3d(params_shape, fixed_lighting, real_crop, real_gx, real_gy, zncc_weight=1.0)
    
    losses_50.append(l_50)
    losses_0.append(l_0)
    losses_100.append(l_100)

plt.figure(figsize=(10, 6))
plt.plot(Rs, losses_50, label='Weight 0.5 (Mixed)')
plt.plot(Rs, losses_0, label='Weight 0.0 (Edges Only)')
plt.plot(Rs, losses_100, label='Weight 1.0 (Pixels Only)')
plt.xlabel('Radius R')
plt.ylabel('Loss')
plt.title('Loss Landscape over Radius')
plt.legend()
plt.grid(True)
plt.savefig('loss_landscape.png')
print("Saved loss_landscape.png")

