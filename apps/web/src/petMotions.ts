/* Everything the pet can do (DESIGN §6 动作, owner 2026-11-24): one entry per motion, plain
 * functions of time, no drawing. petRig.ts turns an Aim into bones; the page decides when.
 * Lengths are in the 200 x 220 space, angles in radians. Arms are given by where the hand is:
 * ``out`` away from the body's middle and ``up`` above the shoulder, both in arm lengths; ``w``
 * says how much that replaces the resting arm. */

export type HandShape = "open" | "relax" | "cup" | "side" | "fist" | "peace" | "point" | "thumb" | "heart";
export type Face = "open" | "closed" | "happy" | "wink";
export type Mouth = "rest" | "smile" | "open" | "o" | "wave" | "cat" | "sad" | "grin";
export type Fx =
  | "hearts" | "sparks" | "notes" | "confetti" | "sweat" | "tear" | "zzz" | "dizzy" | "anger" | "shock" | "bubbles"
  | "blush" | "stars" | "question" | "dots" | "dust" | "kissheart";
export type Prop = "book" | "desk" | "paper" | "questionpaper" | "watch" | "lights" | "tea" | "wand" | "mic";

export type Aim = {
  x: number; y: number; lean: number; sx: number; sy: number;
  spin: number; // turning on the spot
  turn: number; // standing turned to one side (radians), eased into and out of
  roll: number; // head over heels
  chest: number; head: number; headX: number; headY: number; yaw: number; pitch: number;
  armLw: number; armLout: number; armLup: number; armLturn: number; // turn: the wrist bends
  armLroll: number; // and the hand rolls round the forearm
  armRw: number; armRout: number; armRup: number; armRturn: number;
  armRroll: number;
  legL: number; legR: number; // lifted, 0..1
  kickL: number; kickR: number; // swung out
  ears: number; // bow wings up (+) or down (-); the cap's tilt for 汐汐
  hatY: number; // the cap lifted
  eyes: number; // 1 as painted, <1 narrowed, >1 wide
};

export const REST: Aim = {
  x: 0, y: 0, lean: 0, sx: 1, sy: 1, spin: 0, turn: 0, roll: 0, chest: 0, head: 0, headX: 0, headY: 0, yaw: 0, pitch: 0,
  armLw: 0, armLout: 0.2, armLup: -0.9, armLturn: 0, armLroll: 0, armRw: 0, armRout: 0.2, armRup: -0.9, armRturn: 0, armRroll: 0,
  legL: 0, legR: 0, kickL: 0, kickR: 0, ears: 0, hatY: 0, eyes: 1,
};

/** Places on her a hand can go to; where they are differs between the two (petRig.ts). */
export type Place = "eyes" | "cheeks" | "mouth" | "chin" | "brow" | "hat" | "clasp" | "belly" | "lap" | "sip" | "mic" | "book";

/** What one moment of a motion asks for; what it leaves out stays as in standing. */
export type Frame = Partial<Aim> & {
  face?: Face;
  mouth?: Mouth;
  fx?: Fx[];
  prop?: Prop;
  handL?: HandShape;
  handR?: HandShape;
  /** A hand at a place on her, instead of ``out`` and ``up``, as far as the number says. */
  atL?: [Place, number];
  atR?: [Place, number];
};

export type Kind = "dance" | "act" | "mood" | "work" | "touch";
export type Motion = {
  kind: Kind;
  secs: number; // how long once; looping ones repeat until something else happens
  loop?: boolean;
  bpm?: number; // dances: the beat played with them
  at: (s: number, side: 1 | -1) => Frame;
};

const { sin, cos, abs, PI, min, max, floor, exp } = Math;
const TAU = PI * 2;
const clamp = (v: number, lo: number, hi: number): number => max(lo, min(hi, v));
export const smooth = (a: number, b: number, x: number): number => {
  const t = clamp((x - a) / (b - a), 0, 1);
  return t * t * (3 - 2 * t);
};
/** 0 at both ends of ``d`` seconds, 1 in between. */
const span = (s: number, d: number, ease = 0.25): number => smooth(0, ease, s) * (1 - smooth(d - ease, d, s));
const both = (w: number, out: number, up: number, turn = 0): Partial<Aim> => ({
  armLw: w, armLout: out, armLup: up, armLturn: turn, armRw: w, armRout: out, armRup: up, armRturn: turn,
});
const left = (w: number, out: number, up: number, turn = 0): Partial<Aim> => ({ armLw: w, armLout: out, armLup: up, armLturn: turn });
const right = (w: number, out: number, up: number, turn = 0): Partial<Aim> => ({ armRw: w, armRout: out, armRup: up, armRturn: turn });
/** Beats since the start, for a dance at ``bpm``. */
const beats = (s: number, bpm: number): number => (s * bpm) / 60;
const bounce = (b: number): number => abs(sin(b * PI));

/** One hop: height 0..1 and the squash at both ends. */
export function hopAt(phase: number): { up: number; sx: number; sy: number } {
  const p = phase - floor(phase);
  const ground = 0.16;
  if (p < ground || p > 1 - ground) {
    const k = sin(PI * (p < ground ? p / ground : (1 - p) / ground));
    return { up: 0, sx: 1 + 0.09 * k, sy: 1 - 0.12 * k };
  }
  const q = (p - ground) / (1 - 2 * ground);
  const up = 4 * q * (1 - q);
  return { up, sx: 1 - 0.05 * up, sy: 1 + 0.07 * up };
}
function jump(s: number, period: number, height: number, times: number): Partial<Aim> & { n: number; up: number } {
  const n = s / period;
  if (n >= times) return { n, up: 0 };
  const h = hopAt(n);
  return { n, up: h.up, y: -height * h.up, sx: h.sx, sy: h.sy, legL: 0.3 * h.up, legR: 0.3 * h.up, ears: -0.5 * h.up + 0.3 * (1 - h.up) };
}

export const MOTIONS = {
  // ---------------------------------------------------------------- dances
  /** 摇花手: both hands open like flowers, again and again. The wrists circle in front of her,
   * the hands roll over, close as they pass inside and spread as they come up and out. */
  huashou: {
    kind: "dance", secs: 9.6, bpm: 132,
    at: (s) => {
      const b = beats(s, 132);
      const a = b * PI; // a flower every two beats
      const bar = floor(b / 4) % 4;
      const into = smooth(0, 0.8, b % 4);
      const was = [0.16, 0.62, 0.3, 0.3][(bar + 3) % 4]!;
      const base = was + ([0.16, 0.62, 0.3, 0.3][bar]! - was) * into;
      const lean = [0, 0, 1, -1][bar]! * into + [0, 0, 1, -1][(bar + 3) % 4]! * (1 - into);
      // Where each wrist is on its small circle: in and down, up, out and open, down again.
      const wide = 0.46 + 0.13 * -cos(a);
      const high = base + 0.13 * sin(a);
      const bloom = (1 - cos(a)) / 2; // 0 closed inside, 1 open outside
      const bend = 0.85 * sin(a - 0.5);
      const shape: HandShape = bloom > 0.5 ? "open" : bloom > 0.22 ? "relax" : "cup";
      const roll = PI * (0.5 + 0.5 * cos(a + 0.35)) * 0.92;
      return {
        ...left(1, wide - 0.05 * lean, high + 0.06 * lean, bend), armLroll: roll,
        ...right(1, wide + 0.05 * lean, high - 0.06 * lean, -bend), armRroll: roll,
        handL: shape, handR: shape,
        y: -6 * bounce(b), lean: 0.1 * lean + 0.03 * sin(b * PI), chest: 0.07 * sin(b * PI), head: -0.1 * lean - 0.08 * sin(b * PI + 0.5),
        x: 9 * lean, legL: 0.2 * max(0, sin(b * PI)), legR: 0.2 * max(0, -sin(b * PI)), ears: 0.3 * sin(b * TAU),
        face: "happy", mouth: "grin", fx: ["notes", "sparks"],
      };
    },
  },
  sway: {
    kind: "dance", secs: 8, bpm: 104,
    at: (s) => {
      const b = beats(s, 104);
      const w = sin(b * PI * 0.5);
      return {
        x: 14 * w, lean: 0.15 * w, chest: -0.14 * w, head: 0.16 * sin(b * PI * 0.5 + 0.7), y: -5 * bounce(b * 0.5),
        ...both(0.9, 0.75, 0.1), armLup: 0.1 + 0.5 * w, armRup: 0.1 - 0.5 * w, handL: "open", handR: "open",
        ears: 0.3 * w, face: "happy", mouth: "smile", fx: ["notes"],
      };
    },
  },
  step: {
    kind: "dance", secs: 8, bpm: 120,
    at: (s) => {
      const b = beats(s, 120);
      const l = max(0, sin(b * PI));
      const r = max(0, -sin(b * PI));
      return {
        legL: 0.9 * l, legR: 0.9 * r, y: -6 * bounce(b), x: 8 * sin(b * PI * 0.5), chest: 0.08 * sin(b * PI),
        head: -0.1 * sin(b * PI), ...both(0.9, 0.55, -0.2), armLup: -0.35 + 0.75 * r, armRup: -0.35 + 0.75 * l,
        handL: "fist", handR: "fist", face: "happy", mouth: "open", fx: ["notes"],
      };
    },
  },
  bunny: {
    kind: "dance", secs: 8, bpm: 128,
    at: (s) => {
      const b = beats(s, 128);
      const h = hopAt(b / 1);
      const flap = sin(b * TAU);
      return {
        y: -13 * h.up, sx: h.sx, sy: h.sy, x: 12 * sin(b * PI * 0.25), lean: 0.08 * sin(b * PI * 0.5),
        ...both(1, 0.32, 1.05, 0.35 * flap), handL: "open", handR: "open", ears: 0.6 * flap, head: 0.12 * sin(b * PI * 0.5),
        legL: 0.35 * h.up, legR: 0.35 * h.up, face: "happy", mouth: "cat", fx: ["notes"],
      };
    },
  },
  duck: {
    kind: "dance", secs: 8, bpm: 116,
    at: (s) => {
      const b = beats(s, 116);
      const q = floor(b / 4) % 2;
      const w = sin(b * PI * 2);
      return q === 0
        ? { ...both(1, 0.5, -0.15 + 0.22 * w), handL: "open", handR: "open", chest: 0.06 * w, y: -3 * bounce(b), mouth: "o", face: "open", fx: ["notes"], head: 0.06 * w }
        : { x: 6 * w, chest: 0.16 * w, lean: -0.08 * w, sy: 0.95, ...both(1, 0.8, -0.75), handL: "open", handR: "open", face: "happy", mouth: "cat", head: -0.12 * w, fx: ["notes"], legL: 0.25 * max(0, w), legR: 0.25 * max(0, -w) };
    },
  },
  moonwalk: {
    kind: "dance", secs: 7.2, bpm: 100,
    at: (s, side) => {
      const b = beats(s, 100);
      const glide = sin((s / 7.2) * TAU);
      return {
        x: 34 * glide * side, turn: -0.5 * side, lean: -0.13 * cos((s / 7.2) * TAU) * side, chest: 0.1 * side, yaw: -0.3 * side, head: 0.08 * side,
        legL: 0.45 * max(0, sin(b * PI)), legR: 0.45 * max(0, -sin(b * PI)), kickL: 0.3 * sin(b * PI), kickR: -0.3 * sin(b * PI),
        ...left(0.9, 0.3, 0.85), ...right(0.8, 0.6, -0.7 + 0.25 * sin(b * PI)), handL: "open", handR: "fist",
        hatY: 2, face: "wink", mouth: "grin", fx: ["notes", "dust"],
      };
    },
  },
  /** 机械波浪: a wave runs from one hand through the shoulders to the other. */
  armwave: {
    kind: "dance", secs: 8, bpm: 96,
    at: (s) => {
      const p = beats(s, 96) * PI * 0.5;
      return {
        ...left(1, 1.05, 0.05 + 0.45 * sin(p), 0.5 * sin(p - 0.5)), ...right(1, 1.05, 0.05 + 0.45 * sin(p - PI * 0.9), -0.5 * sin(p - PI * 0.9 - 0.5)),
        handL: "open", handR: "open", turn: 0.3 * sin(p - 0.9), chest: 0.12 * sin(p - 1.1), lean: 0.06 * sin(p - 1.4), head: -0.14 * sin(p - 1.6), y: -3 - 3 * sin(p - 1.2),
        face: "open", mouth: "smile", fx: ["notes"], ears: 0.3 * sin(p - 1.8),
      };
    },
  },
  headbang: {
    kind: "dance", secs: 7.2, bpm: 138,
    at: (s) => {
      const b = beats(s, 138);
      const d = sin(b * PI);
      return {
        pitch: 1.1 * abs(d) - 0.2, headY: 8 * abs(d), head: 0.16 * sin(b * PI * 0.5), chest: 0.08 * sin(b * PI * 0.5), y: -5 * bounce(b),
        ...both(1, 0.5, 0.75 + 0.2 * abs(d)), handL: "peace", handR: "peace", ears: -0.6 * abs(d), sy: 1 - 0.03 * abs(d),
        face: "closed", mouth: "open", fx: ["notes", "stars"],
      };
    },
  },
  /** 应援舞: light sticks, up, down and crossed. */
  cheerdance: {
    kind: "dance", secs: 8, bpm: 126,
    at: (s) => {
      const b = beats(s, 126);
      const q = floor(b / 4) % 2;
      const w = sin(b * PI);
      return {
        ...(q ? both(1, 0.55, 0.75 + 0.3 * abs(w), 0.4 * w) : { ...left(1, 0.5 + 0.4 * w, 0.5), ...right(1, 0.5 - 0.4 * w, 0.5) }),
        handL: "fist", handR: "fist", prop: "lights", y: -9 * bounce(b), head: 0.1 * w, lean: 0.06 * w, chest: 0.05 * w,
        legL: 0.3 * max(0, w), legR: 0.3 * max(0, -w), face: "happy", mouth: "open", fx: ["notes"],
      };
    },
  },
  twirl: {
    kind: "dance", secs: 7, bpm: 90,
    at: (s) => {
      const t = s % 3.5;
      const turning = t > 1.2;
      const k = smooth(1.2, 3.2, t);
      return {
        spin: turning ? TAU * 2 * k : 0, y: turning ? -8 * sin(k * PI) : -2 * bounce(beats(s, 90)),
        ...both(1, turning ? 0.28 : 0.85, turning ? 1.05 : 0.25 + 0.2 * sin(s * 3)), handL: "open", handR: "open",
        legL: turning ? 0.6 : 0, sy: turning ? 1.04 : 1, chest: turning ? 0 : 0.08 * sin(s * 3), head: turning ? 0 : -0.1 * sin(s * 3),
        face: turning ? "closed" : "happy", mouth: "smile", fx: ["sparks"],
      };
    },
  },
  disco: {
    kind: "dance", secs: 8, bpm: 118,
    at: (s) => {
      const b = beats(s, 118);
      const up = floor(b) % 2 === 0;
      const r = floor(b / 8) % 2 === 0;
      const w = sin(b * PI);
      const high: Partial<Aim> = r ? right(1, up ? 0.8 : 0.2, up ? 1 : -0.6) : left(1, up ? 0.8 : 0.2, up ? 1 : -0.6);
      const hip: Partial<Aim> = r ? left(1, 0.45, -0.45) : right(1, 0.45, -0.45);
      return {
        ...high, ...hip, handL: r ? "fist" : "point", handR: r ? "point" : "fist", turn: (r ? 0.28 : -0.28), chest: (r ? 1 : -1) * 0.12 * w, lean: (r ? -1 : 1) * 0.07,
        head: (r ? 1 : -1) * 0.1, y: -4 * bounce(b), kickL: 0.2 * max(0, w), face: "wink", mouth: "grin", fx: ["notes", "stars"],
      };
    },
  },
  /** 扭胯舞: knees in and out, hands pulled in and thrown out. */
  hipswing: {
    kind: "dance", secs: 8, bpm: 130,
    at: (s) => {
      const b = beats(s, 130);
      const w = sin(b * PI);
      const throwOut = floor(b) % 4 === 3 ? 1 : 0;
      return {
        turn: 0.22 * w, chest: 0.17 * w, lean: -0.1 * w, x: 7 * w, head: -0.1 * w, kickL: 0.32 * max(0, w), kickR: 0.32 * max(0, -w),
        legL: 0.25 * max(0, w), legR: 0.25 * max(0, -w), ...left(1, throwOut ? 1.1 : 0.35, throwOut ? 0.1 : 0.0 + 0.2 * w),
        ...right(1, throwOut ? 1.1 : 0.35, throwOut ? 0.1 : 0.0 - 0.2 * w), armLturn: throwOut ? 0.6 : 0.55 * w, armRturn: throwOut ? -0.6 : 0.55 * w,
        handL: "open", handR: "open", y: -4 * bounce(b), face: "happy", mouth: "smile", fx: ["notes"],
      };
    },
  },
  clapdance: {
    kind: "dance", secs: 8, bpm: 112,
    at: (s) => {
      const b = beats(s, 112);
      const c = 0.5 - 0.5 * cos(b * TAU);
      const high = floor(b / 4) % 2 ? 0.55 : 0.05;
      return {
        ...both(1, 0.05 + 0.75 * c, high), handL: "open", handR: "open", y: -6 * bounce(b), x: 9 * sin(b * PI * 0.5),
        lean: 0.08 * sin(b * PI * 0.5), head: 0.1 * sin(b * PI), ears: 0.3 * (1 - c), legL: 0.3 * max(0, sin(b * PI)), legR: 0.3 * max(0, -sin(b * PI)),
        face: "happy", mouth: "open", fx: ["notes"],
      };
    },
  },
  robot: {
    kind: "dance", secs: 8, bpm: 92,
    at: (s) => {
      const b = floor(beats(s, 92) * 2) / 2; // moves in jerks
      const q = floor(b * 2) % 8;
      return {
        ...left(1, 0.9, q < 4 ? -0.1 : 0.8, q < 4 ? 0 : 1.2), ...right(1, 0.9, q % 4 < 2 ? 0.8 : -0.6, q % 4 < 2 ? -1.2 : 0),
        handL: "fist", handR: "fist", head: q % 2 ? 0.14 : -0.14, chest: q < 4 ? 0.07 : -0.07, turn: q < 4 ? 0.4 : -0.4, yaw: q < 4 ? 0.4 : -0.4, y: q % 2 ? -2 : 0,
        eyes: 1.06, mouth: "o", face: "open", fx: ["notes"],
      };
    },
  },

  // ---------------------------------------------------------------- acts
  wave: {
    kind: "act", secs: 2.6,
    at: (s) => {
      const k = span(s, 2.6);
      return { turn: -0.18 * k, ...right(k, 0.95, 0.85 + 0.12 * cos(s * 12), 0.5 * sin(s * 12)), handR: "open", lean: -0.07 * k, head: 0.12 * k + 0.04 * sin(s * 6), y: -2.5 * abs(sin(s * 6)) * k, face: "happy", mouth: "open", ears: 0.2 * sin(s * 12) * k };
    },
  },
  bigwave: {
    kind: "act", secs: 3,
    at: (s) => {
      const k = span(s, 3);
      const w = sin(s * 7);
      return { ...both(k, 0.7, 0.95), armLout: 0.7 + 0.3 * w, armRout: 0.7 - 0.3 * w, armLturn: 0.4 * w, armRturn: 0.4 * w, handL: "open", handR: "open", y: -10 * abs(sin(s * 7)) * k, lean: 0.1 * w * k, head: -0.08 * w * k, face: "happy", mouth: "open", fx: ["sparks"] };
    },
  },
  bow: {
    kind: "act", secs: 2.4,
    at: (s) => {
      const k = span(s, 2.4, 0.5);
      return { chest: 0.1 * k, pitch: 1.1 * k, headY: 12 * k, sy: 1 - 0.06 * k, head: 0.05 * k, ...both(k, 0.12, -0.45), atL: ["lap", 1], atR: ["lap", 1], handL: "relax", handR: "relax", ears: -0.5 * k, hatY: 0, face: "closed", mouth: "smile" };
    },
  },
  salute: {
    kind: "act", secs: 2.2,
    at: (s) => {
      const k = span(s, 2.2, 0.15);
      return { ...right(k, 0.55, 1.0, -0.75), atR: ["brow", 1], handR: "relax", sy: 1 + 0.02 * k, chest: -0.02 * k, pitch: -0.3 * k, face: "open", mouth: "rest", eyes: 1.05, ears: 0.4 * k };
    },
  },
  kiss: {
    kind: "act", secs: 2.8,
    at: (s) => {
      const to = smooth(0, 0.4, s) * (1 - smooth(0.9, 1.3, s));
      const fly = smooth(0.9, 1.3, s) * (1 - smooth(2.3, 2.8, s));
      return { turn: 0.3 * fly, ...right(max(to, fly), 0.1 * to + 1.05 * fly, 0.35 * to + 0.55 * fly, -0.5 * fly), atR: ["mouth", to * (1 - fly)], handR: fly > 0.2 ? "open" : "relax", head: 0.14 * (to + fly), lean: -0.05 * fly, yaw: 0.3 * fly, face: s < 1.1 ? "closed" : "wink", mouth: "o", fx: fly > 0.2 ? ["kissheart", "blush"] : ["blush"] };
    },
  },
  heart: {
    kind: "act", secs: 2.8,
    at: (s) => {
      const k = span(s, 2.8);
      return { ...left(k, 0.58, 0.52 + 0.06 * sin(s * 6), 0.68), ...right(k, 0.58, 0.52 + 0.06 * sin(s * 6), -0.68), handL: "heart", handR: "heart", head: 0.1 * sin(s * 3) * k, lean: 0.06 * sin(s * 3) * k, y: -3 * abs(sin(s * 5)) * k, face: "wink", mouth: "smile", fx: ["hearts", "blush"] };
    },
  },
  peace: {
    kind: "act", secs: 2.6,
    at: (s) => {
      const k = span(s, 2.6);
      return { ...right(k, 0.6, 0.95, 0.15 * sin(s * 8)), ...left(k * 0.9, 0.45, -0.4), handR: "peace", handL: "fist", head: 0.16 * k, lean: 0.06 * k, kickL: 0.25 * k, legL: 0.3 * k, face: "wink", mouth: "grin", fx: ["sparks"] };
    },
  },
  thumbs: {
    kind: "act", secs: 2.4,
    at: (s) => {
      const k = span(s, 2.4);
      return { ...right(k, 0.8, 0.25 + 0.08 * sin(s * 8), -1.25 * k), handR: "thumb", head: 0.1 * k, y: -3 * abs(sin(s * 4)) * k, face: "wink", mouth: "grin", fx: ["sparks"] };
    },
  },
  clap: {
    kind: "act", secs: 2.8,
    at: (s) => {
      const k = span(s, 2.8);
      const c = 0.5 - 0.5 * cos(s * 16);
      return { ...both(k, 0.34, 0.22), atL: ["clasp", 1 - c * c], atR: ["clasp", 1 - c * c], handL: "open", handR: "open", y: -4 * abs(sin(s * 9)) * k, head: 0.06 * sin(s * 4.5), face: "happy", mouth: "open", ears: 0.25 * (1 - c) * k, fx: ["sparks"] };
    },
  },
  fistpump: {
    kind: "act", secs: 2.4,
    at: (s) => {
      const k = span(s, 2.4, 0.2);
      const p = abs(sin(s * 6));
      return { ...right(k, 0.5, 0.1 + 0.95 * p), ...left(k * 0.8, 0.4, -0.3), handR: "fist", handL: "fist", y: -12 * p * k, sy: 1 + 0.03 * p, head: -0.06 * k, face: "happy", mouth: "open", fx: ["stars"] };
    },
  },
  jump: {
    kind: "act", secs: 1.1,
    at: (s) => {
      const j = jump(s, 0.95, 36, 1);
      return { ...j, ...both(smooth(0, 0.4, j.up), 0.75, 0.9), handL: "open", handR: "open", face: "happy", mouth: "open", fx: j.up > 0.5 ? ["sparks"] : [] };
    },
  },
  hop: {
    kind: "act", secs: 2,
    at: (s) => {
      const j = jump(s, 0.6, 24, 3);
      return { ...j, ...both(0.8 * smooth(0, 0.5, j.up), 0.7, 0.6), handL: "open", handR: "open", head: 0.06 * sin(s * 10), face: "happy", mouth: "open", fx: ["sparks"] };
    },
  },
  backflip: {
    kind: "act", secs: 1.7,
    at: (s) => {
      const crouch = smooth(0, 0.3, s) * (1 - smooth(0.3, 0.42, s));
      const p = clamp((s - 0.36) / 0.9, 0, 1);
      const up = 4 * p * (1 - p);
      const land = smooth(1.24, 1.32, s) * (1 - smooth(1.32, 1.6, s));
      return { y: -44 * up, roll: -TAU * smooth(0.04, 0.96, p), sy: 1 - 0.14 * crouch - 0.13 * land, sx: 1 + 0.1 * crouch + 0.09 * land, ...both(up > 0 ? 0.9 : 0.5 * crouch, 0.45, up > 0 ? 0.6 : -0.7), legL: 0.6 * up, legR: 0.6 * up, handL: "fist", handR: "fist", face: "happy", mouth: "open", fx: land > 0.1 ? ["dust", "stars"] : [] };
    },
  },
  cartwheel: {
    kind: "act", secs: 2.6,
    at: (s, side) => {
      const p = smooth(0.2, 2.2, s);
      return { x: 40 * sin(p * TAU) * side, roll: TAU * p * side, y: -16 * abs(sin(p * TAU)), ...both(span(s, 2.6, 0.2), 0.8, 0.95), handL: "open", handR: "open", legL: 0.4, legR: 0.4, kickL: 0.3, kickR: 0.3, face: "happy", mouth: "open", fx: ["dust"] };
    },
  },
  spin: {
    kind: "act", secs: 1.3,
    at: (s) => ({ spin: TAU * smooth(0.08, 1.15, s), y: -14 * sin(min(1, s / 1.2) * PI), ...both(span(s, 1.3, 0.2), 0.95, 0.35), handL: "open", handR: "open", face: "happy", mouth: "smile", fx: ["sparks"] }),
  },
  run: {
    kind: "act", secs: 3.2,
    at: (s, side) => {
      const w = sin(s * 16);
      return { turn: 0.48 * side, lean: 0.16 * side, yaw: 0.2 * side, x: 6 * side, y: -5 * abs(w), legL: 0.85 * max(0, w), legR: 0.85 * max(0, -w), kickL: 0.2 * w, kickR: -0.2 * w, ...both(1, 0.5, -0.2), armLup: -0.25 + 0.5 * w, armRup: -0.25 - 0.5 * w, handL: "fist", handR: "fist", head: 0.04 * w, face: "open", mouth: "open", fx: ["dust", "sweat"] };
    },
  },
  march: {
    kind: "act", secs: 3.6,
    at: (s) => {
      const w = sin(s * 5);
      return { legL: max(0, w), legR: max(0, -w), y: -3 * abs(w), ...both(1, 0.4, -0.4), armLup: -0.6 + 0.9 * max(0, -w), armRup: -0.6 + 0.9 * max(0, w), handL: "fist", handR: "fist", sy: 1.02, face: "open", mouth: "rest", ears: 0.3 };
    },
  },
  jumpingjack: {
    kind: "act", secs: 3.6,
    at: (s) => {
      const p = 0.5 - 0.5 * cos(s * 7);
      return { y: -12 * abs(sin(s * 7)), kickL: 0.5 * p, kickR: 0.5 * p, ...both(1, 0.75, -0.8 + 1.75 * p), handL: "open", handR: "open", sy: 1 + 0.03 * p, face: "open", mouth: "open", fx: ["sweat"], ears: -0.4 + 0.8 * p };
    },
  },
  squat: {
    kind: "act", secs: 4,
    at: (s) => {
      const p = 0.5 - 0.5 * cos(s * 3.1);
      return { sy: 1 - 0.2 * p, sx: 1 + 0.09 * p, ...both(1, 0.75, 0.05), handL: "fist", handR: "fist", head: 0.02 * sin(s * 3), face: p > 0.6 ? "closed" : "open", mouth: p > 0.6 ? "wave" : "rest", fx: ["sweat"] };
    },
  },
  stretch: {
    kind: "act", secs: 2.6,
    at: (s) => {
      const k = span(s, 2.6, 0.6);
      return { ...both(k, 0.6, 0.85), handL: "fist", handR: "fist", sy: 1 + 0.08 * k, sx: 1 - 0.03 * k, pitch: -0.7 * k, lean: 0.07 * sin(s * 2.4) * k, face: "closed", mouth: "o", ears: 0.5 * k };
    },
  },
  yawn: {
    kind: "act", secs: 2.4,
    at: (s) => {
      const k = span(s, 2.4, 0.5);
      return { ...left(k, 0.12, 0.45, 0.3), atL: ["mouth", 1], handL: "relax", pitch: -0.8 * k, head: -0.1 * k, sy: 1 + 0.025 * k, face: "closed", mouth: k > 0.4 ? "o" : "rest", fx: k > 0.6 ? ["tear"] : [] };
    },
  },
  sneeze: {
    kind: "act", secs: 1.8,
    at: (s) => {
      const back = smooth(0, 0.8, s) * (1 - smooth(0.8, 0.88, s));
      const out = smooth(0.82, 0.9, s) * (1 - smooth(1.0, 1.5, s));
      return { pitch: -0.9 * back + 1.2 * out, headY: 10 * out - 3 * back, chest: -0.05 * back + 0.08 * out, sy: 1 + 0.03 * back - 0.1 * out, sx: 1 + 0.06 * out, ...both(out, 0.15, 0.3), atL: ["mouth", 1], atR: ["mouth", 1], handL: "relax", handR: "relax", ears: 0.5 * back - 0.8 * out, hatY: 9 * out, face: "closed", mouth: back > 0.3 ? "o" : out > 0.2 ? "open" : "wave", fx: out > 0.3 ? ["shock"] : [] };
    },
  },
  shiver: {
    kind: "act", secs: 2.4,
    at: (s) => {
      const k = span(s, 2.4, 0.3);
      return { x: 1.8 * sin(s * 52) * k, ...both(k, 0.1, -0.1), handL: "fist", handR: "fist", sy: 1 - 0.04 * k, sx: 1 - 0.02 * k, head: 0.02 * sin(s * 45) * k, pitch: 0.3 * k, eyes: 0.9, face: "closed", mouth: "wave", fx: ["sweat"], ears: -0.5 * k };
    },
  },
  taichi: {
    kind: "act", secs: 8,
    at: (s) => {
      const p = s * 0.95;
      return { ...left(1, 0.55 + 0.4 * cos(p), 0.1 + 0.35 * sin(p), 0.4 * sin(p)), ...right(1, 0.55 + 0.4 * cos(p + PI), 0.1 + 0.35 * sin(p + PI), -0.4 * sin(p)), handL: "open", handR: "open", turn: 0.4 * sin(p - 0.3), x: 8 * sin(p), chest: 0.08 * sin(p), lean: 0.05 * sin(p), sy: 0.97, head: -0.05 * sin(p), kickL: 0.2, kickR: 0.2, face: "closed", mouth: "rest" };
    },
  },
  kick: {
    kind: "act", secs: 1.6,
    at: (s, side) => {
      const k = smooth(0.2, 0.36, s) * (1 - smooth(0.7, 1.1, s));
      const leg: Partial<Aim> = side > 0 ? { legR: 0.9 * k, kickR: 1.1 * k } : { legL: 0.9 * k, kickL: 1.1 * k };
      return { ...leg, turn: 0.42 * k * side, lean: -0.17 * k * side, y: -6 * k, ...both(span(s, 1.6, 0.2), 0.6, 0.1 + 0.4 * k), handL: "fist", handR: "fist", head: 0.1 * k * side, face: "open", mouth: "open", fx: k > 0.7 ? ["shock"] : [] };
    },
  },
  punch: {
    kind: "act", secs: 2,
    at: (s) => {
      const n = floor(s / 0.4);
      const p = sin(clamp(((s % 0.4) / 0.4) * PI, 0, PI));
      const r = n % 2 === 0;
      return { ...(r ? right(1, 0.3 + 0.95 * p, 0.2) : right(1, 0.3, 0.1)), ...(r ? left(1, 0.3, 0.1) : left(1, 0.3 + 0.95 * p, 0.2)), handL: "fist", handR: "fist", turn: (r ? -1 : 1) * 0.42 * p, chest: (r ? -1 : 1) * 0.12 * p, x: (r ? 1 : -1) * 4 * p, y: -2 * p, face: "open", mouth: "open", eyes: 0.94, fx: p > 0.8 ? ["shock"] : [] };
    },
  },
  /** 脱帽致意: 汐汐 lifts her cap, 莓莓 waves her bow's ears. */
  hattip: {
    kind: "act", secs: 2.6,
    at: (s) => {
      const k = span(s, 2.6, 0.4);
      return { ...right(k, 0.5, 1.0, -0.2), atR: ["hat", 1], handR: "relax", hatY: 18 * k, ears: 0.7 * sin(s * 9) * k, pitch: 0.4 * k, head: 0.12 * k, chest: 0.05 * k, face: "happy", mouth: "smile" };
    },
  },
  peekaboo: {
    kind: "act", secs: 3.4,
    at: (s) => {
      const hide = span(s, 2, 0.35);
      const boo = smooth(1.9, 2.1, s) * (1 - smooth(2.9, 3.4, s));
      return { ...both(max(hide, boo), 0.85, 0.6), atL: ["eyes", smooth(0, 0.5, hide) * (1 - boo)], atR: ["eyes", smooth(0, 0.5, hide) * (1 - boo)], handL: "open", handR: "open", pitch: 0.4 * hide, y: -10 * boo * abs(sin(s * 6)), sy: 1 - 0.04 * hide, face: hide > 0.5 ? "closed" : "happy", mouth: boo > 0.3 ? "open" : "rest", fx: boo > 0.4 ? ["sparks"] : [] };
    },
  },
  tea: {
    kind: "act", secs: 4.2,
    at: (s) => {
      const k = span(s, 4.2, 0.4);
      const sip = smooth(1, 1.5, s) * (1 - smooth(2.6, 3, s));
      return { ...both(k, -0.16, -0.3), atL: ["sip", sip], atR: ["sip", sip], handL: "fist", handR: "fist", prop: "tea", pitch: 0.3 * sip, head: 0.05 * sin(s * 2) * k, y: s > 3 ? -4 * abs(sin(s * 7)) : 0, face: sip > 0.4 ? "closed" : s > 3 ? "happy" : "open", mouth: sip > 0.4 ? "o" : "smile", fx: s > 3 ? ["hearts", "blush"] : [] };
    },
  },
  magic: {
    kind: "act", secs: 3.4,
    at: (s) => {
      const k = span(s, 3.4, 0.3);
      const p = s * 5;
      return { ...right(k, 0.75 + 0.2 * cos(p), 0.6 + 0.25 * sin(p), 0.4 * sin(p)), handR: "fist", prop: "wand", head: 0.08 * sin(p * 0.5) * k, lean: -0.04 * k, y: s > 2.2 ? -8 * abs(sin(s * 6)) : 0, face: s > 2.2 ? "happy" : "open", mouth: s > 2.2 ? "open" : "o", fx: ["sparks", ...(s > 2 ? (["stars"] as Fx[]) : [])] };
    },
  },
  sing: {
    kind: "act", secs: 6, bpm: 96,
    at: (s) => {
      const k = span(s, 6, 0.4);
      const b = beats(s, 96);
      return { ...right(k, 0.18, 0.28), atR: ["mic", 1], ...left(k, 0.85, 0.35 + 0.35 * sin(b * PI * 0.5), 0.3 * sin(b)), handR: "fist", handL: "open", prop: "mic", turn: 0.28 * sin(b * PI * 0.25), lean: 0.06 * sin(b * PI * 0.5), head: 0.12 * sin(b * PI * 0.5 + 0.5), y: -3 * bounce(b), face: floor(b) % 4 < 2 ? "closed" : "happy", mouth: floor(b * 2) % 3 === 0 ? "o" : "open", fx: ["notes"] };
    },
  },
  bubble: {
    kind: "act", secs: 3,
    at: (s) => ({ pitch: -0.25, head: 0.06 * sin(s * 3), ...left(span(s, 3), 0.15, 0.3), atL: ["mouth", 1], handL: "fist", face: "closed", mouth: "o", fx: ["bubbles"] }),
  },
  splash: {
    kind: "act", secs: 2.6,
    at: (s) => {
      const w = max(0, sin(s * 7));
      return { kickR: 0.75 * w, lean: -0.1 * w, ...both(span(s, 2.6), 0.8, 0.15 + 0.2 * w), handL: "open", handR: "open", face: "happy", mouth: "open", fx: ["bubbles"] };
    },
  },
  // Only one pet does each of these (petKinds.ts TEMPER.own).
  puff: {
    kind: "act", secs: 2.6,
    at: (s) => {
      const draw = smooth(0, 1, s) * (1 - smooth(1, 1.25, s));
      const out = smooth(1.05, 1.3, s) * (1 - smooth(2.1, 2.6, s));
      return { sy: 1 + 0.06 * draw - 0.04 * out, sx: 1 - 0.03 * draw + 0.04 * out, pitch: -0.35 * draw + 0.15 * out, lean: 0.06 * out, ears: 0.3 * draw, face: draw > 0.3 ? "closed" : "open", mouth: out > 0.2 ? "o" : "rest", fx: out > 0.2 ? ["sparks"] : [] };
    },
  },
  tailwag: {
    kind: "act", secs: 3,
    at: (s) => ({ lean: 0.07 * sin(s * 11) * span(s, 3), x: 1.5 * sin(s * 11), chest: 0.03 * sin(s * 11 + 1), head: -0.05 * sin(s * 11 + 0.6), ears: 0.35 * sin(s * 11 + 1.2), face: "happy", mouth: "cat" }),
  },
  windup: {
    kind: "act", secs: 3.2,
    at: (s) => {
      const tick = floor(min(s, 2) / 0.4);
      const step = s < 2 ? exp(-((s % 0.4) * 14)) : 0;
      const hop = s > 2.1 ? hopAt(min(1, (s - 2.1) / 0.7)) : { up: 0, sx: 1, sy: 1 };
      return { lean: (tick % 2 ? 0.05 : -0.05) * (s < 2 ? 1 : 0), sy: (1 - 0.04 * step) * hop.sy, sx: hop.sx, y: -26 * hop.up, ...both(span(s, 2.2), 0.1, -0.5), atL: ["belly", 0.8], atR: ["belly", 0.8], face: s < 2 ? "closed" : "happy", mouth: s < 2 ? "cat" : "open", ears: 0.2 * step, fx: s > 2.1 ? ["sparks"] : [] };
    },
  },
  pounce: {
    kind: "act", secs: 2.4,
    at: (s, side) => {
      const crouch = smooth(0, 0.4, s) * (1 - smooth(1.05, 1.15, s));
      const leap = s > 1.1 ? hopAt(min(1, (s - 1.1) / 0.8)) : { up: 0, sx: 1, sy: 1 };
      const go = smooth(1.1, 1.9, s);
      return { sy: (1 - 0.14 * crouch) * leap.sy, sx: (1 + 0.06 * crouch) * leap.sx, y: -34 * leap.up, x: side * 16 * go * (1 - smooth(1.9, 2.4, s)), lean: side * (0.12 * crouch + 0.1 * leap.up) + 0.03 * sin(s * 30) * crouch, eyes: 1 + 0.15 * crouch, ...both(go * (1 - smooth(2, 2.4, s)), 0.5, 0.6), face: "open", mouth: s > 1.1 ? "open" : "rest", ears: 0.5 * crouch };
    },
  },
  scan: {
    kind: "act", secs: 3,
    at: (s) => ({ yaw: 0.8 * sin((s / 3) * 2 * PI) * span(s, 3), pitch: 0.12 * sin(s * 2), eyes: 1.1, head: 0.04 * sin(s * 4), fx: ["dots"], mouth: "rest" }),
  },
  assemble: {
    kind: "act", secs: 2.8,
    at: (s) => {
      const squeeze = smooth(0, 0.5, s) * (1 - smooth(0.5, 0.8, s));
      const turn = smooth(0.6, 2.2, s);
      return { sy: 1 - 0.1 * squeeze + 0.05 * sin(turn * PI), sx: 1 + 0.06 * squeeze, spin: 2 * PI * turn, y: -14 * sin(turn * PI), ...both(sin(turn * PI), 0.9, 0.5), face: turn > 0.95 ? "happy" : "open", mouth: turn > 0.95 ? "smile" : "o", fx: turn > 0.95 ? ["stars"] : ["sparks"] };
    },
  },
  look: { kind: "act", secs: 2.6, at: (s) => ({ turn: 0.15 * sin(s * 2.6 - 0.3), yaw: 0.75 * sin(s * 2.6), head: 0.06 * sin(s * 2.6), chest: 0.05 * sin(s * 2.6), ears: 0.2 * sin(s * 5), eyes: 1.04 }) },
  tilt: { kind: "act", secs: 2, at: (s) => ({ head: 0.26 * sin(min(1, s / 2) * PI), lean: 0.05 * sin(min(1, s / 2) * PI), ears: 0.4 * sin(s * 8) * exp(-s) }) },
  hum: { kind: "act", secs: 4, at: (s) => ({ y: -3 * abs(sin(s * 5)), head: 0.13 * sin(s * 5), chest: 0.06 * sin(s * 5), ...both(1, 0.25, -0.5), atL: ["belly", 0.9], atR: ["belly", 0.9], ears: 0.3 * sin(s * 5), face: "closed", mouth: "cat", fx: ["notes"] }) },

  // ---------------------------------------------------------------- moods
  nod: { kind: "mood", secs: 1.8, at: (s) => ({ pitch: 0.9 * abs(sin(s * 6.5)), headY: 6 * abs(sin(s * 6.5)), chest: 0.04 * abs(sin(s * 6.5)), face: "happy", mouth: "smile" }) },
  shake: { kind: "mood", secs: 1.8, at: (s) => ({ yaw: 1.2 * sin(s * 12), head: 0.05 * sin(s * 12), headX: 3 * sin(s * 12), face: "closed", mouth: "wave", ears: 0.5 * sin(s * 12 - 0.6) }) },
  question: { kind: "mood", secs: 3, loop: true, at: (s) => ({ head: 0.2 + 0.03 * sin(s * 1.7), lean: 0.05, ...right(1, 0.75, 0.3), handR: "fist", prop: "questionpaper", fx: ["question"], mouth: "wave" }) },
  think: { kind: "mood", secs: 4, loop: true, at: (s) => ({ head: -0.15 + 0.04 * sin(s * 1.3), pitch: -0.7, turn: 0.22, yaw: 0.4, ...left(1, -0.12, 0.06, -1), atL: ["chin", 1], handL: "point", lean: -0.04, legR: 0.14 * max(0, sin(s * 5)), fx: ["dots"], mouth: "wave" }) },
  coy: { kind: "mood", secs: 2.6, at: (s) => ({ turn: 0.26 * sin(s * 3.6 - 0.4), chest: 0.14 * sin(s * 3.6), lean: 0.08 * sin(s * 3.6), x: 5 * sin(s * 3.6), head: 0.15 * sin(s * 3.6 + 0.7), ...both(1, 0.22, 0.35), atL: ["cheeks", 0.85], atR: ["cheeks", 0.85], handL: "fist", handR: "fist", yaw: 0.35 * sin(s * 3.6), face: "happy", mouth: "cat", fx: ["hearts", "blush"], ears: -0.2 }) },
  pout: {
    kind: "mood", secs: 2.4,
    at: (s) => {
      const fit = exp(-((s % 1.8) * 3));
      return { x: 3 * sin(s * 30) * fit, head: -0.1 + 0.05 * sin(s * 30) * fit, pitch: 0.5, ...both(1, 0.35, -0.45 + 0.3 * abs(sin(s * 8)) * fit), handL: "fist", handR: "fist", legR: 0.4 * max(0, sin(s * 9)) * fit, sy: 0.985, ears: -0.6, mouth: "sad", fx: ["tear"], eyes: 0.96 };
    },
  },
  stomp: {
    kind: "mood", secs: 2.4,
    at: (s) => {
      const w = sin(s * 11);
      return { legL: 0.7 * max(0, w), legR: 0.7 * max(0, -w), y: -3 * abs(w), ...both(1, 0.55, -0.55 + 0.35 * abs(w)), handL: "fist", handR: "fist", head: 0.06 * w, ears: -0.7, face: "open", eyes: 0.88, mouth: "sad", fx: ["anger", "dust"] };
    },
  },
  cry: { kind: "mood", secs: 3, at: (s) => ({ ...both(1, 0.2, 0.38), atL: ["eyes", 1], atR: ["eyes", 1], handL: "fist", handR: "fist", headY: 3 + 2 * sin(s * 9), head: 0.05 * sin(s * 4.5), sy: 0.97 + 0.01 * sin(s * 9), pitch: 0.5, ears: -0.8, face: "closed", mouth: "sad", fx: ["tear"] }) },
  laugh: { kind: "mood", secs: 2.8, at: (s) => ({ y: -5 * abs(sin(s * 11)), chest: 0.05 * sin(s * 11), head: 0.12 * sin(s * 5.5), pitch: -0.5, ...both(1, 0.12, -0.35 + 0.08 * sin(s * 11)), atL: ["belly", 0.9], atR: ["belly", 0.9], handL: "relax", handR: "relax", sy: 1 + 0.03 * sin(s * 22), face: "happy", mouth: "open", fx: ["tear"], ears: 0.3 * sin(s * 11) }) },
  shy: { kind: "mood", secs: 2.6, at: (s) => ({ turn: -0.24, yaw: -0.3, pitch: 0.7, head: -0.16 + 0.02 * sin(s * 2), lean: -0.06, chest: -0.07, ...both(1, 0.14, 0.4), atL: ["cheeks", 1], atR: ["cheeks", 1], handL: "relax", handR: "relax", x: -3, ears: -0.5, face: "closed", mouth: "rest", fx: ["blush"] }) },
  surprised: {
    kind: "mood", secs: 1.8,
    at: (s) => {
      const pop = smooth(0, 0.1, s) * (1 - smooth(0.25, 0.6, s));
      const k = span(s, 1.8, 0.15);
      return { y: -26 * pop, sy: 1 + 0.1 * pop, sx: 1 - 0.05 * pop, hatY: 14 * pop, ears: 0.9 * k, eyes: 1 + 0.16 * k, ...both(k, 0.8, 0.45), handL: "open", handR: "open", mouth: "o", face: "open", fx: ["shock"] };
    },
  },
  dizzy: { kind: "mood", secs: 3.2, at: (s) => ({ x: 8 * sin(s * 4), lean: 0.14 * sin(s * 4), head: 0.18 * sin(s * 4 + 0.8), headX: 3 * cos(s * 8), headY: 2 * sin(s * 8), ...both(0.7, 0.7, -0.3 + 0.2 * sin(s * 4)), handL: "open", handR: "open", ears: -0.4, face: "closed", mouth: "wave", fx: ["dizzy"] }) },
  love: { kind: "mood", secs: 3, at: (s) => ({ ...both(1, 0.2, 0.3), atL: ["cheeks", 1], atR: ["cheeks", 1], handL: "relax", handR: "relax", y: -4 * abs(sin(s * 5)), head: 0.1 * sin(s * 2.5), lean: 0.05 * sin(s * 2.5), ears: 0.3, face: "happy", mouth: "cat", fx: ["hearts", "blush"] }) },
  angry: { kind: "mood", secs: 2.2, at: (s) => ({ ...both(1, 0.5, -0.4), handL: "fist", handR: "fist", x: 1.4 * sin(s * 40), turn: 0.24, yaw: 0.3, head: -0.06, sy: 1.02, ears: -0.6, eyes: 0.86, mouth: "sad", fx: ["anger"] }) },
  sleep: { kind: "mood", secs: 8, loop: true, at: (s) => ({ head: 0.2 + 0.035 * sin(s * 1.3), headY: 5 + 1.5 * sin(s * 1.3), pitch: 0.9, sy: 0.975 + 0.016 * sin(s * 1.3), lean: 0.03 * sin(s * 0.65), ears: -0.5, face: "closed", mouth: "rest", fx: ["zzz"] }) },

  // ---------------------------------------------------------------- work (what the backend says)
  write: { kind: "work", secs: 10, loop: true, at: (s) => ({ pitch: 0.8, head: 0.07 + 0.03 * sin(s * 2.2), ...right(1, 0.35, -0.55 + 0.05 * sin(s * 13), 0.2 * sin(s * 13)), ...left(0.8, 0.4, -0.65), handR: "fist", handL: "open", prop: "desk", chest: 0.03 }) },
  read: { kind: "work", secs: 10, loop: true, at: (s) => ({ pitch: 0.8, head: 0.06 * sin(s * 0.9), ...both(1, 0.3, -0.4), atL: ["book", 1], atR: ["book", 1], handL: "fist", handR: "fist", prop: "book" }) },
  paper: { kind: "work", secs: 6, loop: true, at: (s) => ({ ...right(1, 0.85, 0.15 + 0.06 * sin(s * 2.2)), handR: "fist", prop: "paper", head: 0.08, yaw: 0.4 }) },
  watch: { kind: "work", secs: 6, loop: true, at: (s) => ({ ...left(1, 0.5, 0.05), handL: "fist", prop: "watch", head: -0.12 + 0.02 * sin(s * 2), pitch: 0.5, legR: 0.35 * max(0, sin(s * 9)), fx: ["sweat"], mouth: "wave" }) },
  cheer: {
    kind: "work", secs: 2.6,
    at: (s) => {
      const j = jump(s, 0.72, 34, 3);
      return { ...j, spin: j.n >= 1 && j.n < 2 ? TAU * smooth(0.12, 0.88, j.n - 1) : 0, ...both(1, 0.65, 0.85, 0.5 * sin(s * 16)), handL: "open", handR: "open", face: "happy", mouth: "open", fx: ["confetti"] };
    },
  },

  // ---------------------------------------------------------------- touch
  pat: { kind: "touch", secs: 3, loop: true, at: (s) => ({ sy: 0.94 + 0.03 * sin(s * 7), sx: 1.05 - 0.02 * sin(s * 7), head: 0.08 * sin(s * 3.5), headY: 3 + 2 * sin(s * 7), pitch: 0.5, ears: -0.4 + 0.2 * sin(s * 7), face: "happy", mouth: "cat", fx: ["hearts", "blush"] }) },
  tickle: { kind: "touch", secs: 2, at: (s) => ({ sx: 1 + 0.06 * sin(s * 16) * exp(-s), sy: 1 - 0.06 * sin(s * 16) * exp(-s), x: 3 * sin(s * 22) * exp(-s * 0.7), chest: 0.06 * sin(s * 14), ...both(1, 0.12, -0.5 + 0.1 * sin(s * 16)), atL: ["belly", 0.85], atR: ["belly", 0.85], handL: "relax", handR: "relax", y: -4 * abs(sin(s * 9)), pitch: -0.4, face: "happy", mouth: "open", fx: ["tear"] }) },
  pinch: { kind: "touch", secs: 1.6, at: (s) => ({ head: -0.14 * span(s, 1.6), headX: -4 * span(s, 1.6), pitch: -0.2, eyes: 0.92, ears: -0.3, face: s < 1 ? "wink" : "open", mouth: "wave", fx: ["blush"] }) },
  adore: { kind: "touch", secs: 3, loop: true, at: (s) => ({ head: 0.07 * sin(s * 2.6), headY: 1.5, pitch: 0.35, ears: 0.25 * sin(s * 5), face: "happy", mouth: "cat", fx: ["hearts"] }) },
  blushing: { kind: "touch", secs: 2, loop: true, at: (s) => ({ head: -0.1, lean: -0.03, pitch: -0.2, ears: 0.2 * sin(s * 6), mouth: "cat", fx: ["blush"] }) },
  earflick: { kind: "touch", secs: 1.2, at: (s) => ({ ears: 0.9 * sin(s * 20) * exp(-s * 2.2), hatY: 5 * abs(sin(s * 12)) * exp(-s * 2.5), head: 0.05 * sin(s * 10) * exp(-s), face: "wink", mouth: "smile" }) },
  hairsway: { kind: "touch", secs: 2, at: (s) => ({ chest: 0.1 * sin(s * 5), head: -0.1 * sin(s * 5), lean: 0.06 * sin(s * 5), x: 4 * sin(s * 5), ears: 0.3 * sin(s * 5), mouth: "smile" }) },
  highfive: {
    kind: "touch", secs: 1.6,
    at: (s) => {
      const k = span(s, 1.6, 0.15);
      const hit = exp(-((s - 0.35) * (s - 0.35)) * 90);
      return { ...right(k, 0.95, 0.75 + 0.2 * hit, -0.1), handR: "open", lean: -0.08 * k, y: -8 * hit, face: "happy", mouth: "open", fx: hit > 0.2 || s > 0.4 ? ["sparks"] : [] };
    },
  },
  skirt: { kind: "touch", secs: 1.8, at: (s) => ({ ...both(1, 0.2, -0.75), handL: "open", handR: "open", sy: 0.96, y: -5 * abs(sin(s * 10)) * exp(-s), head: -0.1, pitch: 0.3, face: "closed", mouth: "wave", fx: ["blush"] }) },
  foot: { kind: "touch", secs: 1.2, at: (s) => ({ legR: 0.8 * abs(sin(s * 8)) * exp(-s), kickR: 0.5 * sin(s * 8) * exp(-s), y: -6 * abs(sin(s * 8)) * exp(-s), lean: -0.05, eyes: 1.06, mouth: "o" }) },
  /** Held up by the window being dragged: the rest of the swinging comes from the drag. */
  dangle: { kind: "touch", secs: 2, loop: true, at: (s) => ({ legL: 0.15, legR: 0.15, kickL: 0.3 * sin(s * 7), kickR: 0.3 * sin(s * 7 + 0.5), ...both(0.9, 0.6, 0.4 + 0.15 * sin(s * 8)), handL: "open", handR: "open", sy: 1.05, sx: 0.97, eyes: 1.1, ears: 0.5, mouth: "o" }) },
  land: { kind: "touch", secs: 0.9, at: (s) => ({ sy: 1 - 0.2 * exp(-s * 5) * cos(s * 16), sx: 1 + 0.14 * exp(-s * 5) * cos(s * 16), ...both(0.8 * exp(-s * 3), 0.8, 0), handL: "open", handR: "open", face: s < 0.35 ? "closed" : "open", mouth: "wave", fx: ["dust"] }) },
  squashed: { kind: "touch", secs: 0.9, at: (s) => ({ sy: 1 - 0.28 * exp(-s * 3.5) * cos(s * 12), sx: 1 + 0.2 * exp(-s * 3.5) * cos(s * 12), ears: -0.6 * exp(-s * 2), face: "closed", mouth: "wave" }) },
  attention: { kind: "touch", secs: 1.6, loop: true, at: (s) => ({ ears: 0.35 + 0.1 * sin(s * 4), eyes: 1.04, head: 0.04 * sin(s * 2) }) },
  rpsready: { kind: "touch", secs: 1.5, loop: true, at: (s) => ({ ...right(1, 0.7, 0.1 + 0.25 * abs(sin(s * 8))), handR: "fist", y: -3 * abs(sin(s * 8)), face: "open", mouth: "open", ears: 0.2 }) },
  rock: { kind: "touch", secs: 2, at: () => ({ ...right(1, 0.9, 0.5), handR: "fist", lean: -0.05, mouth: "open" }) },
  scissors: { kind: "touch", secs: 2, at: () => ({ ...right(1, 0.9, 0.5), handR: "peace", lean: -0.05, mouth: "open" }) },
  paperhand: { kind: "touch", secs: 2, at: () => ({ ...right(1, 0.9, 0.5), handR: "open", lean: -0.05, mouth: "open" }) },
  walk: {
    kind: "touch", secs: 2, loop: true,
    at: (s, side) => {
      const w = sin(s * 9);
      return { turn: 0.46 * side, yaw: 0.2 * side, lean: 0.05 * side, y: -3 * abs(w), legL: 0.5 * max(0, w), legR: 0.5 * max(0, -w), ...both(0.8, 0.35, -0.5), armLup: -0.55 + 0.25 * w, armRup: -0.55 - 0.25 * w, handL: "fist", handR: "fist", head: 0.04 * w, mouth: "smile" };
    },
  },
  study_bow: {
    kind: "act", secs: 2.3,
    at: (s) => {
      const k = span(s, 2.3, 0.45) * sin(Math.PI * s / 2.3);
      return { ...both(k, 0.12, -0.25), atL: ["lap", 1], atR: ["lap", 1], chest: 0.16 * k, headY: 10 * k, head: 0.12 * k, pitch: 0.55 * k, face: "happy", mouth: "smile", fx: k > 0.5 ? ["stars"] : [] };
    },
  },
  heart_spin: {
    kind: "act", secs: 3,
    at: (s, side) => {
      const lift = span(s, 3, 0.3);
      return { ...both(lift, 0.35, 0.75), handL: "heart", handR: "heart", spin: side * TAU * smooth(0.35, 1.65, s), y: -10 * span(s, 1.9, 0.8), face: "wink", mouth: "smile", fx: lift > 0.5 ? ["hearts"] : [] };
    },
  },
  ribbon_dance: {
    kind: "dance", secs: 6, bpm: 108,
    at: (s) => {
      const k = span(s, 6, 0.35);
      const phase = s * TAU * 1.8;
      return { ...left(k, 0.7, 0.25 + 0.3 * sin(phase)), ...right(k, 0.7, 0.25 + 0.3 * cos(phase)), handL: "open", handR: "open", x: 14 * k * sin(phase / 4), lean: 0.15 * k * sin(phase / 4), y: -6 * k * bounce(phase / TAU), face: "happy", fx: k > 0.5 ? ["notes", "sparks"] : [] };
    },
  },
  encore: {
    kind: "dance", secs: 6.4, bpm: 120,
    at: (s, side) => {
      const k = span(s, 6.4, 0.35);
      const hop = jump(s, 0.9, 18, 4);
      return { ...hop, ...both(k, 0.85, 0.3 + 0.4 * sin(s * 7)), handL: "peace", handR: "peace", spin: side * TAU * smooth(1.8, 4.6, s), face: "happy", mouth: "grin", fx: k > 0.5 ? ["confetti", "stars"] : [] };
    },
  },
} satisfies Record<string, Motion>;

export type MotionId = keyof typeof MOTIONS;

export function motion(id: MotionId): Motion {
  return MOTIONS[id];
}

export function motionsOf(kind: Kind): MotionId[] {
  return (Object.keys(MOTIONS) as MotionId[]).filter((id) => MOTIONS[id].kind === kind);
}

/** The whole pose ``s`` seconds into a motion, over the breathing that never stops. */
export function frameAt(id: MotionId | null, t: number, s: number, side: 1 | -1 = 1): Aim & Frame {
  const breath = sin(t * 2.2);
  const shift = sin(t * 0.85);
  const standing: Aim = {
    ...REST,
    sy: 1 + 0.009 * breath,
    lean: 0.02 * shift,
    chest: 0.022 * sin(t * 0.85 - 0.5),
    head: -0.045 * sin(t * 0.85 - 0.9),
    headY: -0.5 * breath,
    ears: 0.04 * sin(t * 1.1),
  };
  if (!id) return standing;
  const f = MOTIONS[id].at(s, side);
  return { ...standing, ...f };
}
