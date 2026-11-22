"""Saturn + rings from the pixels alone (see mask_demo.py for the steps)."""

import cv2
import numpy as np
from scipy import ndimage

from voyager_flyby import config


def saturn_mask(img):
    # exact-zero padding is not data (the calibrated sky is never exactly 0);
    # eroding by 5 px drops the seam where the real image starts
    valid = (img > config.NORMALIZE_PEDESTAL_FLOOR_DN) & (img != 0)
    b = config.NORMALIZE_BORDER_MARGIN_PX
    valid[:b], valid[-b:], valid[:, :b], valid[:, -b:] = False, False, False, False
    valid = cv2.erode(valid.astype(np.uint8), np.ones((11, 11), np.uint8)).astype(bool)
    blur = cv2.GaussianBlur(np.where(valid, img, 0).astype(np.float32), (0, 0), 2)
    v = blur[valid]
    sky, bright = np.percentile(v, 5), np.percentile(v, 99.5)
    noise = 1.4826 * np.median(np.abs((img - blur)[valid]))
    thr = sky + max(0.08 * (bright - sky), 5 * noise)
    m = (blur > thr) & valid
    lab, n = ndimage.label(m)
    if n == 0:
        return m, thr
    area = ndimage.sum(m, lab, range(1, n + 1))
    keep = np.isin(lab, 1 + np.flatnonzero(area >= 0.02 * area.max()))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    keep = cv2.morphologyEx(keep.astype(np.uint8), cv2.MORPH_CLOSE, k).astype(bool)
    return ndimage.binary_fill_holes(keep) & valid, thr
