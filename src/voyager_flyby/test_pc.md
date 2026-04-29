# test_pc.py

A simple, standalone script for testing the behavior of the OpenCV `cv2.phaseCorrelate` function.

## Key Functionality

- Creates two 100x100 floating-point arrays containing simple centered squares.
- Shifts the square in the second image by 5 pixels on the X-axis.
- Calls `cv2.phaseCorrelate` to verify that it correctly computes the translation offset between the two arrays.
