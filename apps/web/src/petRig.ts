import type { Character, PetMicro, PetPose, PetZone } from "./components/PetGirl";
import rigBoxes from "./assets/pet/rig.json";

/* The puppet (DESIGN §6 形象, owner 2026-11-23): the owner's two pictures in layers (back hair,
 * body, arms, head; art/pet/tools) on one skeleton. Every layer is a mesh; its corners follow
 * bones, so the head always goes where the body goes, hair and skirt lag behind like cloth,
 * and the arms really swing. Plain numbers here; petCanvas.ts draws them. */

export type LayerName = "hairL" | "hairR" | "body" | "armL" | "armR" | "head";
type Pt = [number, number];
/** a b c d e f, as in canvas: x' = a x + c y + e, y' = b x + d y + f. */
export type Mat = [number, number, number, number, number, number];

type Rig = {
  width: number;
  height: number;
  /** Units of the shared 200 x 220 space per picture pixel, and where the picture starts. */
  unit: number;
  x: number;
  y: number;
  ground: Pt;
  hip: Pt;
  waist: Pt;
  neck: Pt;
  shoulderL: Pt;
  shoulderR: Pt;
  elbowL: Pt;
  elbowR: Pt;
  /** Angle of a fully raised arm (radians, clockwise on screen). */
  raiseL: number;
  raiseR: number;
  /** Angle of an arm waved to and fro. */
  wag: number;
  /** How much longer a raised arm is: short sleeves must reach past the cheeks. */
  reach: number;
  rootL: Pt;
  rootR: Pt;
  tipL: Pt;
  tipR: Pt;
  face: Pt;
  skull: { c: Pt; rx: number; ry: number };
  /** Where the skirt starts and ends, and where the legs part. */
  skirt: [number, number];
  legs: { top: number; part: number; kick: boolean };
  order: LayerName[];
};

// Read off the layer pictures (art/pet/tools/layers.py).
export const RIGS: Record<Character, Rig> = {
  berry: {
    ...box("berry"),
    unit: 0.1625,
    x: 9.5,
    y: -3.7,
    ground: [525, 1296],
    hip: [525, 1080],
    waist: [525, 985],
    neck: [505, 812],
    shoulderL: [384, 866],
    shoulderR: [632, 842],
    elbowL: [392, 940],
    elbowR: [640, 912],
    raiseL: 1.75,
    raiseR: -1.75,
    wag: 0.34,
    reach: 0.3,
    rootL: [335, 800],
    rootR: [770, 780],
    tipL: [120, 1180],
    tipR: [850, 1240],
    face: [505, 700],
    skull: { c: [545, 455], rx: 455, ry: 430 },
    skirt: [980, 1100],
    legs: { top: 1120, part: 494, kick: true },
    order: ["hairL", "hairR", "body", "head", "armL", "armR"],
  },
  tide: {
    ...box("tide"),
    unit: 0.1855,
    x: 26.1,
    y: 4.7,
    ground: [395, 1030],
    hip: [385, 760],
    waist: [385, 668],
    neck: [382, 560],
    shoulderL: [272, 700],
    shoulderR: [462, 655],
    elbowL: [282, 610],
    elbowR: [570, 725],
    raiseL: -0.75,
    raiseR: -0.95,
    wag: 0.28,
    reach: 0,
    rootL: [215, 520],
    rootR: [590, 500],
    tipL: [110, 770],
    tipR: [620, 670],
    face: [385, 480],
    skull: { c: [400, 310], rx: 330, ry: 310 },
    skirt: [740, 990],
    legs: { top: 965, part: 395, kick: false },
    order: ["hairL", "hairR", "body", "head", "armR", "armL"],
  },
};

function box(c: Character): { width: number; height: number } {
  return { width: rigBoxes[c].width, height: rigBoxes[c].height };
}

export function layerBox(c: Character, layer: LayerName): [number, number, number, number] {
  return rigBoxes[c].boxes[layer] as [number, number, number, number];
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
const smooth = (a: number, b: number, x: number): number => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};
const THIN = 0.34; // the narrowest a turning figure gets
const clamp = (v: number, lo: number, hi: number): number => Math.max(lo, Math.min(hi, v));

// ------------------------------------------------------------------ poses

/** What a pose asks for; lengths in the 200 x 220 space, angles in radians, arms 0..1 raised. */
type Aim = {
  x: number;
  y: number;
  lean: number;
  sx: number;
  sy: number;
  spin: number;
  chest: number;
  head: number;
  headY: number;
  yaw: number;
  pitch: number;
  armL: number;
  armR: number;
  wagL: number;
  wagR: number;
  bendL: number;
  bendR: number;
  legL: number;
  legR: number;
};

const REST: Aim = {
  x: 0, y: 0, lean: 0, sx: 1, sy: 1, spin: 0, chest: 0, head: 0, headY: 0, yaw: 0, pitch: 0,
  armL: 0, armR: 0, wagL: 0, wagR: 0, bendL: 0, bendR: 0, legL: 0, legR: 0,
};

/** One hop: height 0..1 and the squash at both ends. */
function hop(phase: number): { up: number; sx: number; sy: number } {
  const p = phase - Math.floor(phase);
  const ground = 0.16;
  if (p < ground || p > 1 - ground) {
    const k = Math.sin((Math.PI * (p < ground ? p / ground : (1 - p) / ground)) / 1);
    return { up: 0, sx: 1 + 0.09 * k, sy: 1 - 0.12 * k };
  }
  const q = (p - ground) / (1 - 2 * ground);
  const up = 4 * q * (1 - q);
  return { up, sx: 1 - 0.05 * up, sy: 1 + 0.07 * up };
}

/** Where everything should be: ``t`` seconds since the start, ``s`` seconds into this action. */
export function aimFor(pose: PetPose, micro: PetMicro, zone: PetZone | null, look: { x: number; y: number }, t: number, s: number): Aim {
  const breath = Math.sin(t * 2.2);
  const shift = Math.sin(t * 0.85);
  const a: Aim = {
    ...REST,
    sy: 1 + 0.009 * breath,
    lean: 0.02 * shift,
    chest: 0.022 * Math.sin(t * 0.85 - 0.5),
    head: -0.045 * Math.sin(t * 0.85 - 0.9),
    headY: -0.5 * breath,
    armL: 0.03 + 0.03 * breath,
    armR: 0.03 + 0.03 * breath,
    yaw: clamp(look.x, -1, 1),
    pitch: clamp(look.y, -1, 1),
  };
  const beat = (w: number): number => Math.sin(s * w);
  const jump = (period: number, height: number, times: number, arms: number): number => {
    const n = s / period;
    if (n >= times) return 0;
    const h = hop(n);
    a.y = -height * h.up;
    a.sx *= h.sx;
    a.sy *= h.sy;
    a.armL = Math.max(a.armL, arms * smooth(0, 0.5, h.up));
    a.armR = Math.max(a.armR, arms * smooth(0, 0.5, h.up));
    a.legL = 0.35 * h.up;
    a.legR = -0.35 * h.up;
    return n;
  };

  switch (pose) {
    case "wave":
      a.armR = 0.92;
      a.wagR = beat(11);
      a.lean = -0.07 + 0.035 * beat(5.5);
      a.chest = 0.05 * beat(5.5);
      a.head = 0.1 + 0.06 * Math.sin(s * 5.5 + 0.6);
      a.y = -2.5 * Math.abs(beat(5.5));
      break;
    case "hop":
      jump(0.62, 24, 3, 0.75);
      a.head = 0.06 * beat(10);
      break;
    case "cheer": {
      const n = jump(0.72, 34, 3, 1);
      a.wagL = 0.5 * beat(16);
      a.wagR = 0.5 * beat(16 + 1);
      if (n >= 1 && n < 2) a.spin = Math.PI * 2 * smooth(0.12, 0.88, n - 1);
      if (n === 0) {
        a.armL = a.armR = 0.8;
        a.y = -2 * Math.abs(beat(7));
      }
      break;
    }
    case "nod":
      a.pitch = 0.9 * Math.abs(beat(6.5));
      a.headY = 5 * Math.abs(beat(6.5));
      a.chest = 0.04 * Math.abs(beat(6.5));
      a.armL = a.armR = 0.25;
      break;
    case "question":
      a.head = 0.2 + 0.03 * beat(1.7);
      a.lean = 0.05;
      a.armR = 0.4;
      a.bendR = -0.5;
      break;
    case "think":
      a.head = -0.15 + 0.04 * beat(1.3);
      a.pitch = -0.7;
      a.yaw = 0.5;
      a.armL = 0.5;
      a.bendL = 0.7;
      a.lean = -0.04;
      a.legR = 0.12 * Math.max(0, beat(5));
      break;
    case "coy":
      a.chest = 0.13 * beat(3.6);
      a.lean = 0.07 * beat(3.6);
      a.x = 4 * beat(3.6);
      a.head = 0.14 * Math.sin(s * 3.6 + 0.7);
      a.armL = a.armR = 0.22;
      a.bendL = 0.9;
      a.bendR = -0.9;
      a.yaw = 0.5 * beat(3.6);
      break;
    case "pout": {
      const fit = Math.exp(-((s % 1.8) * 3));
      a.x = 3.2 * Math.sin(s * 30) * fit;
      a.head = -0.1 + 0.05 * Math.sin(s * 30) * fit;
      a.pitch = 0.5;
      a.armL = a.armR = 0.28 + 0.18 * Math.abs(beat(8)) * fit;
      a.legR = 0.4 * Math.max(0, beat(9)) * fit;
      a.sy = 0.985;
      break;
    }
    case "pat":
      a.sy = 0.94 + 0.03 * beat(7);
      a.sx = 1.05 - 0.02 * beat(7);
      a.head = 0.07 * beat(3.5);
      a.headY = 3 + 2 * beat(7);
      a.pitch = 0.5;
      a.armL = a.armR = 0.2;
      break;
    case "shy":
      a.yaw = -0.9;
      a.pitch = 0.7;
      a.head = -0.18 + 0.02 * beat(2);
      a.lean = -0.06;
      a.chest = -0.07;
      a.armL = 0.42;
      a.armR = 0.42;
      a.bendL = 1.1;
      a.bendR = -1.1;
      a.x = -3;
      break;
    case "sleep":
      a.head = 0.2 + 0.035 * Math.sin(t * 1.3);
      a.headY = 5 + 1.5 * Math.sin(t * 1.3);
      a.pitch = 0.9;
      a.yaw = 0;
      a.sy = 0.975 + 0.016 * Math.sin(t * 1.3);
      a.lean = 0.03 * Math.sin(t * 0.65);
      break;
    case "write":
      a.pitch = 0.8;
      a.head = 0.07 + 0.03 * beat(2.2);
      a.armR = 0.22 + 0.05 * beat(13);
      a.bendR = -0.7 + 0.12 * beat(13);
      a.armL = 0.15;
      a.bendL = 0.5;
      a.chest = 0.03;
      break;
    case "read":
      a.pitch = 0.8;
      a.head = 0.06 * beat(0.9);
      a.armL = a.armR = 0.25;
      a.bendL = 0.8;
      a.bendR = -0.8;
      break;
    case "paper":
      a.armR = 0.55 + 0.04 * beat(2.2);
      a.head = 0.08;
      a.yaw = 0.4;
      break;
    case "watch":
      a.armL = 0.5;
      a.bendL = 0.6;
      a.head = -0.12 + 0.02 * beat(2);
      a.pitch = 0.5;
      a.legR = 0.35 * Math.max(0, beat(9));
      break;
  }

  if (pose === "idle") {
    switch (micro) {
      case "look":
        a.yaw = beat(2.6);
        a.head = 0.06 * beat(2.6);
        a.chest = 0.05 * beat(2.6);
        break;
      case "sway":
        a.chest = 0.12 * beat(4);
        a.lean = 0.07 * beat(4);
        a.x = 5 * beat(4);
        a.head = -0.1 * Math.sin(s * 4 + 0.5);
        break;
      case "tilt":
        a.head = 0.24 * Math.sin(Math.min(1, s / 1.8) * Math.PI);
        a.lean = 0.04 * Math.sin(Math.min(1, s / 1.8) * Math.PI);
        break;
      case "hum":
        a.y = -3 * Math.abs(beat(5));
        a.head = 0.12 * beat(5);
        a.chest = 0.06 * beat(5);
        a.armL = a.armR = 0.18;
        break;
      case "yawn":
        a.armL = 0.6;
        a.bendL = 0.6;
        a.pitch = -0.8;
        a.head = -0.1;
        a.sy *= 1.025;
        break;
      case "stretch":
        a.armL = a.armR = smooth(0, 0.5, s);
        a.sy *= 1 + 0.07 * Math.sin(Math.min(1, s / 1.8) * Math.PI);
        a.sx *= 0.97;
        a.pitch = -0.6;
        a.lean = 0.05 * beat(3);
        break;
      case "special":
        a.pitch = -0.2;
        a.legL = 0.55 * Math.max(0, beat(7));
        a.lean = 0.04 * beat(7);
        a.armR = 0.4;
        break;
      case "spin":
        a.spin = Math.PI * 2 * smooth(0.1, 0.9, s / 1.1);
        a.y = -14 * Math.sin(Math.min(1, s / 1.1) * Math.PI);
        a.armL = a.armR = 0.45;
        break;
      case "jump":
        jump(0.75, 32, 1, 0.9);
        break;
      case "dance":
        a.x = 12 * beat(4.2);
        a.lean = 0.13 * beat(4.2);
        a.chest = -0.13 * beat(4.2);
        a.head = 0.15 * Math.sin(s * 4.2 + 0.8);
        a.y = -8 * Math.abs(beat(4.2));
        a.armL = 0.45 + 0.4 * beat(8.4);
        a.armR = 0.45 - 0.4 * beat(8.4);
        a.legL = 0.3 * Math.max(0, beat(4.2));
        a.legR = -0.3 * Math.max(0, -beat(4.2));
        break;
      case "wave":
        a.armR = 0.85;
        a.wagR = beat(11);
        a.lean = -0.05;
        a.head = 0.1;
        break;
    }
    switch (zone) {
      case "head":
        a.sy *= 0.96 + 0.02 * beat(7);
        a.pitch = 0.4;
        a.head = 0.06 * beat(3.5);
        break;
      case "hair":
        a.chest = 0.09 * beat(5);
        a.head = -0.07 * beat(5);
        a.lean = 0.05 * beat(5);
        break;
      case "belly":
        a.sx *= 1 + 0.05 * Math.sin(s * 16) * Math.exp(-s * 1.6);
        a.sy *= 1 - 0.05 * Math.sin(s * 16) * Math.exp(-s * 1.6);
        a.armL = a.armR = 0.35;
        a.y = -3 * Math.abs(beat(8)) * Math.exp(-s);
        break;
      case "face":
        a.head = -0.12;
        a.lean = -0.04;
        a.pitch = -0.3;
        break;
      case "hand":
        a.armR = 0.9;
        a.wagR = beat(10);
        a.lean = -0.05;
        break;
    }
  }
  return a;
}

// ------------------------------------------------------------------ the living puppet

type Spring = { v: number; s: number };
const spring = (): Spring => ({ v: 0, s: 0 });
function step(sp: Spring, target: number, k: number, c: number, dt: number): number {
  sp.s += (k * (target - sp.v) - c * sp.s) * dt;
  sp.v += sp.s * dt;
  return sp.v;
}

/** The state of one puppet between frames: the aim eased, and the cloth that lags behind. */
export class Puppet {
  now: Aim = { ...REST };
  private hairL = spring();
  private hairR = spring();
  private skirt = spring();
  private flare = spring();
  private tuft = spring();
  private hat = spring();
  private headAt: Pt | null = null;
  private lastSpin = 0;
  private key = "";
  private since = 0;

  constructor(readonly character: Character) {}

  /** Advance to time ``t`` (seconds). Poses ease into each other; jumps and spins are exact. */
  tick(t: number, dt: number, pose: PetPose, micro: PetMicro, zone: PetZone | null, look: { x: number; y: number }): void {
    // A blink only closes the eyes; it must not restart what the body is doing.
    const key = `${pose}|${micro === "blink" ? "" : (micro ?? "")}|${zone ?? ""}`;
    if (key !== this.key) {
      this.key = key;
      this.since = t;
    }
    const aim = aimFor(pose, micro, zone, look, t, t - this.since);
    const rate: Partial<Record<keyof Aim, number>> = { y: 45, sx: 30, sy: 30, wagL: 40, wagR: 40, yaw: 7, pitch: 7, head: 9, lean: 10, chest: 9 };
    for (const k of Object.keys(REST) as (keyof Aim)[]) {
      if (k === "spin") continue;
      this.now[k] += (aim[k] - this.now[k]) * (1 - Math.exp(-dt * (rate[k] ?? 12)));
    }
    this.now.spin = aim.spin;

    const rig = RIGS[this.character];
    const head = at(this.bones().head, rig.skull.c[0], rig.skull.c[1]);
    const last = this.headAt ?? head;
    this.headAt = head;
    const h = Math.max(dt, 1 / 240);
    const vx = clamp(((head[0] - last[0]) * rig.unit) / h, -260, 260);
    const vy = clamp(((head[1] - last[1]) * rig.unit) / h, -320, 320);
    const turn = clamp((this.now.spin - this.lastSpin) / h, -12, 12);
    this.lastSpin = this.now.spin;
    // Cloth swings the other way; falling lifts it, and turning throws it outwards.
    const lift = clamp(vy * 0.0022, -0.16, 0.42) + Math.abs(turn) * 0.035;
    const drag = clamp(-vx * 0.0042, -0.5, 0.5);
    for (let left = dt; left > 0; left -= 1 / 120) {
      const d = Math.min(left, 1 / 120);
      step(this.hairL, drag + lift, 70, 6.5, d);
      step(this.hairR, drag - lift, 70, 6.5, d);
      step(this.skirt, drag * 0.8, 110, 8, d);
      step(this.flare, clamp(lift, -0.12, 0.4), 120, 9, d);
      step(this.tuft, drag, 130, 8, d);
      step(this.hat, drag, 180, 11, d);
    }
    this.now.yaw = clamp(this.now.yaw, -1.2, 1.2);
  }

  bones(): Record<"root" | "chest" | "head" | "armL" | "armR" | "foreL" | "foreR" | "legL" | "legR", Mat> {
    const r = RIGS[this.character];
    const p = this.now;
    const px = 1 / r.unit;
    const face = Math.cos(p.spin);
    // Never edge-on: a flat figure of no width would look like a sheet of paper.
    const sx = p.sx * (Math.abs(face) < THIN ? THIN * (face < 0 ? -1 : 1) : face);
    const root = mul(around(r.ground, p.lean, 1, 1, p.x * px, p.y * px), around(r.ground, 0, sx, p.sy));
    const chest = mul(root, around(r.waist, p.chest));
    const head = mul(chest, around(r.neck, p.head, 1, 1, 0, p.headY * px));
    const armL = mul(chest, around(r.shoulderL, p.armL * r.raiseL + p.wagL * r.wag, 1, 1 + r.reach * p.armL));
    const armR = mul(chest, around(r.shoulderR, p.armR * r.raiseR + p.wagR * r.wag, 1, 1 + r.reach * p.armR));
    return {
      root,
      chest,
      head,
      armL,
      armR,
      foreL: mul(armL, around(r.elbowL, p.bendL * 0.6)),
      foreR: mul(armR, around(r.elbowR, p.bendR * 0.6)),
      legL: mul(root, around([r.legs.part - 60, r.legs.top], p.legL * 0.5, 1, 1, 0, -Math.abs(p.legL) * 34)),
      legR: mul(root, around([r.legs.part + 60, r.legs.top], p.legR * 0.5, 1, 1, 0, -Math.abs(p.legR) * 34)),
    };
  }

  /** Where the corners of a layer's mesh are now. ``rest`` and ``out``: x0 y0 x1 y1 ... in picture pixels. */
  deform(layer: LayerName, rest: Float32Array, out: Float32Array, t: number): void {
    const r = RIGS[this.character];
    const p = this.now;
    const b = this.bones();
    const mirrored = Math.cos(p.spin) < 0 ? -1 : 1;
    for (let i = 0; i < rest.length; i += 2) {
      let x = rest[i]!;
      let y = rest[i + 1]!;
      const x0 = x;
      const y0 = y;
      let m: Mat = ID;
      if (layer === "head") {
        const s = this.turned(x, y);
        x = s[0] + this.hat.v * 26 * smooth(r.skull.c[1], r.skull.c[1] - r.skull.ry, y0) * mirrored;
        y = s[1];
        // Loose strands at the sides and below the cheeks.
        const out1 = smooth(0.45, 0.95, Math.abs(x0 - r.face[0]) / r.skull.rx) * smooth(r.face[1] - 180, r.face[1] + 120, y0);
        x += this.tuft.v * 46 * out1 * mirrored;
        y += Math.sin(t * 1.7 + x0 * 0.01) * 2 * out1;
        m = b.head;
      } else if (layer === "hairL" || layer === "hairR") {
        const left = layer === "hairL";
        const root = left ? r.rootL : r.rootR;
        const tip = left ? r.tipL : r.tipR;
        const len = Math.hypot(tip[0] - root[0], tip[1] - root[1]);
        const s = clamp(((x - root[0]) * (tip[0] - root[0]) + (y - root[1]) * (tip[1] - root[1])) / (len * len), 0, 1.15);
        const sp = left ? this.hairL.v : this.hairR.v;
        const wave = Math.sin(t * 1.5 - s * 2.6 + (left ? 0 : 0.9)) * 0.045;
        const angle = (sp * mirrored * Math.pow(s, 0.9) + wave * s) * 1.1;
        [x, y] = at(around(root, angle), x - p.yaw * 8 * (1 - s), y);
        const w = 0.62 * smooth(0, 0.6, s);
        m = mix(b.head, b.chest, w);
      } else if (layer === "armL" || layer === "armR") {
        const left = layer === "armL";
        const [sh, el] = left ? [r.shoulderL, r.elbowL] : [r.shoulderR, r.elbowR];
        const len = Math.hypot(el[0] - sh[0], el[1] - sh[1]);
        const s = ((x - sh[0]) * (el[0] - sh[0]) + (y - sh[1]) * (el[1] - sh[1])) / (len * len);
        m = mix(left ? b.armL : b.armR, left ? b.foreL : b.foreR, smooth(0.6, 1.4, s));
      } else {
        const up = 1 - smooth(r.waist[1] - 30, r.hip[1] + 20, y);
        m = mix(b.root, b.chest, up);
        const cloth = smooth(r.skirt[0], r.skirt[1], y);
        const leg = smooth(r.legs.top - 14, r.legs.top + 30, y);
        if (cloth > 0) {
          const free = r.legs.kick ? cloth * (1 - leg) : cloth;
          const side = (x - r.hip[0]) / 300;
          x += (this.skirt.v * 60 * mirrored + side * this.flare.v * 70 + Math.sin(t * 1.6 + x0 * 0.012) * 3) * free;
          y -= Math.abs(side) * Math.max(0, this.flare.v) * 46 * free;
        }
        if (leg > 0) {
          if (r.legs.kick) m = mix(m, mix(b.legL, b.legR, smooth(r.legs.part - 8, r.legs.part + 8, x0)), leg);
          else if (Math.abs(x0 - r.legs.part) < 70) m = mix(m, b.legL, leg * (1 - smooth(48, 70, Math.abs(x0 - r.legs.part))));
        }
        x += p.yaw * 6 * up;
      }
      const q = at(m, x, y);
      out[i] = q[0];
      out[i + 1] = q[1];
    }
  }

  /** A point of the head turned towards the mouse: the middle moves most, the rim stays. */
  private turned(x: number, y: number): Pt {
    const r = RIGS[this.character];
    const nx = (x - r.skull.c[0]) / r.skull.rx;
    const ny = (y - r.skull.c[1]) / r.skull.ry;
    const z = Math.sqrt(Math.max(0, 1 - nx * nx - ny * ny));
    const fx = (x - r.face[0]) / (r.skull.rx * 0.55);
    const fy = (y - r.face[1]) / (r.skull.ry * 0.45);
    const near = Math.exp(-(fx * fx + fy * fy));
    const yaw = this.now.yaw;
    const pitch = this.now.pitch;
    return [x + yaw * r.skull.rx * (0.05 * z + 0.035 * near), y + pitch * r.skull.ry * (0.035 * z + 0.035 * near)];
  }

  /** The transform, in the 200 x 220 space, of things drawn on the face (mouth, blush, tears). */
  faceTransform(): Mat {
    const r = RIGS[this.character];
    const [tx, ty] = this.turned(r.face[0], r.face[1]);
    const m = mul(this.bones().head, [1, 0, 0, 1, tx - r.face[0], ty - r.face[1]]);
    return this.inUnits(m);
  }

  /** The same for things held in front of the body. */
  bodyTransform(): Mat {
    return this.inUnits(this.bones().chest);
  }

  private inUnits(m: Mat): Mat {
    const r = RIGS[this.character];
    const to: Mat = [r.unit, 0, 0, r.unit, r.x, r.y];
    const from: Mat = [1 / r.unit, 0, 0, 1 / r.unit, -r.x / r.unit, -r.y / r.unit];
    return mul(to, mul(m, from));
  }
}

function mix(m: Mat, n: Mat, w: number): Mat {
  if (w <= 0) return m;
  if (w >= 1) return n;
  return m.map((v, i) => v + (n[i]! - v) * w) as Mat;
}
