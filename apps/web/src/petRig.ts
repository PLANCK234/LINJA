import type { Character } from "./components/PetGirl";
import rigBoxes from "./assets/pet/rig.json";
import { frameAt, REST, type Aim, type Face, type Frame, type HandShape, type MotionId } from "./petMotions";
import { ovalFalloff, projection, wristOffset } from "./petDepth";

/* The puppet (DESIGN §6 形象): the owner's two pictures in layers (art/pet/tools) on one
 * skeleton. Every layer is a mesh; its corners follow bones, so the head always goes where the
 * body goes. Hands are placed and the sleeves reach after them; hair, cap, bow, clips and skirt
 * lag behind on springs; whatever the student grabs stretches and springs back. Plain numbers
 * here; petCanvas.ts draws them. */

export type LayerName = string;
type Pt = [number, number];
/** a b c d e f, as in canvas: x' = a x + c y + e, y' = b x + d y + f. */
export type Mat = [number, number, number, number, number, number];

type ArmRig = {
  shoulder: Pt;
  /** Where the hand is at rest; the sleeve's picture runs from the shoulder to here. */
  hand: Pt;
  /** The length of one unit of reach. */
  reach: number;
  side: 1 | -1;
  bend: number;
  scale: number;
};

type Rig = {
  width: number;
  height: number;
  /** Units of the shared 200 x 220 space per picture pixel, and where the picture starts. */
  unit: number;
  x: number;
  y: number;
  ground: Pt;
  middle: Pt; // what she turns over, head over heels
  hip: Pt;
  waist: Pt;
  neck: Pt;
  armL: ArmRig;
  armR: ArmRig;
  hairL: { root: Pt; tip: Pt };
  hairR: { root: Pt; tip: Pt };
  face: Pt;
  eyes: [Pt, Pt];
  eyeSize: number;
  skull: { c: Pt; rx: number; ry: number };
  skirt: [number, number];
  order: LayerName[];
  handShapes: HandShape[];
};

function box(c: Character): { width: number; height: number } {
  return { width: rigBoxes[c].width, height: rigBoxes[c].height };
}

// Read off the layer pictures (art/pet/tools/layers.py).
export const RIGS: Record<Character, Rig> = {
  berry: {
    ...box("berry"),
    unit: 0.1625, x: 9.5, y: -3.7,
    ground: [525, 1296], middle: [525, 830], hip: [525, 1080], waist: [525, 985], neck: [505, 812],
    armL: { shoulder: [400, 850], hand: [398, 1008], reach: 245, side: -1, bend: -0.16, scale: 1.07 },
    armR: { shoulder: [618, 830], hand: [640, 990], reach: 245, side: 1, bend: 0.16, scale: 1.07 },
    hairL: { root: [335, 800], tip: [120, 1180] },
    hairR: { root: [770, 780], tip: [850, 1240] },
    face: [505, 700], eyes: [[416, 722], [610, 712]], eyeSize: 52,
    skull: { c: [545, 455], rx: 455, ry: 430 },
    skirt: [980, 1100],
    order: ["hairL", "hairR", "beret", "legL", "legR", "body", "head", "mouth", "clipL", "clipR", "bowL", "bowR", "knot", "handL", "armL", "handR", "armR"],
    handShapes: rigBoxes.berry.hand.shapes as HandShape[],
  },
  tide: {
    ...box("tide"),
    unit: 0.1855, x: 26.1, y: 4.7,
    ground: [395, 1030], middle: [395, 640], hip: [385, 760], waist: [385, 668], neck: [382, 560],
    armL: { shoulder: [286, 700], hand: [278, 524], reach: 225, side: -1, bend: -0.1, scale: 0.91 },
    armR: { shoulder: [466, 662], hand: [688, 716], reach: 245, side: 1, bend: 0.12, scale: 0.91 },
    hairL: { root: [215, 520], tip: [110, 770] },
    hairR: { root: [590, 500], tip: [620, 670] },
    face: [385, 480], eyes: [[276, 456], [442, 441]], eyeSize: 44,
    skull: { c: [400, 310], rx: 330, ry: 310 },
    skirt: [740, 990],
    order: ["hairL", "hairR", "boot2", "boot", "body", "head", "mouth", "hat", "handR", "armR", "handL", "armL"],
    handShapes: rigBoxes.tide.hand.shapes as HandShape[],
  },
};

const HAND = rigBoxes.berry.hand; // the same square and wrist for both

/** Which picture a layer shows (before expressions), and its box on the canvas. */
export function layerPicture(layer: LayerName): string {
  return layer === "boot2" ? "boot" : layer;
}
export function layerBox(c: Character, layer: LayerName): [number, number, number, number] {
  if (layer === "handL" || layer === "handR") return [-HAND.wrist[0]!, -HAND.wrist[1]!, HAND.size - HAND.wrist[0]!, HAND.size - HAND.wrist[1]!];
  return (rigBoxes[c].boxes as unknown as Record<string, number[]>)[layerPicture(layer)] as [number, number, number, number];
}

// ------------------------------------------------------------------ matrices

const ID: Mat = [1, 0, 0, 1, 0, 0];
function mul(m: Mat, n: Mat): Mat {
  return [
    m[0] * n[0] + m[2] * n[1],
    m[1] * n[0] + m[3] * n[1],
    m[0] * n[2] + m[2] * n[3],
    m[1] * n[2] + m[3] * n[3],
    m[0] * n[4] + m[2] * n[5] + m[4],
    m[1] * n[4] + m[3] * n[5] + m[5],
  ];
}
function around(p: Pt, angle: number, sx = 1, sy = 1, dx = 0, dy = 0): Mat {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  const [a, b, cc, d] = [c * sx, s * sx, -s * sy, c * sy];
  return [a, b, cc, d, p[0] + dx - a * p[0] - cc * p[1], p[1] + dy - b * p[0] - d * p[1]];
}
function at(m: Mat, x: number, y: number): Pt {
  return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
}
function mix(m: Mat, n: Mat, w: number): Mat {
  if (w <= 0) return m;
  if (w >= 1) return n;
  return m.map((v, i) => v + (n[i]! - v) * w) as Mat;
}
const smooth = (a: number, b: number, x: number): number => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};
const THIN = 0.34; // the narrowest a turning figure gets
const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

type Spring = { v: number; s: number };
const spring = (): Spring => ({ v: 0, s: 0 });
function step(sp: Spring, target: number, k: number, c: number, dt: number): number {
  sp.s += (k * (target - sp.v) - c * sp.s) * dt;
  sp.v += sp.s * dt;
  return sp.v;
}

// ------------------------------------------------------------------ the living puppet

/** What the page tells the puppet every frame. */
export type Input = {
  motion: MotionId | null;
  side: 1 | -1;
  /** Where the mouse is, from her middle: -1..1 inside her box, further away outside. */
  look: { x: number; y: number };
  /** How the window is being dragged, in CSS pixels a second. */
  drag: { x: number; y: number };
  /** What is held and pulled: where (200 x 220 space) and how far. */
  pull: { x: number; y: number; dx: number; dy: number } | null;
};

const RATE: Partial<Record<keyof Aim, number>> = {
  y: 45, sx: 30, sy: 30, yaw: 8, pitch: 8, head: 11, lean: 11, chest: 11, ears: 16, hatY: 16, eyes: 18, x: 16,
  legL: 24, legR: 24, kickL: 24, kickR: 24,
  armLout: 24, armLup: 24, armRout: 24, armRup: 24, armLturn: 26, armRturn: 26, armLw: 12, armRw: 12,
};

export class Puppet {
  now: Aim = { ...REST };
  frame: Aim & Frame = { ...REST };
  blink = false;
  private springs = {
    hairL: spring(), hairR: spring(), skirt: spring(), flare: spring(), tuft: spring(), fringe: spring(), scarf: spring(), hat: spring(), hatUp: spring(),
    earL: spring(), earR: spring(), clipL: spring(), clipR: spring(), swing: spring(), pullX: spring(), pullY: spring(),
  };
  private eye = { x: 0, y: 0 };
  private grabbed: { x: number; y: number } | null = null;
  private headAt: Pt | null = null;
  private lastSpin = 0;
  private lastRoll = 0;
  private key = "";
  private since = 0;

  constructor(readonly character: Character) {}

  /** Seconds into the motion that is running. */
  elapsed(t: number): number {
    return t - this.since;
  }

  /** Start the running motion again from its beginning. */
  restart(): void {
    this.key = "";
  }

  /** Advance to time ``t``. Motions ease into each other; jumps, spins and flips are exact. */
  tick(t: number, dt: number, input: Input): void {
    const key = `${input.motion ?? ""}|${input.side}`;
    if (key !== this.key) {
      this.key = key;
      this.since = t;
    }
    const aim = frameAt(input.motion, t, t - this.since, input.side);
    this.frame = aim;
    const look = { x: clamp(input.look.x, -1.4, 1.4), y: clamp(input.look.y, -1.4, 1.4) };
    const own = input.motion !== null;
    const target: Aim = {
      ...aim,
      yaw: aim.yaw + look.x * (own ? 0.35 : 0.9),
      pitch: aim.pitch + look.y * (own ? 0.25 : 0.8),
      lean: aim.lean + look.x * (own ? 0 : 0.015),
    };
    for (const k of Object.keys(REST) as (keyof Aim)[]) {
      if (k === "spin" || k === "roll") continue;
      // A resting arm has nowhere to come from: it takes the new place at once, weight 0.
      if ((k.startsWith("armL") && k !== "armLw" && this.now.armLw < 0.03) || (k.startsWith("armR") && k !== "armRw" && this.now.armRw < 0.03)) {
        this.now[k] = target[k];
        continue;
      }
      this.now[k] += (target[k] - this.now[k]) * (1 - Math.exp(-dt * (RATE[k] ?? 12)));
    }
    this.now.spin = aim.spin;
    this.now.roll = aim.roll;
    // The eyes get there first, the head follows.
    const quick = 1 - Math.exp(-dt * 16);
    this.eye.x += (clamp(input.look.x, -1, 1) - this.eye.x) * quick;
    this.eye.y += (clamp(input.look.y, -1, 1) - this.eye.y) * quick;

    const rig = RIGS[this.character];
    const head = at(this.bones().head, rig.skull.c[0], rig.skull.c[1]);
    const last = this.headAt ?? head;
    this.headAt = head;
    const h = Math.max(dt, 1 / 240);
    const vx = clamp(((head[0] - last[0]) * rig.unit) / h + input.drag.x * 0.9, -320, 320);
    const vy = clamp(((head[1] - last[1]) * rig.unit) / h + input.drag.y * 0.9, -340, 340);
    const turn = clamp((this.now.spin - this.lastSpin) / h, -12, 12);
    const roll = clamp((this.now.roll - this.lastRoll) / h, -12, 12);
    this.lastSpin = this.now.spin;
    this.lastRoll = this.now.roll;
    // Cloth swings the other way; falling lifts it, and turning throws it outwards.
    const lift = clamp(vy * 0.0022, -0.16, 0.42) + Math.abs(turn) * 0.035 + Math.abs(roll) * 0.02;
    const sway = clamp(-vx * 0.0042, -0.55, 0.55);
    const pull = input.pull;
    if (pull) this.grabbed = { x: pull.x, y: pull.y };
    const sp = this.springs;
    for (let left = dt; left > 0; left -= 1 / 120) {
      const d = Math.min(left, 1 / 120);
      step(sp.hairL, sway + lift, 70, 6.5, d);
      step(sp.hairR, sway - lift, 70, 6.5, d);
      step(sp.skirt, sway * 0.8, 110, 8, d);
      step(sp.flare, clamp(lift, -0.12, 0.4), 120, 9, d);
      step(sp.tuft, sway, 130, 8, d);
      step(sp.fringe, sway * 0.55 - this.now.yaw * 0.08, 170, 12, d);
      step(sp.scarf, sway * 0.6 + this.now.chest * 0.25, 100, 10, d);
      step(sp.hat, sway * 0.5, 150, 9, d);
      step(sp.hatUp, clamp(-vy * 0.05, -4, 12) + this.now.hatY, 190, 12, d);
      step(sp.earL, this.now.ears * 0.5 + lift * 0.9 - sway * 0.6, 160, 8, d);
      step(sp.earR, this.now.ears * 0.5 + lift * 0.9 + sway * 0.6, 160, 8, d);
      step(sp.clipL, sway * 0.9, 120, 5, d);
      step(sp.clipR, sway * 0.9, 120, 5, d);
      step(sp.swing, clamp(-input.drag.x * 0.0011, -0.5, 0.5), 55, 5, d);
      step(sp.pullX, pull ? pull.dx : 0, pull ? 400 : 240, pull ? 32 : 9, d);
      step(sp.pullY, pull ? pull.dy : 0, pull ? 400 : 240, pull ? 32 : 9, d);
    }
    if (!pull && Math.abs(sp.pullX.v) + Math.abs(sp.pullY.v) < 0.05 && Math.abs(sp.pullX.s) < 0.5) this.grabbed = null;
  }

  /** The head picture to show and the hands' shapes. */
  face(): Face {
    const face = this.frame.face ?? "open";
    return this.blink && face === "open" ? "closed" : face;
  }
  hand(side: "L" | "R"): { shape: HandShape; visible: number } {
    const w = side === "L" ? this.now.armLw : this.now.armRw;
    return { shape: (side === "L" ? this.frame.handL : this.frame.handR) ?? "open", visible: smooth(0.06, 0.4, w) };
  }

  /** Sleeves and their wrist seams keep their order as the nearer arm crosses the farther one. */
  paintOrder(): readonly LayerName[] {
    const order = RIGS[this.character].order;
    const p = this.now;
    const depth = p.yaw * 0.32 + (Math.sin(p.spin) * 0.25)
      + (p.armRw * Math.max(0, -p.armRout) - p.armLw * Math.max(0, -p.armLout)) * 0.28;
    if (Math.abs(depth) < 0.055) return order;
    return [...order.slice(0, -4), ...(depth > 0 ? ["handL", "armL", "handR", "armR"] : ["handR", "armR", "handL", "armL"])];
  }

  bones(): Record<"root" | "chest" | "head" | "legL" | "legR", Mat> {
    const r = RIGS[this.character];
    const p = this.now;
    const px = 1 / r.unit;
    const face = Math.cos(p.spin);
    // Never edge-on: a flat figure of no width would look like a sheet of paper.
    const sx = p.sx * (Math.abs(face) < THIN ? THIN * (face < 0 ? -1 : 1) : face);
    const hang: Pt = [r.middle[0], r.skull.c[1] - r.skull.ry * 0.6]; // held by the scruff
    let root = mul(around(r.ground, p.lean, 1, 1, p.x * px, p.y * px), around(r.ground, 0, sx, p.sy));
    if (Math.abs(this.springs.swing.v) > 1e-3) root = mul(around(hang, this.springs.swing.v), root);
    if (p.roll) root = mul(root, around(r.middle, p.roll));
    const chest = mul(root, around(r.waist, p.chest));
    const head = mul(chest, around(r.neck, p.head, 1, 1, p.headX * px, p.headY * px));
    const leg = (hip: Pt, lift: number, kick: number, side: number): Mat =>
      mul(root, around(hip, -kick * 0.9 * side, 1, 1 - 0.12 * lift, 0, -lift * 40));
    const berry = this.character === "berry";
    return {
      root,
      chest,
      head,
      legL: leg(berry ? [452, 1060] : [392, 930], p.legL, p.kickL, -1),
      legR: leg(berry ? [572, 1060] : [392, 930], p.legR, p.kickR, 1),
    };
  }

  /** Where the hand of an arm is, in picture pixels of the chest, and how it got there. */
  private armPose(a: ArmRig, w: number, out: number, up: number) {
    const [sx, sy] = a.shoulder;
    const goal: Pt = [sx + a.side * out * a.reach, sy - up * a.reach];
    const hand: Pt = [a.hand[0] + (goal[0] - a.hand[0]) * w, a.hand[1] + (goal[1] - a.hand[1]) * w];
    const rest = Math.hypot(a.hand[0] - sx, a.hand[1] - sy);
    let dx = hand[0] - sx;
    let dy = hand[1] - sy;
    let len = Math.hypot(dx, dy);
    if (len < 1) [dx, dy, len] = [0, 1, 1];
    const reach = clamp(len, rest * 0.42, rest * 1.75);
    const tip: Pt = [sx + (dx / len) * reach, sy + (dy / len) * reach];
    return { tip, ux: dx / len, uy: dy / len, reach, rest };
  }

  private arms() {
    const r = RIGS[this.character];
    const p = this.now;
    return {
      L: this.armPose(r.armL, p.armLw, p.armLout, p.armLup),
      R: this.armPose(r.armR, p.armRw, p.armRout, p.armRup),
    };
  }

  /** Where the corners of a layer's mesh are now. ``rest`` and ``out``: x0 y0 x1 y1 ... in picture pixels. */
  deform(layer: LayerName, rest: Float32Array, out: Float32Array, t: number): void {
    const r = RIGS[this.character];
    const p = this.now;
    const b = this.bones();
    const sp = this.springs;
    const mirrored = Math.cos(p.spin) < 0 ? -1 : 1;
    const arms = layer.startsWith("arm") || layer.startsWith("hand") ? this.arms() : null;
    const headTurn = this.headTurn(layer);
    const bodyTurn = this.bodyTurn();
    const hatPivot: Pt = this.character === "berry" ? [549, 470] : [385, 250];
    for (let i = 0; i < rest.length; i += 2) {
      let x = rest[i]!;
      let y = rest[i + 1]!;
      const x0 = x;
      const y0 = y;
      let m: Mat = ID;
      switch (layer) {
        case "head":
        case "mouth": {
          if (layer === "head") [x, y] = this.looked(x, y);
          [x, y] = headTurn(x, y);
          m = b.head;
          break;
        }
        case "beret":
        case "hat": {
          [x, y] = headTurn(x, y);
          const up = layer === "hat" ? sp.hatUp.v : sp.hatUp.v * 0.35;
          m = mul(b.head, around(hatPivot, sp.hat.v * 0.28 * mirrored + (layer === "hat" ? p.ears * 0.1 : 0), 1, 1, 0, -up / r.unit));
          break;
        }
        case "bowL":
        case "bowR": {
          const left = layer === "bowL";
          [x, y] = headTurn(x, y);
          const flap = left ? sp.earL.v : -sp.earR.v;
          // The tips bend more than the roots, like ears.
          const far = clamp(Math.abs(x0 - 432) / 260, 0, 1);
          m = mul(b.head, around([432, 315], flap * (0.45 + 0.55 * far) * 0.8));
          break;
        }
        case "knot":
          [x, y] = headTurn(x, y);
          m = b.head;
          break;
        case "clipL":
        case "clipR": {
          const left = layer === "clipL";
          [x, y] = headTurn(x, y);
          m = mul(b.head, around(left ? [205, 470] : [800, 425], (left ? sp.clipL.v : sp.clipR.v) * 0.4 * mirrored));
          break;
        }
        case "hairL":
        case "hairR": {
          const left = layer === "hairL";
          const { root, tip } = left ? r.hairL : r.hairR;
          const len = Math.hypot(tip[0] - root[0], tip[1] - root[1]);
          const s = clamp(((x - root[0]) * (tip[0] - root[0]) + (y - root[1]) * (tip[1] - root[1])) / (len * len), 0, 1.15);
          const wave = Math.sin(t * 1.5 - s * 2.6 + (left ? 0 : 0.9)) * 0.045;
          const angle = ((left ? sp.hairL.v : sp.hairR.v) * mirrored * Math.pow(s, 0.9) + wave * s) * 1.1;
          const [tx, ty] = headTurn(x, y);
          [x, y] = at(around(root, angle), x + (tx - x) * (1 - 0.5 * s), y + (ty - y) * (1 - 0.65 * s));
          m = mix(b.head, b.chest, 0.62 * smooth(0, 0.6, s));
          break;
        }
        case "armL":
        case "armR": {
          const a = layer === "armL" ? r.armL : r.armR;
          const pose = layer === "armL" ? arms!.L : arms!.R;
          const ax = (a.hand[0] - a.shoulder[0]) / pose.rest;
          const ay = (a.hand[1] - a.shoulder[1]) / pose.rest;
          const s = ((x - a.shoulder[0]) * ax + (y - a.shoulder[1]) * ay) / pose.rest;
          const d = (y - a.shoulder[1]) * ax - (x - a.shoulder[0]) * ay;
          const k = pose.reach / pose.rest;
          const across = clamp(1 / Math.sqrt(k), 0.78, 1.18);
          const inside = clamp(s, 0, 1);
          const bend = a.bend * 4 * inside * (1 - inside) * pose.rest * (layer === "armL" ? p.armLw : p.armRw) * (1.2 - 0.5 * k);
          const along = s * pose.reach;
          const off = d * across + bend;
          x = a.shoulder[0] + pose.ux * along - pose.uy * off;
          y = a.shoulder[1] + pose.uy * along + pose.ux * off;
          [x, y] = bodyTurn(x, y);
          m = b.chest;
          break;
        }
        case "handL":
        case "handR": {
          const left = layer === "handL";
          const a = left ? r.armL : r.armR;
          const pose = left ? arms!.L : arms!.R;
          const { point, turn } = this.wrist(left ? "L" : "R", pose);
          const hx = x * (left ? -1 : 1) * a.scale;
          const hy = y * a.scale;
          x = point[0] + Math.cos(turn) * hx - Math.sin(turn) * hy;
          y = point[1] + Math.sin(turn) * hx + Math.cos(turn) * hy;
          [x, y] = bodyTurn(x, y);
          m = b.chest;
          break;
        }
        case "legL":
          m = b.legL;
          break;
        case "legR":
          m = b.legR;
          break;
        case "boot":
          m = b.legR;
          break;
        case "boot2": {
          // The other boot, hidden in the skirt until that leg moves.
          const show = smooth(0.02, 0.4, p.legL + Math.abs(p.kickL));
          x = 2 * r.ground[0] - 6 - x;
          y -= 78 * (1 - show);
          m = b.legL;
          break;
        }
        default: {
          const up = 1 - smooth(r.waist[1] - 30, r.hip[1] + 20, y);
          m = mix(b.root, b.chest, up);
          const cloth = smooth(r.skirt[0], r.skirt[1], y);
          if (cloth > 0) {
            const side = (x - r.hip[0]) / 300;
            const step_ = (p.legL * (side < 0 ? 1 : 0.2) + p.legR * (side > 0 ? 1 : 0.2)) * 10;
            x += (sp.skirt.v * 60 * mirrored + side * sp.flare.v * 70 + Math.sin(t * 1.6 + x0 * 0.012) * 3) * cloth;
            y -= (Math.abs(side) * Math.max(0, sp.flare.v) * 46 + step_) * cloth;
          }
          // The scarf (Berry) or cape (Tide) moves around its attachment while the shirt stays planted.
          const fabric = this.character === "berry"
            ? ovalFalloff(x0, y0, 510, 879, 90, 139)
            : ovalFalloff(x0, y0, 391, 745, 181, 113);
          const fixed = this.character === "berry" ? 760 : 650;
          x += sp.scarf.v * 39 * fabric * smooth(fixed, fixed + 79, y0);
          [x, y] = bodyTurn(x, y);
        }
      }
      let [qx, qy] = at(m, x, y);
      if (this.grabbed && !layer.startsWith("hand")) {
        // What is held follows the mouse, its surroundings less and less.
        const ux = x0 * r.unit + r.x - this.grabbed.x;
        const uy = y0 * r.unit + r.y - this.grabbed.y;
        const w = Math.exp(-(ux * ux + uy * uy) / 420);
        qx += (sp.pullX.v * w) / r.unit;
        qy += (sp.pullY.v * w) / r.unit;
      }
      out[i] = qx;
      out[i + 1] = qy;
    }
  }

  /** Separate relief for the painted face, the hat and the hair behind the shoulders. */
  private headTurn(layer: LayerName): (x: number, y: number) => Pt {
    const r = RIGS[this.character];
    const { c, rx, ry } = r.skull;
    const [fx, fy] = r.face;
    const yaw = clamp(this.now.yaw, -1.4, 1.4) * 0.29;
    const pitch = clamp(this.now.pitch, -1.4, 1.4) * 0.16;
    const turn = projection([fx, c[1] + ry * 0.32], yaw, pitch);
    const sp = this.springs;
    if (layer.startsWith("hair")) {
      return (x, y) => turn(x, y, -rx * (0.07 + 0.13 * smooth(fy - 80, r.neck[1] + 110, y)));
    }
    if (layer === "hat" || layer === "beret" || layer.startsWith("bow") || layer === "knot") {
      const base = layer === "hat" || layer === "beret" ? 0.10 : 0.17;
      return (x, y) => turn(x, y, rx * (base + 0.14 * ovalFalloff(x, y, c[0], c[1] - ry * 0.25, rx, ry * 0.8)));
    }
    return (x, y) => {
      const face = ovalFalloff(x, y, fx, fy, rx * 0.78, ry * 0.56);
      const fringe = ovalFalloff(x, y, fx, fy - ry * 0.33, rx * 0.74, ry * 0.24);
      const side = smooth(0.43, 0.88, Math.abs(x - fx) / rx) * ovalFalloff(x, y, fx, fy - ry * 0.12, rx * 1.9, ry * 0.74);
      const depth = rx * (0.11 + 0.30 * face + 0.16 * fringe + 0.06 * side);
      const hair = layer !== "mouth" ? sp.fringe.v * 29 * fringe + sp.tuft.v * 31 * side : 0;
      return turn(x + hair, y, depth);
    };
  }

  private bodyTurn(): (x: number, y: number) => Pt {
    const r = RIGS[this.character];
    const turn = projection(r.waist, clamp(this.now.yaw, -1.4, 1.4) * 0.10, clamp(this.now.pitch, -1.4, 1.4) * 0.04);
    return (x, y) => turn(x, y, 32);
  }

  private wrist(side: "L" | "R", pose: ReturnType<Puppet["armPose"]>): { point: Pt; turn: number } {
    const { visible } = this.hand(side);
    const offset = wristOffset(visible);
    const turn = Math.atan2(pose.uy, pose.ux) + Math.PI / 2 + (side === "L" ? this.now.armLturn : this.now.armRturn) * visible;
    return { point: [pose.tip[0] + pose.ux * offset, pose.tip[1] + pose.uy * offset], turn };
  }

  /** The eyes: the iris slides towards the mouse, and the whole eye opens or narrows. */
  private looked(x: number, y: number): Pt {
    const r = RIGS[this.character];
    let [ox, oy] = [0, 0];
    for (const [ex, ey] of r.eyes) {
      const dx = (x - ex) / r.eyeSize;
      const dy = (y - ey) / r.eyeSize;
      const d = dx * dx + dy * dy;
      const iris = Math.exp(-d * 2.6);
      const lid = Math.exp(-d * 0.8);
      ox += this.eye.x * r.eyeSize * 0.17 * iris;
      oy += this.eye.y * r.eyeSize * 0.14 * iris + (y - ey) * (this.now.eyes - 1) * lid;
      ox += (x - ex) * (this.now.eyes - 1) * 0.5 * lid;
    }
    return [x + ox, y + oy];
  }

  // ---------------------------------------------------------------- for what is drawn on top

  /** The transform, in the 200 x 220 space, of things drawn on the face (mouth, blush, tears). */
  faceTransform(): Mat {
    const r = RIGS[this.character];
    return this.inUnits(mul(this.bones().head, localAffine(this.headTurn("mouth"), r.face)));
  }

  bodyTransform(): Mat {
    return this.inUnits(mul(this.bones().chest, localAffine(this.bodyTurn(), RIGS[this.character].waist)));
  }

  /** Where a hand is and which way it points (degrees), in the 200 x 220 space. */
  handPlace(side: "L" | "R"): { x: number; y: number; deg: number; visible: number } {
    const r = RIGS[this.character];
    const pose = side === "L" ? this.arms().L : this.arms().R;
    const chest = this.bones().chest;
    const { point, turn } = this.wrist(side, pose);
    const project = this.bodyTurn();
    const [x, y] = at(chest, ...project(...point));
    const [ex, ey] = at(chest, ...project(point[0] + Math.cos(turn), point[1] + Math.sin(turn)));
    return { x: x * r.unit + r.x, y: y * r.unit + r.y, deg: (Math.atan2(ey - y, ex - x) * 180) / Math.PI, visible: this.hand(side).visible };
  }

  private inUnits(m: Mat): Mat {
    const r = RIGS[this.character];
    const to: Mat = [r.unit, 0, 0, r.unit, r.x, r.y];
    const from: Mat = [1 / r.unit, 0, 0, 1 / r.unit, -r.x / r.unit, -r.y / r.unit];
    return mul(to, mul(m, from));
  }
}

function localAffine(warp: (x: number, y: number) => Pt, [x, y]: Pt): Mat {
  const [cx, cy] = warp(x, y);
  const [rx, ry] = warp(x + 1, y);
  const [dx, dy] = warp(x, y + 1);
  const a = rx - cx, b = ry - cy, c = dx - cx, d = dy - cy;
  return [a, b, c, d, cx - a * x - c * y, cy - b * x - d * y];
}
