import numpy as np
from voyager_flyby.synthesis import render_saturn_model
import cv2

params = [200.0, 200.0, 100.0, np.radians(15.0), 0.0, 0.0, np.radians(30.0), 0.0, 400.0, 0.0, 400.0]
img = render_saturn_model(params, 400, 400)
cv2.imwrite("test_render_0.png", img)

params = [200.0, 200.0, 100.0, np.radians(15.0), np.radians(45.0), 0.0, np.radians(30.0), 0.0, 400.0, 0.0, 400.0]
img = render_saturn_model(params, 400, 400)
cv2.imwrite("test_render_45.png", img)
