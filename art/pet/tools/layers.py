"""Take the cleaned pictures apart into the puppet's layers (hair, hat, bows, clips, body, legs, arms, head) with
Segment Anything, paint in what is hidden behind the arms and the chin with LaMa, give the arms
hands in several shapes, and write the layers for the app as WebP plus ``rig.json`` (their boxes).

    layers.py <art/pet> <work> <out>      after clean.py <art/pet> <work>

Coordinates were read off the pictures; they only fit these two."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from models import Sam, inpaint

A, W, OUT = (Path(p) for p in sys.argv[1:4])
HEIGHT = 900  # the pet shows at about 212 px; this keeps it sharp on 3x screens

# Eyes on the layer canvas, the ink of the closed lids (BGR), and the line's width.
EYES = {
    "berry": ([((416, 720), (46, 44)), ((612, 712), (60, 52))], (122, 104, 178), 7),
    "tide": ([((276, 454), (44, 36)), ((442, 439), (54, 46))], (92, 62, 44), 6),
}


def K(n):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))


def dil(m, n):
    return cv2.dilate(m.astype(np.uint8), K(n)) > 0


def ero(m, n):
    return cv2.erode(m.astype(np.uint8), K(n)) > 0


def poly(shape, pts):
    m = np.zeros(shape, np.uint8)
    cv2.fillPoly(m, [np.array(pts, np.int32)], 1)
    return m > 0


def biggest(m, keep=1):
    _n, lab, st, _c = cv2.connectedComponentsWithStats(m.astype(np.uint8))
    order = np.argsort(-st[1:, 4])[:keep] + 1
    return np.isin(lab, order)


def fill(m):
    h, w = m.shape
    p = cv2.copyMakeBorder(m.astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT)
    f = np.zeros((h + 4, w + 4), np.uint8)
    cv2.floodFill(p, f, (0, 0), 2)
    return (p != 2)[1:-1, 1:-1]


def assign(sil, seeds):
    """Every pixel of the figure to its nearest part, so nothing is lost between masks."""
    names = list(seeds)
    d = np.stack([cv2.distanceTransform((~seeds[n]).astype(np.uint8), cv2.DIST_L2, 5) for n in names])
    a = d.argmin(0)
    return {n: (a == i) & sil for i, n in enumerate(names)}


def soft(m, sig=1.1):
    return cv2.GaussianBlur(m.astype(np.float32), (0, 0), sig)


def rgba(img, alpha):
    return np.dstack([img, np.clip(alpha * 255, 0, 255).astype(np.uint8)])


def closed_eyes(rgba_, spec, happy, which=(0, 1)):
    """Cover each eye with the skin just below it (soft edge), then draw the closed lid."""
    eyes, ink, lash = spec
    out = rgba_.copy()
    rgb = out[:, :, :3].astype(np.float32)
    # The skin between the eyes and a little below: under the eyes it is blush.
    mx = (eyes[0][0][0] + eyes[1][0][0]) // 2
    my = (eyes[0][0][1] + eyes[1][0][1]) // 2 + 34
    patch = rgb[my - 14 : my + 14, mx - 22 : mx + 22].reshape(-1, 3)
    skin = np.median(patch[patch.sum(axis=1) >= np.percentile(patch.sum(axis=1), 50)], axis=0)
    shut = [e for i, e in enumerate(eyes) if i in which]
    for (cx, cy), (rx, ry) in shut:
        mask = np.zeros(rgb.shape[:2], np.float32)
        cv2.ellipse(mask, (cx, cy - ry // 8), (int(rx * 1.18), int(ry * 1.22)), 0, 0, 360, 1.0, -1)
        mask = cv2.GaussianBlur(mask, (0, 0), 5)[:, :, None]
        rgb = rgb * (1 - mask) + skin * mask
    rgb = np.ascontiguousarray(rgb.astype(np.uint8))
    for (cx, cy), (rx, _ry) in shut:
        if happy:  # arcs bowed upwards
            cv2.ellipse(rgb, (cx, cy + rx // 3), (int(rx * 0.8), int(rx * 0.55)), 0, 200, 340, ink, lash, cv2.LINE_AA)
        else:  # relaxed: arcs bowed downwards
            cv2.ellipse(rgb, (cx, cy - rx // 5), (int(rx * 0.8), int(rx * 0.42)), 0, 15, 165, ink, lash, cv2.LINE_AA)
    out[:, :, :3] = rgb
    return out


def dump(char, layers, names):
    """Each layer cropped to what it shows, with its box on the common canvas."""
    layers = dict(layers)
    layers["head-closed"] = closed_eyes(layers["head"], EYES[char], False)
    layers["head-happy"] = closed_eyes(layers["head"], EYES[char], True)
    layers["head-wink"] = closed_eyes(layers["head"], EYES[char], True, (1,))
    h, w = layers["head"].shape[:2]
    k = HEIGHT / h
    boxes = {}
    for n in [*names, "head-closed", "head-happy", "head-wink"]:
        lay = layers[n]
        ys, xs = np.where(layers[n.split("-")[0]][:, :, 3] > 4)
        x0, x1 = max(xs.min() - 4, 0), min(xs.max() + 5, w)
        y0, y1 = max(ys.min() - 4, 0), min(ys.max() + 5, h)
        crop = lay[y0:y1, x0:x1].astype(np.float32)
        # Averaged with their alpha, or the hidden colours bleed into the edges.
        crop[:, :, :3] *= crop[:, :, 3:4] / 255
        small = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        small[:, :, :3] /= np.maximum(small[:, :, 3:4] / 255, 1e-3)
        small = np.clip(small, 0, 255).astype(np.uint8)
        cv2.imwrite(str(OUT / f"{char}-{n}.webp"), small, [cv2.IMWRITE_WEBP_QUALITY, 88])
        boxes[n] = [int(x0), int(y0), int(x1), int(y1)]
    rgb, alpha = np.zeros((h, w, 3), np.float32), np.zeros((h, w, 1), np.float32)
    for n in names:
        a = layers[n][:, :, 3:4] / 255.0
        rgb = rgb * (1 - a) + layers[n][:, :, :3] * a
        alpha = alpha * (1 - a) + a
    whole = np.dstack([np.where(alpha > 0.01, rgb / np.maximum(alpha, 0.01), 255), alpha * 255])
    cv2.imwrite(str(A / f"{char}.png"), np.clip(whole, 0, 255).astype(np.uint8))
    RIG[char] = {"width": w, "height": h, "order": names, "boxes": boxes}


RIG: dict = {}

HAND, WRIST = 200, (100, 172)  # the hand pictures: square, wrist at the bottom


def hands(char, ink, skin, line):
    """The hands, drawn in the picture's own line and skin: the source hides them in sleeves.
    Each finger is a rounded stroke, inked and filled before the next one."""
    shapes = {
        "open": [((70, 108), -112, 46, 11), ((128, 108), -62, 44, 11), ((88, 98), -98, 56, 11.5), ((111, 98), -80, 56, 11.5),
                 ((66, 132), -152, 42, 12)],
        "fist": [((74, 112), -90, 8, 13), ((91, 106), -90, 8, 13), ((109, 106), -90, 8, 13), ((126, 112), -90, 8, 13)],
        "peace": [((88, 100), -104, 62, 12), ((112, 100), -76, 62, 12), ((126, 116), -90, 6, 13), ((72, 118), -20, 34, 12)],
        "point": [((76, 104), -94, 66, 12.5), ((98, 108), -90, 6, 13), ((114, 111), -90, 6, 13), ((129, 117), -90, 6, 13),
                  ((76, 128), -14, 30, 12)],
        "thumb": [((82, 102), -98, 48, 14), ((112, 106), -90, 6, 13), ((128, 114), -90, 6, 13)],
        "heart": [((112, 104), -112, 48, 12), ((84, 108), -58, 46, 12)],
    }  # fmt: skip
    ss = 4
    size = HAND * ss

    def stroke(a_, b_, r, color):
        pa, pb = ((round(q[0] * ss), round(q[1] * ss)) for q in (a_, b_))
        cv2.line(out, pa, pb, color, max(1, round(2 * r * ss)))
        for q in (pa, pb):
            cv2.circle(out, q, round(r * ss), color, -1)

    for name, fingers in shapes.items():
        out = np.zeros((size, size, 4), np.uint8)
        inked, filled = (*ink, 255), (*skin, 255)
        parts = [(q, (q[0] + n * np.cos(np.radians(ang)), q[1] + n * np.sin(np.radians(ang))), r) for q, ang, n, r in fingers]
        stroke((100, 124), (100, 184), 21 + line, inked)
        for q, e, r in parts:
            stroke(q, e, r + line, inked)
        cv2.circle(out, (100 * ss, 124 * ss), round((37 + line) * ss), inked, -1)
        stroke((100, 124), (100, 184), 21, filled)
        cv2.circle(out, (100 * ss, 124 * ss), 37 * ss, filled, -1)
        for q, e, r in parts:
            stroke(q, e, r + line * 0.55, inked)
            stroke(q, e, r, filled)
        # The palm closes over the roots of the fingers; folded ones stay on top of it.
        if name in ("open", "heart"):
            cv2.circle(out, (100 * ss, 126 * ss), 33 * ss, filled, -1)
        tip = np.zeros((size, size), np.float32)
        for _q, e, r in parts:
            cv2.circle(tip, (round(e[0] * ss), round(e[1] * ss)), round(r * ss), 0.3, -1)
        tip = cv2.GaussianBlur(tip, (0, 0), 4 * ss) * np.all(out[:, :, :3] == np.array(skin), axis=2)
        pic = out.astype(np.float32)
        pic[:, :, :3] = pic[:, :, :3] * (1 - tip[:, :, None]) + np.array((190, 190, 250)) * tip[:, :, None]
        al = pic[:, :, 3:4] / 255
        small = cv2.resize(np.dstack([pic[:, :, :3] * al, pic[:, :, 3]]), (HAND, HAND), interpolation=cv2.INTER_AREA)
        small[:, :, :3] /= np.maximum(small[:, :, 3:4] / 255, 1e-3)
        cv2.imwrite(str(OUT / f"{char}-hand-{name}.webp"), np.clip(small, 0, 255).astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 90])
    RIG[char]["hand"] = {"size": HAND, "wrist": list(WRIST), "shapes": list(shapes)}


def crop_sam(img, box):
    """SAM on an enlarged part of the picture: finer edges than on the whole."""
    x0, y0, x1, y1 = box
    sam = Sam(img[y0:y1, x0:x1])

    def mask(pos, neg=(), b=None):
        m = sam.mask(
            [(x - x0, y - y0) for x, y in pos],
            [(x - x0, y - y0) for x, y in neg],
            None if b is None else (b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0),
        )
        full = np.zeros(img.shape[:2], bool)
        full[y0:y1, x0:x1] = m
        return full

    return mask


def berry_fine():
    """The small parts: bow, heart clips, ice creams, legs, mouth."""
    img = cv2.imread(str(W / "b-clean1.png"))[26 : 26 + 1233, 102 : 102 + 1114]
    al = cv2.imread(str(A / "berry-mask.png"), 0)[:, :, None] / 255.0
    img = (img * al + 255 * (1 - al)).astype(np.uint8)
    top = crop_sam(img, (90, 0, 1010, 600))
    low = crop_sam(img, (300, 690, 800, 1233))
    face = crop_sam(img, (260, 480, 760, 780))
    return {
        "iceL": top([(350, 100), (340, 150), (390, 60)], [(280, 250), (540, 60), (250, 200)], (285, 5, 430, 230)),
        "iceR": top([(540, 40), (490, 90), (600, 30)], [(560, 170), (640, 120), (390, 60)], (455, 5, 640, 130)),
        "bowL": top([(280, 220), (230, 260), (330, 260), (190, 200)], [(430, 250), (350, 80), (250, 400), (340, 340)], (145, 135, 420, 345)),
        "bowR": top([(560, 170), (640, 110), (520, 230), (600, 200)], [(432, 250), (530, 50), (800, 150), (600, 330)], (445, 45, 690, 290)),
        "knot": top([(432, 245), (432, 230)], [(350, 250), (520, 230)], (395, 205, 470, 290)),
        "clipL": top([(200, 440), (190, 510), (150, 470)], [(320, 450), (150, 350)], (105, 405, 285, 590)),
        "clipR": top([(780, 420), (840, 420), (760, 460)], [(650, 450), (920, 400)], (690, 350, 878, 522)),
        "mouth": face([(497, 697)], [(497, 650)], (478, 686, 518, 706)),
        "skirt": low([(530, 1000), (450, 980), (630, 990)], [(530, 850), (450, 1060)], (380, 900, 690, 1035)),
        "legL": low([(440, 1080), (440, 1050), (420, 1160)], [(580, 1100), (520, 1000)], (362, 1028, 497, 1218)),
        "legR": low([(560, 1090), (580, 1165), (600, 1120)], [(440, 1100), (520, 1000), (720, 1100)], (488, 1030, 672, 1230)),
    }  # fmt: skip


def berry_parts():
    img = cv2.imread(str(W / "b-clean1.png"))[26 : 26 + 1233, 102 : 102 + 1114]
    al = cv2.imread(str(A / "berry-mask.png"), 0)[:, :, None] / 255.0
    S = Sam((img * al + 255 * (1 - al)).astype(np.uint8))
    return {
        "face": S.mask([(500,640),(420,700),(560,690)],[(500,400),(500,830)]),
        "sleeveR": S.mask([(640,800),(630,880),(680,850)],[(540,830),(760,850),(500,900)],(575,725,715,925)),
        "sleeveL": S.mask([(370,850),(380,900),(360,810)],[(460,830),(250,900),(500,900)],(320,750,460,935)),
        "skirt": S.mask([(530,1000),(450,980),(630,990)],[(530,850),(450,1060)],(380,900,690,1035)),
        "shoeL": S.mask([(420,1160)],[(580,1160)],(360,1110,490,1220)),
        "shoeR": S.mask([(580,1165)],[(420,1160)],(490,1130,665,1230)),
        "hairL": S.mask([(150,900),(300,850),(150,1050),(270,1100),(60,960)],[(400,850),(200,650),(430,1000)],(0,790,400,1215)),
        "hairR": S.mask([(800,850),(850,1000),(760,1050),(900,1080)],[(640,800),(640,1000),(850,600)],(680,700,1114,1200)),
        "hat": S.mask([(830,200),(900,400),(560,150),(250,230),(350,100)],[(500,450),(500,650)]),
        "head": S.mask([(500,400),(500,640),(250,600),(800,600),(850,250),(250,220)],[(530,830),(250,900),(800,900)],(100,0,1010,800)),
    }  # fmt: skip


def tide_parts(src):
    S = Sam(src)

    def P(pts):
        return [(x + 250, y + 48) for x, y in pts]

    def Bx(b):
        return (b[0] + 250, b[1] + 48, b[2] + 250, b[3] + 48)

    return {
        "all": S.mask(P([(350,100),(350,300),(500,480),(330,480),(340,600),(200,780),(450,800),(240,600),(550,720),(350,980),(100,920),(600,950)]),P([(30,30),(700,60),(20,450),(700,500),(350,1080),(690,900)]),Bx((-20,-5,725,1015))),
        "hat": S.mask(P([(350,90),(150,180),(600,170),(350,160)]),P([(350,300),(30,30)]),Bx((45,0,670,285))),
        "face": S.mask(P([(330,470),(280,480),(400,490)]),P([(340,600),(330,300)])),
        "sleeveL": S.mask(P([(230,600),(250,560),(220,650)]),P([(340,620),(150,600),(250,750)]),Bx((165,490,305,700))),
        "sleeveR": S.mask(P([(550,720),(480,680),(600,700),(580,790)]),P([(430,780),(350,620),(680,900)]),Bx((385,590,690,840))),
        "skirt": S.mask(P([(200,780),(450,800),(150,830),(560,860),(330,880)]),P([(550,720),(330,630),(340,980)]),Bx((30,640,680,965))),
        "boot": S.mask(P([(345,970)]),P([(200,950),(345,880)]),Bx((300,915,400,1015))),
        "hairback": S.mask(P([(130,640),(120,560),(590,580)]),P([(230,600),(340,600)])),
        "head": S.mask(P([(350,100),(350,300),(330,470),(560,450),(130,420),(600,300)]),P([(340,620),(240,620),(550,720),(30,30)]),Bx((40,-5,680,600))),
    }  # fmt: skip


def berry():
    img = cv2.imread(str(W / "b-clean1.png"))[26 : 26 + 1233, 102 : 102 + 1114]
    old = cv2.imread(str(A / "berry-mask.png"), 0)
    img = cv2.edgePreservingFilter(img, flags=1, sigma_s=5, sigma_r=0.10)
    h, w = old.shape
    sh = (h, w)
    sil = old > 110
    thick = cv2.morphologyEx(sil.astype(np.uint8), cv2.MORPH_OPEN, K(25)) > 0
    sil &= dil(thick, 17)  # stray thin lines go
    sil &= ~poly(sh, [(905, 585), (1114, 560), (1114, 720), (905, 690)]) | dil(thick, 5)
    sil = biggest(sil)
    M = berry_parts()
    chin = poly(
        sh,
        [(0, 0), (1114, 0), (1114, 690), (905, 692), (872, 716), (832, 750), (800, 716), (745, 704), (700, 702),
         (645, 716), (600, 716), (560, 716), (522, 746), (470, 748), (430, 742), (392, 738), (366, 748), (345, 792),
         (268, 802), (190, 778), (140, 770), (0, 770)],
    )  # fmt: skip
    seeds = {
        "head": (fill(M["head"] | M["hat"] | M["face"]) & chin) | (chin & ero(chin, 9) & sil),
        "armL": M["sleeveL"],
        "armR": M["sleeveR"],
        "hairL": fill(M["hairL"]) & ~chin,
        "hairR": fill(M["hairR"]) & ~chin,
        "body": M["skirt"] | M["shoeL"] | M["shoeR"]
        | poly(sh, [(460, 760), (530, 760), (565, 900), (470, 900)])
        | poly(sh, [(400, 1035), (662, 1035), (662, 1200), (380, 1200)]),
    }  # fmt: skip
    P = assign(sil, seeds)
    P["armL"] = dil(M["sleeveL"], 13) & sil & ~P["head"]
    P["armR"] = dil(M["sleeveR"], 13) & sil & ~P["head"]
    arms = P["armL"] | P["armR"]
    under = inpaint(img, dil(arms, 27) & sil & ~P["head"], 90)  # what is behind the sleeves
    ink = (128, 122, 186)
    for pts, edge in (
        ([(540, 735), (606, 735), (618, 830), (606, 925), (560, 915)], [(604, 735), (618, 830), (604, 925)]),
        ([(404, 770), (470, 770), (480, 925), (440, 935), (412, 860)], [(402, 772), (414, 860), (442, 935)]),
    ):  # the jacket's sides, plain, so a raised sleeve shows a body behind it
        side = poly(sh, pts) & dil(arms, 27)
        under[side] = (248, 238, 252)
        for x in (pts[0][0] + 14, pts[0][0] + 44):
            cv2.line(under, (x, 760), (x + 6, 900), (214, 178, 240), 9, cv2.LINE_AA)
        cv2.polylines(under, [np.array(edge, np.int32)], False, ink, 9, cv2.LINE_AA)
    headzone = P["head"] & poly(sh, [(150, 600), (900, 600), (900, 830), (150, 830)])
    under2 = inpaint(under, dil(headzone, 11) & (sil | dil(P["head"], 3)), 60)  # hair and collar behind the chin
    Q = assign(
        sil & ~P["head"],
        {"hairL": P["hairL"], "hairR": P["hairR"], "body": P["body"] | poly(sh, [(400, 760), (660, 740), (660, 900), (400, 900)])},
    )
    inner = ero(sil, 31)
    lay = {}
    hl = Q["hairL"] | (inner & poly(sh, [(175, 560), (400, 560), (400, 830), (175, 800)]))
    hr = Q["hairR"] | (inner & poly(sh, [(640, 560), (880, 560), (880, 760), (640, 800)]))
    bd = Q["body"] | poly(sh, [(405, 640), (640, 640), (690, 760), (660, 820), (400, 820), (368, 770)])
    bd &= ~(poly(sh, [(622, 765), (760, 700), (760, 925), (612, 925)]) | poly(sh, [(300, 780), (398, 780), (408, 860), (438, 940), (300, 960)]))
    hr |= poly(sh, [(600, 740), (720, 740), (720, 940), (600, 930)]) & sil
    hl |= poly(sh, [(330, 780), (430, 780), (450, 950), (330, 960)]) & sil
    lay["hairL"] = rgba(under2, soft(fill(dil(hl, 3) & (sil | hl))))
    lay["hairR"] = rgba(under2, soft(fill(dil(hr, 3) & (sil | hr))))
    lay["body"] = rgba(under2, soft(bd))
    skin = (226, 238, 253)
    for n in ("armL", "armR"):
        lay[n] = rgba(img, soft(P[n]))

    F = berry_fine()
    bows = {"bowL": dil(fill(F["bowL"]), 17), "bowR": dil(fill(F["bowR"]), 17), "knot": dil(fill(F["knot"]), 15)}
    for n in ("bowL", "bowR"):  # the loops of the knot cut notches into the wings
        bows[n] = cv2.morphologyEx(bows[n].astype(np.uint8), cv2.MORPH_CLOSE, K(71)) > 0
    bows["knot"] &= poly(sh, [(392, 195), (472, 195), (472, 300), (392, 300)])
    bows["bowL"] &= ~poly(sh, [(395, 130), (500, 130), (500, 330), (408, 330)]) & ~poly(sh, [(300, 0), (430, 0), (430, 190), (300, 150)])
    bows["bowR"] &= ~poly(sh, [(380, 130), (446, 130), (446, 330), (380, 330)])
    clips = {"clipL": dil(fill(F["clipL"]), 7), "clipR": dil(fill(F["clipR"]), 7)}
    trinkets = np.logical_or.reduce([*bows.values(), *clips.values()])
    for n, m in {**bows, **clips}.items():
        lay[n] = rgba(img, soft(m & (sil | dil(m, 1))))
    # Below this line is the head with its headband, above it the beret.
    dome = poly(
        sh,
        [(905, 900), (905, 575), (890, 500), (868, 490), (878, 420), (850, 362), (805, 356), (745, 272), (690, 222),
         (600, 252), (500, 262), (430, 266), (380, 284), (300, 318), (255, 320), (215, 366), (200, 412), (172, 432),
         (168, 590), (136, 610), (130, 900)],
    )  # fmt: skip
    ring = dome & ~ero(dome, 91) & poly(sh, [(150, 180), (950, 180), (950, 480), (150, 480)])
    mouth = dil(F["mouth"], 11)
    head_img = inpaint(img, (dil(trinkets, 9) & dome) | dil(mouth, 5), 60)
    lay["head"] = rgba(head_img, soft(P["head"] & dome))
    lay["mouth"] = rgba(img, soft(mouth, 1.6))
    round_ = np.zeros(sh, np.uint8)
    cv2.ellipse(round_, (549, 380), (440, 340), 0, 0, 360, 1, -1)
    ices = dil(F["iceL"], 13) | dil(F["iceR"], 13)
    cap = ((P["head"] & ~dome) & ((round_ > 0) | ices) & ~(dil(trinkets, 3) & ~(round_ > 0))) | (ring & sil)
    cap_img = inpaint(img, (dil(trinkets, 11) | ring) & dil(cap, 9), 70)
    lay["beret"] = rgba(cap_img, soft(fill(cap)))
    # The legs by themselves, and the body without them.
    hem = dil(fill(F["skirt"]), 15)
    for n, up in (("legL", [(414, 940), (499, 940), (499, 1060), (404, 1060)]), ("legR", [(493, 940), (648, 940), (668, 1060), (493, 1060)])):
        leg = cv2.morphologyEx(dil(fill(F[n]), 11).astype(np.uint8), cv2.MORPH_CLOSE, K(35)) > 0
        leg = fill(leg & sil) & (poly(sh, [(0, 1020), (500, 1020), (500, 1300), (0, 1300)]) if n == "legL" else poly(sh, [(488, 1020), (1114, 1020), (1114, 1300), (488, 1300)]))
        pic = img.copy()
        stump = poly(sh, up) & (np.arange(h)[:, None] < 1034)
        pic[stump] = (232, 241, 252)
        (xa, _), (xb, _) = up[0], up[1]
        for x in (xa + 4, xb - 4):
            cv2.line(pic, (x, 940), (x, 1034), ink, 8, cv2.LINE_AA)
        lay[n] = rgba(pic, soft(biggest(leg | stump)))
    by = np.arange(h)[:, None] * np.ones((1, w), int)
    # Only what is really hidden at rest is painted; the rest is the picture itself.
    hidden = soft(dil(arms, 5) | dil(P["head"], 5), 2)[:, :, None]
    body_img = (img * (1 - hidden) + under2 * hidden).astype(np.uint8)
    lay["body"] = rgba(body_img, soft(biggest(bd & (hem | (by < 985)))))
    # The source cuts the ice creams off at its edge: give them their tops back.
    top = 70
    lay = {n: cv2.copyMakeBorder(v, top, 0, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255, 0)) for n, v in lay.items()}
    hd = lay["beret"].astype(np.float32)
    for (cx, rx, ry) in ((367, 41, 30), (541, 74, 46)):
        dome, line = np.zeros(hd.shape[:2], np.uint8), np.zeros(hd.shape[:2], np.uint8)
        cv2.ellipse(dome, (cx, top + 16), (rx, ry), 0, 180, 360, 255, -1, cv2.LINE_AA)
        cv2.ellipse(line, (cx, top + 16), (rx, ry), 0, 180, 360, 255, 9, cv2.LINE_AA)
        cv2.rectangle(dome, (cx - rx + 5, top + 8), (cx + rx - 5, top + 18), 255, -1)
        for mask, col in ((dome, (252, 246, 250)), (line, ink)):
            a = mask[:, :, None] / 255.0
            hd[:, :, :3] = hd[:, :, :3] * (1 - a) + np.array(col) * a
            hd[:, :, 3] = np.maximum(hd[:, :, 3], mask)
        for dx, dy, ang in ((-rx * 0.4, -ry * 0.35, 20), (rx * 0.15, -ry * 0.6, -30), (rx * 0.5, -ry * 0.2, 50)):
            c = (int(cx + dx), int(top + 14 + dy))
            cv2.ellipse(hd, c, (7, 3), ang, 0, 360, (190, 160, 235, 255), -1, cv2.LINE_AA)
    lay["beret"] = hd.astype(np.uint8)
    dump(
        "berry",
        lay,
        ["hairL", "hairR", "beret", "legL", "legR", "body", "head", "mouth", "bowL", "bowR", "knot", "clipL", "clipR", "armL", "armR"],
    )
    hands("berry", ink, skin, 8)


def tide():
    ox, oy = 210, 30
    x1, y1 = ox + 800, oy + 1110
    src = cv2.imread(str(A / "tide-source.png"))
    den = cv2.imread(str(W / "t-den.png"))
    T = tide_parts(src)
    f = np.zeros(src.shape[:2], np.float32)
    cv2.ellipse(f, (580, 490), (175, 75), 0, 0, 360, 1, -1)
    f = cv2.GaussianBlur(f, (0, 0), 14)[:, :, None]
    img = den * (1 - f) + src * f  # the face keeps every detail
    hsv = cv2.cvtColor(img.astype(np.uint8), cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.22, 0, 255)
    img = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR).astype(np.float32)
    bl = cv2.GaussianBlur(img, (0, 0), 2.2)
    img = np.clip(img + (img - bl) * 0.8, 0, 255).astype(np.uint8)

    def g(m):
        return m[oy:y1, ox:x1]

    img = img[oy:y1, ox:x1]
    T = {k: g(v) for k, v in T.items()}
    h, w = img.shape[:2]
    sh = (h, w)

    def pt(pts):
        return [(x + 250 - ox, y + 48 - oy) for x, y in pts]

    sil = fill(T["all"] | T["hat"] | T["head"] | T["skirt"] | T["boot"] | T["sleeveR"] | T["sleeveL"])
    under_poly = poly(
        sh,
        pt([(20, 830), (60, 790), (640, 790), (690, 900), (640, 940), (560, 965), (520, 955), (490, 985), (300, 985),
            (200, 975), (180, 955), (70, 920), (25, 880)]),
    )  # fmt: skip
    scallops = np.zeros(sh, np.uint8)
    for x0c, x1c, yb in ((18, 110, 922), (95, 200, 958), (190, 312, 982), (385, 470, 978), (455, 560, 968), (545, 640, 946), (610, 692, 915)):
        (a, b), (c, d) = pt([(x0c, 790), (x1c, yb)])
        cv2.ellipse(scallops, ((a + c) // 2, d - 34), ((c - a) // 2, 34), 0, 0, 180, 1, -1)
        cv2.rectangle(scallops, (a, b), (c, d - 34), 1, -1)
    scallops = (scallops > 0) & poly(sh, pt([(52, 790), (622, 790), (640, 830), (694, 900), (690, 1000), (20, 1000), (14, 890)]))
    below_hem = poly(sh, pt([(0, 780), (45, 790), (75, 880), (180, 915), (300, 925), (420, 925), (560, 905), (612, 860), (622, 790), (720, 780), (720, 1010), (0, 1010)]))
    sil = (sil & ~below_hem) | (scallops & (below_hem | sil)) | T["boot"]
    sil &= ~poly(sh, [(40, 90), (172, 118), (94, 236), (40, 270)])
    sil &= ~poly(sh, pt([(-60, 60), (50, 60), (50, 250), (-60, 250)])) & ~poly(sh, pt([(-60, 250), (58, 250), (100, 276), (100, 302), (60, 306), (-60, 340)]))
    sil = cv2.morphologyEx(sil.astype(np.uint8), cv2.MORPH_CLOSE, K(15)) > 0
    sil = cv2.morphologyEx(sil.astype(np.uint8), cv2.MORPH_OPEN, K(9)) > 0
    sil = biggest(fill(sil))
    seeds = {
        "head": fill(T["head"] | T["hat"] | T["face"]) & ~T["sleeveL"],
        "armL": T["sleeveL"],
        "armR": T["sleeveR"],
        "hairL": T["hairback"] & ~T["sleeveL"] & poly(sh, pt([(0, 400), (170, 400), (170, 760), (60, 760), (0, 920)])),
        "hairR": poly(sh, pt([(560, 560), (640, 560), (640, 660), (580, 650)])) & sil,
        "body": T["skirt"] | T["boot"] | poly(sh, pt([(300, 545), (470, 545), (400, 690), (290, 690)])) | (scallops & below_hem),
    }
    P = assign(sil, seeds)
    P["armL"] = dil(T["sleeveL"], 7) & sil
    P["armR"] = (dil(T["sleeveR"], 7) & (sil | dil(T["sleeveR"], 5)))
    P["head"] &= ~P["armL"]
    arms = P["armL"] | P["armR"]
    # Splash fragments over the underskirt: filled with its blue, then the hem gets its line.
    white = (img.min(axis=2) > 222) & scallops & below_hem & ~dil(T["skirt"], 3) & ~T["boot"]
    img = inpaint(img, dil(white, 7) & scallops, 60)
    veil = scallops & below_hem & ~dil(T["skirt"], 2) & ~dil(T["boot"], 3)
    tint = cv2.GaussianBlur(veil.astype(np.float32), (0, 0), 2)[:, :, None] * 0.45
    img = (img * (1 - tint) + np.array((246, 214, 196)) * tint).astype(np.uint8)
    cs, _ = cv2.findContours((scallops & below_hem).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    edge = np.zeros(sh, np.uint8)
    cv2.drawContours(edge, cs, -1, 255, 5, cv2.LINE_AA)
    edge[~dil(scallops, 5)] = 0
    edge[poly(sh, pt([(-20, 780), (720, 780), (640, 870), (560, 912), (300, 935), (75, 895), (30, 850)]))] = 0
    edge[dil(T["boot"], 3) | dil(T["skirt"], 2)] = 0
    e = edge[:, :, None] / 255.0
    img = (img * (1 - e) + np.array((122, 84, 62)) * e).astype(np.uint8)
    orn = np.zeros(sh, np.uint8)
    cv2.circle(orn, pt([(508, 805)])[0], 62, 1, -1)
    under = inpaint(img, dil(arms, 11) | ((orn > 0) & dil(arms, 41)), 80)
    hz = P["head"] & poly(sh, pt([(60, 430), (640, 430), (640, 640), (60, 640)]))
    under2 = inpaint(under, dil(hz, 9), 60)
    inner = ero(sil, 27)
    Q = assign(
        sil & ~P["head"],
        {
            "hairL": P["hairL"],
            "hairR": P["hairR"],
            "body": P["body"] | poly(sh, pt([(300, 545), (470, 545), (560, 700), (600, 820), (180, 820), (250, 690)])),
        },
    )
    hl = Q["hairL"] | (inner & poly(sh, pt([(110, 430), (205, 430), (285, 560), (290, 690), (110, 650)])))
    hr = Q["hairR"] | (inner & poly(sh, pt([(500, 430), (630, 400), (610, 640), (480, 640)])))
    hl = biggest(hl)
    bd = Q["body"] | poly(sh, pt([(290, 470), (440, 470), (470, 560), (480, 640), (290, 640)]))
    # Beside the dress there is only air behind the long sleeve.
    bd &= ~poly(sh, pt([(418, 640), (478, 590), (760, 560), (760, 815), (628, 815), (560, 762), (480, 716), (424, 700)]))
    bd = biggest(bd & ~poly(sh, pt([(0, 400), (284, 400), (284, 640), (250, 690), (0, 690)])) & ~poly(sh, pt([(478, 400), (800, 400), (800, 600), (478, 580)])))
    lay = {"hairL": rgba(under2, soft(hl)), "hairR": rgba(under2, soft(hr)), "body": rgba(under2, soft(bd))}
    ink, skin = (96, 70, 52), (222, 232, 250)
    for n in ("armL", "armR"):
        lay[n] = rgba(img, soft(P[n]))
    hd = P["head"] | (P["armL"] & poly(sh, pt([(190, 480), (310, 480), (310, 528), (250, 516), (190, 500)])))
    hd = biggest(hd & ~poly(sh, pt([(150, 528), (290, 531), (290, 640), (150, 640)])))
    # The cap comes off: hair is painted where it sat.
    hat = dil(fill(T["hat"]), 11) & sil
    crown = np.zeros(sh, np.uint8)
    cv2.ellipse(crown, pt([(345, 320)])[0], (262, 205), 0, 0, 360, 1, -1)
    bald = (crown > 0) & hat
    mouth = np.zeros(sh, np.uint8)
    cv2.circle(mouth, pt([(309, 492)])[0], 13, 1, -1)
    head_img = under.copy().astype(np.float32)
    yy = np.arange(h, dtype=np.float32)[:, None, None]
    y0, y1_ = pt([(0, 110)])[0][1], pt([(0, 300)])[0][1]
    tone = np.clip((yy - y0) / (y1_ - y0), 0, 1)
    silver = np.array((240, 226, 222)) * (1 - tone) + np.array((247, 240, 238)) * tone
    m = cv2.GaussianBlur(dil(hat, 9).astype(np.float32), (0, 0), 4)[:, :, None]
    head_img = head_img * (1 - m) + silver * m
    cx, cy = pt([(345, 122)])[0]
    for k, (ex, bend) in enumerate(((100, -70), (180, -46), (262, -20), (345, 4), (430, 26), (512, 50), (585, 74))):
        ex_, ey_ = pt([(ex, 300)])[0]
        pts = [
            (
                round((1 - u) ** 2 * cx + 2 * u * (1 - u) * ((cx + ex_) / 2 + bend) + u * u * ex_),
                round((1 - u) ** 2 * cy + 2 * u * (1 - u) * (cy + 30) + u * u * ey_),
            )
            for u in np.linspace(0.08, 0.96, 24)
        ]
        strand = np.zeros(sh, np.float32)
        cv2.polylines(strand, [np.array(pts, np.int32)], False, 0.55 if k % 2 else 0.3, 4 if k % 2 else 12, cv2.LINE_AA)
        strand = (cv2.GaussianBlur(strand, (0, 0), 0.8 if k % 2 else 5) * hat)[:, :, None]
        col = np.array((150, 116, 96)) if k % 2 else np.array((252, 250, 250))
        head_img = head_img * (1 - strand) + col * strand
    head_img = head_img.astype(np.uint8)
    head_img = inpaint(head_img, dil(mouth > 0, 5), 40)
    rim = np.zeros(sh, np.uint8)
    cv2.ellipse(rim, pt([(345, 320)])[0], (261, 204), 0, 180, 360, 255, 5, cv2.LINE_AA)
    rim[~dil(hat, 3)] = 0
    e = rim[:, :, None] / 255.0
    head_img = (head_img * (1 - e) + np.array((122, 84, 62)) * e).astype(np.uint8)
    lay["head"] = rgba(head_img, soft(biggest((hd & ~hat) | bald)))
    lay["mouth"] = rgba(under, soft(mouth > 0, 2.2))
    lay["hat"] = rgba(img, soft(hat))
    # The boot by itself with some leg above it, and the body without it.
    boot = biggest(dil(fill(T["boot"]), 9) & sil & poly(sh, pt([(296, 905), (404, 905), (404, 1030), (296, 1030)])))
    shaft = poly(sh, pt([(318, 850), (388, 850), (388, 945), (316, 945)]))
    boot_img = img.copy()
    tone = np.median(img[boot], axis=0)
    boot_img[shaft & ~boot] = tone
    for x in (317, 388):
        cv2.line(boot_img, pt([(x, 850)])[0], pt([(x, 935)])[0], (122, 84, 62), 5, cv2.LINE_AA)
    lay["boot"] = rgba(boot_img, soft(boot | shaft))
    lay["body"] = rgba(under2, soft(biggest(bd & ~(boot & ~dil(T["skirt"], 9)))))
    dump("tide", lay, ["hairL", "hairR", "boot", "body", "armR", "head", "mouth", "hat", "armL"])
    hands("tide", ink, skin, 5)


OUT.mkdir(parents=True, exist_ok=True)
berry()
tide()
(OUT / "rig.json").write_text(json.dumps(RIG, indent=1) + "\n", encoding="utf-8", newline="\n")
