"""Generate the LINJA app icon (1024x1024 PNG), original artwork, standard library only.

Design (DESIGN.md §4.1, revised 2026-11-21): a rounded square shaded from dark grey to
black; on it, in white, four leaves around a seed, leaning the same way every 90 degrees -
"Life Is Not Just Academics": life grows beyond the desk, and four agents around the
student. No text, simple geometry, readable at 16 px. Shapes are drawn with signed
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


def segment_sdf(x: float, y: float, ax: float, ay: float, bx: float, by: float) -> float:
    """Distance to the segment a-b."""
    px, py, dx, dy = x - ax, y - ay, bx - ax, by - ay
    t = max(0.0, min(1.0, (px * dx + py * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - t * dx, py - t * dy)


def coverage(d: float) -> float:
    """Signed distance (px) -> pixel coverage, a one-pixel anti-aliased edge."""
    return min(1.0, max(0.0, 0.5 - d))


def render() -> bytes:
    c = SIZE / 2
    # Squircle-like tile: ~22% corner radius, inset so the OS mask never clips it.
    tile = (c, c, SIZE * 0.44, SIZE * 0.44, SIZE * 0.2)
    # Four leaves around a seed, the same every 90 degrees (owner, 2026-11-21: a cyclically
    # symmetric mark). Each leaf starts near the seed and leans TWIST degrees off the
    # radius, so the four turn together like growth, not a star or a cross. A thin vein
    # down each leaf makes it read as a leaf even at small sizes.
    twist = math.radians(28)
    half_len, half_wid = SIZE * 0.15, SIZE * 0.062
    offset = (half_len**2 - half_wid**2) / (2 * half_wid)  # circle centres off the axis
    r = offset + half_wid
    gap = SIZE * 0.085  # from the middle to each leaf's inner tip
    leaves, veins = [], []
    for k in range(4):
        theta = math.radians(45 + 90 * k)
        tip = (c + gap * math.cos(theta), c + gap * math.sin(theta))
        phi = theta + twist
        centre = (tip[0] + half_len * math.cos(phi), tip[1] + half_len * math.sin(phi))
        leaves.append((centre[0], centre[1], phi, r, offset))
        vein_end = (tip[0] + 1.45 * half_len * math.cos(phi), tip[1] + 1.45 * half_len * math.sin(phi))
        veins.append((tip, vein_end))
    vein_width = SIZE * 0.011
    seed = (c, c, SIZE * 0.048)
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
            a_leaf = max(coverage(leaf_sdf(x, y, *leaf)) for leaf in leaves)
            a_vein = max(coverage(segment_sdf(x, y, *a, *b) - vein_width / 2) for a, b in veins)
            a_paper = max(coverage(circle_sdf(x, y, *seed)), a_leaf * (1 - a_vein))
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
