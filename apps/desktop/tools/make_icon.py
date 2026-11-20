"""Generate the LINJA app icon (1024x1024 PNG), original artwork, standard library only.

Design (DESIGN.md §4.1): a rounded square shaded from dark grey to black, with a white
sprout growing from a desk line - "Life Is Not Just Academics": life grows beyond the
desk. No text, simple geometry, readable at 16 px. Shapes are drawn with signed
distance fields so every edge is anti-aliased.

Usage: python make_icon.py <out.png>   then   npx tauri icon <out.png>
"""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

SIZE = 1024
TOP = (0x34, 0x34, 0x36)  # dark grey at the top left ...
BOTTOM = (0x05, 0x05, 0x05)  # ... to black at the bottom right (--gradient-hero)
WHITE = (0xFA, 0xFA, 0xFA)


def rounded_rect_sdf(x: float, y: float, cx: float, cy: float, hw: float, hh: float, r: float) -> float:
    qx, qy = abs(x - cx) - hw + r, abs(y - cy) - hh + r
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    return outside + inside - r


def circle_sdf(x: float, y: float, cx: float, cy: float, r: float) -> float:
    return math.hypot(x - cx, y - cy) - r


def leaf_sdf(x: float, y: float, cx: float, cy: float, angle: float, r: float, offset: float) -> float:
    """A leaf (vesica): intersection of two circles of radius r whose centres sit
    +-offset across the leaf's long axis; the axis is rotated by angle from horizontal."""
    dx, dy = x - cx, y - cy
    lx = dx * math.cos(angle) + dy * math.sin(angle)
    ly = -dx * math.sin(angle) + dy * math.cos(angle)
    return max(circle_sdf(lx, ly, 0.0, offset, r), circle_sdf(lx, ly, 0.0, -offset, r))


def coverage(d: float) -> float:
    """Signed distance (px) -> pixel coverage, a one-pixel anti-aliased edge."""
    return min(1.0, max(0.0, 0.5 - d))


def render() -> bytes:
    c = SIZE / 2
    # Squircle-like tile: ~22% corner radius, inset so the OS mask never clips it.
    tile = (c, c, SIZE * 0.44, SIZE * 0.44, SIZE * 0.2)
    # A sprout growing from the desk: two leaves on a stem above a desk line.
    desk = (c, SIZE * 0.72, SIZE * 0.26, SIZE * 0.024, SIZE * 0.024)
    tip_y = SIZE * 0.45  # where both leaves meet the stem
    stem = (c, (tip_y + SIZE * 0.72) / 2, SIZE * 0.019, (SIZE * 0.72 - tip_y) / 2, SIZE * 0.019)

    def leaf_from_tip(direction_deg: float, r: float, offset: float) -> tuple[float, float, float, float, float]:
        """A leaf whose inner point sits on the stem tip and grows along direction_deg
        (screen angle, 0 = right, negative = up)."""
        half = math.sqrt(r * r - offset * offset)  # half the leaf length
        a = math.radians(direction_deg)
        return (c + half * math.cos(a), tip_y + half * math.sin(a), a, r, offset)

    left_leaf = leaf_from_tip(-148, SIZE * 0.135, SIZE * 0.089)
    right_leaf = leaf_from_tip(-38, SIZE * 0.160, SIZE * 0.105)
    rows = []
    for py in range(SIZE):
        row = bytearray([0])  # PNG filter type 0
        y = py + 0.5
        for px in range(SIZE):
            x = px + 0.5
            a_tile = coverage(rounded_rect_sdf(x, y, *tile))
            if a_tile == 0.0:
                row += b"\x00\x00\x00\x00"
                continue
            a_paper = max(
                coverage(rounded_rect_sdf(x, y, *desk)),
                coverage(rounded_rect_sdf(x, y, *stem)),
                coverage(leaf_sdf(x, y, *left_leaf)),
                coverage(leaf_sdf(x, y, *right_leaf)),
            )
            g = min(1.0, max(0.0, (x + y) / (2 * SIZE) * 1.15 - 0.05))  # diagonal shade
            base = [TOP[i] * (1 - g) + BOTTOM[i] * g for i in range(3)]
            rgb = [round(base[i] * (1 - a_paper) + WHITE[i] * a_paper) for i in range(3)]
            row += bytes(rgb) + bytes([round(255 * a_tile)])
        rows.append(bytes(row))
    return b"".join(rows)


def png(raw: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "app-icon.png")
    out.write_bytes(png(render()))
    print(f"wrote {out} ({out.stat().st_size} bytes)")
