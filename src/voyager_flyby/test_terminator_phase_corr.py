import cv2
import numpy as np

src1 = np.zeros((100, 100), dtype=np.float32)
cv2.circle(src1, (50, 50), 20, 1.0, -1)

src2 = np.ones((100, 100), dtype=np.float32) * 50.0  # Big DC background
# Half illuminated circle
for y in range(100):
    for x in range(100):
        if (x - 65)**2 + (y - 55)**2 <= 20**2:
            if x > 65:  # Right half is illuminated
                src2[y, x] += 100.0

(dx, dy), _ = cv2.phaseCorrelate(src1, src2)
print(f"Shift for half-illuminated circle with DC background: dx={dx}, dy={dy}")
print(f"Expected: dx=15, dy=5")

