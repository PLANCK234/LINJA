"""Clean the two pictures: paint out the watermark on 莓莓 (LaMa continues the lines behind it) and
flatten the embossed bubble texture over 汐汐 while keeping her lines.

    clean.py <art/pet> <work>"""

import sys
from pathlib import Path

import cv2
import numpy as np
from models import inpaint

A, W = Path(sys.argv[1]), Path(sys.argv[2])
W.mkdir(parents=True, exist_ok=True)


def thin_white(img, boxes, threshold, grow):
    """Thin strokes whiter than what is behind them, inside ``boxes``."""
    mask = np.zeros(img.shape[:2], bool)
    for x0, y0, x1, y1 in boxes:
        ya, yb, xa, xb = max(y0 - 40, 0), y1 + 40, max(x0 - 40, 0), x1 + 40
        g = img[ya:yb, xa:xb].min(axis=2)
        hat = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
        m = ((hat > threshold) & (g > 205)).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        m = cv2.dilate(m, np.ones((grow, grow), np.uint8)) > 0
        full = np.zeros(img.shape[:2], bool)
        full[ya:yb, xa:xb] = m
        band = np.zeros(img.shape[:2], bool)
        band[y0:y1, x0:x1] = True
        mask |= full & band
    return mask


berry = cv2.imread(str(A / "berry-source.png"))
text = [(102 + 570, 26 + 208, 102 + 985, 26 + 278), (102 - 10, 26 + 905, 102 + 448, 26 + 985)]
once = inpaint(berry, thin_white(berry, text, 7, 7), 60)
cv2.imwrite(str(W / "b-clean1.png"), inpaint(once, thin_white(once, text, 6, 5), 50))

tide = cv2.imread(str(A / "tide-source.png"))
flat = cv2.fastNlMeansDenoisingColored(tide, None, 9, 9, 7, 25)
cv2.imwrite(str(W / "t-den.png"), cv2.edgePreservingFilter(flat, flags=1, sigma_s=8, sigma_r=0.12))
