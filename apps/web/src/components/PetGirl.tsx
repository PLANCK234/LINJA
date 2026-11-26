import { useEffect, useId, useRef, useState } from "react";
import { painter, VIEW } from "../petCanvas";
import type { Fx, MotionId, Mouth as MouthShape, Prop } from "../petMotions";
import { GROWN, Puppet, RIGS, type Growth, type Input, type Mat } from "../petRig";
import { Wear, WEAR_AT, type WearId } from "./Wear";
import { BodyProps, Effects, HandProps, Mouth, Speaker, UPRIGHT, Water } from "./PetEffects";

/* 莓莓 and 汐汐 (DESIGN §6 形象): the owner's own pictures, taken apart (art/pet/tools) and moved
 * on one skeleton (petRig.ts) by the motions of petMotions.ts, drawn by petCanvas.ts. Mouths,
 * blush, props and effects are drawn on top in SVG and follow the head, the body or a hand.
 * Everything uses a 200 x 220 space shared by both. */

export type Character = "berry" | "tide";
export type PetZone = "head" | "ear" | "face" | "belly" | "skirt" | "hair" | "hand" | "foot";

type Pt = { x: number; y: number };
type Look = {
  mouth: Pt;
  eyes: [Pt, Pt];
  /** Invisible places for the mouse, drawn in this order (the last ones win). */
  zones: [PetZone, string][];
  /** Where things are worn: the place, its depth, and what it moves with. */
  wear: Record<"crown" | "side" | "eyes" | "ears" | "neck" | "back", { at: [number, number]; z: number; on: "head" | "body" }>;
};
const oval = (cx: number, cy: number, rx: number, ry: number): string =>
  `M${cx - rx} ${cy} a${rx} ${ry} 0 1 0 ${rx * 2} 0 a${rx} ${ry} 0 1 0 ${-rx * 2} 0 Z`;

// Measured on the pictures, in the 200 x 220 space.
const LOOKS: Record<Character, Look> = {
  berry: {
    mouth: { x: 90.7, y: 120.8 },
    eyes: [{ x: 77, y: 113.6 }, { x: 108.8, y: 112.2 }],
    zones: [
      ["hair", "M10 138 L58 126 L62 206 L12 206 Z M120 118 L186 110 L188 206 L120 206 Z"],
      ["head", oval(100, 62, 80, 56)],
      ["ear", `${oval(48, 46, 25, 18)} ${oval(100, 38, 24, 22)}`],
      ["skirt", oval(95, 170, 27, 8)],
      ["foot", oval(93, 195, 26, 14)],
      ["belly", oval(91, 148, 22, 16)],
      ["face", oval(92, 116, 32, 14)],
      ["hand", `${oval(74, 150, 11, 14)} ${oval(113, 146, 12, 15)}`],
    ],
    wear: {
      crown: { at: [98, 12], z: -40, on: "head" },
      side: { at: [141, 92], z: 130, on: "head" },
      eyes: { at: [92.9, 113], z: 262, on: "head" },
      ears: { at: [94, 104], z: 60, on: "head" },
      neck: { at: [91, 131], z: 128, on: "body" },
      back: { at: [93, 140], z: -90, on: "body" },
    },
  },
  tide: {
    mouth: { x: 91.2, y: 99.5 },
    eyes: [{ x: 77.3, y: 88.8 }, { x: 108.1, y: 85.9 }],
    zones: [
      ["hair", "M36 70 L58 70 L62 150 L36 150 Z M140 66 L162 66 L160 132 L140 128 Z"],
      ["skirt", oval(98, 172, 64, 22)],
      ["foot", oval(99, 196, 12, 12)],
      ["head", oval(100, 70, 60, 42)],
      ["ear", oval(99, 34, 62, 28)],
      ["belly", oval(92, 134, 22, 16)],
      ["face", oval(93, 94, 30, 13)],
      ["hand", `${oval(77, 116, 11, 16)} ${oval(136, 141, 22, 14)}`],
    ],
    wear: {
      crown: { at: [99, 14], z: 60, on: "head" },
      side: { at: [136, 70], z: 120, on: "head" },
      eyes: { at: [92.7, 87.4], z: 214, on: "head" },
      ears: { at: [99, 84], z: 40, on: "head" },
      neck: { at: [95, 112], z: 110, on: "body" },
      back: { at: [97, 128], z: -80, on: "body" },
    },
  },
};

type Shown = { fx: Fx[]; mouth: MouthShape; props: Prop | null };
const NOTHING: Shown = { fx: [], mouth: "rest", props: null };
const STILL_INPUT = { look: { x: 0, y: 0 }, drag: { x: 0, y: 0 }, pull: null };
const CALM = new Set<MotionId | null>([null, "sleep", "read", "paper", "question", "think", "attention"]);
const matrix = (m: Mat): string => `matrix(${m.map((v) => v.toFixed(4)).join(" ")})`;

export type PetGirlProps = {
  character: Character;
  motion: MotionId | null;
  /** Which way motions with a direction go. */
  side?: 1 | -1;
  /** Changes when the same motion starts again. */
  take?: number;
  blink?: boolean;
  /** Read every frame, so the mouse does not re-render the page. */
  live?: React.RefObject<Pick<Input, "look" | "drag" | "pull">>;
  onZone?: (z: PetZone | null) => void;
  /** A small speaker over her head after double-clicking the hat (DESIGN §6). */
  badge?: "sound-on" | "sound-off" | null;
  /** What she has on, by slot. */
  wearing?: Record<string, string>;
  /** How grown up she is (her younger forms). */
  growth?: Growth;
};

const BARE: Record<string, string> = {};

export function PetGirl({ character, motion, side = 1, take = 0, blink = false, live, onZone, badge = null, wearing = BARE, growth = GROWN }: PetGirlProps) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const L = LOOKS[character];
  const canvas = useRef<HTMLCanvasElement>(null);
  const onFace = useRef<SVGGElement>(null);
  const onBody = useRef<SVGGElement>(null);
  const onHandL = useRef<SVGGElement>(null);
  const onHandR = useRef<SVGGElement>(null);
  const ground = useRef<SVGGElement>(null);
  const worn = useRef(new Map<string, SVGGElement>());
  const [shown, setShown] = useState<Shown>(NOTHING);
  const latest = useRef({ motion, side, take, blink, live });
  latest.current = { motion, side, take, blink, live };

  useEffect(() => {
    const gl = painter();
    const el = canvas.current;
    const ctx = el?.getContext("2d");
    if (!el || !ctx) return undefined;
    const puppet = new Puppet(character, growth);
    const calmer = window.matchMedia("(prefers-reduced-motion: reduce)");
    const start = performance.now();
    let before = start;
    let frame = 0;
    let seen = "";
    let lastTake = latest.current.take;

    const paint = (t: number) => {
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.max(1, Math.round(el.clientWidth * ratio));
      const h = Math.max(1, Math.round(el.clientHeight * ratio));
      if (el.width !== w) el.width = w;
      if (el.height !== h) el.height = h;
      gl.draw(puppet, t, ctx);
      onFace.current?.setAttribute("transform", matrix(puppet.faceTransform()));
      // Turned away, there is no face to draw on.
      onFace.current?.setAttribute("opacity", Math.max(0, Math.min(1, (puppet.facing() - 0.15) * 5)).toFixed(2));
      onBody.current?.setAttribute("opacity", Math.cos(puppet.now.spin + puppet.now.turn) > 0.1 ? "1" : "0");
      onBody.current?.setAttribute("transform", matrix(puppet.bodyTransform()));
      for (const [key, el] of worn.current) {
        const [layer, id] = key.split(":") as ["front" | "behind", WearId];
        const how = WEAR_AT[id];
        const place = LOOKS[character].wear[how.on];
        const { m, front } = puppet.pin(place.on, place.at, place.z, how.as === "card");
        el.setAttribute("transform", matrix(m));
        // What is on her back is in front of her once she has turned round.
        const bowed = how.on === "neck" && (puppet.now.pitch > 0.5 || puppet.now.chest > 0.22); // her head hides it
        const shows = how.round ? true : bowed ? false : how.behind ? (layer === "behind") === front > 0 : how.as === "pin" || front > 0.12;
        el.setAttribute("opacity", shows ? "1" : "0");
      }
      const upright = puppet.frame.prop !== undefined && UPRIGHT.includes(puppet.frame.prop);
      for (const [ref, hand] of [[onHandL, "L"], [onHandR, "R"]] as const) {
        const p = puppet.handPlace(hand);
        ref.current?.setAttribute("transform", `translate(${p.x.toFixed(2)} ${p.y.toFixed(2)}) rotate(${upright ? 0 : p.deg.toFixed(1)}) scale(${Math.max(0.01, p.visible).toFixed(2)})`);
      }
      const r = RIGS[character];
      const k = 1 - Math.min(0.5, Math.max(0, -puppet.now.y) / 80);
      const gx = r.ground[0] * r.unit + r.x;
      ground.current?.setAttribute("transform", `translate(${(gx + puppet.now.x * 0.8).toFixed(2)} 207) scale(${(k * puppet.growth.size).toFixed(3)}) translate(${(-gx).toFixed(2)} -207)`);
      const f = puppet.frame;
      const now: Shown = { fx: f.fx ?? [], mouth: f.mouth ?? "rest", props: f.prop ?? null };
      const key = `${now.fx.join()}|${now.mouth}|${now.props ?? ""}`;
      if (key !== seen) {
        seen = key;
        setShown(now);
      }
    };
    const run = (stamp: number) => {
      frame = window.requestAnimationFrame(run);
      const now = latest.current;
      const input = now.live?.current ?? STILL_INPUT;
      const busy = Boolean(input.pull) || Math.abs(input.drag.x) + Math.abs(input.drag.y) > 1;
      // An always-visible pet must cost next to nothing while it only breathes.
      const pause = busy ? 0 : now.motion === "sleep" ? 1000 / 12 : CALM.has(now.motion) ? 1000 / 24 : 0;
      if (stamp - before < pause - 4) return;
      const dt = Math.min(0.1, (stamp - before) / 1000);
      before = stamp;
      const t = (stamp - start) / 1000;
      if (now.take !== lastTake) {
        lastTake = now.take;
        puppet.restart();
      }
      puppet.blink = now.blink;
      puppet.tick(t, dt, { motion: now.motion, side: now.side, ...input });
      paint(t);
    };
    const rest = () => {
      const now = latest.current;
      for (let i = 0; i < 60; i++) puppet.tick(0.35, 1 / 30, { motion: now.motion, side: now.side, ...STILL_INPUT });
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
    const forget = gl.load(character, () => {
      if (calmer.matches) rest();
    });
    // Older WebKit only knows addListener.
    const listen = (on: boolean) => {
      if (calmer.addEventListener) {
        if (on) calmer.addEventListener("change", go);
        else calmer.removeEventListener("change", go);
      }
    };
    listen(true);
    go();
    return () => {
      window.cancelAnimationFrame(frame);
      listen(false);
      forget();
    };
  }, [character, growth.size, growth.tall, growth.head]);

  const things = Object.values(wearing).filter((id): id is WearId => id in WEAR_AT);
  const worn_ = (layer: "front" | "behind", id: WearId) => (
    <g
      key={id}
      opacity="0"
      ref={(el) => {
        if (el) worn.current.set(`${layer}:${id}`, el);
        else worn.current.delete(`${layer}:${id}`);
      }}
    >
      <Wear id={id} gap={WEAR_AT[id].on === "ears" ? (character === "berry" ? 31 : 29) : 31} half={WEAR_AT[id].round ? layer : undefined} />
    </g>
  );
  const blush = `blush${uid}`;
  const place = {
    left: `${VIEW.x / 2}%`,
    top: `${(VIEW.y / 220) * 100}%`,
    width: `${VIEW.w / 2}%`,
    height: `${(VIEW.h / 220) * 100}%`,
  };
  const cls = ["girl", `girl-${character}`, motion ? `does-${motion}` : "", ...shown.fx.map((f) => `on-${f}`)].join(" ");

  return (
    <div className={cls} aria-hidden="true">
      <svg className="girl-layer" viewBox="0 0 200 220">
        <g ref={ground}>{character === "berry" ? <ellipse className="girl-shadow" cx="97" cy="207" rx="46" ry="5.5" /> : <Water />}</g>
        {things.filter((id) => WEAR_AT[id].behind || WEAR_AT[id].round).map((id) => worn_("behind", id))}
      </svg>
      {character === "berry" && (
        <>
          <span className="fx-drift d1" />
          <span className="fx-drift d2" />
          <span className="fx-drift d3" />
        </>
      )}
      <canvas ref={canvas} className="girl-canvas" style={place} />
      <svg className="girl-layer" viewBox="0 0 200 220">
        <defs>
          <radialGradient id={blush}>
            <stop offset="0" className="st-blush" />
            <stop offset="1" className="st-blush-edge" />
          </radialGradient>
        </defs>
        <g ref={onFace}>
          <g className="girl-blush">
            <ellipse fill={`url(#${blush})`} cx={L.eyes[0].x - 3} cy={L.eyes[0].y + 12} rx="9" ry="5" />
            <ellipse fill={`url(#${blush})`} cx={L.eyes[1].x + 3} cy={L.eyes[1].y + 12} rx="9" ry="5" />
          </g>
          <Mouth shape={shown.mouth} at={L.mouth} />
          <Effects where="face" fx={shown.fx} character={character} mouth={L.mouth} eyes={L.eyes} />
        </g>
        <g ref={onBody}>
          <BodyProps prop={shown.props} />
        </g>
        <g ref={onHandL}>
          <HandProps prop={shown.props} hand="L" />
        </g>
        <g ref={onHandR}>
          <HandProps prop={shown.props} hand="R" />
        </g>
        {things.map((id) => worn_("front", id))}
        <Effects where="air" fx={shown.fx} character={character} mouth={L.mouth} eyes={L.eyes} />
        {badge && <Speaker on={badge === "sound-on"} />}
        {/* Places for the mouse (DESIGN §6 鼠标互动): drawn last, invisible. "head" is the hat. */}
        <g transform={`translate(100 207) scale(${growth.size} ${growth.size * growth.tall}) translate(-100 -207)`}>
          {L.zones.map(([z, d]) => (
            <path key={z} className="girl-zone" data-zone={z} d={d} onPointerEnter={() => onZone?.(z)} onPointerLeave={() => onZone?.(null)} />
          ))}
        </g>
      </svg>
    </div>
  );
}
