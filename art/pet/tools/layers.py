"""Split each cleaned picture into a body layer and a head layer (2.5D), and make the head's
expressions: eyes closed (blink, sleep) and happy (eyes as arcs). Output: WebP for the app."""

import sys
from pathlib import Path

import cv2
import numpy as np

work = Path(sys.argv[1])
dest = Path(sys.argv[2])
dest.mkdir(parents=True, exist_ok=True)
HEIGHT = 720  # the pet shows at 212 px; this keeps it sharp up to 3x screens

# Measured on the cleaned pictures (pixels): where the head ends, the eyes, the ink colour.
SPEC = {
    "berry": {
        "neck": 705,
        "eyes": [((416, 650), (46, 44)), ((612, 642), (60, 52))],
        "ink": (122, 104, 178),  # BGR, rose-brown
        "lash": 7,
    },
    "tide": {
        "neck": 548,
        "eyes": [((236, 436), (44, 36)), ((402, 421), (54, 46))],
        "ink": (92, 62, 44),  # BGR, navy
        "lash": 6,
    },
}


def ramp(h: int, w: int, top: int, bottom: int) -> np.ndarray:
    """1 above `top`, 0 below `bottom`, smooth between."""
    y = np.arange(h, dtype=np.float32)[:, None]
    t = np.clip((y - top) / max(bottom - top, 1), 0, 1)
    return np.repeat(1 - (t * t * (3 - 2 * t)), w, axis=1)


def write(img: np.ndarray, path: Path) -> None:
    scale = HEIGHT / img.shape[0]
    small = cv2.resize(img, (round(img.shape[1] * scale), HEIGHT), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(path), small, [cv2.IMWRITE_WEBP_QUALITY, 90])
    print(path.name, small.shape[1], small.shape[0], path.stat().st_size // 1024, "KB")


def closed_eyes(rgba: np.ndarray, spec: dict, happy: bool) -> np.ndarray:
    """Cover each eye with the skin just below it (soft edge), then draw the closed lid."""
    out = rgba.copy()
    rgb = out[:, :, :3].astype(np.float32)
    samples = []
    for (cx, cy), (rx, ry) in spec["eyes"]:
        sy = cy + int(ry * 1.25)
        patch = rgb[sy - 6 : sy + 6, cx - rx // 2 : cx + rx // 2].reshape(-1, 3)
        samples.append(np.median(patch[patch.sum(axis=1) > np.percentile(patch.sum(axis=1), 40)], axis=0))
    skin = max(samples, key=lambda c: float(c.sum()))  # the lighter one: the other may be blush
    for (cx, cy), (rx, ry) in spec["eyes"]:
        mask = np.zeros(rgb.shape[:2], np.float32)
        cv2.ellipse(mask, (cx, cy - ry // 8), (int(rx * 1.18), int(ry * 1.22)), 0, 0, 360, 1.0, -1)
        mask = cv2.GaussianBlur(mask, (0, 0), 5)[:, :, None]
        rgb = rgb * (1 - mask) + skin * mask
    rgb = np.ascontiguousarray(rgb.astype(np.uint8))
    for (cx, cy), (rx, _ry) in spec["eyes"]:
        if happy:  # ∩: arcs bowed upwards
            cv2.ellipse(
                rgb,
                (cx, cy + rx // 3),
                (int(rx * 0.8), int(rx * 0.55)),
                0,
                200,
                340,
                spec["ink"],
                spec["lash"],
                cv2.LINE_AA,
            )
        else:  # relaxed: arcs bowed downwards
            cv2.ellipse(
                rgb,
                (cx, cy - rx // 5),
                (int(rx * 0.8), int(rx * 0.42)),
                0,
                15,
                165,
                spec["ink"],
                spec["lash"],
                cv2.LINE_AA,
            )
    out[:, :, :3] = rgb
    return out


for name, spec in SPEC.items():
    rgba = cv2.imread(str(work / f"{name}.png"), cv2.IMREAD_UNCHANGED)
    h, w = rgba.shape[:2]
    neck = spec["neck"]
    alpha = rgba[:, :, 3].astype(np.float32)
    head = rgba.copy()
    head[:, :, 3] = (alpha * ramp(h, w, neck - 15, neck + 25)).astype(np.uint8)
    body = rgba.copy()
    # The body keeps a band under the head's soft edge, so moving the head opens no gap.
    body[:, :, 3] = (alpha * (1 - ramp(h, w, neck - 60, neck - 30))).astype(np.uint8)
    write(body, dest / f"{name}-body.webp")
    write(head, dest / f"{name}-head.webp")
    write(closed_eyes(head, spec, happy=False), dest / f"{name}-head-closed.webp")
    write(closed_eyes(head, spec, happy=True), dest / f"{name}-head-happy.webp")
    # Previews to look at.
    for kind in ("head-closed", "head-happy"):
        im = cv2.imread(str(dest / f"{name}-{kind}.webp"), cv2.IMREAD_UNCHANGED)
        a = im[:, :, 3:4] / 255.0
        cv2.imwrite(str(work / "debug" / f"{name}-{kind}.jpg"), (im[:, :, :3] * a + 120 * (1 - a)).astype(np.uint8))
    print(name, "source", w, h)
