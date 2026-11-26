import { useEffect, useId, useRef, useState } from "react";
import { Follow } from "../petDepth";
import type { Form, PetId } from "../petKinds";
import { TEMPER } from "../petKinds";
import { frameAt, REST, type Aim, type Face, type Fx, type Mouth as MouthShape, type MotionId } from "../petMotions";
import { WAYS } from "../petRig";
import type { Input } from "../petRig";
import { Effects, Speaker } from "./PetEffects";
import type { PetZone } from "./PetGirl";
import { Wear, WEAR_AT, type WearId } from "./Wear";

/* The pets that are drawn rather than cut out of a picture (DESIGN 五只桌宠与形态): 奶糖龙, 发条猫,
 * 机器魔方 in all four forms, 莓莓 and 汐汐 in their first two. Each is a few shapes with light and
 * shade; the same motions as the girls' move a body, a head, ears or horns, little paws, feet, a
 * tail, wings. Everything in the shared 200 x 220 space; the ground is at y = 207. */

type Pt = [number, number];
type Pal = { base: string; light: string; shade: string; ink: string } & Record<string, string>;

type Design = {
  pal: Pal;
  /** Where the head turns and nods. */
  neck: Pt;
  face: { at: Pt; gap: number; eye: number; kind: "gem" | "cat" | "led" | "dot"; iris?: string; mouth: number; cheeks?: boolean };
  ears?: { pivot: [Pt, Pt]; spread: number };
  arms?: { shoulder: [Pt, Pt]; rest: [Pt, Pt]; reach: number; paw: number; float?: boolean };
  feet?: [Pt, Pt];
  tail?: Pt;
  wings?: [Pt, Pt];
  hover?: number;
  /** Where things worn sit, in the head's or the body's own place. */
  wear: Record<"crown" | "side" | "eyes" | "ears" | "neck" | "back", Pt>;
  shadow: number;
  draw: Partial<Record<"behind" | "tail" | "wings" | "body" | "feet" | "earL" | "earR" | "head" | "over" | "back" | "orbit", (g: Grad) => React.ReactNode>>;
};
type Grad = (name: string) => string;

// ------------------------------------------------------------------------------- palettes

const PAL: Record<string, Pal> = {
  cream: { base: "var(--cr-cream-base)", light: "var(--cr-cream-light)", shade: "var(--cr-cream-shade)", ink: "var(--cr-cream-ink)", belly: "var(--cr-cream-belly)", blush: "var(--cr-cream-blush)", horn: "var(--cr-cream-horn)", hornShade: "var(--cr-cream-horn-shade)", wing: "var(--cr-cream-wing)" },
  star: { base: "var(--cr-star-base)", light: "var(--cr-star-light)", shade: "var(--cr-star-shade)", ink: "var(--cr-star-ink)", belly: "var(--cr-star-belly)", blush: "var(--cr-star-blush)", horn: "var(--cr-star-horn)", hornShade: "var(--cr-star-horn-shade)", wing: "var(--cr-star-wing)", star: "var(--cr-star-star)", flame: "var(--cr-star-flame)" },
  clock: { base: "var(--cr-clock-base)", light: "var(--cr-clock-light)", shade: "var(--cr-clock-shade)", ink: "var(--cr-clock-ink)", stripe: "var(--cr-clock-stripe)", inner: "var(--cr-clock-inner)", brass: "var(--cr-clock-brass)", brassShade: "var(--cr-clock-brass-shade)", blush: "var(--cr-clock-blush)", ribbon: "var(--cr-clock-ribbon)" },
  cube: { base: "var(--cr-cube-base)", light: "var(--cr-cube-light)", shade: "var(--cr-cube-shade)", ink: "var(--cr-cube-ink)", edge: "var(--cr-cube-edge)", screen: "var(--cr-cube-screen)", screen2: "var(--cr-cube-screen2)", led: "var(--cr-cube-led)", accent: "var(--cr-cube-accent)", glow: "var(--cr-cube-glow)" },
  berry: { base: "var(--cr-berry-base)", light: "var(--cr-berry-light)", shade: "var(--cr-berry-shade)", ink: "var(--cr-berry-ink)", seed: "var(--cr-berry-seed)", leaf: "var(--cr-berry-leaf)", leafShade: "var(--cr-berry-leaf-shade)", bow: "var(--cr-berry-bow)", beret: "var(--cr-berry-beret)", blush: "var(--cr-berry-blush)" },
  tide: { base: "var(--cr-tide-base)", light: "var(--cr-tide-light)", shade: "var(--cr-tide-shade)", ink: "var(--cr-tide-ink)", cap: "var(--cr-tide-cap)", band: "var(--cr-tide-band)", blush: "var(--cr-tide-blush)", jelly: "var(--cr-tide-jelly)" },
};

// --------------------------------------------------------------------------------- shapes

const P = (d: string, g: Grad, fill = "body", ink = true) => <path d={d} fill={g(fill)} className={ink ? "cr-ink" : undefined} />;
const egg = (cx: number, cy: number, rx: number, ry: number) =>
  `M${cx} ${cy - ry} C${cx + rx * 0.98} ${cy - ry} ${cx + rx} ${cy + ry * 0.2} ${cx + rx} ${cy + ry * 0.35} C${cx + rx} ${cy + ry} ${cx - rx} ${cy + ry} ${cx - rx} ${cy + ry * 0.35} C${cx - rx} ${cy + ry * 0.2} ${cx - rx * 0.98} ${cy - ry} ${cx} ${cy - ry} Z`;
const blob = (cx: number, cy: number, rx: number, ry: number, flat = 0.15) =>
  `M${cx} ${cy - ry} C${cx + rx * 0.9} ${cy - ry} ${cx + rx} ${cy - ry * 0.25} ${cx + rx} ${cy + ry * 0.2} C${cx + rx} ${cy + ry * (0.9 - flat)} ${cx + rx * 0.6} ${cy + ry} ${cx} ${cy + ry} C${cx - rx * 0.6} ${cy + ry} ${cx - rx} ${cy + ry * (0.9 - flat)} ${cx - rx} ${cy + ry * 0.2} C${cx - rx} ${cy - ry * 0.25} ${cx - rx * 0.9} ${cy - ry} ${cx} ${cy - ry} Z`;
const star = (cx: number, cy: number, r: number, k = 0.45, n = 5) =>
  Array.from({ length: n * 2 }, (_, i) => {
    const a = (i * Math.PI) / n - Math.PI / 2;
    const q = i % 2 ? r * k : r;
    return `${i ? "L" : "M"}${(cx + q * Math.cos(a)).toFixed(1)} ${(cy + q * Math.sin(a)).toFixed(1)}`;
  }).join(" ") + " Z";

/** A cube seen a little from above and from the right: front, top, side. */
function cube(g: Grad, x: number, y: number, s: number, depth = 0.22) {
  const d = s * depth;
  const r = s * 0.16;
  return (
    <>
      <path d={`M${x + r} ${y} L${x + s - r} ${y} L${x + s - r + d} ${y - d} L${x + r + d} ${y - d} Z`} fill={g("top")} className="cr-ink" />
      <path d={`M${x + s} ${y + r} L${x + s + d} ${y + r - d} L${x + s + d} ${y + s - r - d} L${x + s} ${y + s - r} Z`} fill={g("side")} className="cr-ink" />
      <rect x={x} y={y} width={s} height={s} rx={r} fill={g("body")} className="cr-ink" />
    </>
  );
}

function screen(g: Grad, x: number, y: number, w: number, h: number) {
  return <rect x={x} y={y} width={w} height={h} rx={h * 0.22} fill={g("screen")} className="cr-ink-thin" />;
}

// -------------------------------------------------------------------------------- designs

const W_HEAD = (crown: Pt, eyes: Pt, neck: Pt, back: Pt, side?: Pt, ears?: Pt) => ({
  crown, eyes, neck, back, side: side ?? [crown[0] + 26, crown[1] + 14], ears: ears ?? [eyes[0], eyes[1] - 6],
});

const DESIGNS: Record<string, Design> = {
  // ------------------------------------------------------------------ 奶糖龙
  "cream-1": {
    pal: PAL.cream!, neck: [100, 160], shadow: 40,
    face: { at: [100, 146], gap: 22, eye: 6.2, kind: "gem", iris: "var(--cr-iris-cream)", mouth: 13 },
    wear: W_HEAD([100, 98], [100, 146], [100, 182], [100, 160]),
    draw: {
      body: (g) => (
        <>
          {P(egg(100, 156, 44, 54), g, "shell")}
          {[[78, 176, 7], [118, 186, 5], [126, 160, 6], [84, 196, 4], [110, 128, 4]].map(([x, y, r], i) => <circle key={i} cx={x} cy={y} r={r} fill={g("spot")} />)}
        </>
      ),
      head: (g) => (
        <>
          <path d="M60 140 L74 132 L86 142 L100 130 L114 142 L126 132 L140 140 L140 150 L60 150 Z" fill={g("shell")} className="cr-ink-thin" />
          <path d="M84 110 Q88 96 94 108 M106 108 Q112 96 116 110" fill="none" className="cr-ink-thick" />
        </>
      ),
    },
  },
  "cream-2": {
    pal: PAL.cream!, neck: [100, 150], shadow: 44,
    face: { at: [100, 140], gap: 26, eye: 8.5, kind: "gem", iris: "var(--cr-iris-cream)", mouth: 14, cheeks: true },
    ears: { pivot: [[84, 104], [116, 104]], spread: 1 },
    arms: { shoulder: [[66, 156], [134, 156]], rest: [[64, 172], [136, 172]], reach: 24, paw: 7.5 },
    feet: [[84, 201], [116, 201]], tail: [128, 186], wings: [[72, 140], [128, 140]],
    wear: W_HEAD([100, 98], [100, 140], [100, 168], [100, 150]),
    draw: {
      tail: (g) => <path d="M0 0 C18 6 30 -6 34 -20 C38 -12 34 4 22 10 C14 14 4 12 -2 6 Z" fill={g("body")} className="cr-ink" />,
      wings: (g) => <path d="M0 0 C-10 -16 -26 -18 -28 -8 C-22 -6 -22 0 -14 2 C-18 8 -8 10 0 6 Z" fill={g("wing")} className="cr-ink" />,
      body: (g) => (
        <>
          {P(blob(100, 152, 44, 52), g)}
          <ellipse cx="100" cy="170" rx="24" ry="22" fill={g("belly")} />
        </>
      ),
      earL: (g) => <path d="M-8 4 C-8 -8 -4 -14 0 -16 C4 -14 8 -8 8 4 Z" fill={g("horn")} className="cr-ink" />,
      earR: (g) => <path d="M-8 4 C-8 -8 -4 -14 0 -16 C4 -14 8 -8 8 4 Z" fill={g("horn")} className="cr-ink" />,
      feet: (g) => <ellipse rx="11" ry="7" fill={g("body")} className="cr-ink" />,
    },
  },
  "cream-3": {
    pal: PAL.cream!, neck: [100, 142], shadow: 46,
    face: { at: [100, 116], gap: 30, eye: 9, kind: "gem", iris: "var(--cr-iris-cream)", mouth: 15, cheeks: true },
    ears: { pivot: [[80, 84], [120, 84]], spread: 1.2 },
    arms: { shoulder: [[74, 156], [126, 156]], rest: [[70, 176], [130, 176]], reach: 32, paw: 8 },
    feet: [[86, 201], [114, 201]], tail: [122, 188], wings: [[78, 146], [122, 146]],
    wear: W_HEAD([100, 72], [100, 116], [100, 146], [100, 160]),
    draw: {
      tail: (g) => (
        <>
          <path d="M0 0 C22 8 40 -4 46 -24 C48 -12 44 6 28 12 C16 16 6 12 -2 6 Z" fill={g("body")} className="cr-ink" />
          <path d="M44 -24 L52 -34 L56 -22 L48 -18 Z" fill={g("blush")} className="cr-ink-thin" />
        </>
      ),
      wings: (g) => <path d="M0 0 C-12 -24 -36 -30 -42 -14 C-34 -12 -34 -4 -24 -2 C-30 6 -16 12 0 8 Z" fill={g("wing")} className="cr-ink" />,
      body: (g) => (
        <>
          {P(blob(100, 174, 34, 32), g)}
          <ellipse cx="100" cy="180" rx="20" ry="20" fill={g("belly")} />
        </>
      ),
      earL: (g) => <path d="M-9 6 C-12 -10 -6 -22 4 -26 C0 -16 4 -6 8 6 Z" fill={g("horn")} className="cr-ink" />,
      earR: (g) => <path d="M9 6 C12 -10 6 -22 -4 -26 C0 -16 -4 -6 -8 6 Z" fill={g("horn")} className="cr-ink" />,
      head: (g) => P(blob(100, 114, 46, 40, 0.3), g),
      feet: (g) => <ellipse rx="11" ry="7" fill={g("body")} className="cr-ink" />,
    },
  },
  "cream-4": {
    pal: PAL.star!, neck: [100, 140], shadow: 52,
    face: { at: [100, 112], gap: 30, eye: 9.5, kind: "gem", iris: "var(--cr-iris-star)", mouth: 15, cheeks: true },
    ears: { pivot: [[78, 80], [122, 80]], spread: 1.3 },
    arms: { shoulder: [[72, 154], [128, 154]], rest: [[68, 174], [132, 174]], reach: 34, paw: 8.5 },
    feet: [[86, 201], [114, 201]], tail: [122, 186], wings: [[76, 140], [124, 140]],
    wear: W_HEAD([100, 66], [100, 112], [100, 144], [100, 158]),
    draw: {
      behind: (g) => <ellipse cx="100" cy="130" rx="74" ry="64" fill={g("halo")} />,
      tail: (g) => (
        <>
          <path d="M0 0 C24 8 44 -6 50 -28 C52 -14 48 6 30 12 C18 16 6 12 -2 6 Z" fill={g("body")} className="cr-ink" />
          <path d="M48 -26 C44 -40 56 -48 60 -58 C64 -46 70 -38 62 -24 Z" fill={g("flame")} className="cr-ink-thin cr-flicker" />
        </>
      ),
      wings: (g) => (
        <>
          <path d="M0 0 C-14 -34 -52 -44 -60 -18 C-48 -16 -48 -6 -36 -4 C-44 8 -22 16 0 10 Z" fill={g("wing")} className="cr-ink" />
          <path d={star(-30, -18, 4)} fill={g("star")} />
          <path d={star(-44, -26, 3)} fill={g("star")} />
        </>
      ),
      body: (g) => (
        <>
          {P(blob(100, 172, 36, 34), g)}
          <ellipse cx="100" cy="178" rx="21" ry="21" fill={g("belly")} />
          <path d={star(100, 178, 7)} fill={g("star")} className="cr-ink-thin" />
        </>
      ),
      earL: (g) => <path d="M-8 6 L-14 -16 L-4 -10 L2 -30 L6 -8 L10 6 Z" fill={g("horn")} className="cr-ink" />,
      earR: (g) => <path d="M8 6 L14 -16 L4 -10 L-2 -30 L-6 -8 L-10 6 Z" fill={g("horn")} className="cr-ink" />,
      head: (g) => (
        <>
          {P(blob(100, 110, 48, 42, 0.3), g)}
          <path d={star(78, 90, 4)} fill={g("star")} />
          <path d={star(124, 92, 3)} fill={g("star")} />
        </>
      ),
      orbit: (g) => (
        <>
          {[0, 1, 2].map((i) => (
            <path key={i} className="cr-crystal" style={{ animationDelay: `${-i * 1.3}s` }} d="M0 -7 L5 0 L0 7 L-5 0 Z" fill={g("horn")} />
          ))}
        </>
      ),
      feet: (g) => <ellipse rx="12" ry="7" fill={g("body")} className="cr-ink" />,
    },
  },
  // ------------------------------------------------------------------ 发条猫
  "clock-1": {
    pal: PAL.clock!, neck: [100, 170], shadow: 42,
    face: { at: [100, 160], gap: 30, eye: 9, kind: "cat", iris: "var(--cr-iris-cat)", mouth: 15, cheeks: true },
    ears: { pivot: [[74, 128], [126, 128]], spread: 1 },
    tail: [138, 168],
    wear: W_HEAD([100, 112], [100, 158], [100, 200], [120, 140]),
    draw: {
      tail: (g) => (
        <g className="cr-key">
          <rect x="-3" y="-6" width="16" height="6" rx="2" fill={g("brass")} className="cr-ink-thin" />
          <path d="M12 -12 C22 -18 28 -8 20 -3 C28 2 22 12 12 6 Z" fill={g("brass")} className="cr-ink-thin" />
        </g>
      ),
      earL: (g) => (
        <>
          <path d="M-12 8 L-6 -22 L14 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M-7 4 L-4 -12 L7 1 Z" fill={g("inner")} />
        </>
      ),
      earR: (g) => (
        <>
          <path d="M12 8 L6 -22 L-14 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M7 4 L4 -12 L-7 1 Z" fill={g("inner")} />
        </>
      ),
      head: (g) => (
        <>
          {P(blob(100, 166, 46, 40, 0.1), g)}
          <path d="M92 130 Q100 124 108 130 M90 138 Q100 132 110 138" fill="none" stroke={g("stripe")} strokeWidth="3.5" strokeLinecap="round" />
          <path d="M52 166 L70 168 M52 176 L70 174 M148 166 L130 168 M148 176 L130 174" className="cr-whisker" />
        </>
      ),
    },
  },
  "clock-2": {
    pal: PAL.clock!, neck: [100, 152], shadow: 42,
    face: { at: [100, 124], gap: 28, eye: 8.5, kind: "cat", iris: "var(--cr-iris-cat)", mouth: 14, cheeks: true },
    ears: { pivot: [[76, 96], [124, 96]], spread: 1 },
    arms: { shoulder: [[84, 168], [116, 168]], rest: [[86, 192], [114, 192]], reach: 24, paw: 7 },
    feet: [[86, 202], [114, 202]], tail: [124, 190], wings: [[112, 168], [112, 168]],
    wear: W_HEAD([100, 82], [100, 124], [100, 152], [100, 168]),
    draw: {
      tail: (g) => <path d="M0 0 C16 -2 22 -16 18 -30 C26 -24 30 -6 20 4 C14 10 4 10 -2 6 Z" fill={g("body")} className="cr-ink" />,
      wings: (g) => (
        <g className="cr-key">
          <rect x="-2" y="-4" width="16" height="6" rx="2" fill={g("brass")} className="cr-ink-thin" />
          <path d="M14 -10 C24 -16 30 -6 22 -1 C30 4 24 14 14 8 Z" fill={g("brass")} className="cr-ink-thin" />
        </g>
      ),
      body: (g) => (
        <>
          {P(blob(100, 178, 26, 26), g)}
          <ellipse cx="100" cy="184" rx="14" ry="13" fill={g("light")} />
          <path d="M84 160 Q100 166 116 160" fill="none" stroke={g("ribbon")} strokeWidth="4" strokeLinecap="round" />
        </>
      ),
      earL: (g) => (
        <>
          <path d="M-12 8 L-6 -20 L13 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M-7 4 L-4 -11 L7 1 Z" fill={g("inner")} />
        </>
      ),
      earR: (g) => (
        <>
          <path d="M12 8 L6 -20 L-13 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M7 4 L4 -11 L-7 1 Z" fill={g("inner")} />
        </>
      ),
      head: (g) => (
        <>
          {P(blob(100, 126, 42, 36, 0.15), g)}
          <path d="M92 98 Q100 93 108 98 M91 105 Q100 100 109 105" fill="none" stroke={g("stripe")} strokeWidth="3" strokeLinecap="round" />
          <path d="M56 126 L72 128 M56 134 L72 133 M144 126 L128 128 M144 134 L128 133" className="cr-whisker" />
        </>
      ),
      feet: (g) => <ellipse rx="9" ry="6" fill={g("body")} className="cr-ink" />,
    },
  },
  "clock-3": {
    pal: PAL.clock!, neck: [100, 148], shadow: 46,
    face: { at: [100, 118], gap: 30, eye: 9.5, kind: "cat", iris: "var(--cr-iris-cat-blue)", mouth: 15, cheeks: true },
    ears: { pivot: [[74, 88], [126, 88]], spread: 1.1 },
    arms: { shoulder: [[80, 166], [120, 166]], rest: [[82, 192], [118, 192]], reach: 28, paw: 7.5 },
    feet: [[86, 202], [114, 202]], tail: [126, 186], wings: [[114, 164], [114, 164]],
    wear: W_HEAD([100, 76], [100, 118], [100, 148], [100, 168]),
    draw: {
      tail: (g) => <path d="M0 0 C22 -4 30 -24 22 -42 C36 -36 42 -10 28 4 C18 14 6 12 -2 6 Z" fill={g("body")} className="cr-ink cr-fluff" />,
      wings: (g) => (
        <g className="cr-key">
          <rect x="-2" y="-4" width="18" height="7" rx="2" fill={g("brass")} className="cr-ink-thin" />
          <path d="M16 -12 C28 -20 34 -6 25 -1 C34 6 26 18 16 10 Z" fill={g("brass")} className="cr-ink-thin" />
        </g>
      ),
      body: (g) => (
        <>
          {P(blob(100, 176, 30, 30), g)}
          <path d="M80 158 L86 168 L92 160 L100 170 L108 160 L114 168 L120 158 L118 176 Q100 190 82 176 Z" fill={g("light")} className="cr-ink-thin" />
          <circle cx="100" cy="160" r="5.5" fill={g("brass")} className="cr-ink-thin" />
          <path d="M84 156 Q100 162 116 156" fill="none" stroke={g("brassShade")} strokeWidth="3.5" strokeDasharray="3 2" />
        </>
      ),
      earL: (g) => (
        <>
          <path d="M-13 9 L-7 -24 L14 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M-8 5 L-5 -14 L8 1 Z" fill={g("inner")} />
          <path d="M-9 -20 L-14 -30 M-6 -22 L-6 -32" className="cr-whisker" />
        </>
      ),
      earR: (g) => (
        <>
          <path d="M13 9 L7 -24 L-14 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M8 5 L5 -14 L-8 1 Z" fill={g("inner")} />
          <path d="M9 -20 L14 -30 M6 -22 L6 -32" className="cr-whisker" />
        </>
      ),
      head: (g) => (
        <>
          {P("M56 124 L50 112 L60 112 L58 98 C64 80 136 80 142 98 L140 112 L150 112 L144 124 C146 146 126 158 100 158 C74 158 54 146 56 124 Z", g)}
          <path d={star(100, 96, 5)} fill={g("stripe")} />
          <path d="M54 124 L70 126 M54 132 L70 131 M146 124 L130 126 M146 132 L130 131" className="cr-whisker" />
        </>
      ),
      feet: (g) => <ellipse rx="9.5" ry="6" fill={g("body")} className="cr-ink" />,
    },
  },
  "clock-4": {
    pal: PAL.clock!, neck: [100, 140], shadow: 48,
    face: { at: [100, 108], gap: 30, eye: 9.5, kind: "cat", iris: "var(--cr-iris-cat-gold)", mouth: 14, cheeks: true },
    ears: { pivot: [[74, 78], [126, 78]], spread: 1.2 },
    arms: { shoulder: [[80, 160], [120, 160]], rest: [[84, 194], [116, 194]], reach: 32, paw: 7.5 },
    feet: [[88, 202], [112, 202]], tail: [124, 190], wings: [[116, 158], [116, 158]],
    wear: W_HEAD([100, 66], [100, 108], [100, 140], [100, 168]),
    draw: {
      behind: (g) => (
        <g className="cr-spin-slow">
          <circle cx="100" cy="128" r="62" fill="none" stroke={g("brass")} strokeWidth="2" strokeDasharray="6 6" opacity="0.55" />
        </g>
      ),
      tail: (g) => (
        <>
          <path d="M0 0 C24 -4 34 -26 30 -48 C42 -40 44 -14 32 2 C22 14 6 12 -2 6 Z" fill={g("body")} className="cr-ink" />
          <g transform="translate(32 -52)">
            <g className="cr-spin">
              <circle r="9" fill={g("brass")} className="cr-ink-thin" />
              {Array.from({ length: 8 }, (_, i) => <rect key={i} x="-2" y="-13" width="4" height="5" rx="1" fill={g("brass")} transform={`rotate(${i * 45})`} />)}
              <circle r="3" fill={g("brassShade")} />
            </g>
          </g>
        </>
      ),
      wings: (g) => (
        <g className="cr-key">
          <rect x="-2" y="-4" width="20" height="7" rx="2" fill={g("brass")} className="cr-ink-thin" />
          <path d="M18 -16 C34 -26 42 -6 28 -1 C42 6 34 26 18 14 Z" fill={g("brass")} className="cr-ink-thin" />
          <path d={star(26, -1, 4)} fill={g("light")} />
        </g>
      ),
      body: (g) => (
        <>
          {P("M74 196 C68 172 76 150 100 146 C124 150 132 172 126 196 Z", g)}
          <circle cx="100" cy="172" r="12" fill={g("light")} className="cr-ink-thin" />
          <path d="M100 172 L100 164 M100 172 L106 175" className="cr-hands" />
          <path d="M82 152 Q100 160 118 152" fill="none" stroke={g("ribbon")} strokeWidth="5" strokeLinecap="round" />
        </>
      ),
      earL: (g) => (
        <>
          <path d="M-13 9 L-7 -26 L14 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M-8 5 L-5 -15 L8 1 Z" fill={g("inner")} />
          <path d="M-12 -4 C-20 -6 -22 4 -14 4" fill="none" stroke={g("ribbon")} strokeWidth="3" />
        </>
      ),
      earR: (g) => (
        <>
          <path d="M13 9 L7 -26 L-14 2 Z" fill={g("body")} className="cr-ink" />
          <path d="M8 5 L5 -15 L-8 1 Z" fill={g("inner")} />
        </>
      ),
      head: (g) => (
        <>
          {P(blob(100, 112, 46, 38, 0.2), g)}
          <path d={star(100, 84, 5)} fill={g("brass")} />
          <path d="M52 112 L70 114 M52 120 L70 119 M148 112 L130 114 M148 120 L130 119" className="cr-whisker" />
        </>
      ),
      feet: (g) => <ellipse rx="9" ry="6" fill={g("body")} className="cr-ink" />,
    },
  },
  // ------------------------------------------------------------------ 机器魔方
  "cube-1": {
    pal: PAL.cube!, neck: [100, 170], shadow: 44,
    face: { at: [96, 160], gap: 24, eye: 7, kind: "led", mouth: 12 },
    ears: { pivot: [[100, 112], [100, 112]], spread: 0 },
    wear: W_HEAD([104, 112], [96, 156], [100, 200], [100, 160]),
    draw: {
      head: (g) => (
        <>
          {cube(g, 62, 124, 70)}
          {screen(g, 70, 134, 54, 46)}
        </>
      ),
    },
  },
  "cube-2": {
    pal: PAL.cube!, neck: [100, 168], shadow: 44, hover: 4,
    face: { at: [96, 152], gap: 24, eye: 7, kind: "led", mouth: 12 },
    ears: { pivot: [[106, 112], [106, 112]], spread: 0 },
    arms: { shoulder: [[56, 160], [144, 160]], rest: [[54, 174], [146, 174]], reach: 26, paw: 9, float: true },
    wear: W_HEAD([104, 104], [96, 150], [100, 196], [100, 160]),
    draw: {
      earL: (g) => (
        <>
          <path d="M0 0 L0 -14" className="cr-ink-thick" />
          <circle cx="0" cy="-17" r="4.5" fill={g("accent")} className="cr-ink-thin cr-blink" />
        </>
      ),
      head: (g) => (
        <>
          {cube(g, 62, 116, 70)}
          {screen(g, 70, 126, 54, 46)}
        </>
      ),
    },
  },
  "cube-3": {
    pal: PAL.cube!, neck: [100, 150], shadow: 46, hover: 5,
    face: { at: [96, 112], gap: 22, eye: 6.5, kind: "led", mouth: 11 },
    ears: { pivot: [[108, 76], [108, 76]], spread: 0 },
    arms: { shoulder: [[66, 168], [134, 168]], rest: [[60, 182], [140, 182]], reach: 30, paw: 9, float: true },
    wear: W_HEAD([104, 70], [96, 110], [100, 150], [100, 172]),
    draw: {
      body: (g) => (
        <>
          <ellipse cx="100" cy="200" rx="16" ry="5" fill={g("glow")} className="cr-jet" />
          <circle cx="100" cy="174" r="28" fill={g("body")} className="cr-ink" />
          <path d="M72 174 Q100 186 128 174" fill="none" stroke={g("accent")} strokeWidth="4" />
          <circle cx="100" cy="168" r="5" fill={g("led")} className="cr-blink" />
        </>
      ),
      earL: (g) => (
        <>
          <path d="M0 0 L0 -14" className="cr-ink-thick" />
          <circle cx="0" cy="-17" r="4.5" fill={g("accent")} className="cr-ink-thin cr-blink" />
        </>
      ),
      head: (g) => (
        <>
          {cube(g, 66, 80, 62)}
          {screen(g, 73, 89, 48, 40)}
        </>
      ),
    },
  },
  "cube-4": {
    pal: PAL.cube!, neck: [100, 150], shadow: 50, hover: 6,
    face: { at: [96, 112], gap: 26, eye: 7.5, kind: "led", mouth: 13 },
    ears: { pivot: [[108, 66], [108, 66]], spread: 0 },
    arms: { shoulder: [[60, 150], [140, 150]], rest: [[54, 168], [146, 168]], reach: 34, paw: 10, float: true },
    wings: [[64, 120], [136, 120]],
    wear: W_HEAD([104, 62], [96, 110], [100, 156], [100, 150]),
    draw: {
      behind: (g) => <ellipse cx="100" cy="118" rx="66" ry="20" fill="none" stroke={g("glow")} strokeWidth="3" opacity="0.7" />,
      wings: (g) => <path d="M0 0 L-34 -22 L-40 4 L-30 22 Z" fill={g("panel")} className="cr-ink-thin" />,
      body: (g) => (
        <>
          <path d="M84 178 L116 178 L108 198 L92 198 Z" fill={g("side")} className="cr-ink" />
          <ellipse cx="100" cy="202" rx="18" ry="5" fill={g("glow")} className="cr-jet" />
          <rect x="78" y="146" width="44" height="34" rx="10" fill={g("body")} className="cr-ink" />
          <circle cx="100" cy="163" r="7" fill={g("led")} className="cr-blink" />
        </>
      ),
      earL: (g) => (
        <>
          <path d="M-10 0 L0 -14 L10 0" fill="none" className="cr-ink-thick" />
          <path d={star(0, -18, 6)} fill={g("accent")} className="cr-ink-thin" />
        </>
      ),
      head: (g) => (
        <>
          {cube(g, 62, 72, 72)}
          {screen(g, 70, 82, 56, 48)}
        </>
      ),
      orbit: (g) => (
        <>
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <rect key={i} className="cr-module" style={{ animationDelay: `${-i}s` }} x="-6" y="-6" width="12" height="12" rx="3" fill={g(i % 2 ? "accent" : "top")} />
          ))}
        </>
      ),
    },
  },
  // ------------------------------------------------------------------ 莓莓, 汐汐: the first two forms
  "berry-1": {
    pal: PAL.berry!, neck: [100, 160], shadow: 40,
    face: { at: [100, 152], gap: 24, eye: 7, kind: "gem", iris: "var(--cr-iris-berry)", mouth: 13, cheeks: true },
    wear: W_HEAD([100, 96], [100, 150], [100, 194], [100, 160]),
    draw: {
      body: (g) => (
        <>
          {P("M100 204 C70 200 52 168 56 140 C60 116 80 108 100 116 C120 108 140 116 144 140 C148 168 130 200 100 204 Z", g)}
          {[[76, 176], [90, 190], [112, 190], [126, 176], [100, 172], [70, 150], [132, 150]].map(([x, y], i) => <ellipse key={i} cx={x} cy={y} rx="2.4" ry="3.4" fill={g("seed")} />)}
        </>
      ),
      head: (g) => (
        <>
          <path d="M100 118 C86 102 72 108 70 116 C82 118 92 120 100 118 C108 120 118 118 130 116 C128 108 114 102 100 118 Z" fill={g("leaf")} className="cr-ink" />
          <path d="M100 116 L96 104" className="cr-ink-thick" />
          <path d="M100 100 C88 88 76 92 78 102 C86 106 94 104 100 100 C106 104 114 106 122 102 C124 92 112 88 100 100 Z" fill={g("bow")} className="cr-ink" />
          {[[86, 96], [114, 96]].map(([x, y], i) => <circle key={i} cx={x} cy={y} r="2.4" fill="var(--cr-white)" />)}
        </>
      ),
    },
  },
  "berry-2": {
    pal: PAL.berry!, neck: [100, 150], shadow: 42,
    face: { at: [100, 136], gap: 28, eye: 9, kind: "gem", iris: "var(--cr-iris-berry)", mouth: 14, cheeks: true },
    ears: { pivot: [[78, 100], [122, 100]], spread: 1.2 },
    arms: { shoulder: [[66, 156], [134, 156]], rest: [[64, 174], [136, 174]], reach: 26, paw: 7 },
    feet: [[86, 202], [114, 202]], tail: [120, 182],
    wear: W_HEAD([104, 84], [100, 136], [100, 168], [100, 150]),
    draw: {
      tail: (g) => <path d="M0 0 C14 -4 26 -12 30 -26 C34 -14 30 0 20 6 C12 10 2 8 -2 4 Z" fill={g("shade")} className="cr-ink-thin" />,
      body: (g) => (
        <>
          {P(blob(100, 150, 44, 52), g)}
          <ellipse cx="100" cy="174" rx="22" ry="20" fill={g("light")} />
          {[[80, 186], [120, 186], [100, 192]].map(([x, y], i) => <ellipse key={i} cx={x} cy={y} rx="2" ry="3" fill={g("seed")} />)}
        </>
      ),
      earL: (g) => (
        <>
          <path d="M6 4 C-8 -18 -30 -12 -28 2 C-26 14 -8 12 6 4 Z" fill={g("bow")} className="cr-ink" />
          <circle cx="-16" cy="-2" r="2.6" fill="var(--cr-white)" />
          <circle cx="-8" cy="-8" r="2" fill="var(--cr-white)" />
        </>
      ),
      earR: (g) => (
        <>
          <path d="M-6 4 C8 -18 30 -12 28 2 C26 14 8 12 -6 4 Z" fill={g("bow")} className="cr-ink" />
          <circle cx="16" cy="-2" r="2.6" fill="var(--cr-white)" />
          <circle cx="8" cy="-8" r="2" fill="var(--cr-white)" />
        </>
      ),
      head: (g) => <path d="M70 108 C78 84 122 82 132 104 C124 102 110 96 100 98 C88 98 78 102 70 108 Z" fill={g("beret")} className="cr-ink" />,
      feet: (g) => <ellipse rx="10" ry="6" fill={g("body")} className="cr-ink" />,
    },
  },
  "tide-1": {
    pal: PAL.tide!, neck: [100, 160], shadow: 40,
    face: { at: [100, 160], gap: 24, eye: 7, kind: "gem", iris: "var(--cr-iris-tide)", mouth: 13, cheeks: true },
    wear: W_HEAD([100, 110], [100, 158], [100, 198], [100, 160]),
    draw: {
      body: (g) => (
        <>
          {P("M100 112 C118 136 144 156 144 176 C144 198 124 206 100 206 C76 206 56 198 56 176 C56 156 82 136 100 112 Z", g)}
          <path d="M72 168 C74 152 84 142 92 134" fill="none" stroke="var(--cr-white)" strokeWidth="5" strokeLinecap="round" opacity="0.8" />
        </>
      ),
      head: (g) => (
        <>
          <path d="M80 122 C82 108 118 108 120 122 Z" fill={g("cap")} className="cr-ink" />
          <path d="M78 122 L122 122 L126 128 L74 128 Z" fill={g("band")} className="cr-ink-thin" />
        </>
      ),
    },
  },
  "tide-2": {
    pal: PAL.tide!, neck: [100, 150], shadow: 40, hover: 8,
    face: { at: [100, 132], gap: 28, eye: 8.5, kind: "gem", iris: "var(--cr-iris-tide)", mouth: 14, cheeks: true },
    arms: { shoulder: [[70, 150], [130, 150]], rest: [[66, 166], [134, 166]], reach: 24, paw: 6, float: true },
    wear: W_HEAD([100, 90], [100, 132], [100, 154], [100, 150]),
    draw: {
      body: (g) => (
        <>
          {[0, 1, 2, 3].map((i) => (
            <path key={i} className="cr-tentacle" style={{ animationDelay: `${-i * 0.35}s` }} d={`M${78 + i * 15} 150 C${74 + i * 15} 166 ${86 + i * 15} 176 ${80 + i * 15} 192`} fill="none" stroke={g("jelly")} strokeWidth="6" strokeLinecap="round" />
          ))}
          {P("M56 150 C56 112 78 96 100 96 C122 96 144 112 144 150 C130 158 116 154 100 158 C84 154 70 158 56 150 Z", g)}
          <path d="M70 120 C74 110 82 104 90 102" fill="none" stroke="var(--cr-white)" strokeWidth="5" strokeLinecap="round" opacity="0.85" />
        </>
      ),
      head: (g) => (
        <>
          <path d="M74 100 C76 80 124 80 126 100 Z" fill={g("cap")} className="cr-ink" />
          <path d="M70 100 L130 100 L136 108 L64 108 Z" fill={g("band")} className="cr-ink-thin" />
          <circle cx="100" cy="92" r="3.5" fill="var(--cr-tide-badge)" />
        </>
      ),
    },
  },
};

export const CRITTER_FORMS = Object.keys(DESIGNS);
export function hasDrawing(pet: PetId, form: Form): boolean {
  return `${pet}-${form}` in DESIGNS;
}

// ---------------------------------------------------------------------------- the faces

function Eye({ kind, at, r, face, iris, left }: { kind: string; at: Pt; r: number; face: Face; iris: string; left: boolean }) {
  const [x, y] = at;
  const shut = face === "closed" || (face === "wink" && !left);
  if (kind === "led") {
    if (shut) return <rect x={x - r} y={y - 1.5} width={r * 2} height="3" rx="1.5" className="cr-led" />;
    if (face === "happy" || (face === "wink" && left)) return <path d={`M${x - r} ${y + 2} L${x} ${y - r * 0.8} L${x + r} ${y + 2}`} className="cr-led-line" />;
    return <rect x={x - r * 0.62} y={y - r} width={r * 1.24} height={r * 2} rx={r * 0.6} className="cr-led" />;
  }
  if (shut) return <path d={`M${x - r} ${y} Q${x} ${y + r * 0.7} ${x + r} ${y} M${x + r} ${y} l${r * 0.35} ${-r * 0.3}`} className="cr-lid" />;
  if (face === "happy" || (face === "wink" && left)) return <path d={`M${x - r} ${y + r * 0.3} Q${x} ${y - r * 0.9} ${x + r} ${y + r * 0.3}`} className="cr-lid" />;
  if (kind === "dot") return <circle cx={x} cy={y} r={r * 0.6} className="cr-pupil" />;
  return (
    <g>
      <ellipse cx={x} cy={y} rx={r * 0.82} ry={r} className="cr-pupil" />
      <ellipse cx={x} cy={y + r * 0.2} rx={r * 0.62} ry={r * 0.68} fill={iris} />
      {kind === "cat" ? <ellipse cx={x} cy={y + r * 0.15} rx={r * 0.16} ry={r * 0.6} className="cr-pupil" /> : <ellipse cx={x} cy={y + r * 0.3} rx={r * 0.34} ry={r * 0.4} className="cr-pupil" />}
      <circle cx={x - r * 0.3} cy={y - r * 0.42} r={r * 0.3} className="cr-shine" />
      <circle cx={x + r * 0.32} cy={y + r * 0.42} r={r * 0.14} className="cr-shine" />
    </g>
  );
}

function MouthOf({ shape, at, w, led, cat }: { shape: MouthShape; at: Pt; w: number; led: boolean; cat: boolean }) {
  const [x, y] = at;
  const h = w * 0.5;
  const cls = led ? "cr-led-line" : "cr-mouth";
  if (shape === "open" || shape === "grin") return <path d={`M${x - h} ${y - 1} Q${x} ${y + h * 1.4} ${x + h} ${y - 1} Z`} className={led ? "cr-led" : "cr-mouth-open"} />;
  if (shape === "o") return <ellipse cx={x} cy={y + 1} rx={h * 0.38} ry={h * 0.5} className={led ? "cr-led" : "cr-mouth-open"} />;
  if (shape === "sad") return <path d={`M${x - h * 0.6} ${y + 2} Q${x} ${y - h * 0.4} ${x + h * 0.6} ${y + 2}`} className={cls} />;
  if (shape === "wave") return <path d={`M${x - h * 0.7} ${y} q${h * 0.35} ${-h * 0.3} ${h * 0.7} 0 t${h * 0.7} 0`} className={cls} />;
  if (shape === "cat" || (cat && shape === "rest")) return <path d={`M${x - h * 0.7} ${y - 1} q${h * 0.35} ${h * 0.55} ${h * 0.7} 0 q${h * 0.35} ${h * 0.55} ${h * 0.7} 0`} className={cls} />;
  if (shape === "smile") return <path d={`M${x - h * 0.7} ${y - 1} Q${x} ${y + h * 0.7} ${x + h * 0.7} ${y - 1}`} className={cls} />;
  return <path d={`M${x - h * 0.35} ${y} Q${x} ${y + h * 0.3} ${x + h * 0.35} ${y}`} className={cls} />;
}

// ------------------------------------------------------------------------------- moving

const ARMS: (keyof Aim)[] = ["armLw", "armLout", "armLup", "armRw", "armRout", "armRup"];

/** The pose now: the motion's, followed with weight, at this pet's own pace. */
class Mover {
  now: Aim = { ...REST };
  frame = frameAt(null, 0, 0);
  private follow = Object.fromEntries((Object.keys(WAYS) as (keyof Aim)[]).map((k) => [k, new Follow(REST[k], ...WAYS[k]!)])) as Partial<Record<keyof Aim, Follow>>;
  private key = "";
  private since = 0;
  constructor(readonly pet: PetId) {}

  restart(): void {
    this.key = "";
  }

  tick(t: number, dt: number, motion: MotionId | null, side: 1 | -1): void {
    const key = `${motion ?? ""}|${side}`;
    if (key !== this.key) {
      this.key = key;
      this.since = t;
    }
    const temper = TEMPER[this.pet];
    const aim = frameAt(motion, t, (t - this.since) * temper.tempo, side);
    this.frame = aim;
    for (const k of Object.keys(REST) as (keyof Aim)[]) {
      let target = aim[k];
      if (k === "x" || k === "y" || k === "lean" || k === "head" || k === "chest") target = REST[k] + (target - REST[k]) * temper.swing;
      const f = this.follow[k];
      if (!f || k === "spin" || k === "roll" || k === "sx" || k === "sy" || k === "y") {
        this.now[k] = k === "y" ? this.now[k] + (target - this.now[k]) * (1 - Math.exp(-dt * 40)) : target;
        continue;
      }
      if (ARMS.includes(k) && !k.endsWith("w") && (k.startsWith("armL") ? this.now.armLw : this.now.armRw) < 0.03) {
        f.jump(target);
        this.now[k] = target;
        continue;
      }
      this.now[k] = f.step(target, dt);
    }
  }
}

const rot = (deg: number, [x, y]: Pt) => `rotate(${deg.toFixed(2)} ${x} ${y})`;

export type CritterProps = {
  pet: PetId;
  form: Form;
  motion: MotionId | null;
  side?: 1 | -1;
  take?: number;
  blink?: boolean;
  live?: React.RefObject<Pick<Input, "look" | "drag" | "pull">>;
  wearing?: Record<string, string>;
  onZone?: (z: PetZone | null) => void;
  badge?: "sound-on" | "sound-off" | null;
};

const NONE: Record<string, string> = {};

export function Critter({ pet, form, motion, side = 1, take = 0, blink = false, live, wearing = NONE, onZone, badge = null }: CritterProps) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const d = DESIGNS[`${pet}-${form}`]!;
  const refs = {
    root: useRef<SVGGElement>(null), body: useRef<SVGGElement>(null), head: useRef<SVGGElement>(null), face: useRef<SVGGElement>(null),
    earL: useRef<SVGGElement>(null), earR: useRef<SVGGElement>(null), armL: useRef<SVGGElement>(null), armR: useRef<SVGGElement>(null),
    footL: useRef<SVGGElement>(null), footR: useRef<SVGGElement>(null), tail: useRef<SVGGElement>(null), wingL: useRef<SVGGElement>(null),
    wingR: useRef<SVGGElement>(null), shadow: useRef<SVGEllipseElement>(null), behind: useRef<SVGGElement>(null),
  }; // prettier-ignore
  const [shown, setShown] = useState<{ face: Face; mouth: MouthShape; fx: Fx[] }>({ face: "open", mouth: "rest", fx: [] });
  const latest = useRef({ motion, side, take, blink, live });
  latest.current = { motion, side, take, blink, live };

  useEffect(() => {
    const mover = new Mover(pet);
    const calmer = window.matchMedia("(prefers-reduced-motion: reduce)");
    const start = performance.now();
    let before = start;
    let frame = 0;
    let lastTake = latest.current.take;
    let seen = "";
    const set = (ref: React.RefObject<SVGElement | null>, v: string) => ref.current?.setAttribute("transform", v);
    const paint = (t: number) => {
      const p = mover.now;
      const now = latest.current;
      const look = now.live?.current?.look ?? { x: 0, y: 0 };
      const hover = d.hover ? -d.hover - 3 * Math.sin(t * 2.1) : 0;
      const facing = Math.cos(p.spin + p.turn * 0.6);
      const wide = Math.sign(facing || 1) * Math.max(0.28, Math.abs(facing)) * p.sx;
      const deg = (p.lean + p.roll) * 57.3;
      set(refs.root, `translate(${(p.x * 0.9).toFixed(2)} ${(p.y + hover).toFixed(2)}) ${rot(deg, [100, 150])} translate(100 207) scale(${wide.toFixed(3)} ${p.sy.toFixed(3)}) translate(-100 -207)`);
      set(refs.body, rot(p.chest * 40, [100, 190]));
      set(refs.head, `translate(${p.headX.toFixed(2)} ${p.headY.toFixed(2)}) ${rot(p.head * 57.3, d.neck)}`);
      const fx = (p.yaw * 7 + p.turn * 6 + look.x * 3) * (facing < 0 ? -1 : 1);
      const fy = p.pitch * 4 + look.y * 2;
      refs.face.current?.setAttribute("transform", `translate(${fx.toFixed(2)} ${fy.toFixed(2)})`);
      refs.face.current?.setAttribute("opacity", Math.max(0, Math.min(1, facing * 3 + 0.4)).toFixed(2));
      if (d.ears) {
        const e = p.ears * 18 * d.ears.spread;
        set(refs.earL, `translate(${d.ears.pivot[0][0]} ${d.ears.pivot[0][1]}) rotate(${(-e).toFixed(1)})`);
        set(refs.earR, `translate(${d.ears.pivot[1][0]} ${d.ears.pivot[1][1] - p.hatY * 0.4}) rotate(${e.toFixed(1)})`);
      }
      if (d.arms) {
        for (const [ref, k, i] of [[refs.armL, "L", 0], [refs.armR, "R", 1]] as const) {
          const w = p[`arm${k}w`];
          const sgn = i === 0 ? -1 : 1;
          const [sx, sy] = d.arms.shoulder[i];
          const [rx, ry] = d.arms.rest[i];
          const tx = sx + sgn * p[`arm${k}out`] * d.arms.reach;
          const ty = sy - p[`arm${k}up`] * d.arms.reach;
          const bob = d.arms.float ? 2.5 * Math.sin(t * 2.4 + i * 1.7) : 0;
          const x = rx + (tx - rx) * w;
          const y = ry + (ty - ry) * w + bob;
          const g = ref.current;
          if (g) {
            g.querySelectorAll<SVGPathElement>("path.cr-limb").forEach((el) => el.setAttribute("d", `M${sx} ${sy} Q${(sx + x) / 2 + sgn * 4} ${(sy + y) / 2 + 4} ${x.toFixed(1)} ${y.toFixed(1)}`));
            g.querySelector("g.cr-paw")?.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)})`);
          }
        }
      }
      if (d.feet) {
        set(refs.footL, `translate(${(d.feet[0][0] - p.kickL * 8).toFixed(1)} ${(d.feet[0][1] - p.legL * 14).toFixed(1)})`);
        set(refs.footR, `translate(${(d.feet[1][0] + p.kickR * 8).toFixed(1)} ${(d.feet[1][1] - p.legR * 14).toFixed(1)})`);
      }
      if (d.tail) set(refs.tail, `translate(${d.tail[0]} ${d.tail[1]}) rotate(${(Math.sin(t * 3.1) * 6 + p.lean * -30 + p.ears * 10).toFixed(1)})`);
      if (d.wings) {
        const flap = 8 + Math.sin(t * 5) * 4 + Math.max(0, -p.y) * 0.8;
        set(refs.wingL, `translate(${d.wings[0][0]} ${d.wings[0][1]}) rotate(${(-flap).toFixed(1)})`);
        set(refs.wingR, `translate(${d.wings[1][0]} ${d.wings[1][1]}) scale(-1 1) rotate(${(-flap).toFixed(1)})`);
      }
      const lift = Math.min(0.5, Math.max(0, -(p.y + hover)) / 80);
      refs.shadow.current?.setAttribute("transform", `translate(${(100 + p.x * 0.9).toFixed(1)} 207) scale(${(1 - lift).toFixed(3)} 1)`);
      const f = mover.frame;
      const face: Face = now.blink && (f.face ?? "open") === "open" ? "closed" : (f.face ?? "open");
      const k = `${face}|${f.mouth ?? "rest"}|${(f.fx ?? []).join()}`;
      if (k !== seen) {
        seen = k;
        setShown({ face, mouth: f.mouth ?? "rest", fx: f.fx ?? [] });
      }
    };
    const run = (stamp: number) => {
      frame = window.requestAnimationFrame(run);
      const now = latest.current;
      const pause = now.motion === "sleep" ? 1000 / 12 : now.motion === null ? 1000 / 30 : 0;
      if (stamp - before < pause - 4) return;
      const dt = Math.min(0.1, (stamp - before) / 1000);
      before = stamp;
      const t = (stamp - start) / 1000;
      if (now.take !== lastTake) {
        lastTake = now.take;
        mover.restart();
      }
      mover.tick(t, dt, now.motion, now.side);
      paint(t);
    };
    const rest = () => {
      for (let i = 0; i < 40; i++) mover.tick(0.4, 1 / 30, latest.current.motion, latest.current.side);
      paint(0);
    };
    const go = () => {
      window.cancelAnimationFrame(frame);
      if (calmer.matches) rest();
      else {
        before = performance.now();
        frame = window.requestAnimationFrame(run);
      }
    };
    go();
    calmer.addEventListener?.("change", go);
    return () => {
      window.cancelAnimationFrame(frame);
      calmer.removeEventListener?.("change", go);
    };
  }, [pet, form]);

  const shades = (base: string) => ({ light: `color-mix(in srgb, ${base} 45%, white)`, shade: `color-mix(in srgb, ${base} 75%, black)` });
  const grads: [string, string, string, string][] = [
    ["body", d.pal.light, d.pal.base, d.pal.shade],
    ...Object.entries(d.pal)
      .filter(([k]) => !["base", "light", "shade", "ink"].includes(k))
      .map(([k, v]) => [k, shades(v).light, v, v] as [string, string, string, string]),
    ["top", d.pal.light, d.pal.light, d.pal.base],
    ["side", d.pal.base, d.pal.shade, d.pal.shade],
    ["shell", "var(--cr-shell-1)", "var(--cr-shell-2)", "var(--cr-shell-3)"],
    ["spot", "var(--cr-spot-1)", "var(--cr-spot-2)", "var(--cr-spot-3)"],
    ["halo", "var(--cr-halo-1)", "var(--cr-halo-2)", "var(--cr-halo-3)"],
    ["panel", "var(--cr-panel-1)", "var(--cr-panel-2)", "var(--cr-panel-3)"],
  ];
  // A shape is filled with its gradient; a plain colour of the palette where there is none.
  const graded = new Set(grads.map(([name]) => name));
  const g: Grad = (name) => (graded.has(name) ? `url(#${uid}-${name})` : (d.pal[name] ?? name));
  const parts = d.draw;
  const fxAt = { mouth: { x: d.face.at[0], y: d.face.at[1] + d.face.mouth }, eyes: [{ x: d.face.at[0] - d.face.gap / 2, y: d.face.at[1] }, { x: d.face.at[0] + d.face.gap / 2, y: d.face.at[1] }] as [{ x: number; y: number }, { x: number; y: number }] };
  const worn = Object.values(wearing).filter((id): id is WearId => id in WEAR_AT);
  const wearAt = (id: WearId) => {
    const at = WEAR_AT[id];
    const [x, y] = d.wear[at.on];
    const scale = at.on === "eyes" ? d.face.gap / 31 : at.on === "back" ? 0.6 : 0.8;
    return <g key={id} transform={`translate(${x} ${y}) scale(${scale.toFixed(2)})`}><Wear id={id} gap={at.on === "eyes" ? 31 : 26} /></g>;
  }; // prettier-ignore
  const headWear = worn.filter((id) => ["crown", "side", "eyes", "ears"].includes(WEAR_AT[id].on));
  const bodyWear = worn.filter((id) => WEAR_AT[id].on === "neck");
  const backWear = worn.filter((id) => WEAR_AT[id].on === "back");

  return (
    <div className={`critter critter-${pet} critter-form-${form}${motion ? ` does-${motion}` : ""}`} aria-hidden="true">
      <svg className="girl-layer" viewBox="0 0 200 220">
        <defs>
          {grads.map(([name, a, b, c]) => (
            <radialGradient key={name} id={`${uid}-${name}`} cx="0.35" cy="0.28" r="0.85">
              <stop offset="0" style={{ stopColor: a }} />
              <stop offset="0.55" style={{ stopColor: b }} />
              <stop offset="1" style={{ stopColor: c }} />
            </radialGradient>
          ))}
        </defs>
        <ellipse ref={refs.shadow} className="girl-shadow" cx="0" cy="0" rx={d.shadow} ry="5.5" />
        <g ref={refs.root} style={{ "--cr-ink": d.pal.ink } as React.CSSProperties}>
          {parts.behind?.(g)}
          {backWear.map(wearAt)}
          {d.tail && parts.tail && <g ref={refs.tail}>{parts.tail(g)}</g>}
          {d.wings && parts.wings && (
            <>
              <g ref={refs.wingL}>{parts.wings(g)}</g>
              <g ref={refs.wingR}>{parts.wings(g)}</g>
            </>
          )}
          <g ref={refs.body}>
            {parts.body?.(g)}
            {bodyWear.map(wearAt)}
          </g>
          {d.feet && parts.feet && (
            <>
              <g ref={refs.footL}>{parts.feet(g)}</g>
              <g ref={refs.footR}>{parts.feet(g)}</g>
            </>
          )}
          <g ref={refs.head}>
            {d.ears && (
              <>
                <g ref={refs.earL}>{parts.earL?.(g)}</g>
                {parts.earR && <g ref={refs.earR}>{parts.earR(g)}</g>}
              </>
            )}
            {parts.head?.(g)}
            <g ref={refs.face}>
              <Eye kind={d.face.kind} at={[d.face.at[0] - d.face.gap / 2, d.face.at[1]]} r={d.face.eye} face={shown.face} iris={d.face.iris ?? d.pal.ink} left />
              <Eye kind={d.face.kind} at={[d.face.at[0] + d.face.gap / 2, d.face.at[1]]} r={d.face.eye} face={shown.face} iris={d.face.iris ?? d.pal.ink} left={false} />
              {d.face.cheeks && (
                <>
                  <ellipse cx={d.face.at[0] - d.face.gap / 2 - d.face.eye * 0.6} cy={d.face.at[1] + d.face.eye * 1.3} rx={d.face.eye * 0.8} ry={d.face.eye * 0.45} className="cr-cheek" />
                  <ellipse cx={d.face.at[0] + d.face.gap / 2 + d.face.eye * 0.6} cy={d.face.at[1] + d.face.eye * 1.3} rx={d.face.eye * 0.8} ry={d.face.eye * 0.45} className="cr-cheek" />
                </>
              )}
              <MouthOf shape={shown.mouth} at={[d.face.at[0], d.face.at[1] + d.face.mouth]} w={d.face.gap * 0.42} led={d.face.kind === "led"} cat={pet === "clock" || pet === "cream"} />
            </g>
            {parts.over?.(g)}
            {headWear.map(wearAt)}
          </g>
          {parts.orbit && <g className="cr-orbit" transform="translate(100 118)">{parts.orbit(g)}</g>}
          {d.arms &&
            ([refs.armL, refs.armR] as const).map((ref, i) => (
              <g key={i} ref={ref}>
                {!d.arms!.float && (
                  <>
                    <path className="cr-limb cr-limb-ink" d="M0 0" />
                    <path className="cr-limb cr-limb-fill" d="M0 0" stroke={g("body")} />
                  </>
                )}
                <g className="cr-paw">
                  <circle r={d.arms!.paw} fill={g("body")} className="cr-ink" />
                  {d.arms!.float && <circle r={d.arms!.paw * 0.4} cx={-d.arms!.paw * 0.25} cy={-d.arms!.paw * 0.25} className="cr-shine" opacity="0.7" />}
                </g>
              </g>
            ))}
        </g>
        <Effects where="air" fx={shown.fx} character="berry" mouth={fxAt.mouth} eyes={fxAt.eyes} />
        {badge && <Speaker on={badge === "sound-on"} />}
        {/* Places for the mouse: the whole of it is the belly, the face and what is above it the head. */}
        <ellipse className="girl-zone" data-zone="belly" cx="100" cy={(d.neck[1] + 207) / 2} rx="46" ry={(207 - d.neck[1]) / 2 + 6} onPointerEnter={() => onZone?.("belly")} onPointerLeave={() => onZone?.(null)} />
        <ellipse className="girl-zone" data-zone="head" cx={d.face.at[0]} cy={d.face.at[1] - 8} rx={d.face.gap + 22} ry={d.face.gap + 10} onPointerEnter={() => onZone?.("head")} onPointerLeave={() => onZone?.(null)} />
      </svg>
    </div>
  );
}
