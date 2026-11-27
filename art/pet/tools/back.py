"""The sides the pictures do not show: the back of the head, the body and the cap, for a pet that
can really turn round (DESIGN §6, 2.5D). Run once after layers.py, on its output folder (a second
run would fade the hidden edges twice):

    python back.py <apps/web/src/assets/pet>

The back of the head is painted from the hair's own colours: the same outline as the front, a
gradient, a ring of light, and strands that run from the crown to the rim. The body keeps its
cloth; what belongs only on the front is painted over. Nothing is drawn mirrored: the pet's
meshes show these from behind by themselves.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

# Per character: the crown the strands start from, the skull (centre and radii), all in the
# layer's own pixels relative to the whole picture, and three hair colours (light, mid, dark), ink.
LOOK = {
    "berry": {
        "box": (133, 286, 912, 877), "crown": (525, 300), "skull": (522, 600, 400, 330),
        "hair": ((250, 214, 222), (240, 168, 190), (222, 128, 160)), "ink": (186, 104, 124),
        "body": (470, 800, 590, 1090),
    },
    "tide": {
        "box": None, "crown": (392, 190), "skull": (392, 400, 330, 250),
        "hair": ((236, 238, 248), (205, 211, 232), (168, 178, 214)), "ink": (92, 106, 150),
    },
}  # fmt: skip


def load(path: Path) -> np.ndarray:
    return cv2.cvtColor(cv2.imread(str(path), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGBA)


def save(path: Path, img: np.ndarray) -> None:
    cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA), [cv2.IMWRITE_WEBP_QUALITY, 88])
    print(path.name, img.shape, path.stat().st_size)


def silhouette(alpha: np.ndarray) -> np.ndarray:
    """Filled, without the small holes between strands."""
    m = (alpha > 90).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    out = np.zeros_like(m)
    cv2.drawContours(out, cs, -1, 1, -1)
    # Rounded: the cut-out front has corners where another layer lies over it.
    out = cv2.morphologyEx(out, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))
    return (cv2.GaussianBlur(out.astype(np.float32), (0, 0), 6) > 0.5).astype(np.uint8)


def rounded(sil: np.ndarray) -> np.ndarray:
    """A head of hair seen from behind: inside the front's outline (it must not show round it), but
    without the corners that were cut where ribbons and clips lie over it."""
    h, w = sil.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.abs((xx - w * 0.5) / (w * 0.475)) ** 2.4 + np.abs((yy - h * 0.56) / (h * 0.55)) ** 2.4
    tips = h * (0.93 + 0.025 * np.sin(xx / w * 8 * np.pi))  # the ends of the hair
    m = ((d < 1) & (yy < tips) & (sil > 0)).astype(np.uint8)
    k = int(w * 0.2) | 1
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    m = cv2.copyMakeBorder(m[4:-4, 4:-4], 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=0)
    return (cv2.GaussianBlur(m.astype(np.float32), (0, 0), 7) > 0.5).astype(np.uint8)


def softened(img: np.ndarray, box: tuple[int, int, int, int], covered: np.ndarray) -> np.ndarray:
    """Edges that nothing shows from the front (``covered``, the whole picture: what lies over this
    layer) were cut straight. They fade, for when she turns and they come out."""
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    hidden = cv2.resize(covered[y0:y1, x0:x1], (w, h), interpolation=cv2.INTER_AREA)
    k = int(9 * w / (x1 - x0)) | 1
    hidden = cv2.erode((hidden > 0.9).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
    hidden = cv2.GaussianBlur(hidden.astype(np.float32), (0, 0), k / 2.5)
    solid = cv2.copyMakeBorder((img[..., 3] > 100).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    depth = cv2.distanceTransform(solid, cv2.DIST_L2, 5)[1:-1, 1:-1]
    t = np.clip(depth / (34 * w / (x1 - x0)), 0, 1)
    fade = t * t * (3 - 2 * t)
    out = img.copy()
    out[..., 3] = (img[..., 3] * (1 - hidden + hidden * fade)).astype(np.uint8)
    return out


def patch_holes(folder: Path, char: str, rig: dict) -> None:
    """Where nothing is painted behind a folded arm: filled (LaMa) and given to the body."""
    from models import inpaint

    h, w = rig["height"], rig["width"]
    rgb, alpha = np.full((h, w, 3), 255, np.float32), np.zeros((h, w), np.float32)
    arms = np.zeros((h, w), np.float32)
    for n in rig["order"]:
        x0, y0, x1, y1 = rig["boxes"][n]
        pic = cv2.resize(load(folder / f"{char}-{n}.webp").astype(np.float32), (x1 - x0, y1 - y0))
        a = pic[..., 3] / 255
        if n.startswith("arm"):
            arms[y0:y1, x0:x1] = np.maximum(arms[y0:y1, x0:x1], a)
            continue
        s = rgb[y0:y1, x0:x1]
        s[:] = s * (1 - a[..., None]) + pic[..., :3] * a[..., None]
        alpha[y0:y1, x0:x1] = np.maximum(alpha[y0:y1, x0:x1], a)
    hole = ((arms > 0.4) & (alpha < 0.85)).astype(np.uint8)
    # Only holes: surrounded by her. Beyond her outline there is nothing to fill.
    n, lab, stats, _c = cv2.connectedComponentsWithStats(hole)
    whole = np.zeros_like(hole)
    for i in range(1, n):
        if not 60 < stats[i, 4] < 4000:
            continue
        ring = cv2.dilate((lab == i).astype(np.uint8), np.ones((13, 13), np.uint8)) - (lab == i)
        if (alpha[ring > 0] > 0.6).mean() > 0.5:
            whole |= (lab == i).astype(np.uint8)
    if not whole.any():
        return
    grown = cv2.dilate(whole, np.ones((9, 9), np.uint8)) > 0
    bgr = inpaint(np.ascontiguousarray(rgb[..., ::-1]).astype(np.uint8), grown)
    x0, y0, x1, y1 = rig["boxes"]["body"]
    body = load(folder / f"{char}-body.webp")
    size = (body.shape[1], body.shape[0])
    # Not past the arm's own outline: with folded arms nothing of it may show.
    under = cv2.erode((arms > 0.95).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32)
    m = cv2.resize((cv2.GaussianBlur(grown.astype(np.float32), (0, 0), 2) * under)[y0:y1, x0:x1], size, interpolation=cv2.INTER_AREA)
    fill = cv2.resize(bgr[y0:y1, x0:x1, ::-1].astype(np.float32), size, interpolation=cv2.INTER_AREA)
    a0 = body[..., 3:].astype(np.float32) / 255
    a1 = m[..., None]
    out = a0 + a1 * (1 - a0)
    mixed = (body[..., :3] * a0 + fill * a1 * (1 - a0)) / np.maximum(out, 1e-3)
    save(folder / f"{char}-body.webp", np.clip(np.dstack([mixed, out * 255]), 0, 255).astype(np.uint8))


def soften_all(folder: Path, char: str, rig: dict) -> None:
    """Not under the sleeves: those go up and leave the body bare."""
    size = (rig["height"], rig["width"])
    order = [n for n in rig["order"] if not n.startswith(("arm", "mouth"))]
    masks = {}
    for n in order:
        x0, y0, x1, y1 = rig["boxes"][n]
        a = load(folder / f"{char}-{n}.webp")[..., 3].astype(np.float32) / 255
        whole = np.zeros(size, np.float32)
        whole[y0:y1, x0:x1] = cv2.resize(a, (x1 - x0, y1 - y0))[: size[0] - y0, : size[1] - x0]
        masks[n] = whole
    for i, n in enumerate(order):
        if n not in ("hairL", "hairR", "beret", "head", "body"):
            continue
        over = np.zeros(size, np.float32)
        for m in order[i + 1 :]:
            over = np.maximum(over, masks[m])
        for name in [n] if n != "head" else ["head", "head-closed", "head-happy", "head-wink"]:
            save(folder / f"{char}-{name}.webp", softened(load(folder / f"{char}-{name}.webp"), tuple(rig["boxes"][n]), over))


def strand(img: np.ndarray, pts: np.ndarray, colour: tuple[int, int, int], wide: float, strength: float) -> None:
    """A tapering line: thin at both ends."""
    layer = np.zeros(img.shape[:2], np.float32)
    n = len(pts)
    for i in range(n - 1):
        t = i / (n - 1)
        w = max(1, int(round(wide * (0.25 + 0.75 * np.sin(np.pi * min(1, t * 1.15))))))
        cv2.line(layer, tuple(map(int, pts[i])), tuple(map(int, pts[i + 1])), strength * (0.35 + 0.65 * t), w, cv2.LINE_AA)
    a = layer[..., None]
    img[:] = img * (1 - a) + np.array(colour, np.float32) * a


def head_back(char: str, head: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    look = LOOK[char]
    x0, y0, x1, y1 = box
    h, w = head.shape[:2]
    kx, ky = w / (x1 - x0), h / (y1 - y0)
    sil = rounded(silhouette(head[..., 3]))
    light, mid, dark = (np.array(c, np.float32) for c in look["hair"])
    cx, cy, rx, ry = look["skull"]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    px, py = xx / kx + x0, yy / ky + y0
    v = np.clip((py - (cy - ry)) / (2 * ry), 0, 1)
    side = np.clip(np.abs(px - cx) / rx, 0, 1)
    img = (light * (1 - v)[..., None] + mid * v[..., None]).astype(np.float32)
    shade = np.clip(0.15 + 0.75 * (v**2) * 0.6 + 0.45 * side**3, 0, 1)[..., None]
    img = img * (1 - shade * 0.55) + dark * shade * 0.55
    # The ring of light round the crown, broken up by strands.
    ring_y = cy - ry * 0.35 + 0.18 * ry * side**2
    glow = np.exp(-(((py - ring_y) / (ry * 0.10)) ** 2)) * (0.55 + 0.45 * np.sin(px * 0.11) * np.sin(px * 0.037 + 1))
    img = img * (1 - (glow * 0.6)[..., None]) + 255 * (glow * 0.6)[..., None]
    rng = np.random.default_rng(7)
    ux, uy = look["crown"]
    for i, a in enumerate(np.linspace(-1.02, 1.02, 15)):
        bend = a + rng.normal(0, 0.03)
        t = np.linspace(0.06, 1.0 - rng.uniform(0, 0.12), 40)
        ex = ux + np.sin(bend * 1.25) * rx * 1.02 * np.sin(t * np.pi / 2)
        ey = uy + (cy + ry - uy) * (1 - np.cos(t * np.pi / 2) ** 1.0) * (1 - 0.18 * abs(bend)) + 18 * np.sin(t * 5 + i)
        pts = np.stack([(ex - x0) * kx, (ey - y0) * ky], 1)
        ink = np.array(look["ink"], np.float32)
        strand(img, pts, tuple(ink), 4.2 * kx if i % 3 == 0 else 2.6 * kx, 0.8 if i % 3 == 0 else 0.42)
    # The front's own outline, where it is hair (not chin and cheeks).
    edge = cv2.dilate(sil, np.ones((3, 3), np.uint8)) - cv2.erode(sil, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(9 * kx) | 1,) * 2))
    e = cv2.GaussianBlur(edge.astype(np.float32), (0, 0), 1.1)[..., None] * 0.9
    img = img * (1 - e) + np.array(look["ink"], np.float32) * e
    alpha = cv2.GaussianBlur(sil.astype(np.float32), (0, 0), 1.0)
    return np.dstack([np.clip(img, 0, 255), alpha * 255]).astype(np.uint8)


def painted_over(img: np.ndarray, box: tuple[float, float, float, float], radius: int = 9) -> np.ndarray:
    """What only the front has, filled in from around it."""
    x0, y0, x1, y1 = (int(v) for v in box)
    m = np.zeros(img.shape[:2], np.uint8)
    cv2.ellipse(m, ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 255, -1)
    m[img[..., 3] < 200] = 0
    rgb = cv2.inpaint(img[..., :3].copy(), m, radius, cv2.INPAINT_TELEA)
    soft = cv2.GaussianBlur(rgb, (0, 0), 3)
    a = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 6)[..., None]
    out = img.copy()
    out[..., :3] = (img[..., :3] * (1 - a) + soft * a).astype(np.uint8)
    return out


def striped(img: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray:
    """The back of the sweater: the stripes of the sleeves, straight across."""
    x0, y0, x1, y1 = box
    yy, xx = np.mgrid[0 : img.shape[0], 0 : img.shape[1]].astype(np.float32)
    inside = 1 / (1 + np.exp(-(np.minimum(np.minimum(xx - x0 + 8, x1 + 8 - xx), np.minimum(yy - y0, y1 - yy)) / 2.5)))
    wave = np.clip((np.sin((yy - y0) / (y1 - y0) * 5 * np.pi + ((xx - (x0 + x1) / 2) / (x1 - x0)) ** 2) - 0.1) * 3, 0, 1)
    cloth = np.array((253, 236, 243), np.float32) * (1 - wave[..., None]) + np.array((243, 184, 207), np.float32) * wave[..., None]
    a = (inside * (img[..., 3] > 120))[..., None]
    out = img.copy()
    out[..., :3] = (img[..., :3] * (1 - a) + cloth * a).astype(np.uint8)
    return out


def soft_top(img: np.ndarray, rows: float) -> np.ndarray:
    """Long hair starts under the head: the straight cut there must not show when she turns."""
    out = img.copy()
    t = np.clip(np.arange(img.shape[0], dtype=np.float32) / rows, 0, 1)
    out[..., 3] = (img[..., 3] * (t * t * (3 - 2 * t))[:, None]).astype(np.uint8)
    return out


def beret_back(img: np.ndarray) -> np.ndarray:
    """The beret from behind: a puffed disc in its own colours."""
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy, rx, ry = w * 0.5, h * 0.52, w * 0.485, h * 0.46
    d = np.sqrt(((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2)
    top = np.clip(((xx - cx) * -0.5 + (yy - cy) * -0.85) / ry, -1, 1) * 0.5 + 0.5
    white, blue, deep = (np.array(c, np.float32) for c in ((250, 252, 255), (190, 222, 244), (148, 196, 232)))
    img2 = white * top[..., None] + blue * (1 - top[..., None])
    rim = np.clip((d - 0.72) / 0.28, 0, 1)[..., None] ** 2
    img2 = img2 * (1 - rim * 0.5) + deep * rim * 0.5
    ink = np.array(LOOK["berry"]["ink"], np.float32)
    line = np.exp(-(((d - 0.975) / 0.012) ** 2))[..., None] * 0.85
    img2 = img2 * (1 - line) + ink * line
    for k in (-0.5, 0.0, 0.5):  # soft folds
        fold = np.exp(-((((xx - cx) / rx - k * (0.4 + 0.6 * (yy - cy) / ry)) / 0.02) ** 2)) * np.clip((yy - cy) / ry, 0, 1) * (d < 0.93)
        img2 = img2 * (1 - 0.35 * fold[..., None]) + deep * 0.35 * fold[..., None]
    alpha = np.clip((0.99 - d) * 120, 0, 1) * 255
    return np.dstack([np.clip(img2, 0, 255), alpha]).astype(np.uint8)


def main() -> None:
    import json

    folder = Path(sys.argv[1])
    rig = json.loads((folder / "rig.json").read_text("utf-8"))
    for char, look in LOOK.items():
        boxes = rig[char]["boxes"]
        patch_holes(folder, char, rig[char])
        soften_all(folder, char, rig[char])
        for name in ("hairL", "hairR"):
            hair = load(folder / f"{char}-{name}.webp")
            b = boxes[name]
            save(folder / f"{char}-{name}.webp", soft_top(hair, (120 if char == "berry" else 60) * hair.shape[0] / (b[3] - b[1])))
        if char == "berry":
            save(folder / "berry-beret-back.webp", beret_back(load(folder / "berry-beret.webp")))
        save(folder / f"{char}-head-back.webp", head_back(char, load(folder / f"{char}-head.webp"), tuple(boxes["head"])))
        if char == "berry":  # 汐汐's cape is the same from behind
            body = load(folder / "berry-body.webp")
            x0, y0, x1, _ = boxes["body"]
            k = body.shape[1] / (x1 - x0)
            bx = look["body"]
            save(folder / "berry-body-back.webp", striped(body, ((bx[0] - x0) * k, (bx[1] - y0) * k, (bx[2] - x0) * k, (1010 - y0) * k)))
    hat = load(folder / "tide-hat.webp")
    x0, y0, x1, _ = rig["tide"]["boxes"]["hat"]
    k = hat.shape[1] / (x1 - x0)
    save(folder / "tide-hat-back.webp", painted_over(hat, ((272 - x0) * k, (102 - y0) * k, (378 - x0) * k, (212 - y0) * k)))


if __name__ == "__main__":
    main()
