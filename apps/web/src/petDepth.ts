/* The third dimension of the pet (DESIGN §6, 2.5D): every flat layer is blown up into a surface
 * (a dome, a tube, a slab), turned in space and seen through a camera. Plain numbers, no drawing. */

export type P2 = [number, number];
export type P3 = [number, number, number];

/** How a layer stands out from the picture's plane. Lengths in picture pixels. */
export type Relief =
  | { kind: "dome"; c: P2; r: P3; z: number; back?: number } // an ellipsoid; ``back``: its depth behind
  | { kind: "tube"; c: number; w: number; r: number; z: number } // upright, like a leg
  | { kind: "slab"; z: number; thick?: number };

export const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

/** The height of a surface above z = 0 at a place of the picture; ``back``: of its other side. */
export function height(shape: Relief, x: number, y: number, back: boolean): number {
  if (shape.kind === "slab") return shape.z + (shape.thick ?? 0) * (back ? -0.5 : 0.5);
  if (shape.kind === "tube") {
    const d = clamp((x - shape.c) / shape.w, -1, 1);
    return shape.z + (back ? -1 : 1) * shape.r * Math.sqrt(1 - d * d);
  }
  const [rx, ry, rz] = shape.r;
  const d = ((x - shape.c[0]) / rx) ** 2 + ((y - shape.c[1]) / ry) ** 2;
  // A little gentler than a true ellipsoid near the rim, so that the rim's pictures do not smear.
  if (d >= 1) return shape.z - Math.min(50, 36 * (Math.sqrt(d) - 1));
  return shape.z + (back ? -(shape.back ?? rz) : rz) * Math.pow(1 - d, 0.62);
}

/** Which way the surface faces there. */
export function normal(shape: Relief, x: number, y: number, back: boolean): P3 {
  const e = 6;
  const gx = (height(shape, x + e, y, back) - height(shape, x - e, y, back)) / (2 * e);
  const gy = (height(shape, x, y + e, back) - height(shape, x, y - e, back)) / (2 * e);
  const n = Math.hypot(gx, gy, 1) * (back ? -1 : 1);
  return [-gx / n, -gy / n, 1 / n];
}

/** Turns about a centre: first from side to side (yaw, to the right), then up and down (pitch, down). */
export function turner(c: P3, yaw: number, pitch: number): (p: P3) => P3 {
  const cy = Math.cos(yaw), sy = Math.sin(yaw);
  const cp = Math.cos(pitch), sp = Math.sin(pitch);
  return ([x, y, z]) => {
    const dx = x - c[0], dy = y - c[1], dz = z - c[2];
    const z1 = dz * cy - dx * sy;
    return [c[0] + dx * cy + dz * sy, c[1] + dy * cp + z1 * sp, c[2] + z1 * cp - dy * sp];
  };
}

/** A camera in front of the picture. ``lift`` undoes, for a point that has not moved, what the
 * camera will do: facing forward she is exactly the drawing. */
export function camera(c: P2, distance: number) {
  return {
    lift: (x: number, y: number, z: number): P3 => {
      const k = (distance - z) / distance;
      return [c[0] + (x - c[0]) * k, c[1] + (y - c[1]) * k, z];
    },
    see: ([x, y, z]: P3): P2 => {
      const k = distance / Math.max(distance * 0.35, distance - z);
      return [c[0] + (x - c[0]) * k, c[1] + (y - c[1]) * k];
    },
  };
}

// Light from above, over her right shoulder (the picture's left), as the pictures are painted.
const LIGHT: P3 = [-0.42, -0.58, 0.7];
const lit = (n: P3): number => n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2];

/** How much brighter or darker than painted, and how much edge light: the pictures carry their
 * own shading, so it is mostly the difference a turn makes. */
export function shade(rest: P3, now: P3, back: boolean, thin: boolean): { mul: number; add: number } {
  // A back is compared with how it looks from behind, a thin thing with the side one sees.
  const a = lit(back ? [-rest[0], rest[1], -rest[2]] : rest);
  const seen: P3 = thin && now[2] < 0 ? [-now[0], -now[1], -now[2]] : now;
  const b = lit(seen);
  const edge = clamp(1 - Math.abs(seen[2]), 0, 1);
  return {
    mul: clamp(1 + 0.14 * (b - a) + 0.07 * (a - 0.7) - 0.07 * edge * edge * (seen[0] > 0 ? 1 : 0.3), 0.78, 1.08) * (back ? 0.96 : 1),
    add: 0.07 * edge ** 3 * (seen[0] < 0 ? 1 : 0.15),
  };
}

export function ovalFalloff(x: number, y: number, cx: number, cy: number, rx: number, ry: number): number {
  const d = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2;
  return Math.exp(-d * 2);
}

/** Move the wrist through the cuff. The palm keeps the drawn proportions as it emerges. */
export function wristOffset(visible: number): number {
  return -13 + 28 * visible;
}

// ------------------------------------------------------------------ how things follow

/** A value that follows another like a body with weight: ``f`` how fast (Hz), ``z`` how much it
 * settles at once (1) or swings past (below 1), ``r`` whether it sets off at once (1), lags (0) or
 * first draws back (below 0). */
export class Follow {
  v: number;
  s = 0;
  private before: number;
  readonly f: number;
  readonly z: number;
  readonly r: number;
  constructor(start: number, f: number, z: number, r: number) {
    this.f = f;
    this.z = z;
    this.r = r;
    this.v = start;
    this.before = start;
  }
  step(target: number, dt: number): number {
    const w = 2 * Math.PI * this.f;
    const k1 = this.z / (Math.PI * this.f);
    const k2 = 1 / (w * w);
    const k3 = (this.r * this.z) / w;
    const speed = clamp((target - this.before) / Math.max(dt, 1e-4), -60, 60);
    this.before = target;
    // Small steps, and never stiffer than a step can bear: it must not explode after a pause.
    const n = Math.max(1, Math.ceil(dt / (1 / 120)));
    const h = dt / n;
    const safe = Math.max(k2, (h * h) / 2 + (h * k1) / 2, h * k1);
    for (let i = 0; i < n; i++) {
      this.v += h * this.s;
      this.s += (h * (target + k3 * speed - this.v - k1 * this.s)) / safe;
    }
    return this.v;
  }
  jump(to: number): void {
    this.v = to;
    this.before = to;
    this.s = 0;
  }
}

/** Smooth, never repeating, between -1 and 1: for what a living thing does without meaning to. */
export function drift(t: number, seed: number): number {
  return (Math.sin(t * 0.83 + seed) + Math.sin(t * 0.47 + seed * 2.3) * 0.8 + Math.sin(t * 1.31 + seed * 0.7) * 0.4) / 2.2;
}
