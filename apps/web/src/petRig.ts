import type { Character } from "./components/PetGirl";
import rigBoxes from "./assets/pet/rig.json";
import { frameAt, REST, type Aim, type Face, type Frame, type HandShape, type MotionId, type Place } from "./petMotions";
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
  /** Where the palm goes for each place: the hand on the left of the picture, the one on the right. */
  places: Record<Place, [Pt, Pt]>;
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
    armL: { shoulder: [400, 850], hand: [398, 1008], reach: 256, side: -1, bend: -0.16, scale: 1.07 },
    armR: { shoulder: [618, 830], hand: [640, 990], reach: 256, side: 1, bend: 0.16, scale: 1.07 },
    hairL: { root: [335, 800], tip: [120, 1180] },
    hairR: { root: [770, 780], tip: [850, 1240] },
    face: [505, 700], eyes: [[416, 722], [610, 712]], eyeSize: 52,
    skull: { c: [545, 455], rx: 455, ry: 430 },
    skirt: [980, 1100],
    order: ["hairL", "hairR", "beret", "scalp", "legL", "legR", "trunk", "body", "head", "mouth", "clipL", "clipR", "bowL", "bowR", "knot", "cuffL", "handL", "armL", "sleeveL", "cuffR", "handR", "armR", "sleeveR"],
    handShapes: rigBoxes.berry.hand.shapes as HandShape[],
    nape: [522, 730, -20], far: 3200,
    places: {
      eyes: [[418, 722], [612, 716]], cheeks: [[392, 792], [640, 784]], mouth: [[478, 782], [532, 782]], chin: [[456, 806], [556, 806]], brow: [[392, 664], [648, 656]],
      hat: [[280, 560], [770, 548]], clasp: [[490, 848], [528, 848]], belly: [[458, 985], [582, 985]], lap: [[474, 1020], [556, 1020]], sip: [[470, 830], [548, 830]], mic: [[456, 792], [556, 788]], book: [[398, 1004], [640, 1004]],
    },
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
    armL: { shoulder: [286, 700], hand: [278, 524], reach: 250, side: -1, bend: -0.1, scale: 0.91 },
    armR: { shoulder: [466, 662], hand: [688, 716], reach: 254, side: 1, bend: 0.12, scale: 0.91 },
    hairL: { root: [215, 520], tip: [110, 770] },
    hairR: { root: [590, 500], tip: [620, 670] },
    face: [385, 480], eyes: [[276, 456], [442, 441]], eyeSize: 44,
    skull: { c: [400, 310], rx: 330, ry: 310 },
    skirt: [740, 990],
    order: ["hairL", "hairR", "scalp", "boot2", "boot", "trunk", "body", "head", "mouth", "hat", "cuffR", "handR", "armR", "sleeveR", "cuffL", "handL", "armL", "sleeveL"],
    handShapes: rigBoxes.tide.hand.shapes as HandShape[],
    nape: [388, 520, -15], far: 2700,
    places: {
      eyes: [[280, 462], [440, 448]], cheeks: [[262, 524], [462, 510]], mouth: [[338, 518], [380, 516]], chin: [[330, 552], [402, 548]], brow: [[262, 396], [478, 382]],
      hat: [[190, 330], [556, 318]], clasp: [[362, 652], [400, 652]], belly: [[326, 748], [442, 748]], lap: [[340, 800], [428, 800]], sip: [[340, 566], [402, 566]], mic: [[318, 570], [420, 562]], book: [[268, 826], [470, 826]],
    },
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
const SLEEVE = rigBoxes.berry.sleeve;
const CUFF = 80; // half the opening's picture
/** Which side of the limb a layer is on, if it is one of the moving arm's. */
const limbSide = (layer: LayerName): "L" | "R" | null =>
  layer.startsWith("sleeve") || layer.startsWith("cuff") || layer.startsWith("hand") || layer.startsWith("arm") ? (layer.endsWith("L") ? "L" : "R") : null;

/** Which picture a layer shows (before expressions), and its box on the canvas. */
export function layerPicture(layer: LayerName): string {
  if (layer.startsWith("sleeve") || layer.startsWith("cuff")) return layer.slice(0, -1); // one picture for both arms
  return layer === "boot2" ? "boot" : layer === "scalp" ? "head-back" : layer === "trunk" ? "body" : layer;
}
export function layerBox(c: Character, layer: LayerName): [number, number, number, number] {
  if (layer === "handL" || layer === "handR") return [-HAND.wrist[0]!, -HAND.wrist[1]!, HAND.size - HAND.wrist[0]!, HAND.size - HAND.wrist[1]!];
  // Along the arm in thousandths of its length, across it in pixels.
  if (layer.startsWith("sleeve")) return [SLEEVE.s0 * 1000, -SLEEVE.half, SLEEVE.s1 * 1000, SLEEVE.half];
  if (layer.startsWith("cuff")) return [-CUFF, -CUFF, CUFF, CUFF];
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
export const CASTS = new Set<LayerName>(["head", "hat", "bowL", "bowR", "clipL", "clipR", "armL", "armR", "sleeveL", "sleeveR", "handL", "handR"]);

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
export const WAYS: Partial<Record<keyof Aim, [number, number, number]>> = {
  x: [4.5, 0.85, 1], turn: [2.4, 0.8, 0.4], lean: [3.4, 0.6, 0.8], chest: [4, 0.6, 0.9], head: [3.1, 0.52, 0.4], headX: [5, 0.7, 0.8], headY: [5, 0.6, 0.8],
  yaw: [2.7, 0.72, 0.5], pitch: [3, 0.65, 0.5], ears: [4.4, 0.32, 1], hatY: [5, 0.5, 0.8], eyes: [7, 0.8, 1],
  legL: [6, 0.75, 1], legR: [6, 0.75, 1], kickL: [5, 0.6, 1], kickR: [5, 0.6, 1],
  armLout: [4.2, 0.66, 1], armLup: [4.2, 0.62, 1], armLturn: [4.6, 0.6, 0.8], armLroll: [4.4, 0.8, 1], armLw: [2.6, 0.95, 0],
  armRout: [4.2, 0.66, 1], armRup: [4.2, 0.62, 1], armRturn: [4.6, 0.6, 0.8], armRroll: [4.4, 0.8, 1], armRw: [2.6, 0.95, 0],
};
/** These are exact: a jump is a jump. */
const EXACT = new Set<keyof Aim>(["y", "sx", "sy", "spin", "roll"]);

/** How grown up she is (DESIGN 五只桌宠与形态, owner 2026-11-26: the girls are little girls when
 * young): her whole size, how much shorter the body is, and how big the head is for that body. */
export type Growth = { size: number; tall: number; head: number };
export const GROWN: Growth = { size: 1, tall: 1, head: 1 };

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
  private lid = 1; // how far the lids are open on the way from one look to another
  private eye = { x: 0, y: 0 };
  private grabbed: { x: number; y: number } | null = null;
  private headAt: Pt | null = null;
  private lastSpin = 0;
  private lastRoll = 0;
  private key = "";
  private since = 0;

  constructor(
    readonly character: Character,
    readonly growth: Growth = GROWN,
  ) {}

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
    const own = input.motion !== null;
    const look = this.whereTo(t, input.look, own);
    const target: Aim = {
      ...aim,
      yaw: aim.yaw + look.x * (own ? 0.35 : 0.95),
      pitch: aim.pitch + look.y * (own ? 0.25 : 0.8),
      lean: aim.lean + look.x * (own ? 0 : 0.02),
    };
    this.reachFor(target, "L", aim.atL);
    this.reachFor(target, "R", aim.atR);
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
    this.lids(dt);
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

  /** The lids come down, the look changes behind them, and they open again. */
  private lids(dt: number): void {
    const wanted: Face = this.blink && (this.frame.face ?? "open") === "open" ? "closed" : (this.frame.face ?? "open");
    if (wanted !== this.shownFace) {
      this.lid = Math.max(0, this.lid - dt / 0.055);
      if (this.lid <= 0 || this.shownFace === "closed" || this.shownFace === "happy") {
        this.shownFace = wanted;
        this.lid = 0;
      }
    } else this.lid = Math.min(1, this.lid + dt / 0.11);
  }

  /** The head picture to show. */
  face(): Face {
    return this.shownFace;
  }

  hand(side: "L" | "R"): { shape: HandShape; visible: number } {
    const w = side === "L" ? this.now.armLw : this.now.armRw;
    const shape = (side === "L" ? this.frame.handL : this.frame.handR) ?? "relax";
    // Rolled round the forearm, a flat hand is seen from its edge for a moment.
    const roll = side === "L" ? this.now.armLroll : this.now.armRroll;
    const edge = (shape === "open" || shape === "relax" || shape === "cup") && Math.abs(Math.cos(roll)) < 0.42;
    return { shape: edge ? "side" : shape, visible: smooth(0.1, 0.36, w) };
  }

  /** How much of a layer shows: the folded arm of the picture gives way to the moving one. */
  shown(layer: LayerName): number {
    const side = limbSide(layer);
    if (!side) return 1;
    const w = side === "L" ? this.now.armLw : this.now.armRw;
    if (layer.startsWith("arm")) return 1 - smooth(0.16, 0.34, w);
    return smooth(0.08, 0.2, w);
  }

  /** How she stands in space: the whole figure, the upper body on top of it, the head on top of that. */
  private turns(): { spin: number; body: number; bodyDown: number; head: number; headDown: number } {
    const yaw = clamp(this.now.yaw, -1.6, 1.6);
    const pitch = clamp(this.now.pitch, -1.6, 1.6);
    // Edge-on is the least of her: she hurries through it.
    const spin = this.now.spin - 0.36 * Math.sin(2 * this.now.spin) + this.now.turn;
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
      if (limbSide(layer)) {
        // A hand reaching across the front passes over the other arm.
        const across = layer.endsWith("R") ? p.armRw * Math.max(0, -p.armRout) : p.armLw * Math.max(0, -p.armLout);
        key = (layer.startsWith("arm") ? 247 : layer.startsWith("cuff") ? 249 : layer.startsWith("hand") ? 250 : 252) * c + across * 60 * c - (layer.endsWith("R") ? 1 : -1) * 150 * Math.sin(yaw) + (layer.endsWith("R") === (this.character === "berry") ? 4 : 0) * c;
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
    const g = this.growth;
    let root = mul(around(r.ground, p.lean, 1, 1, p.x * px, p.y * px), around(r.ground, 0, p.sx * g.size, p.sy * g.size * g.tall));
    if (Math.abs(this.springs.swing.v) > 1e-3) root = mul(around(hang, this.springs.swing.v), root);
    if (p.roll) root = mul(root, around(r.middle, p.roll));
    const chest = mul(root, around(r.waist, p.chest));
    // A child's head is big for her body: undo the body's shortening and make it bigger, at the neck.
    const head = mul(
      mul(chest, around(r.neck, p.head, 1, 1, p.headX * px, p.headY * px)),
      around(r.neck, 0, g.head, g.head / g.tall),
    );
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
  /** A hand that goes to a place on her: out and up of its wrist, the hand pointing up and in. */
  private reachFor(target: Aim, side: "L" | "R", to: [Place, number] | undefined): void {
    if (!to || to[1] <= 0) return;
    const r = RIGS[this.character];
    const a = side === "L" ? r.armL : r.armR;
    const [px, py] = r.places[to[0]][side === "L" ? 0 : 1];
    const low = to[0] === "lap" || to[0] === "belly" || to[0] === "book";
    const wx = px + a.side * (low ? 34 : 20) * a.scale;
    const wy = py + (low ? -34 : 54) * a.scale;
    const out = ((wx - a.shoulder[0]) * a.side) / a.reach;
    const up = (a.shoulder[1] - wy) / a.reach;
    const [o, u] = [`arm${side}out`, `arm${side}up`] as ["armLout", "armLup"];
    target[o] += (out - target[o]) * to[1];
    target[u] += (up - target[u]) * to[1];
  }

  /** Where the hand is asked to be, on the way from where it rests: round the shoulder, in an arc. */
  private armPose(a: ArmRig, w: number, out: number, up: number) {
    const [sx, sy] = a.shoulder;
    const polar = (dx: number, dy: number) => ({ angle: Math.atan2(dx * a.side, dy), len: Math.hypot(dx, dy) }); // 0 hangs, pi/2 is out
    const rest = polar(a.hand[0] - sx, a.hand[1] - sy);
    const goal = polar(a.side * out * a.reach, -up * a.reach);
    let turn = goal.angle - rest.angle;
    if (turn < -Math.PI * 0.75) turn += Math.PI * 2; // behind the back is not a way up
    const angle = rest.angle + turn * w;
    const len = clamp(rest.len + (goal.len - rest.len) * w, a.reach * 0.36, a.reach * 0.99);
    const ux = Math.sin(angle) * a.side;
    const uy = Math.cos(angle);
    const tip: Pt = [sx + ux * len, sy + uy * len];
    return { tip, ux, uy, reach: len, rest: rest.len, angle: angle * a.side };
  }

  /** The moving arm: upper arm and forearm of fixed length, the elbow out and down, as a curve from
   * the shoulder (0) to the wrist (1). */
  private limb(side: "L" | "R") {
    const a = side === "L" ? RIGS[this.character].armL : RIGS[this.character].armR;
    const pose = side === "L" ? this.arms().L : this.arms().R;
    const flex = side === "L" ? this.springs.elbowL.v : this.springs.elbowR.v;
    const [sx, sy] = a.shoulder;
    const half = a.reach / 2;
    const h = Math.sqrt(Math.max(0, half * half - (pose.reach / 2) ** 2));
    const n: Pt = [-pose.uy, pose.ux];
    // An elbow hangs down and away from the body; where that says nothing, the arm is nearly straight.
    const way = clamp((n[0] * a.side * 0.5 + n[1] * 0.87) * 3.2, -1, 1);
    const push = (way * h + flex * a.reach * 0.16) * 1.06;
    const c: Pt = [sx + pose.ux * (pose.reach / 2) + n[0] * push, sy + pose.uy * (pose.reach / 2) + n[1] * push];
    const N = 24;
    const pts: Pt[] = [];
    const run: number[] = [0];
    for (let i = 0; i <= N; i++) {
      const t = i / N;
      const [p, q, r] = [(1 - t) * (1 - t), 2 * t * (1 - t), t * t];
      pts.push([p * sx + q * c[0] + r * pose.tip[0], p * sy + q * c[1] + r * pose.tip[1]]);
      if (i) run.push(run[i - 1]! + Math.hypot(pts[i]![0] - pts[i - 1]![0], pts[i]![1] - pts[i - 1]![1]));
    }
    const whole = run[N]!;
    const tangent = (i: number): Pt => {
      const [p, q] = [pts[Math.max(0, i - 1)]!, pts[Math.min(N, i + 1)]!];
      const l = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1;
      return [(q[0] - p[0]) / l, (q[1] - p[1]) / l];
    };
    // How sharply it bends, evened out along the arm: cloth does not crease at one point.
    const bends: number[] = [];
    for (let i = 0; i <= N; i++) {
      const [t0, t1] = [tangent(Math.max(0, i - 2)), tangent(Math.min(N, i + 2))];
      bends.push((t0[0] * t1[1] - t0[1] * t1[0]) / (run[Math.min(N, i + 2)]! - run[Math.max(0, i - 2)]! || 1));
    }
    /** The place ``s`` along the arm, its direction, and how sharply it bends there. */
    const along = (s: number): { p: Pt; d: Pt; bend: number } => {
      const want = clamp(s, 0, 1) * whole;
      let i = 1;
      while (i < N && run[i]! < want) i++;
      const f = (want - run[i - 1]!) / (run[i]! - run[i - 1]! || 1);
      const [p, q] = [pts[i - 1]!, pts[i]!];
      const [t0, t1] = [tangent(i - 1), tangent(i)];
      const dx = t0[0] + (t1[0] - t0[0]) * f;
      const dy = t0[1] + (t1[1] - t0[1]) * f;
      const l = Math.hypot(dx, dy) || 1;
      const over = (s - clamp(s, 0, 1)) * whole; // past the ends it goes straight on
      const d: Pt = [dx / l, dy / l];
      return {
        p: [p[0] + (q[0] - p[0]) * f + d[0] * over, p[1] + (q[1] - p[1]) * f + d[1] * over],
        d,
        bend: bends[i - 1]! + (bends[i]! - bends[i - 1]!) * f,
      };
    };
    return { along, side: a.side, scale: a.scale };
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
    const p_ = p;
    const mine = limbSide(layer);
    const limb = mine && !layer.startsWith("arm") ? this.limb(mine) : null;
    const wrist = mine && layer.startsWith("hand") ? this.wrist(mine) : null;
    const across = mine ? Math.max(0, mine === "L" ? -p_.armLout : -p_.armRout) : 0;
    /** A place on the arm as it is seen, and from there so far along it and so far across: an arm is
     * round, so from any side it is as wide as it is. */
    const frames = new Map<number, [number, number, number, number, number]>();
    /** ``key``: corners with the same one are at the same place along the arm, worked out once. */
    const cloth = (key: number, pt: Pt, d: Pt, depth: number, along: number, off: number): Pt => {
      const known = frames.get(key);
      if (known) return [known[0] + (known[2] * along - known[3] * off * flip) * known[4], known[1] + (known[3] * along + known[2] * off * flip) * known[4]];
      const put = (x: number, y: number): Pt => {
        const l = space.lift(x, y - 3.2 * breath, depth);
        const [qx, qy] = at(b.chest, l[0], l[1]);
        return space.see([qx, qy, l[2]], layer);
      };
      const c = put(pt[0], pt[1]);
      const e = put(pt[0] + d[0] * 20, pt[1] + d[1] * 20);
      const o = put(pt[0], pt[1] + 20); // her own size and tilt here
      const size = Math.hypot(o[0] - c[0], o[1] - c[1]) / 20;
      let [dx, dy] = [e[0] - c[0], e[1] - c[1]];
      const len = Math.hypot(dx, dy);
      // Pointing at the viewer or away: it has no direction left, it hangs as her body does.
      const k = clamp(len / (20 * size), 0, 1);
      if (k < 0.3) {
        dx += ((o[0] - c[0]) * (0.3 - k)) / 0.3;
        dy += ((o[1] - c[1]) * (0.3 - k)) / 0.3;
      }
      const n = Math.hypot(dx, dy) || 1;
      [dx, dy] = [dx / n, dy / n];
      frames.set(key, [c[0], c[1], dx, dy, size]);
      return [c[0] + (dx * along - dy * off * flip) * size, c[1] + (dy * along + dx * off * flip) * size];
    };
    const flip = Math.cos(p.spin + p.turn) < 0 ? -1 : 1;
    const parts = new Map<number, { p: Pt; d: Pt; bend: number }>();
    const rim = layer.startsWith("cuff") && limb ? limb.along(0.985) : null;
    const reliefOf = (k: "L" | "R") => r.relief[k === "L" ? "armL" : "armR"] as { z: number };
    for (let i = 0; i < rest.length; i += 2) {
      const x0 = rest[i]!;
      const y0 = rest[i + 1]!;
      let [x, y, z] = space.lift(x0, y0, form.z[i / 2]!);
      const [lx, ly] = [x - x0, y - y0];
      let m: Mat = ID;
      let direct: Pt | null = null;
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
        case "sleeveL":
        case "sleeveR": {
          let part = parts.get(x0);
          if (!part) {
            part = limb!.along(x0 / 1000);
            parts.set(x0, part);
          }
          const { p, d, bend } = part;
          // On the inside of the elbow the cloth folds, it does not turn over.
          let off = y0 * limb!.side * 0.9;
          if (off * bend > 0) {
            const room = 0.86 / Math.max(Math.abs(bend), 1e-6);
            off = room * Math.tanh(off / room);
          }
          const inside = clamp(x0 / 1000, 0, 1);
          z = reliefOf(mine!).z + 40 * inside + 70 * inside * across;
          direct = cloth(x0, p, d, z, 0, off);
          break;
        }
        case "cuffL":
        case "cuffR": {
          const { p, d } = rim!;
          direct = cloth(0, p, d, reliefOf(mine!).z + 36 + 70 * across, y0 * 0.9, x0);
          break;
        }
        case "handL":
        case "handR": {
          const left = layer === "handL";
          const a = left ? r.armL : r.armR;
          const { point, dir, bend } = wrist!;
          const roll = Math.cos(left ? p_.armLroll : p_.armRroll);
          const hx = x0 * (left ? -1 : 1) * a.scale * Math.sign(roll || 1) * Math.max(0.62, Math.abs(roll));
          const hy = y0 * a.scale;
          // Fingers up is along the forearm, bent at the wrist.
          const along = Math.sin(bend) * hx * -1 - Math.cos(bend) * hy;
          const side = Math.cos(bend) * hx - Math.sin(bend) * hy;
          direct = cloth(0, point, dir, z + this.handDepth(left), along, side);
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
      const seen = direct ?? (core ? this.filled(layer, m, x0, y0, space, turnHead) : space.see([qx, qy, z], layer));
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
    const [dx, dy] = [(x - shape.c[0]) * wide * 0.94, (y - shape.c[1]) * (layer === "scalp" && y > shape.c[1] ? 0.8 : 0.95)]; // not out under the chin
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

  /** The wrist, inside the cuff, and which way the hand points: with the forearm, as far as a wrist bends. */
  private wrist(side: "L" | "R"): { point: Pt; dir: Pt; bend: number; turn: number } {
    const { visible } = this.hand(side);
    const { p, d } = this.limb(side).along(0.95);
    const trail = side === "L" ? this.springs.wristL.v : this.springs.wristR.v;
    const asked = ((side === "L" ? this.now.armLturn : this.now.armRturn) + trail) * visible;
    const bend = 1.15 * Math.tanh(asked / 1.15);
    const offset = wristOffset(visible);
    return { point: [p[0] + d[0] * offset, p[1] + d[1] * offset], dir: d, bend, turn: Math.atan2(d[1], d[0]) + Math.PI / 2 + bend };
  }

  /** The eyes: the iris slides towards the mouse, and the whole eye opens or narrows. */
  private looked(x: number, y: number): Pt {
    const r = RIGS[this.character];
    const open = this.now.eyes * (this.shownFace === "open" || this.shownFace === "wink" ? 0.2 + 0.8 * this.lid : 1);
    let [ox, oy] = [0, 0];
    for (const [ex, ey] of r.eyes) {
      const dx = (x - ex) / r.eyeSize;
      const dy = (y - ey) / r.eyeSize;
      const d = dx * dx + dy * dy;
      if (d > 9) continue; // nothing of an eye reaches here
      const iris = Math.exp(-d * 2.6);
      const lid = Math.exp(-d * 0.8);
      ox += this.eye.x * r.eyeSize * 0.17 * iris;
      oy += this.eye.y * r.eyeSize * 0.14 * iris + (y - ey) * (open - 1) * lid;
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
    const chest = this.bones().chest;
    const { point, turn } = this.wrist(side);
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
