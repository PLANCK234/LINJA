import { useEffect, useId, useRef } from "react";
import { renderer, stillPictures, VIEW, type Face } from "../petCanvas";
import { Puppet, RIGS, type Mat } from "../petRig";

/* 莓莓 and 汐汐 (DESIGN §6 形象): the owner's own pictures, taken apart (art/pet/tools) and moved
 * on one skeleton (petRig.ts), drawn by petCanvas.ts. Expressions swap the head's picture
 * (eyes open, closed, happy); mouths, blush, props and effects are drawn on top in SVG and
 * follow the head or the body. Everything uses a 200 x 220 space shared by both. */

export type Character = "berry" | "tide";
export type PetPose =
  | "idle"
  | "sleep"
  | "write"
  | "read"
  | "paper"
  | "watch"
  | "hop"
  | "nod"
  | "question"
  | "wave"
  | "think"
  | "coy" // 撒娇: blushing, swaying, hearts
  | "pout" // 委屈: a tear, a wobbly mouth
  | "pat" // being patted: eyes shut, squished, hearts
  | "cheer" // done / right answer: jump with confetti
  | "shy"; // poked: head down, red cheeks
export type PetZone = "head" | "face" | "belly" | "hair" | "hand";
export type PetMicro = "blink" | "look" | "sway" | "tilt" | "hum" | "yawn" | "stretch" | "special" | "spin" | "jump" | "dance" | "wave" | null;

type Pt = { x: number; y: number };
type Look = {
  mouth: Pt;
  eyes: [Pt, Pt];
  zones: { head: [number, number, number, number]; face: [number, number, number, number]; belly: [number, number, number, number]; hand: [number, number, number]; hair: string };
};

// Measured on the pictures, in the 200 x 220 space.
const LOOKS: Record<Character, Look> = {
  berry: {
    mouth: { x: 90.7, y: 120.8 },
    eyes: [
      { x: 77, y: 113.6 },
      { x: 108.8, y: 112.2 },
    ],
    zones: {
      head: [100, 50, 78, 44],
      face: [93, 116, 30, 14],
      belly: [95, 166, 30, 24],
      hand: [114, 158, 11],
      hair: "M14 120 L54 120 L54 205 L14 205 Z M140 120 L186 120 L186 205 L140 205 Z",
    },
  },
  tide: {
    mouth: { x: 91.2, y: 99.5 },
    eyes: [
      { x: 77.3, y: 88.8 },
      { x: 108.1, y: 85.9 },
    ],
    zones: {
      head: [100, 42, 64, 36],
      face: [93, 93, 28, 13],
      belly: [100, 160, 36, 26],
      hand: [152, 140, 14],
      hair: "M36 70 L58 70 L58 135 L36 135 Z M140 70 L164 70 L164 130 L140 130 Z",
    },
  },
};

const HAPPY: PetPose[] = ["hop", "nod", "pat", "coy", "cheer"];

export function Heart({ x, y, s = 1, className = "" }: { x: number; y: number; s?: number; className?: string }) {
  return (
    <path
      className={`fx-heart ${className}`}
      d={`M${x} ${y + 7 * s} C ${x - 10 * s} ${y}, ${x - 7 * s} ${y - 8 * s}, ${x} ${y - 3 * s} C ${x + 7 * s} ${y - 8 * s}, ${x + 10 * s} ${y}, ${x} ${y + 7 * s} Z`}
    />
  );
}

export function Spark({ x, y, s = 1, className = "" }: { x: number; y: number; s?: number; className?: string }) {
  const r = 7 * s;
  const k = r * 0.18;
  return (
    <path
      className={`fx-spark ${className}`}
      d={`M${x} ${y - r} Q${x + k} ${y - k} ${x + r} ${y} Q${x + k} ${y + k} ${x} ${y + r} Q${x - k} ${y + k} ${x - r} ${y} Q${x - k} ${y - k} ${x} ${y - r} Z`}
    />
  );
}

function Zed({ x, y, s, className }: { x: number; y: number; s: number; className: string }) {
  return <path className={`fx-zed ${className}`} d={`M${x} ${y} h${8 * s} l${-8 * s} ${8 * s} h${8 * s}`} />;
}

function Note({ x, y, className }: { x: number; y: number; className: string }) {
  return (
    <g className={`fx-note ${className}`}>
      <ellipse cx={x} cy={y + 10} rx="3.6" ry="2.8" transform={`rotate(-20 ${x} ${y + 10})`} />
      <path d={`M${x + 3.2} ${y + 9} L${x + 3.2} ${y - 2} Q${x + 8} ${y} ${x + 9} ${y + 4}`} />
    </g>
  );
}

const CONFETTI = [
  [34, 70, "c1"],
  [58, 46, "c2"],
  [86, 34, "c3"],
  [116, 38, "c4"],
  [142, 48, "c5"],
  [166, 70, "c6"],
  [46, 96, "c3"],
  [156, 96, "c1"],
] as const;

export function PetGirl({
  character,
  pose,
  micro = null,
  zone = null,
  look = { x: 0, y: 0 },
  onZone,
  badge = null,
}: {
  character: Character;
  pose: PetPose;
  micro?: PetMicro;
  zone?: PetZone | null;
  look?: { x: number; y: number };
  onZone?: (z: PetZone | null) => void;
  /** A small speaker over her head after double-clicking the hat (DESIGN §6). */
  badge?: "sound-on" | "sound-off" | null;
}) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const L = LOOKS[character];
  const asleep = pose === "sleep";
  const happy = !asleep && (HAPPY.includes(pose) || zone === "head" || micro === "dance");
  const closed = asleep || micro === "blink" || micro === "yawn";
  const face: Face = closed ? "closed" : happy ? "happy" : "open";
  const cls = ["girl", `girl-${character}`, `pose-${pose}`, micro ? `micro-${micro}` : "", zone ? `zone-${zone}` : ""].join(" ");
  const { canvas, onFace, onBody, shadow, drawn } = usePuppet({ character, pose, micro, zone, look, face });
  const zoneProps = (z: PetZone) => ({
    className: "girl-zone",
    "data-zone": z,
    onPointerEnter: () => onZone?.(z),
    onPointerLeave: () => onZone?.(null),
  });
  const blush = `blush${uid}`;
  const [hz, fz, bz, handz] = [L.zones.head, L.zones.face, L.zones.belly, L.zones.hand];
  const { mouth } = L;
  const place = {
    left: `${VIEW.x / 2}%`,
    top: `${(VIEW.y / 220) * 100}%`,
    width: `${VIEW.w / 2}%`,
    height: `${(VIEW.h / 220) * 100}%`,
  };

  return (
    <div className={cls} aria-hidden="true">
      <svg className="girl-layer" viewBox="0 0 200 220">
        <g ref={shadow} className="girl-ground">
          {character === "berry" ? <ellipse className="girl-shadow" cx="97" cy="207" rx="46" ry="5.5" /> : <Water />}
        </g>
      </svg>
      {character === "berry" && <Drifting />}
      {drawn ? <canvas ref={canvas} className="girl-canvas" style={place} /> : <Still character={character} face={face} />}
      <svg className="girl-layer girl-front" viewBox="0 0 200 220">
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
          <Mouth pose={pose} micro={micro} at={mouth} />
          {pose === "pout" && (
            <path className="fx-tear" d={`M${L.eyes[1].x + 6} ${L.eyes[1].y + 6} q5 9 0 13 q-5 -4 0 -13 Z`} />
          )}
          {micro === "special" && character === "berry" && (
            <g>
              <circle className="fx-bubble b1" cx={mouth.x + 10} cy={mouth.y + 2} r="7" />
              <circle className="fx-bubble b2" cx={mouth.x + 16} cy={mouth.y - 8} r="4" />
              <circle className="fx-bubble b3" cx={mouth.x + 4} cy={mouth.y - 6} r="3" />
            </g>
          )}
        </g>

        <g ref={onBody}>
          <Props pose={pose} />
        </g>

        {asleep && (
          <g>
            <Zed x={150} y={44} s={1} className="z1" />
            <Zed x={164} y={26} s={1.3} className="z2" />
          </g>
        )}
        {(zone === "head" || pose === "pat" || pose === "coy") && (
          <g>
            <Heart x={50} y={40} className="h1" />
            <Heart x={150} y={32} className="h2" />
            <Heart x={100} y={14} className="h3" />
          </g>
        )}
        {(pose === "hop" || pose === "wave" || zone === "hand" || micro === "spin") && (
          <g>
            <Spark x={26} y={80} className="s1" />
            <Spark x={176} y={70} s={0.8} className="s2" />
            <Spark x={24} y={140} s={0.6} className="s3" />
          </g>
        )}
        {pose === "cheer" && (
          <g className="fx-confetti">
            {CONFETTI.map(([x, y, c], i) => (
              <rect key={i} className={`confetti ${c} k${i}`} x={x} y={y} width="5" height="8" rx="1.2" />
            ))}
          </g>
        )}
        {(micro === "hum" || micro === "dance") && (
          <g>
            <Note x={160} y={60} className="n1" />
            <Note x={30} y={68} className="n2" />
          </g>
        )}
        {pose === "watch" && <path className="fx-sweat" d="M156 62 Q163 74 156 79 Q149 74 156 62 Z" />}
        {pose === "think" && <path className="fx-think" d="M168 40 Q168 30 176 30 Q184 30 184 38 Q184 44 176 46 L176 50" />}
        {pose === "question" && <path className="fx-think" d="M166 36 Q166 26 174 26 Q182 26 182 34 Q182 40 174 42 L174 48" />}
        {badge && <Speaker on={badge === "sound-on"} />}

      {/* Mouse zones (DESIGN §6 鼠标互动): drawn last, invisible. "head" is the hat. */}
      <path {...zoneProps("hair")} d={L.zones.hair} />
      <ellipse {...zoneProps("belly")} cx={bz[0]} cy={bz[1]} rx={bz[2]} ry={bz[3]} />
      <ellipse {...zoneProps("face")} cx={fz[0]} cy={fz[1]} rx={fz[2]} ry={fz[3]} />
      <circle {...zoneProps("hand")} cx={handz[0]} cy={handz[1]} r={handz[2]} />
      <ellipse {...zoneProps("head")} cx={hz[0]} cy={hz[1]} rx={hz[2]} ry={hz[3]} />
      </svg>
    </div>
  );
}

type Shown = { character: Character; pose: PetPose; micro: PetMicro; zone: PetZone | null; look: { x: number; y: number }; face: Face };

const CALM: PetPose[] = ["idle", "sleep", "read", "paper", "question", "think"];
const matrix = (m: Mat): string => `matrix(${m.map((v) => v.toFixed(4)).join(" ")})`;

/** Runs one puppet: a frame per screen refresh while it moves a lot, fewer when calm, none while
 * the window is hidden, and a still one for people who asked for less motion. */
function usePuppet(shown: Shown) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const onFace = useRef<SVGGElement>(null);
  const onBody = useRef<SVGGElement>(null);
  const shadow = useRef<SVGGElement>(null);
  const latest = useRef(shown);
  latest.current = shown;
  const { character } = shown;
  const drawn = renderer() !== null;

  useEffect(() => {
    const gl = renderer();
    const el = canvas.current;
    const ctx = el?.getContext("2d");
    if (!gl || !el || !ctx) return undefined;
    const puppet = new Puppet(character);
    const still = window.matchMedia("(prefers-reduced-motion: reduce)");
    const start = performance.now();
    let before = start;
    let frame = 0;

    const paint = (t: number) => {
      const now = latest.current;
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.max(1, Math.round(el.clientWidth * ratio));
      const h = Math.max(1, Math.round(el.clientHeight * ratio));
      if (el.width !== w) el.width = w;
      if (el.height !== h) el.height = h;
      gl.draw(puppet, now.face, t, ctx);
      onFace.current?.setAttribute("transform", matrix(puppet.faceTransform()));
      onBody.current?.setAttribute("transform", matrix(puppet.bodyTransform()));
      const up = Math.max(0, -puppet.now.y);
      const k = 1 - Math.min(0.45, up / 70);
      const [gx, gy] = [RIGS[character].ground[0] * RIGS[character].unit + RIGS[character].x, 207];
      shadow.current?.setAttribute("transform", `translate(${(gx + puppet.now.x * 0.8).toFixed(2)} ${gy}) scale(${k.toFixed(3)}) translate(${(-gx).toFixed(2)} ${-gy})`);
    };
    const run = (stamp: number) => {
      frame = window.requestAnimationFrame(run);
      const now = latest.current;
      const calm = CALM.includes(now.pose) && (!now.micro || now.micro === "blink") && !now.zone;
      // An always-visible pet must cost next to nothing while it only breathes.
      const pause = now.pose === "sleep" ? 1000 / 12 : calm ? 1000 / 24 : 0;
      if (stamp - before < pause - 4) return;
      const dt = Math.min(0.1, (stamp - before) / 1000);
      before = stamp;
      const t = (stamp - start) / 1000;
      puppet.tick(t, dt, now.pose, now.micro, now.zone, now.look);
      paint(t);
    };
    const rest = () => {
      const now = latest.current;
      for (let i = 0; i < 60; i++) puppet.tick(0.35, 1 / 30, now.pose, null, now.zone, { x: 0, y: 0 });
      paint(0);
    };
    const go = () => {
      window.cancelAnimationFrame(frame);
      if (still.matches) rest();
      else {
        before = performance.now();
        frame = window.requestAnimationFrame(run);
      }
    };
    const forget = gl.load(character, () => {
      if (still.matches) rest();
    });
    still.addEventListener("change", go);
    go();
    return () => {
      window.cancelAnimationFrame(frame);
      still.removeEventListener("change", go);
      forget();
    };
  }, [character, drawn]);

  return { canvas, onFace, onBody, shadow, drawn };
}

/** Where WebGL is not available: the picture, unmoving. */
function Still({ character, face }: { character: Character; face: Face }) {
  const r = RIGS[character];
  return (
    <svg className="girl-layer" viewBox="0 0 200 220">
      {stillPictures(character, face).map(({ url, box }) => (
        <image key={url} href={url} x={r.x + box[0] * r.unit} y={r.y + box[1] * r.unit} width={(box[2] - box[0]) * r.unit} height={(box[3] - box[1]) * r.unit} />
      ))}
    </svg>
  );
}

/** 莓莓's bubbles: the specks painted around her in the picture, now rising and fading. Plain
 * elements, not SVG: the compositor moves them without repainting anything. */
function Drifting() {
  return (
    <>
      <span className="fx-drift d1" />
      <span className="fx-drift d2" />
      <span className="fx-drift d3" />
    </>
  );
}

/** Mouths drawn over the picture's own small mouth for the poses that need another one. */
function Mouth({ pose, micro, at }: { pose: PetPose; micro: PetMicro; at: Pt }) {
  const { x, y } = at;
  if (micro === "yawn" || micro === "hum") return <ellipse className="girl-mouth-open" cx={x} cy={y + 1} rx="2.6" ry={micro === "yawn" ? 3.6 : 2.4} />;
  if (pose === "hop" || pose === "cheer") return <path className="girl-mouth-open" d={`M${x - 4.5} ${y - 1} Q${x} ${y + 6} ${x + 4.5} ${y - 1} Z`} />;
  if (pose === "pout") return <path className="girl-mouth" d={`M${x - 5} ${y + 1} q2.5 -3 5 0 q2.5 3 5 0`} />;
  if (pose === "coy") return <path className="girl-mouth" d={`M${x - 5} ${y} q2.5 3.5 5 0 q2.5 3.5 5 0`} />;
  return null;
}

function Water() {
  // 汐汐 stands in a little pool: rings spread from her feet; drops fly when she kicks.
  return (
    <g className="tide-water">
      <ellipse className="tide-pool" cx="100" cy="202" rx="74" ry="11" />
      <ellipse className="tide-ring r1" cx="100" cy="201" rx="24" ry="4.5" />
      <ellipse className="tide-ring r2" cx="100" cy="201" rx="24" ry="4.5" />
      <g className="tide-drops">
        <circle className="tide-drop d1" cx="80" cy="196" r="2.4" />
        <circle className="tide-drop d2" cx="122" cy="196" r="2" />
        <circle className="tide-drop d3" cx="92" cy="198" r="1.6" />
        <circle className="tide-drop d4" cx="110" cy="198" r="1.8" />
      </g>
    </g>
  );
}

function Props({ pose }: { pose: PetPose }) {
  if (pose === "read")
    return (
      <g className="prop-book">
        <path className="prop-paper-sheet" d="M70 158 Q85 150 100 159 L100 184 Q85 176 70 183 Z" />
        <path className="prop-paper-sheet prop-page" d="M130 158 Q115 150 100 159 L100 184 Q115 176 130 183 Z" />
        <path className="prop-line" d="M76 164 Q86 160 94 165 M76 171 Q86 167 94 172 M106 165 Q115 160 124 164" />
      </g>
    );
  if (pose === "write")
    return (
      <g>
        <path className="prop-paper-sheet" d="M62 180 L138 180 L144 194 L56 194 Z" />
        <g className="prop-pencil">
          <rect className="prop-pencil-body" x="121" y="152" width="6" height="28" rx="2" transform="rotate(25 124 166)" />
        </g>
      </g>
    );
  if (pose === "paper" || pose === "question")
    return (
      <g className="prop-held">
        <rect className="prop-paper-sheet" x="138" y="112" width="40" height="50" rx="3" transform="rotate(-10 158 137)" />
        {pose === "question" ? (
          <>
            <path className="prop-line prop-thick" d="M151 128 Q158 119 165 126 Q169 133 159 137 L159 144" />
            <circle className="prop-dot" cx="159" cy="151" r="2.4" />
          </>
        ) : (
          <path className="prop-line" d="M146 127 L169 123 M147 135 L170 131 M148 143 L165 140" />
        )}
      </g>
    );
  if (pose === "watch")
    return (
      <g className="prop-watch">
        <circle className="prop-paper-sheet" cx="40" cy="128" r="9" />
        <path className="prop-line" d="M40 128 L40 122 M40 128 L44.5 130" />
      </g>
    );
  return null;
}

function Speaker({ on }: { on: boolean }) {
  return (
    <g className="fx-speaker">
      <circle className="fx-speaker-disc" cx="100" cy="12" r="11" />
      <path className="fx-speaker-icon" d="M93 9 L96 9 L100 5.5 L100 18.5 L96 15 L93 15 Z" />
      {on ? <path className="fx-speaker-wave" d="M103 8.5 Q106 12 103 15.5 M105.5 6 Q110 12 105.5 18" /> : <path className="fx-speaker-wave" d="M103 8 L109 16 M109 8 L103 16" />}
    </g>
  );
}
