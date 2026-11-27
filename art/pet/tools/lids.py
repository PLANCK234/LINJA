"""Closed, smiling and winking eyes that keep the lashes of the pictures (owner, 2026-11-26: a lid is
not a bare arc). Runs on the head pictures layers.py wrote, before back.py:

    python lids.py <apps/web/src/assets/pet>

The open eye is painted out with the skin around it. Then the upper lashes themselves, cut out of
the picture, are laid along the line where the lid comes to rest: each column is moved, so the
strokes, the colours and the tips stay the artist's.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from models import inpaint

# Read off the head pictures (their own pixels). ``lash``: what the upper lashes are; ``edge``: their
# lower edge, where the lid ends; ``eye``: what must be gone when it is closed; ``smile`` and
# ``shut``: where that edge comes to rest; ``thin``: how much thinner the lashes look from there.
EYES = {
    "berry": [
        {
            "lash": [(136, 300), (140, 292), (152, 280), (165, 270), (180, 262), (194, 259), (205, 263), (213, 271), (216, 284),
                     (208, 286), (200, 284), (190, 287), (180, 291), (170, 299), (161, 311), (136, 311)],
            "edge": [(130, 309), (146, 309), (160, 308), (165, 302), (170, 297), (180, 289), (190, 285), (200, 283), (216, 285)],
            "eye": [(137, 314), (137, 296), (150, 278), (165, 266), (182, 258), (198, 256), (216, 266), (228, 292), (228, 322),
                    (218, 338), (202, 338), (186, 331), (170, 328), (150, 317)],
            "smile": [(130, 321), (146, 316), (164, 306), (182, 301), (200, 304), (218, 316)],
            "shut": [(130, 305), (146, 312), (164, 320), (182, 323), (200, 319), (218, 309)],
        },
        {
            "lash": [(266, 270), (272, 259), (284, 251), (300, 249), (314, 247), (330, 241), (350, 245), (364, 253), (376, 265),
                     (376, 280), (374, 296), (368, 296), (360, 287), (350, 279), (338, 272), (325, 268), (310, 266), (295, 268),
                     (284, 273), (277, 279), (268, 276)],
            "edge": [(264, 276), (277, 277), (284, 271), (295, 266), (310, 264), (325, 266), (338, 270), (350, 277), (360, 285), (376, 296)],
            "eye": [(264, 280), (266, 264), (276, 253), (290, 249), (306, 248), (320, 241), (342, 238), (364, 248), (382, 264),
                    (381, 282), (374, 299), (366, 306), (350, 309), (338, 313), (330, 324), (306, 325), (290, 308), (284, 284)],
            "smile": [(264, 311), (280, 303), (300, 292), (322, 287), (344, 291), (362, 301), (378, 311)],
            "shut": [(264, 290), (280, 299), (300, 309), (322, 313), (344, 309), (362, 299), (378, 289)],
        },
    ],
    "tide": [
        {
            "lash": [(84, 262), (92, 261), (102, 252), (103, 241), (120, 240), (136, 240), (150, 242), (154, 250), (147, 253), (138, 251),
                     (126, 254), (118, 256), (113, 262), (120, 268), (114, 270), (113, 278), (103, 271), (95, 267), (84, 268)],
            "edge": [(84, 266), (95, 268), (104, 271), (112, 271), (116, 260), (122, 256), (138, 252), (154, 250)],
            "eye": [(97, 268), (100, 252), (103, 242), (120, 239), (150, 241), (153, 248), (158, 259), (162, 272), (161, 288),
                    (153, 298), (132, 299), (122, 293), (114, 284), (104, 277)],
            "smile": [(84, 281), (96, 278), (110, 271), (126, 266), (140, 267), (156, 275)],
            "shut": [(84, 268), (96, 273), (110, 280), (126, 284), (140, 282), (156, 273)],
        },
        {
            "lash": [(231, 246), (231, 235), (240, 226), (255, 216), (275, 212), (291, 214), (304, 223), (314, 230), (329, 230), (324, 241),
                     (313, 249), (302, 259), (299, 254), (302, 246), (296, 242), (288, 238), (275, 235), (262, 234), (250, 238), (240, 236)],
            "edge": [(224, 246), (232, 239), (245, 236), (260, 235), (275, 235), (288, 238), (296, 243), (303, 250), (314, 246), (329, 234)],
            "eye": [(222, 250), (224, 234), (232, 228), (241, 223), (257, 213), (286, 212), (305, 222), (318, 229), (316, 246), (303, 260), (299, 270),
                    (301, 292), (291, 299), (262, 296), (250, 282), (246, 264), (234, 262), (224, 254)],
            "smile": [(224, 279), (236, 270), (252, 260), (270, 256), (288, 259), (304, 268), (318, 273), (330, 272)],
            "shut": [(224, 259), (236, 268), (252, 278), (270, 281), (288, 278), (304, 269), (318, 260), (330, 252)],
        },
    ],
}  # fmt: skip
SMILE_THIN, SHUT_THIN = 0.82, 0.72
SS = 4  # drawn larger, then taken down


def curve(points: list[tuple[int, int]], x: np.ndarray) -> np.ndarray:
    """A smooth line through the points."""
    px, py = (np.array(v, np.float32) for v in zip(*points, strict=True))
    dense = np.interp(np.linspace(px[0], px[-1], 400), px, py)
    dense = cv2.GaussianBlur(np.pad(dense, 40, mode="reflect", reflect_type="odd")[None], (0, 0), 11)[0][40:-40]
    return np.interp(x, np.linspace(px[0], px[-1], 400), dense)


def polygon(shape: tuple[int, int], points: list[tuple[int, int]], grow: int = 0) -> np.ndarray:
    m = np.zeros((shape[0] * SS, shape[1] * SS), np.uint8)
    cv2.fillPoly(m, [np.array(points, np.int32) * SS], 255, cv2.LINE_AA)
    if grow:
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow * SS * 2 + 1,) * 2))
    return cv2.resize(m, (shape[1], shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


def skin_over(img: np.ndarray, eye: np.ndarray) -> np.ndarray:
    """The eye painted out (LaMa), then smoothed where it is skin: a lid has no texture."""
    rgb = img[..., :3].copy()
    rgb[img[..., 3] < 8] = 255
    big = cv2.resize(rgb, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    mask = cv2.resize(eye, (big.shape[1], big.shape[0]), interpolation=cv2.INTER_LINEAR) > 0.04
    filled = inpaint(big, mask, 60)
    filled = cv2.resize(filled, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32)
    inner = cv2.GaussianBlur(cv2.erode(eye, np.ones((7, 7), np.uint8)), (0, 0), 3)[..., None]
    calm = cv2.bilateralFilter(filled, 0, 22, 7)
    filled = filled * (1 - inner) + calm * inner
    soft = np.clip(cv2.GaussianBlur(cv2.dilate(eye, np.ones((3, 3), np.uint8)), (0, 0), 0.8), 0, 1)[..., None]
    out = img.copy()
    out[..., :3] = np.clip(img[..., :3] * (1 - soft) + filled * soft, 0, 255).astype(np.uint8)
    return out


def lid(img: np.ndarray, out: np.ndarray, e: dict, target: list[tuple[int, int]], thin: float) -> np.ndarray:
    """The lashes of ``img`` laid onto ``out`` along ``target``."""
    h, w = img.shape[:2]
    lash = polygon((h, w), e["lash"], 1)
    depth = cv2.distanceTransform((lash > 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    # Only their strokes and fill, not the skin or the white of the eye caught in the outline.
    rgb = img[..., :3].astype(np.float32)
    whiteness = np.clip((rgb.min(2) - 205) / 25, 0, 1) * np.clip((5 - depth) / 3, 0, 1)
    below = np.arange(h, dtype=np.float32)[:, None] - curve(e["edge"], np.arange(w, dtype=np.float32))[None]
    lash = lash * (1 - whiteness) * np.clip(2.2 - below, 0, 1)
    xs = np.arange(w * SS, dtype=np.float32) / SS
    ys = np.arange(h * SS, dtype=np.float32) / SS
    gx, gy = np.meshgrid(xs, ys)
    src, dst = curve(e["edge"], xs), curve(target, xs)
    # Columns outside the lash keep nothing.
    x0, x1 = min(p[0] for p in e["lash"]), max(p[0] for p in e["lash"])
    sy = src[None] + (gy - dst[None]) / thin
    warped = cv2.remap(np.dstack([rgb * lash[..., None], lash * 255]), gx, sy.astype(np.float32), cv2.INTER_CUBIC, borderValue=0)
    ends = np.clip(np.minimum(xs - x0 + 1, x1 + 1 - xs) / 2, 0, 1)
    warped *= ends[None, :, None]
    warped = np.clip(cv2.resize(warped, (w, h), interpolation=cv2.INTER_AREA), 0, 255)
    a = warped[..., 3:] / 255
    res = out.copy()
    res[..., :3] = np.clip(out[..., :3] * (1 - a) + warped[..., :3], 0, 255).astype(np.uint8)
    return res


def main() -> None:
    folder = Path(sys.argv[1])
    for char, eyes in EYES.items():
        img = cv2.imread(str(folder / f"{char}-head.webp"), cv2.IMREAD_UNCHANGED)
        for name, which, key, thin in (
            ("closed", (0, 1), "shut", SHUT_THIN), ("happy", (0, 1), "smile", SMILE_THIN), ("wink", (1,), "smile", SMILE_THIN),
        ):  # fmt: skip
            out = img.copy()
            for i in which:
                out = skin_over(out, np.maximum(polygon(img.shape[:2], eyes[i]["eye"], 1), polygon(img.shape[:2], eyes[i]["lash"], 2)))
            for i in which:
                out = lid(img, out, eyes[i], eyes[i][key], thin)
            cv2.imwrite(str(folder / f"{char}-head-{name}.webp"), out, [cv2.IMWRITE_WEBP_QUALITY, 92])


if __name__ == "__main__":
    main()
