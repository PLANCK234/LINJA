import type { Character } from "./components/PetGirl";
import rigBoxes from "./assets/pet/rig.json";
import { frameAt, REST, type Aim, type Face, type Frame, type HandShape, type MotionId } from "./petMotions";
import { camera, clamp, drift, Follow, height, normal, ovalFalloff, shade, turner, wristOffset, type P3, type Relief } from "./petDepth";

/* The puppet (DESIGN §6 形象): the owner's two pictures in layers (art/pet/tools) on one
 * skeleton. Every layer is a mesh; its corners follow bones, so the head always goes where the
 * body goes. Each mesh is also a surface in space (petDepth.ts): the head is round, has a back,
 * and turns under a light. Hands are placed and the sleeves reach after them in an arc; hair,
 * cap, bow, clips and skirt lag behind on springs; whatever the student grabs stretches and
 * springs back. Plain numbers here; petCanvas.ts draws them. */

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
  /** The surfaces, and where the head turns. ``far`` is the camera's distance. */
  relief: Record<string, Relief>;
  nape: P3;
  far: number;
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
    order: ["hairL", "hairR", "beret", "scalp", "legL", "legR", "trunk", "body", "head", "mouth", "clipL", "clipR", "bowL", "bowR", "knot", "handL", "armL", "handR", "armR"],
    handShapes: rigBoxes.berry.hand.shapes as HandShape[],
    nape: [522, 730, -20], far: 3200,
    relief: {
      head: { kind: "dome", c: [522, 590], r: [372, 300, 235], z: 30, back: 245 },
      mouth: { kind: "dome", c: [522, 590], r: [372, 300, 235], z: 32 },
      beret: { kind: "dome", c: [549, 350], r: [440, 305, 90], z: -70, back: 200 },
      scalp: { kind: "slab", z: -46 },
      bowL: { kind: "slab", z: 142, thick: 24 }, bowR: { kind: "slab", z: 138, thick: 24 }, knot: { kind: "slab", z: 158, thick: 30 },
      clipL: { kind: "slab", z: 74, thick: 24 }, clipR: { kind: "slab", z: 74, thick: 24 },
      hairL: { kind: "dome", c: [230, 950], r: [190, 380, 60], z: -150 }, hairR: { kind: "dome", c: [800, 940], r: [190, 380, 60], z: -150 },
      body: { kind: "dome", c: [528, 910], r: [170, 215, 120], z: 0, back: 120 },
      legL: { kind: "tube", c: 430, w: 82, r: 56, z: 0 }, legR: { kind: "tube", c: 585, w: 104, r: 56, z: 0 },
      armL: { kind: "slab", z: 104, thick: 50 }, armR: { kind: "slab", z: 104, thick: 50 },
      handL: { kind: "slab", z: 132, thick: 20 }, handR: { kind: "slab", z: 132, thick: 20 },
    },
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
    order: ["hairL", "hairR", "scalp", "boot2", "boot", "trunk", "body", "head", "mouth", "hat", "handR", "armR", "handL", "armL"],
    handShapes: rigBoxes.tide.hand.shapes as HandShape[],
    nape: [388, 520, -15], far: 2700,
    relief: {
      head: { kind: "dome", c: [405, 385], r: [292, 252, 190], z: 26, back: 200 },
      mouth: { kind: "dome", c: [405, 385], r: [292, 252, 190], z: 28 },
      scalp: { kind: "slab", z: -40 },
      hat: { kind: "dome", c: [398, 168], r: [306, 148, 115], z: 60, back: 235 },
      hairL: { kind: "dome", c: [205, 610], r: [140, 190, 46], z: -110 }, hairR: { kind: "dome", c: [595, 540], r: [110, 150, 46], z: -110 },
      body: { kind: "dome", c: [393, 790], r: [345, 310, 150], z: 0, back: 150 },
      boot: { kind: "tube", c: 390, w: 56, r: 44, z: 0 }, boot2: { kind: "tube", c: 390, w: 56, r: 44, z: 0 },
      armL: { kind: "slab", z: 150, thick: 40 }, armR: { kind: "slab", z: 140, thick: 40 },
      handL: { kind: "slab", z: 172, thick: 18 }, handR: { kind: "slab", z: 162, thick: 18 },
    },
  },
};

const HAND = rigBoxes.berry.hand; // the same square and wrist for both

/** Which picture a layer shows (before expressions), and its box on the canvas. */
export function layerPicture(layer: LayerName): string {
  return layer === "boot2" ? "boot" : layer === "scalp" ? "head-back" : layer === "trunk" ? "body" : layer;
}
export function layerBox(c: Character, layer: LayerName): [number, number, number, number] {
  if (layer === "handL" || layer === "handR") return [-HAND.wrist[0]!, -HAND.wrist[1]!, HAND.size - HAND.wrist[0]!, HAND.size - HAND.wrist[1]!];
  return (rigBoxes[c].boxes as unknown as Record<string, number[]>)[layer === "scalp" ? "head" : layerPicture(layer)] as [number, number, number, number];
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
/** Surfaces with another side of their own; the rest are thick enough to be seen from both. */
const ROUND = new Set<LayerName>(["head", "body", "beret", "hat", "legL", "legR", "boot", "boot2"]);
const HEADY = new Set<LayerName>(["head", "scalp", "mouth", "beret", "hat", "bowL", "bowR", "knot", "clipL", "clipR", "hairL", "hairR"]);
/** What fills her out: always face the viewer, as wide as the head or body is from there. */
const CORES: Record<string, LayerName> = { scalp: "head", trunk: "body" };
/** What casts a shadow on what lies behind it. */
export const CASTS = new Set<LayerName>(["head", "hat", "bowL", "bowR", "clipL", "clipR", "armL", "armR", "handL", "handR"]);

/** One picture of a layer to draw: its front or its other side. */
export type Item = { layer: LayerName; back: boolean; cull: boolean; key: number };
/** A layer's corners: where they are in the picture, and their place and facing in space. */
export type Form = { rest: Float32Array; z: Float32Array; n: Float32Array; back: boolean };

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

/** How each part follows what a motion asks: [speed, settling, start] (petDepth.ts, Follow). The
 * body leads, the head comes after it, hands are quick, ears and cap swing past. */
const WAYS: Partial<Record<keyof Aim, [number, number, number]>> = {
  x: [4.5, 0.85, 1], turn: [2.4, 0.8, 0.4], lean: [3.4, 0.6, 0.8], chest: [4, 0.6, 0.9], head: [3.1, 0.52, 0.4], headX: [5, 0.7, 0.8], headY: [5, 0.6, 0.8],
  yaw: [2.7, 0.72, 0.5], pitch: [3, 0.65, 0.5], ears: [4.4, 0.32, 1], hatY: [5, 0.5, 0.8], eyes: [7, 0.8, 1],
  legL: [6, 0.75, 1], legR: [6, 0.75, 1], kickL: [5, 0.6, 1], kickR: [5, 0.6, 1],
  armLout: [4.2, 0.66, 1], armLup: [4.2, 0.62, 1], armLturn: [4.6, 0.5, 0.8], armLw: [2.6, 0.95, 0],
  armRout: [4.2, 0.66, 1], armRup: [4.2, 0.62, 1], armRturn: [4.6, 0.5, 0.8], armRw: [2.6, 0.95, 0],
};
/** These are exact: a jump is a jump. */
const EXACT = new Set<keyof Aim>(["y", "sx", "sy", "spin", "roll"]);

export class Puppet {
  now: Aim = { ...REST };
  frame: Aim & Frame = { ...REST };
  blink = false;
  private springs = {
    hairL: spring(), hairR: spring(), skirt: spring(), flare: spring(), tuft: spring(), fringe: spring(), scarf: spring(), hat: spring(), hatUp: spring(),
    earL: spring(), earR: spring(), clipL: spring(), clipR: spring(), swing: spring(), pullX: spring(), pullY: spring(),
    elbowL: spring(), elbowR: spring(), wristL: spring(), wristR: spring(), breath: spring(),
  };
  private follow = Object.fromEntries(
    (Object.keys(WAYS) as (keyof Aim)[]).map((k) => [k, new Follow(REST[k], ...WAYS[k]!)]),
  ) as Partial<Record<keyof Aim, Follow>>;
  private reach = { L: 0, R: 0 };
  private angle = { L: 0, R: 0 };
  private gaze = { x: 0, y: 0, until: 0 };
  private looked_ = { x: 0, y: 0, at: -9 };
  private shownFace: Face = "open";
  private faceSince = 0;
  private clock = 0;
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
    this.clock = t;
    const aim = frameAt(input.motion, t, t - this.since, input.side);
    this.frame = aim;
    const own = input.motion !== null;
    const look = this.whereTo(t, input.look, own);
    const target: Aim = {
      ...aim,
      yaw: aim.yaw + look.x * (own ? 0.35 : 0.95),
      pitch: aim.pitch + look.y * (own ? 0.25 : 0.8),
      lean: aim.lean + look.x * (own ? 0 : 0.02),
    };
    // Weight: a lifted leg puts her over the other one, and the shoulders answer the hips.
    const step_ = target.legL - target.legR;
    target.x += step_ * 5;
    target.lean += step_ * 0.025;
    target.chest -= step_ * 0.03;
    for (const k of Object.keys(REST) as (keyof Aim)[]) {
      if (EXACT.has(k)) {
        const quick = k === "y" ? 45 : 30;
        this.now[k] = k === "spin" || k === "roll" ? aim[k] : this.now[k] + (target[k] - this.now[k]) * (1 - Math.exp(-dt * quick));
        continue;
      }
      const follow = this.follow[k]!;
      // A resting arm has nowhere to come from: it takes the new place at once, weight 0.
      if ((k.startsWith("armL") && k !== "armLw" && this.now.armLw < 0.03) || (k.startsWith("armR") && k !== "armRw" && this.now.armRw < 0.03)) {
        follow.jump(target[k]);
        this.now[k] = target[k];
        continue;
      }
      this.now[k] = follow.step(target[k], dt);
    }
    this.now.armLw = clamp(this.now.armLw, 0, 1);
    this.now.armRw = clamp(this.now.armRw, 0, 1);
    this.now.legL = Math.max(-0.1, this.now.legL);
    this.now.legR = Math.max(-0.1, this.now.legR);
    // The eyes get there first, the head follows.
    const quick = 1 - Math.exp(-dt * 18);
    this.eye.x += (clamp(look.x, -1, 1) - this.eye.x) * quick;
    this.eye.y += (clamp(look.y, -1, 1) - this.eye.y) * quick;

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
      step(sp.fringe, sway * 0.55 - (this.follow.yaw?.s ?? 0) * 0.05, 150, 9, d);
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
      // Elbows and wrists trail behind the hand's path.
      step(sp.elbowL, clamp(-this.reach.L * 0.035, -0.35, 0.35), 120, 11, d);
      step(sp.elbowR, clamp(-this.reach.R * 0.035, -0.35, 0.35), 120, 11, d);
      step(sp.wristL, clamp(-this.reach.L * 0.05, -0.5, 0.5), 150, 10, d);
      step(sp.wristR, clamp(-this.reach.R * 0.05, -0.5, 0.5), 150, 10, d);
      step(sp.breath, Math.sin(t * 2.1) + 0.25 * drift(t, 4), 60, 12, d);
    }
    const arms = this.arms();
    for (const k of ["L", "R"] as const) {
      const was = this.angle[k];
      this.angle[k] = arms[k].angle;
      this.reach[k] = clamp((arms[k].angle - was) / h, -14, 14);
    }
    if (!pull && Math.abs(sp.pullX.v) + Math.abs(sp.pullY.v) < 0.05 && Math.abs(sp.pullX.s) < 0.5) this.grabbed = null;
  }

  /** Where she looks: after the mouse while it moves, otherwise here and there by herself. */
  private whereTo(t: number, look: { x: number; y: number }, own: boolean): { x: number; y: number } {
    const l = { x: clamp(look.x, -1.4, 1.4), y: clamp(look.y, -1.4, 1.4) };
    if (Math.hypot(l.x - this.looked_.x, l.y - this.looked_.y) > 0.02) this.looked_ = { ...l, at: t };
    const still = t - this.looked_.at;
    if (t > this.gaze.until) {
      const away = Math.random() < 0.6;
      this.gaze = { x: away ? (Math.random() - 0.5) * 0.9 : 0, y: away ? (Math.random() - 0.5) * 0.45 : 0, until: t + 1.2 + Math.random() * 3 };
    }
    const w = own ? 0 : smooth(2.5, 4, still);
    return { x: l.x * (1 - 0.65 * w) + this.gaze.x * w, y: l.y * (1 - 0.65 * w) + this.gaze.y * w };
  }

  /** The head picture to show. One look turns into another behind a blink. */
  face(): Face {
    const face = this.frame.face ?? "open";
    if (face !== this.shownFace) {
      if (this.faceSince === 0) this.faceSince = this.clock;
      const open = face !== "closed" && this.shownFace !== "closed";
      if (open && this.clock - this.faceSince < 0.075) return "closed";
      this.shownFace = face;
    }
    this.faceSince = 0;
    return this.blink && this.shownFace === "open" ? "closed" : this.shownFace;
  }
  hand(side: "L" | "R"): { shape: HandShape; visible: number } {
    const w = side === "L" ? this.now.armLw : this.now.armRw;
    return { shape: (side === "L" ? this.frame.handL : this.frame.handR) ?? "open", visible: smooth(0.06, 0.4, w) };
  }

  /** How she stands in space: the whole figure, the upper body on top of it, the head on top of that. */
  private turns(): { spin: number; body: number; bodyDown: number; head: number; headDown: number } {
    const yaw = clamp(this.now.yaw, -1.6, 1.6);
    const pitch = clamp(this.now.pitch, -1.6, 1.6);
    // Edge-on is the least of her: she hurries through it.
    const spin = this.now.spin - 0.24 * Math.sin(2 * this.now.spin) + this.now.turn;
    return { spin, body: yaw * 0.13 + this.now.chest * 0.25, bodyDown: pitch * 0.03, head: yaw * 0.27, headDown: pitch * 0.17 };
  }

  /** Which way the face looks: 1 at the viewer, 0 sideways, -1 away. */
  facing(): number {
    const r = this.turns();
    return Math.cos(r.spin + r.body + r.head);
  }

  /** What to draw, from the farthest to the nearest. */
  items(): Item[] {
    const r = RIGS[this.character];
    const turns = this.turns();
    const out: Item[] = [];
    const p = this.now;
    r.order.forEach((layer, i) => {
      const heady = HEADY.has(layer);
      const yaw = turns.spin + turns.body + (heady ? turns.head : 0);
      const c = Math.cos(yaw);
      const [x0, , x1] = layerBox(this.character, layer);
      const off = layer.startsWith("hand") ? 0 : (x0 + x1) / 2 - r.ground[0];
      // The pictures' own order while she faces the viewer; from behind the other way round.
      let key = (i - r.order.indexOf("body")) * 40 * c - off * Math.sin(yaw) * 0.6;
      if (layer === "body") key = 0;
      else if (layer.startsWith("leg") || layer.startsWith("boot")) key = -12 - off * Math.sin(yaw) * 0.02;
      else if (layer === "head") key = 70;
      else if (layer === "scalp") key = 60;
      else if (layer === "trunk") key = -8;
      else if (layer === "hat") key = 75;
      else if (layer === "mouth") key = 71 * (c > 0 ? 1 : -1);
      if (layer.startsWith("arm") || layer.startsWith("hand")) {
        // A hand reaching across the front passes over the other arm.
        const across = layer.endsWith("R") ? p.armRw * Math.max(0, -p.armRout) : p.armLw * Math.max(0, -p.armLout);
        key = (layer.startsWith("hand") ? 250 : 252) * c + across * 60 * c - (layer.endsWith("R") ? 1 : -1) * 150 * Math.sin(yaw) + (layer.endsWith("R") === (this.character === "berry") ? 4 : 0) * c;
      }
      const cull = ROUND.has(layer) || layer === "mouth";
      if (ROUND.has(layer)) out.push({ layer, back: true, cull, key: key - 0.5 });
      out.push({ layer, back: false, cull, key });
    });
    return out.sort((a, b) => a.key - b.key);
  }

  /** A layer's corners as a surface: computed once, when its mesh is made. */
  form(layer: LayerName, rest: Float32Array, back: boolean): Form {
    const shape = RIGS[this.character].relief[layer] ?? { kind: "slab", z: 0 };
    const n = rest.length / 2;
    const f: Form = { rest, z: new Float32Array(n), n: new Float32Array(n * 3), back };
    for (let i = 0; i < n; i++) {
      const [x, y] = [rest[i * 2]!, rest[i * 2 + 1]!];
      f.z[i] = height(shape, x, y, back);
      f.n.set(normal(shape, x, y, back), i * 3);
    }
    return f;
  }

  bones(): Record<"root" | "chest" | "head" | "legL" | "legR", Mat> {
    const r = RIGS[this.character];
    const p = this.now;
    const px = 1 / r.unit;
    const hang: Pt = [r.middle[0], r.skull.c[1] - r.skull.ry * 0.6]; // held by the scruff
    let root = mul(around(r.ground, p.lean, 1, 1, p.x * px, p.y * px), around(r.ground, 0, p.sx, p.sy));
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

  /** Where the hand of an arm is, in picture pixels of the chest, and how it got there: it
   * swings round the shoulder, outwards, instead of cutting straight across the body. */
  private armPose(a: ArmRig, w: number, out: number, up: number) {
    const [sx, sy] = a.shoulder;
    const polar = (dx: number, dy: number) => ({ angle: Math.atan2(dx * a.side, dy), len: Math.hypot(dx, dy) }); // 0 hangs, pi/2 is out
    const rest = polar(a.hand[0] - sx, a.hand[1] - sy);
    const goal = polar(a.side * out * a.reach, -up * a.reach);
    let turn = goal.angle - rest.angle;
    if (turn < -Math.PI * 0.75) turn += Math.PI * 2; // behind the back is not a way up
    const angle = rest.angle + turn * w;
    const len = clamp(rest.len + (goal.len - rest.len) * w, rest.len * 0.42, rest.len * 1.75);
    const ux = Math.sin(angle) * a.side;
    const uy = Math.cos(angle);
    const tip: Pt = [sx + ux * len, sy + uy * len];
    return { tip, ux, uy, reach: len, rest: rest.len, angle: angle * a.side };
  }

  private arms() {
    const r = RIGS[this.character];
    const p = this.now;
    return {
      L: this.armPose(r.armL, p.armLw, p.armLout, p.armLup),
      R: this.armPose(r.armR, p.armRw, p.armRout, p.armRup),
    };
  }

  /** Where the corners of a layer's mesh are now, as the camera sees them, and the light on them.
   * ``out``: x, y, how much brighter, edge light, for each corner; in picture pixels. */
  deform(layer: LayerName, form: Form, out: Float32Array, t: number): void {
    const { rest } = form;
    const r = RIGS[this.character];
    const p = this.now;
    const b = this.bones();
    const sp = this.springs;
    const mirrored = Math.cos(p.spin) < 0 ? -1 : 1;
    const arms = layer.startsWith("arm") || layer.startsWith("hand") ? this.arms() : null;
    const turns = this.turns();
    const heady = HEADY.has(layer);
    const space = this.space();
    const thin = !ROUND.has(layer);
    const core = CORES[layer] !== undefined;
    const turnHead = turner(r.nape, turns.head, turns.headDown);
    const turnNormal = turner([0, 0, 0], turns.spin + turns.body + (heady ? turns.head : 0), turns.bodyDown + (heady ? turns.headDown : 0));
    const breath = sp.breath.v;
    const hatPivot: Pt = this.character === "berry" ? [549, 470] : [385, 250];
    for (let i = 0; i < rest.length; i += 2) {
      const x0 = rest[i]!;
      const y0 = rest[i + 1]!;
      let [x, y, z] = space.lift(x0, y0, form.z[i / 2]!);
      const [lx, ly] = [x - x0, y - y0];
      let m: Mat = ID;
      switch (layer) {
        case "scalp":
        case "trunk":
          m = layer === "scalp" ? b.head : b.chest;
          break;
        case "head":
        case "mouth": {
          if (layer === "head") {
            const [ex, ey] = this.looked(x0, y0);
            const [fx, fy] = this.fringed(x0, y0);
            [x, y] = [ex + fx + lx, ey + fy + ly];
          }
          [x, y, z] = turnHead([x, y, z]);
          m = b.head;
          break;
        }
        case "beret":
        case "hat": {
          [x, y, z] = turnHead([x, y, z]);
          const up = layer === "hat" ? sp.hatUp.v : sp.hatUp.v * 0.35;
          m = mul(b.head, around(hatPivot, sp.hat.v * 0.28 * mirrored + (layer === "hat" ? p.ears * 0.1 : 0), 1, 1, 0, -up / r.unit));
          break;
        }
        case "bowL":
        case "bowR": {
          const left = layer === "bowL";
          [x, y, z] = turnHead([x, y, z]);
          const flap = left ? sp.earL.v : -sp.earR.v;
          // The tips bend more than the roots, like ears.
          const far = clamp(Math.abs(x0 - 432) / 260, 0, 1);
          m = mul(b.head, around([432, 315], flap * (0.45 + 0.55 * far) * 0.8));
          break;
        }
        case "knot":
          [x, y, z] = turnHead([x, y, z]);
          m = b.head;
          break;
        case "clipL":
        case "clipR": {
          const left = layer === "clipL";
          [x, y, z] = turnHead([x, y, z]);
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
          const turned = turnHead([x, y, z]);
          z += (turned[2] - z) * (1 - 0.4 * s) - 60 * s * Math.abs(angle);
          [x, y] = at(around(root, angle), x + (turned[0] - x) * (1 - 0.5 * s), y + (turned[1] - y) * (1 - 0.65 * s));
          m = mix(b.head, b.chest, 0.62 * smooth(0, 0.6, s));
          break;
        }
        case "armL":
        case "armR": {
          const a = layer === "armL" ? r.armL : r.armR;
          const pose = layer === "armL" ? arms!.L : arms!.R;
          [x, y] = [x0, y0]; // measured along the sleeve, put into space below
          const ax = (a.hand[0] - a.shoulder[0]) / pose.rest;
          const ay = (a.hand[1] - a.shoulder[1]) / pose.rest;
          const s = ((x - a.shoulder[0]) * ax + (y - a.shoulder[1]) * ay) / pose.rest;
          const d = (y - a.shoulder[1]) * ax - (x - a.shoulder[0]) * ay;
          const k = pose.reach / pose.rest;
          const across = clamp(1 / Math.sqrt(k), 0.78, 1.18);
          const inside = clamp(s, 0, 1);
          const flex = (layer === "armL" ? sp.elbowL.v : sp.elbowR.v) * 0.55;
          const bend = (a.bend * (layer === "armL" ? p.armLw : p.armRw) * (1.2 - 0.5 * k) + flex) * 4 * inside * (1 - inside) * pose.rest;
          const along = s * pose.reach;
          const off = d * across + bend;
          x = a.shoulder[0] + pose.ux * along - pose.uy * off;
          y = a.shoulder[1] + pose.uy * along + pose.ux * off - 3.2 * breath;
          // A reaching arm comes towards the viewer; across the chest most of all.
          z += 26 * inside * (layer === "armL" ? p.armLw : p.armRw) + 70 * inside * Math.max(0, layer === "armL" ? -p.armLout : -p.armRout);
          [x, y, z] = space.lift(x, y, z);
          m = b.chest;
          break;
        }
        case "handL":
        case "handR": {
          const left = layer === "handL";
          const a = left ? r.armL : r.armR;
          const pose = left ? arms!.L : arms!.R;
          const { point, turn } = this.wrist(left ? "L" : "R", pose);
          const hx = x0 * (left ? -1 : 1) * a.scale;
          const hy = y0 * a.scale;
          x = point[0] + Math.cos(turn) * hx - Math.sin(turn) * hy;
          y = point[1] + Math.sin(turn) * hx + Math.cos(turn) * hy - 3.2 * breath;
          z += this.handDepth(left);
          [x, y, z] = space.lift(x, y, z);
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
          // She breathes: the chest widens, the shoulders come up.
          x += (x0 - r.waist[0]) * 0.011 * breath * up;
          y -= 3.2 * breath * up;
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
        z += (Math.hypot(sp.pullX.v, sp.pullY.v) * w * 0.6) / r.unit;
      }
      const seen = core ? this.filled(layer, m, x0, y0, space, turnHead) : space.see([qx, qy, z], layer);
      const at_ = i * 2;
      out[at_] = seen[0];
      out[at_ + 1] = seen[1];
      const j = (i / 2) * 3;
      const n: P3 = [form.n[j]!, form.n[j + 1]!, form.n[j + 2]!];
      const light = shade(n, turnNormal(n), form.back, thin);
      out[at_ + 2] = light.mul;
      out[at_ + 3] = light.add;
    }
  }

  /** From the skeleton's plane into the world, round her own axis, and through the camera. */
  private space() {
    const r = RIGS[this.character];
    const turns = this.turns();
    const cam = camera([r.ground[0], r.middle[1]], r.far);
    const root = this.bones().root;
    const axis = at(root, r.ground[0], r.waist[1]);
    const whole = turner([axis[0], axis[1], 0], turns.spin, 0);
    const upper = turner([axis[0], axis[1], 0], turns.body, turns.bodyDown);
    const planted = (layer: LayerName) => layer.startsWith("leg") || layer.startsWith("boot");
    const view = (p: P3, layer: LayerName): Pt => cam.see(whole(planted(layer) ? p : upper(p)));
    return { lift: cam.lift, see: view };
  }

  /** A corner of a core: round its centre, squeezed to the outline a round body has from here. */
  private filled(layer: LayerName, m: Mat, x: number, y: number, space: ReturnType<Puppet["space"]>, turnHead: (p: P3) => P3): Pt {
    const shape = RIGS[this.character].relief[CORES[layer]!]!;
    if (shape.kind !== "dome") return [x, y];
    const turns = this.turns();
    const yaw = turns.spin + turns.body + (layer === "scalp" ? turns.head : 0);
    const [rx, , rz] = shape.r;
    const wide = Math.hypot(rx * Math.cos(yaw), ((rz + (shape.back ?? rz)) / 2) * Math.sin(yaw)) / rx;
    const c: P3 = space.lift(shape.c[0], shape.c[1], shape.z);
    const p = layer === "scalp" ? turnHead(c) : c;
    const [qx, qy] = at(m, p[0], p[1]);
    const [sx, sy] = space.see([qx, qy, p[2]], layer);
    const [dx, dy] = [(x - shape.c[0]) * wide * 0.94, (y - shape.c[1]) * 0.95];
    return [sx + m[0] * dx + m[2] * dy, sy + m[1] * dx + m[3] * dy];
  }

  private handDepth(left: boolean): number {
    const p = this.now;
    return 40 * (left ? p.armLw : p.armRw) + 80 * Math.max(0, left ? -p.armLout : -p.armRout);
  }

  /** The fringe and the locks at the sides swing a little on their own. */
  private fringed(x: number, y: number): Pt {
    const r = RIGS[this.character];
    const { rx, ry, c } = r.skull;
    const [fx, fy] = r.face;
    const sp = this.springs;
    const fringe = ovalFalloff(x, y, fx, fy - ry * 0.33, rx * 0.74, ry * 0.24);
    const side = smooth(0.43, 0.88, Math.abs(x - fx) / rx) * ovalFalloff(x, y, fx, fy - ry * 0.12, rx * 1.9, ry * 0.74);
    return [sp.fringe.v * 34 * fringe + sp.tuft.v * 34 * side, Math.abs(sp.tuft.v) * -6 * side * (y > c[1] ? 1 : 0)];
  }

  private wrist(side: "L" | "R", pose: ReturnType<Puppet["armPose"]>): { point: Pt; turn: number } {
    const { visible } = this.hand(side);
    const offset = wristOffset(visible);
    const trail = side === "L" ? this.springs.wristL.v : this.springs.wristR.v;
    const turn = Math.atan2(pose.uy, pose.ux) + Math.PI / 2 + ((side === "L" ? this.now.armLturn : this.now.armRturn) + trail) * visible;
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
    const turns = this.turns();
    const turnHead = turner(r.nape, turns.head, turns.headDown);
    const space = this.space();
    const head = this.bones().head;
    const shape = r.relief.mouth!;
    return this.inUnits(
      localAffine((x, y) => {
        const p = turnHead(space.lift(x, y, height(shape, x, y, false)));
        const [qx, qy] = at(head, p[0], p[1]);
        return space.see([qx, qy, p[2]], "head");
      }, r.face),
    );
  }

  /** The transform of something worn, drawn around 0, 0, at a place of the 200 x 220 space and at
   * a depth. A card turns with her; a pin always shows its front. ``front``: 1 facing, -1 away. */
  pin(on: "head" | "body", [ux, uy]: Pt, z: number, card: boolean): { m: Mat; front: number } {
    const r = RIGS[this.character];
    const turns = this.turns();
    const head = on === "head";
    const turnHead = turner(r.nape, turns.head, turns.headDown);
    const space = this.space();
    const bones = this.bones();
    const bone = head ? bones.head : bones.chest;
    const here: Pt = [(ux - r.x) / r.unit, (uy - r.y) / r.unit];
    const [a, b, c, d, e, f] = localAffine((x, y) => {
      let p = space.lift(x, y, z);
      if (head) p = turnHead(p);
      const [qx, qy] = at(bone, p[0], p[1]);
      return space.see([qx, qy, p[2]], on);
    }, here);
    const px = (a * here[0] + c * here[1] + e) * r.unit + r.x;
    const py = (b * here[0] + d * here[1] + f) * r.unit + r.y;
    const front = head ? this.facing() : Math.cos(turns.spin + turns.body);
    if (card) return { m: [a, b, c, d, px, py], front };
    const size = Math.hypot(c, d);
    return { m: [d, -c, c, d, px, py].map((v, i) => (i < 4 && size < 0.05 ? (i === 0 || i === 3 ? 1 : 0) : v)) as Mat, front };
  }

  bodyTransform(): Mat {
    const r = RIGS[this.character];
    const space = this.space();
    const chest = this.bones().chest;
    const shape = r.relief.body!;
    return this.inUnits(
      localAffine((x, y) => {
        const p = space.lift(x, y, height(shape, x, y, false));
        const [qx, qy] = at(chest, p[0], p[1]);
        return space.see([qx, qy, p[2]], "body");
      }, r.waist),
    );
  }

  /** Where a hand is and which way it points (degrees), in the 200 x 220 space. */
  handPlace(side: "L" | "R"): { x: number; y: number; deg: number; visible: number } {
    const r = RIGS[this.character];
    const pose = side === "L" ? this.arms().L : this.arms().R;
    const chest = this.bones().chest;
    const { point, turn } = this.wrist(side, pose);
    const space = this.space();
    const depth = height(r.relief[side === "L" ? "handL" : "handR"]!, 0, 0, false) + this.handDepth(side === "L");
    const put = (x: number, y: number): Pt => {
      const p = space.lift(x, y, depth);
      const [qx, qy] = at(chest, p[0], p[1]);
      return space.see([qx, qy, p[2]], "handL");
    };
    const [x, y] = put(...point);
    const [ex, ey] = put(point[0] + Math.cos(turn), point[1] + Math.sin(turn));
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
