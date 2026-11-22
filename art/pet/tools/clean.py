"""Clean the cut-outs: fill 莓莓's beret, paint out the watermark, trim 汐汐's splashes."""

import sys
from pathlib import Path

import cv2
import numpy as np

src = Path(sys.argv[1])  # art/pet (sources)
out = Path(sys.argv[2])  # work dir
dbg = out / "debug"
dbg.mkdir(parents=True, exist_ok=True)


def load(name: str) -> tuple[np.ndarray, np.ndarray]:
    rgb = cv2.imread(str(src / f"{name}-source.png"), cv2.IMREAD_COLOR)
    cut = cv2.imread(str(out / f"{name}-cut.png"), cv2.IMREAD_UNCHANGED)
    return rgb, cut[:, :, 3]


def fill_holes(mask: np.ndarray) -> np.ndarray:
    h, w = mask.shape
    flood = mask.copy()
    ff = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(flood, ff, (0, 0), 255)
    return mask | cv2.bitwise_not(flood)


def save(name: str, rgb: np.ndarray, alpha: np.ndarray) -> None:
    rgba = cv2.cvtColor(rgb, cv2.COLOR_BGR2BGRA)
    rgba[:, :, 3] = alpha
    ys, xs = np.where(alpha > 8)
    pad = 6
    y0, y1, x0, x1 = max(ys.min() - pad, 0), ys.max() + pad, max(xs.min() - pad, 0), xs.max() + pad
    rgba = rgba[y0:y1, x0:x1]
    cv2.imwrite(str(out / f"{name}.png"), rgba)
    grey = np.full_like(rgba[:, :, :3], 120)
    a = rgba[:, :, 3:4] / 255.0
    cv2.imwrite(str(dbg / f"{name}-clean-preview.jpg"), (rgba[:, :, :3] * a + grey * (1 - a)).astype(np.uint8))
    print(name, "crop", (x0, y0, x1, y1), "size", rgba.shape[1], rgba.shape[0])


# ---- 莓莓 ----
rgb, alpha = load("berry")
h, w = alpha.shape
# The beret is a big closed outline behind the head; its pale inside was taken for background.
hard = (alpha > 128).astype(np.uint8) * 255
lines = cv2.inRange(cv2.cvtColor(rgb, cv2.COLOR_BGR2HSV), (0, 60, 60), (20, 255, 200))  # the rose-brown ink
lines |= cv2.inRange(cv2.cvtColor(rgb, cv2.COLOR_BGR2HSV), (160, 60, 60), (180, 255, 200))
outline = cv2.dilate(hard | lines, np.ones((5, 5), np.uint8))
top = np.zeros_like(hard)
top[: int(h * 0.48), :] = 255  # only the beret area, not the gaps between strands of hair
filled = fill_holes(outline) & top
alpha = np.maximum(alpha, cv2.GaussianBlur(filled, (5, 5), 0))
cv2.imwrite(str(dbg / "berry-filled.png"), filled)

# The watermark: white text in two places. Mask bright, low-saturation pixels there and inpaint.
# The text is thin and whiter than what is behind it; a wide median filter removes it and
# serves both to find it and to fill it (the beret's own white stays: it is not thin).
bg = cv2.medianBlur(rgb, 31)
hsv = cv2.cvtColor(rgb, cv2.COLOR_BGR2HSV).astype(np.int16)
hsv_bg = cv2.cvtColor(bg, cv2.COLOR_BGR2HSV).astype(np.int16)
lift = ((hsv[:, :, 2] - hsv_bg[:, :, 2]) > 4) & ((hsv[:, :, 1] < hsv_bg[:, :, 1] - 6) | (hsv[:, :, 1] < 45))
bright = (hsv[:, :, 2] > 200) & (hsv[:, :, 1] < 80)
# Bright pieces that are small (letters) count as text even where the median cannot see
# them; big white areas (the beret) never do.
count, labels, stats, _ = cv2.connectedComponentsWithStats(bright.astype(np.uint8), 8)
small = np.isin(labels, np.where(stats[:, cv2.CC_STAT_AREA] < 2500)[0]) & bright
white = (lift | small).astype(np.uint8) * 255
boxes = [(670, 232, 1075, 312), (100, 930, 545, 1010)]
wm = np.zeros_like(white)
for x0, y0, x1, y1 in boxes:
    wm[y0:y1, x0:x1] = white[y0:y1, x0:x1]
wm = cv2.morphologyEx(wm, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
wm = cv2.dilate(wm, np.ones((3, 3), np.uint8), iterations=4)
cv2.imwrite(str(dbg / "berry-watermark-mask.png"), wm)
soft = cv2.GaussianBlur(wm, (0, 0), 2)[:, :, None] / 255.0
rgb = (rgb * (1 - soft) + bg * soft).astype(np.uint8)
# The watermark also punched holes in the cut-out where it crossed the edge of the hair.
alpha = np.where(wm > 0, np.maximum(alpha, cv2.GaussianBlur(alpha, (31, 31), 0)), alpha).astype(np.uint8)
save("berry", rgb, alpha)

# ---- 汐汐 ----
rgb, alpha = load("tide")
keep = np.zeros_like(alpha)
poly = np.array(
    [
        (300, 30),
        (930, 30),
        (925, 330),
        (900, 430),
        (882, 560),
        (882, 690),
        (952, 712),
        (955, 900),
        (905, 960),
        (860, 1000),
        (640, 1050),
        (560, 1062),
        (470, 1040),
        (340, 1005),
        (262, 960),
        (275, 790),
        (330, 745),
        (362, 690),
        (362, 560),
        (335, 450),
        (295, 300),
    ],
    np.int32,
)
cv2.fillPoly(keep, [poly], 255)
keep = cv2.GaussianBlur(keep, (21, 21), 0)
alpha = (alpha.astype(np.float32) * keep / 255).astype(np.uint8)
save("tide", rgb, alpha)
