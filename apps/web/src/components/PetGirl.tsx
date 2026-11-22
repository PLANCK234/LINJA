import { useId } from "react";
import berryBody from "../assets/pet/berry-body.webp";
import berryHeadClosed from "../assets/pet/berry-head-closed.webp";
import berryHeadHappy from "../assets/pet/berry-head-happy.webp";
import berryHead from "../assets/pet/berry-head.webp";
import tideBody from "../assets/pet/tide-body.webp";
import tideHeadClosed from "../assets/pet/tide-head-closed.webp";
import tideHeadHappy from "../assets/pet/tide-head-happy.webp";
import tideHead from "../assets/pet/tide-head.webp";

/* 莓莓 and 汐汐 (DESIGN §6 形象, owner 2026-11-22): the owner's own pictures, cut out and split
 * into a body layer and a head layer (art/pet/tools). "2.5D": the two layers shift by different
 * amounts as the mouse moves while the whole picture turns a little towards it in 3D; the
 * head nods, tilts and dozes on its own pivot at the neck. Expressions swap the head layer
 * (eyes open, closed, happy); mouths, blush, props and effects are drawn on top in SVG.
 * Effects and props use a 200 x 220 space shared by both characters. */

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
export type PetMicro = "blink" | "look" | "sway" | "tilt" | "hum" | "yawn" | "stretch" | "special" | null;

type Pt = { x: number; y: number };
type Look = {
  /** Where the picture sits in the 200 x 220 space. */
  box: { x: number; y: number; w: number; h: number };
  neck: Pt; // the head's pivot
  mouth: Pt;
  eyes: [Pt, Pt];
  body: string;
  head: { open: string; closed: string; happy: string };
  zones: { head: [number, number, number, number]; face: [number, number, number, number]; belly: [number, number, number, number]; hand: [number, number, number]; hair: string };
};

// Measured on the layer images (art/pet/tools/layers.py) and mapped into the 200 x 220 space.
const LOOKS: Record<Character, Look> = {
  berry: {
    box: { x: 9.5, y: 8, w: 181, h: 200 },
    neck: { x: 92, y: 122 },
    mouth: { x: 90.7, y: 120.8 },
    eyes: [
      { x: 77, y: 113.6 },
      { x: 108.8, y: 112.2 },
    ],
    body: berryBody,
    head: { open: berryHead, closed: berryHeadClosed, happy: berryHeadHappy },
    zones: {
      head: [100, 50, 78, 44],
      face: [93, 116, 30, 14],
      belly: [95, 166, 30, 24],
      hand: [96, 132, 13],
      hair: "M14 120 L54 120 L54 205 L14 205 Z M140 120 L186 120 L186 205 L140 205 Z",
    },
  },
  tide: {
    box: { x: 33.5, y: 8, w: 133, h: 190 },
    neck: { x: 94, y: 109 },
    mouth: { x: 91.2, y: 99.5 },
    eyes: [
      { x: 77.3, y: 88.8 },
      { x: 108.1, y: 85.9 },
    ],
    body: tideBody,
    head: { open: tideHead, closed: tideHeadClosed, happy: tideHeadHappy },
    zones: {
      head: [100, 42, 64, 36],
      face: [93, 93, 28, 13],
      belly: [100, 160, 36, 26],
      hand: [72, 105, 10],
      hair: "M36 70 L58 70 L58 135 L36 135 Z M140 70 L164 70 L164 135 L140 135 Z",
    },
  },
};

const HAPPY: PetPose[] = ["hop", "nod", "pat", "coy", "cheer"];
const DOWN: PetPose[] = ["write", "read"];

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
  const happy = !asleep && (HAPPY.includes(pose) || zone === "head");
  const closed = asleep || micro === "blink" || micro === "yawn";
  const eyes: "open" | "closed" | "happy" = closed ? "closed" : happy ? "happy" : "open";
  const down = DOWN.includes(pose);
  const lx = down ? 0 : Math.max(-1, Math.min(1, look.x));
  const ly = down ? 0.6 : pose === "think" ? -0.8 : Math.max(-1, Math.min(1, look.y));
  const cls = ["girl", `girl-${character}`, `pose-${pose}`, micro ? `micro-${micro}` : "", zone ? `zone-${zone}` : ""].join(" ");
  // 2.5D: the head moves further with the mouse than the body; the whole figure turns towards it.
  const layer = (depth: number) => ({ transform: `translate(${(lx * depth).toFixed(2)}px, ${(ly * depth * 0.6).toFixed(2)}px)` });
  const turn = { transform: `perspective(520px) rotateY(${(lx * 9).toFixed(2)}deg) rotateX(${(-ly * 5).toFixed(2)}deg)` };
  const pivot = { transformOrigin: `${L.neck.x}px ${L.neck.y}px` };
  const { box } = L;
  const zoneProps = (z: PetZone) => ({
    className: "girl-zone",
    "data-zone": z,
    onPointerEnter: () => onZone?.(z),
    onPointerLeave: () => onZone?.(null),
  });
  const blush = `blush${uid}`;
  const [hz, fz, bz, handz] = [L.zones.head, L.zones.face, L.zones.belly, L.zones.hand];
  const { mouth } = L;

  return (
    <svg className={cls} viewBox="0 0 200 220" aria-hidden="true" style={turn}>
      <defs>
        <radialGradient id={blush}>
          <stop offset="0" className="st-blush" />
          <stop offset="1" className="st-blush-edge" />
        </radialGradient>
      </defs>

      {character === "berry" ? <ellipse className="girl-shadow" cx="100" cy="207" rx="50" ry="6" /> : <Water />}

      <g className="girl-all">
        <g style={layer(-1)}>
          <g className="girl-body">
            <image href={L.body} x={box.x} y={box.y} width={box.w} height={box.h} />
          </g>
        </g>

        <g style={layer(2.2)}>
          <g className="girl-head-pivot" style={pivot}>
            <g className="girl-head">
              {(["open", "closed", "happy"] as const).map((k) => (
                <image key={k} className={`girl-face${eyes === k ? " is-on" : ""}`} href={L.head[k]} x={box.x} y={box.y} width={box.w} height={box.h} />
              ))}
              <g className="girl-blush">
                <ellipse fill={`url(#${blush})`} cx={L.eyes[0].x - 3} cy={L.eyes[0].y + 12} rx="9" ry="5" />
                <ellipse fill={`url(#${blush})`} cx={L.eyes[1].x + 3} cy={L.eyes[1].y + 12} rx="9" ry="5" />
              </g>
              <Mouth pose={pose} micro={micro} at={mouth} />
              {pose === "pout" && (
                <path className="fx-tear" d={`M${L.eyes[1].x + 6} ${L.eyes[1].y + 6} q5 9 0 13 q-5 -4 0 -13 Z`} />
              )}
            </g>
          </g>
        </g>

        <g style={layer(1)}>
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
        {(pose === "hop" || pose === "think" || pose === "wave" || zone === "face" || zone === "hand") && (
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
        {micro === "hum" && (
          <g>
            <Note x={152} y={66} className="n1" />
            <Note x={36} y={74} className="n2" />
          </g>
        )}
        {micro === "special" && character === "berry" && (
          <g>
            <circle className="fx-bubble b1" cx={mouth.x + 10} cy={mouth.y + 2} r="7" />
            <circle className="fx-bubble b2" cx={mouth.x + 16} cy={mouth.y - 8} r="4" />
            <circle className="fx-bubble b3" cx={mouth.x + 4} cy={mouth.y - 6} r="3" />
          </g>
        )}
        {pose === "watch" && <path className="fx-sweat" d="M156 62 Q163 74 156 79 Q149 74 156 62 Z" />}
        {pose === "think" && <path className="fx-think" d="M154 46 Q154 36 162 36 Q170 36 170 44 Q170 50 162 52 L162 56" />}
        {pose === "question" && <path className="fx-think" d="M150 40 Q150 30 158 30 Q166 30 166 38 Q166 44 158 46 L158 52" />}
        {badge && <Speaker on={badge === "sound-on"} />}
      </g>

      {/* Mouse zones (DESIGN §6 鼠标互动): drawn last, invisible. "head" is the hat. */}
      <path {...zoneProps("hair")} d={L.zones.hair} />
      <ellipse {...zoneProps("belly")} cx={bz[0]} cy={bz[1]} rx={bz[2]} ry={bz[3]} />
      <ellipse {...zoneProps("face")} cx={fz[0]} cy={fz[1]} rx={fz[2]} ry={fz[3]} />
      <circle {...zoneProps("hand")} cx={handz[0]} cy={handz[1]} r={handz[2]} />
      <ellipse {...zoneProps("head")} cx={hz[0]} cy={hz[1]} rx={hz[2]} ry={hz[3]} />
    </svg>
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
