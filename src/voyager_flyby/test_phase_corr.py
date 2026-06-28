import cv2
import numpy as np

src1 = np.zeros((100, 100), dtype=np.float32)
src1[40:60, 40:60] = 1.0  # Center is at 50, 50

src2 = np.zeros((100, 100), dtype=np.float32)
src2[45:65, 55:75] = 1.0  # Shifted right by 15, down by 5. Center is at 65, 55

(dx, dy), _ = cv2.phaseCorrelate(src1, src2)
print(f"Shift to move src1 to src2: dx={dx}, dy={dy}")

# So if center of src1 is (50, 50), new center is (50 + dx, 50 + dy)
print(f"New center: x={50+dx}, y={50+dy}")

