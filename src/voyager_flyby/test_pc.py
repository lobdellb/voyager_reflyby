import cv2
import numpy as np

src1 = np.zeros((100, 100), dtype=np.float32)
src1[45:55, 45:55] = 1.0 # center is (50, 50)

src2 = np.zeros((100, 100), dtype=np.float32)
src2[45:55, 50:60] = 1.0 # shifted right, center is (55, 50). delta_x = +5

shift, response = cv2.phaseCorrelate(src1, src2)
print("Shift src1 -> src2:", shift)
