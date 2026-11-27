"""Segment Anything (ViT-B) and LaMa inpainting, both as ONNX files on disk. Authoring tools
only: nothing here ships with LINJA. Usage: from models import Sam, inpaint."""

import os
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

MODELS = Path(os.environ.get("PET_MODELS", r"D:\data\petart\models"))
CPU = ["CPUExecutionProvider"]


class Sam:
    """One picture (BGR); masks from points and boxes."""

    SIZE = (684, 1024)  # the canvas this export was made for (height, width)

    def __init__(self, bgr: np.ndarray) -> None:
        self.h, self.w = bgr.shape[:2]
        self.scale = min(self.SIZE[0] / self.h, self.SIZE[1] / self.w)
        small = cv2.resize(bgr, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_AREA)
        pad = np.zeros((*self.SIZE, 3), np.float32)
        pad[: small.shape[0], : small.shape[1]] = small[:, :, ::-1]
        enc = ort.InferenceSession(str(MODELS / "sam_enc.onnx"), providers=CPU)
        self.emb = enc.run(None, {"input_image": pad})[0]
        self.dec = ort.InferenceSession(str(MODELS / "sam_dec.onnx"), providers=CPU)

    def mask(self, pos: list, neg: list = (), box: tuple | None = None, refine: int = 2) -> np.ndarray:
        pts = [*pos, *neg]
        labels = [1] * len(pos) + [0] * len(neg)
        if box is not None:
            pts += [(box[0], box[1]), (box[2], box[3])]
            labels += [2, 3]
        else:
            pts.append((0, 0))
            labels.append(-1)
        coords = (np.array(pts, np.float32) * self.scale)[None]
        prior, has = np.zeros((1, 1, 256, 256), np.float32), np.zeros(1, np.float32)
        for _ in range(refine):  # feeding the first answer back sharpens it
            masks, _iou, low = self.dec.run(
                None,
                {
                    "image_embeddings": self.emb,
                    "point_coords": coords,
                    "point_labels": np.array([labels], np.float32),
                    "mask_input": prior,
                    "has_mask_input": has,
                    "orig_im_size": np.array(self.SIZE, np.float32),
                },
            )
            prior, has = low[:, :1], np.ones(1, np.float32)
        m = masks[0, 0][: round(self.h * self.scale), : round(self.w * self.scale)]
        return cv2.resize(m, (self.w, self.h), interpolation=cv2.INTER_CUBIC) > 0


_LAMA: ort.InferenceSession | None = None


def inpaint(bgr: np.ndarray, mask: np.ndarray, margin: int = 90) -> np.ndarray:
    """Fill ``mask`` (bool). Works on one square around each blob, so detail is kept."""
    global _LAMA
    if _LAMA is None:
        _LAMA = ort.InferenceSession(str(MODELS / "lama.onnx"), providers=CPU)
    out = bgr.copy()
    joined = cv2.dilate(mask.astype(np.uint8), np.ones((41, 41), np.uint8))
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(joined)
    h, w = mask.shape
    for i in range(1, n):
        x, y, bw, bh, _a = stats[i]
        side = min(max(bw, bh) + 2 * margin, max(h, w))
        cx, cy = x + bw // 2, y + bh // 2
        x0, y0 = cx - side // 2, cy - side // 2
        # Reflect at the border so the square always has content.
        l, t = max(-x0, 0), max(-y0, 0)
        r, b = max(x0 + side - w, 0), max(y0 + side - h, 0)
        big = cv2.copyMakeBorder(out, t, b, l, r, cv2.BORDER_REFLECT_101)
        bigm = cv2.copyMakeBorder(mask.astype(np.uint8), t, b, l, r, cv2.BORDER_CONSTANT, value=0)
        sx, sy = x0 + l, y0 + t
        crop, cm = big[sy : sy + side, sx : sx + side], bigm[sy : sy + side, sx : sx + side]
        img = cv2.resize(crop, (512, 512), interpolation=cv2.INTER_AREA if side > 512 else cv2.INTER_CUBIC)
        msk = (cv2.resize(cm, (512, 512), interpolation=cv2.INTER_NEAREST) > 0).astype(np.float32)
        res = _LAMA.run(
            None,
            {"image": (img[:, :, ::-1].astype(np.float32) / 255).transpose(2, 0, 1)[None], "mask": msk[None, None]},
        )[0][0]
        res = res.transpose(1, 2, 0)[:, :, ::-1]
        res = np.clip(res * 255 if res.max() <= 2 else res, 0, 255).astype(np.uint8)
        res = cv2.resize(res, (side, side), interpolation=cv2.INTER_CUBIC)
        soft = cv2.GaussianBlur(cm.astype(np.float32), (0, 0), 1.2)[:, :, None]
        soft = np.maximum(soft, cm[:, :, None].astype(np.float32))
        mixed = crop * (1 - soft) + res * soft
        big[sy : sy + side, sx : sx + side] = mixed.astype(np.uint8)
        out = big[t : t + h, l : l + w].copy()
    return out
