"""Sleeves that bend and hands that belong to them (owner, 2026-11-26: hands must not look deformed).
The pictures show only folded arms, so the moving arm is drawn here, in the pictures' own cloth,
line and skin: a straight sleeve the rig lays along shoulder, elbow and wrist, the opening of its
cuff behind the hand, and the hands. Run after layers.py (it replaces its hands):

    python arms.py <apps/web/src/assets/pet>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

SS = 4
# The sleeve's picture: along the arm from S0 to S1 (shoulder 0, wrist 1), across +-HALF pixels.
SLEEVE = {"w": 330, "h": 176, "s0": -0.2, "s1": 1.06, "half": 88}
HAND, WRIST = 200, (100, 176)

CLOTH = {
    "berry": {
        "ink": (186, 112, 128), "line": 7.5, "light": (255, 243, 248), "dark": (246, 214, 228), "stripe": (241, 170, 198),
        "inside": (222, 150, 178), "trim": (255, 252, 253), "trim2": (247, 219, 231),
        "skin": (255, 238, 228), "blush": (250, 190, 186), "shade": (246, 214, 204), "hand_ink": (190, 112, 122), "hand_line": 5.2,
        "width": [(-0.17, 0), (-0.14, 26), (-0.08, 41), (0.05, 50), (0.3, 50), (0.55, 47), (0.75, 52), (0.9, 62), (1.0, 68)],
    },
    "tide": {
        "ink": (70, 84, 124), "line": 4.6, "light": (252, 253, 255), "dark": (214, 222, 242), "stripe": None,
        "inside": (168, 182, 214), "trim": (244, 247, 255), "trim2": (176, 194, 236),
        "skin": (253, 236, 230), "blush": (247, 190, 190), "shade": (240, 212, 208), "hand_ink": (66, 78, 112), "hand_line": 4.0,
        "width": [(-0.17, 0), (-0.14, 24), (-0.08, 38), (0.05, 46), (0.3, 46), (0.55, 45), (0.75, 53), (0.9, 68), (1.0, 78)],
    },
}  # fmt: skip


def smooth(points, n=240):
    x, y = (np.array(v, np.float32) for v in zip(*points, strict=True))
    t = np.linspace(x[0], x[-1], n)
    v = np.interp(t, x, y)
    pad = np.pad(v, 30, mode="edge")
    out = cv2.GaussianBlur(pad[None].astype(np.float32), (0, 0), 6)[0][30:-30]
    out[:8] = v[:8]
    return t, out


def save(path: Path, rgba: np.ndarray, size: tuple[int, int]) -> None:
    """RGB with straight alpha, taken down with its alpha."""
    a = rgba[..., 3:] / 255
    small = cv2.resize(np.dstack([rgba[..., :3] * a, rgba[..., 3]]), size, interpolation=cv2.INTER_AREA)
    small[..., :3] /= np.maximum(small[..., 3:] / 255, 1e-3)
    small = np.clip(small, 0, 255).astype(np.uint8)
    cv2.imwrite(str(path), cv2.cvtColor(small, cv2.COLOR_RGBA2BGRA), [cv2.IMWRITE_WEBP_QUALITY, 92])


def over(base: np.ndarray, colour, mask: np.ndarray) -> None:
    m = mask[..., None]
    base[..., :3] = base[..., :3] * (1 - m) + np.array(colour, np.float32) * m


def sleeve(char: str) -> np.ndarray:
    c = CLOTH[char]
    w, h = SLEEVE["w"] * SS, SLEEVE["h"] * SS
    s0, s1, half = SLEEVE["s0"], SLEEVE["s1"], SLEEVE["half"]
    X = lambda s: (np.asarray(s) - s0) / (s1 - s0) * w  # noqa: E731
    Y = lambda d: (np.asarray(d) + half) / (2 * half) * h  # noqa: E731
    t, hw = smooth(c["width"])
    # The rim: gently round towards the hand, in scallops.
    d = np.linspace(-1, 1, 120)
    waves = 5 if char == "berry" else 6
    rim_s = 1.0 + 0.022 * (1 - d**2) + (0.016 if char == "berry" else 0.02) * np.abs(np.sin((d + 1) / 2 * waves * np.pi))
    rim = np.stack([X(rim_s), Y(d * hw[-1])], 1)
    top = np.stack([X(t), Y(-hw)], 1)
    low = np.stack([X(t), Y(hw)], 1)[::-1]
    outline = np.concatenate([top, rim, low]).astype(np.int32)
    shape = np.zeros((h, w), np.uint8)
    cv2.fillPoly(shape, [outline], 255, cv2.LINE_AA)
    inside = shape.astype(np.float32) / 255

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    s = xx / w * (s1 - s0) + s0
    dd = yy / h * 2 * half - half
    width = np.interp(s, t, np.maximum(hw, 8))
    u = np.clip(dd / width, -1, 1)
    img = np.zeros((h, w, 4), np.float32)
    k = np.clip(0.5 + 0.5 * u, 0, 1)[..., None] ** 1.4
    img[..., :3] = np.array(c["light"]) * (1 - k) + np.array(c["dark"]) * k
    if c["stripe"]:
        # The stripes of the sweater, along the arm, closing in towards the elbow like in the picture.
        for centre, wide in ((-0.52, 0.17), (0.14, 0.2), (0.74, 0.13)):
            band = np.exp(-(((u - centre - 0.06 * np.sin(s * 5)) / wide) ** 4))
            over(img, c["stripe"], band * 0.92)
    else:
        # Soft folds that start at the elbow and run to the cuff.
        for centre, wide, strength in ((-0.28, 0.12, 0.5), (0.22, 0.16, 0.6), (0.62, 0.1, 0.5)):
            fold = np.exp(-(((u - centre - 0.14 * (s - 0.5)) / wide) ** 2)) * np.clip((s - 0.1) / 0.7, 0, 1)
            over(img, (190, 203, 232), fold * strength)
        over(img, (255, 255, 255), np.exp(-(((u + 0.62) / 0.16) ** 2)) * 0.8)
    # A little shade under the shoulder and where the elbow folds.
    over(img, np.array(c["dark"]) * 0.93, np.exp(-(((s - 0.5) / 0.07) ** 2)) * np.clip(u, 0, 1) * 0.45)
    # The trim.
    edge = 0.9 + 0.02 * (1 - u**2)
    trim = 1 / (1 + np.exp(-(s - edge) / 0.004))
    over(img, c["trim"], trim)
    pleats = np.exp(-((np.sin((u + 1) / 2 * waves * np.pi * 1.0) / 0.22) ** 2)) * np.clip((s - edge) / 0.05, 0, 1)
    over(img, c["trim2"], pleats * trim * 0.85)
    ink = np.array(c["ink"], np.float32)
    line = c["line"] * SS * 0.5
    seam = np.exp(-(((s - edge) * (w / (s1 - s0)) / (line * 0.75)) ** 2))
    over(img, ink, seam * 0.9)
    # The outline: even for her sweater, finer and broken for the cape's cloth. Open at the shoulder,
    # where the arm goes on into the body.
    pen = np.zeros((h, w), np.uint8)
    for path in (top[int(0.12 * len(top)) :], low[: int(0.88 * len(low))], rim):
        cv2.polylines(pen, [path.astype(np.int32)], False, 255, int(round(c["line"] * SS)), cv2.LINE_AA)
    stroke = cv2.GaussianBlur(pen.astype(np.float32) / 255, (0, 0), 1.2)
    over(img, ink, np.clip(stroke, 0, 1) * 0.95)
    alpha = np.maximum(inside, stroke)
    # It grows out of the shoulder.
    alpha *= np.clip((s + 0.17) / 0.09, 0, 1)
    img[..., 3] = alpha * 255
    return img


def cuff(char: str) -> np.ndarray:
    """What one sees of the sleeve's inside round the wrist."""
    c = CLOTH[char]
    size = 160 * SS
    img = np.zeros((size, size, 4), np.float32)
    m = np.zeros((size, size), np.uint8)
    rx, ry = (64 if char == "berry" else 73) * SS, 23 * SS
    centre = (size // 2, size // 2)
    cv2.ellipse(m, centre, (rx, ry), 0, 0, 360, 255, -1, cv2.LINE_AA)
    inside = m.astype(np.float32) / 255
    yy = (np.mgrid[0:size, 0:size][0].astype(np.float32) - centre[1]) / ry
    k = np.clip(0.5 + 0.5 * yy, 0, 1)[..., None]
    img[..., :3] = np.array(c["inside"]) * (1 - 0.25 * (1 - k)) + 30 * k * 0.4
    pen = np.zeros((size, size), np.uint8)
    cv2.ellipse(pen, centre, (rx, ry), 0, 0, 360, 255, int(c["line"] * SS * 0.8), cv2.LINE_AA)
    stroke = pen.astype(np.float32) / 255
    over(img, c["ink"], stroke * 0.95)
    img[..., 3] = np.maximum(inside, stroke) * 255
    return img


# Fingers: root, direction (degrees, up is -90), length, radius at the root. ``palm``: centre, half width.
# Drawn from the first to the last; ``front``: those that lie over the palm.
HANDS = {
    "open": {"palm": ((100, 126), 33, 35), "fingers": [((125, 108), -58, 35, 10.5), ((83, 101), -108, 45, 11.5), ((112, 98), -79, 46, 11.5), ((98, 96), -93, 50, 12)],
             "front": [((76, 132), -146, 36, 12.5)]},
    "relax": {"palm": ((100, 126), 31, 35), "fingers": [((123, 107), -76, 31, 10.5), ((83, 101), -101, 40, 11.5), ((111, 98), -84, 42, 11.5), ((97, 97), -92, 45, 12)],
              "front": [((77, 130), -120, 33, 12.5)]},
    "cup": {"palm": ((100, 128), 32, 33), "fingers": [((123, 110), -70, 20, 11.5), ((81, 104), -108, 24, 12), ((111, 102), -82, 25, 12), ((96, 101), -95, 27, 12.5)],
            "front": [((76, 132), -100, 30, 12.5)]},
    "side": {"palm": ((100, 128), 21, 34), "fingers": [((108, 104), -80, 42, 11), ((100, 101), -90, 48, 12)], "front": [((88, 126), -104, 38, 11.5)]},
    "fist": {"palm": ((100, 128), 33, 34), "fingers": [], "front": [((126, 112), -90, 10, 12), ((111, 106), -90, 11, 12.5), ((95, 105), -90, 11, 12.5), ((79, 110), -90, 10, 12.5), ((76, 134), -22, 34, 12)]},
    "peace": {"palm": ((100, 128), 32, 34), "fingers": [((88, 102), -104, 54, 12), ((108, 101), -76, 54, 12)], "front": [((127, 116), -90, 8, 12), ((115, 112), -90, 9, 12), ((76, 128), -18, 34, 12)]},
    "point": {"palm": ((100, 128), 32, 34), "fingers": [((82, 104), -93, 58, 12.5)], "front": [((127, 115), -90, 9, 12), ((113, 109), -90, 10, 12.5), ((98, 108), -90, 10, 12.5), ((76, 131), -16, 32, 12)]},
    "thumb": {"palm": ((100, 128), 33, 34), "fingers": [((84, 106), -97, 48, 14)], "front": [((127, 116), -90, 8, 12), ((113, 110), -90, 10, 12.5), ((98, 112), -90, 10, 12.5)]},
    "heart": {"palm": ((100, 128), 32, 35), "fingers": [((108, 106), -112, 46, 12)], "front": [((84, 112), -58, 44, 12.5), ((128, 116), -90, 8, 12), ((116, 112), -90, 8, 12)]},
}  # fmt: skip


def hand(char: str, name: str) -> np.ndarray:
    c, spec = CLOTH[char], HANDS[name]
    size = HAND * SS
    line = c["hand_line"]

    def blank() -> np.ndarray:
        return np.zeros((size, size), np.uint8)

    def finger(f, grow: float = 0.0) -> np.ndarray:
        (x, y), ang, n, r = f
        e = (x + n * np.cos(np.radians(ang)), y + n * np.sin(np.radians(ang)))
        m = blank()
        # Slimmer towards the tip, and round.
        steps = 24
        for i in range(steps + 1):
            q = i / steps
            rr = r * (1 - 0.2 * q) + grow
            cv2.circle(m, (round((x + (e[0] - x) * q) * SS), round((y + (e[1] - y) * q) * SS)), round(rr * SS), 255, -1, cv2.LINE_AA)
        return m

    def palm(grow: float = 0.0) -> np.ndarray:
        (px, py), hw, hh = spec["palm"]
        m = blank()
        cv2.ellipse(m, (px * SS, py * SS), (round((hw + grow) * SS), round((hh + grow) * SS)), 0, 0, 360, 255, -1, cv2.LINE_AA)
        wrist = round((min(hw, 20) + grow) * SS)
        cv2.rectangle(m, (px * SS - wrist, py * SS), (px * SS + wrist, (HAND + 4) * SS), 255, -1)
        # From the palm into the wrist without a corner.
        pts = np.array([[px - hw * 0.97 - grow, py + 8], [px + hw * 0.97 + grow, py + 8], [px + min(hw, 20) + grow, py + 46], [px - min(hw, 20) - grow, py + 46]]) * SS
        cv2.fillPoly(m, [pts.astype(np.int32)], 255, cv2.LINE_AA)
        return m

    img = np.zeros((size, size, 4), np.float32)
    img[..., :3] = c["hand_ink"]
    alpha = np.zeros((size, size), np.float32)

    def lay(mask: np.ndarray, colour, strength: float = 1.0) -> None:
        nonlocal alpha
        m = mask.astype(np.float32) / 255 * strength
        over(img, colour, m)
        alpha = np.maximum(alpha, m)

    parts = spec["fingers"]
    for f in parts:
        lay(finger(f, line), c["hand_ink"])
    lay(palm(line), c["hand_ink"])
    for f in parts:
        lay(finger(f, line * 0.55), c["hand_ink"])
        lay(finger(f), c["skin"])
    lay(palm(), c["skin"])
    # The gaps between the fingers go a little way into the palm, finer and finer.
    for f in spec["front"]:
        lay(finger(f, line * (0.85 if name in ("fist", "peace", "point", "thumb", "heart") else 1.0)), c["hand_ink"], 1.0)
        lay(finger(f), c["skin"])
    if name in ("open", "relax", "cup", "side"):
        # The thumb grows out of the palm: no line across its root.
        (x, y), _a, _n, r = spec["front"][0]
        root = blank()
        cv2.circle(root, (round((x + 10) * SS), round((y + 4) * SS)), round((r + 5) * SS), 255, -1, cv2.LINE_AA)
        inside = cv2.min(root, palm(-2))
        lay(cv2.GaussianBlur(inside, (0, 0), SS * 0.8), c["skin"])
        crease = blank()
        cv2.ellipse(crease, (round((x + 17) * SS), round((y - 2) * SS)), (13 * SS, 19 * SS), 0, 25, 95, 255, round(2.2 * SS), cv2.LINE_AA)
        lay(cv2.min(crease, palm(-4)), c["hand_ink"], 0.45)
    # Warm finger tips, a shade at the wrist, light at the top left.
    skin = np.all(np.abs(img[..., :3] - np.array(c["skin"])) < 14, axis=2).astype(np.float32)
    tips = np.zeros((size, size), np.float32)
    for (x, y), ang, n, r in [*parts, *spec["front"]]:
        cv2.circle(tips, (round((x + n * np.cos(np.radians(ang))) * SS), round((y + n * np.sin(np.radians(ang))) * SS)), round(r * SS), 1.0, -1)
    tips = cv2.GaussianBlur(tips, (0, 0), 5 * SS)
    over(img, c["blush"], np.clip(tips, 0, 1) * 0.42 * skin)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32) / SS
    over(img, c["shade"], np.clip((yy - 138) / 34, 0, 1) * 0.6 * skin)
    over(img, c["shade"], np.clip((xx - 112) / 26, 0, 1) * np.clip((yy - 100) / 30, 0, 1) * 0.35 * skin)
    img[..., 3] = alpha * 255
    return img


def main() -> None:
    out = Path(sys.argv[1])
    rig = json.loads((out / "rig.json").read_text("utf-8"))
    for char in CLOTH:
        save(out / f"{char}-sleeve.webp", sleeve(char), (SLEEVE["w"], SLEEVE["h"]))
        save(out / f"{char}-cuff.webp", cuff(char), (160, 160))
        for name in HANDS:
            save(out / f"{char}-hand-{name}.webp", hand(char, name), (HAND, HAND))
        rig[char]["hand"] = {"size": HAND, "wrist": list(WRIST), "shapes": list(HANDS)}
        rig[char]["sleeve"] = SLEEVE
    (out / "rig.json").write_text(json.dumps(rig, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
