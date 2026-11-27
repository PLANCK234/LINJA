import type { Fx, Mouth as MouthShape, Prop } from "../petMotions";
import type { Character } from "./PetGirl";

/* What is drawn over the pet (DESIGN §6): mouths, effects and things in her hands. Positions are
 * in the 200 x 220 space; things in a hand are drawn around its wrist, fingers up. */

type Pt = { x: number; y: number };

function Heart({ x, y, s = 1, className = "" }: { x: number; y: number; s?: number; className?: string }) {
  return (
    <path
      className={`fx-heart ${className}`}
      d={`M${x} ${y + 7 * s} C ${x - 10 * s} ${y}, ${x - 7 * s} ${y - 8 * s}, ${x} ${y - 3 * s} C ${x + 7 * s} ${y - 8 * s}, ${x + 10 * s} ${y}, ${x} ${y + 7 * s} Z`}
    />
  );
}

function Spark({ x, y, s = 1, className = "" }: { x: number; y: number; s?: number; className?: string }) {
  const r = 7 * s;
  const k = r * 0.18;
  return (
    <path
      className={`fx-spark ${className}`}
      d={`M${x} ${y - r} Q${x + k} ${y - k} ${x + r} ${y} Q${x + k} ${y + k} ${x} ${y + r} Q${x - k} ${y + k} ${x - r} ${y} Q${x - k} ${y - k} ${x} ${y - r} Z`}
    />
  );
}

function Star({ x, y, r, className }: { x: number; y: number; r: number; className: string }) {
  const points = Array.from({ length: 10 }, (_, i) => {
    const a = (i * Math.PI) / 5 - Math.PI / 2;
    const q = i % 2 ? r * 0.45 : r;
    return `${(x + q * Math.cos(a)).toFixed(1)},${(y + q * Math.sin(a)).toFixed(1)}`;
  }).join(" ");
  return <polygon className={`fx-star ${className}`} points={points} />;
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
  [34, 70, "c1"], [58, 46, "c2"], [86, 34, "c3"], [116, 38, "c4"], [142, 48, "c5"], [166, 70, "c6"], [46, 96, "c3"], [156, 96, "c1"],
] as const;

export function Effects({ where, fx, character, mouth, eyes }: { where: "face" | "air"; fx: Fx[]; character: Character; mouth: Pt; eyes: [Pt, Pt] }) {
  const on = (f: Fx): boolean => fx.includes(f);
  const berry = character === "berry";
  const top = berry ? 20 : 24;
  if (where === "face")
    return (
      <>
        {on("tear") && (
          <>
            <path className="fx-tear" d={`M${eyes[1].x + 6} ${eyes[1].y + 6} q5 9 0 13 q-5 -4 0 -13 Z`} />
            <path className="fx-tear t2" d={`M${eyes[0].x - 6} ${eyes[0].y + 6} q5 9 0 13 q-5 -4 0 -13 Z`} />
          </>
        )}
        {on("bubbles") && berry && (
          <g>
            <circle className="fx-bubble b1" cx={mouth.x + 10} cy={mouth.y + 2} r="7" />
            <circle className="fx-bubble b2" cx={mouth.x + 16} cy={mouth.y - 8} r="4" />
            <circle className="fx-bubble b3" cx={mouth.x + 4} cy={mouth.y - 6} r="3" />
          </g>
        )}
        {on("dizzy") && (
          <g className="fx-dizzy">
            <Star x={mouth.x - 34} y={top + 18} r={7} className="o1" />
            <Star x={mouth.x} y={top + 4} r={5.5} className="o2" />
            <Star x={mouth.x + 36} y={top + 18} r={7} className="o3" />
          </g>
        )}
        {on("anger") && (
          <path className="fx-anger" d={`M${eyes[1].x + 26} ${eyes[1].y - 34} q4 4 0 9 M${eyes[1].x + 36} ${eyes[1].y - 34} q-4 4 0 9 M${eyes[1].x + 25} ${eyes[1].y - 24} q5 -4 6 -10 M${eyes[1].x + 37} ${eyes[1].y - 24} q-5 -4 -6 -10`} />
        )}
      </>
    );
  return (
    <>
      {on("zzz") && (
        <g>
          <Zed x={150} y={44} s={1} className="z1" />
          <Zed x={164} y={26} s={1.3} className="z2" />
        </g>
      )}
      {on("hearts") && (
        <g>
          <Heart x={46} y={44} className="h1" />
          <Heart x={154} y={36} className="h2" />
          <Heart x={100} y={10} className="h3" />
        </g>
      )}
      {on("kissheart") && <Heart x={158} y={96} s={1.7} className="kiss" />}
      {on("sparks") && (
        <g>
          <Spark x={22} y={80} className="s1" />
          <Spark x={180} y={70} s={0.8} className="s2" />
          <Spark x={20} y={142} s={0.6} className="s3" />
        </g>
      )}
      {on("stars") && (
        <g>
          <Star x={24} y={54} r={7} className="p1" />
          <Star x={178} y={50} r={6} className="p2" />
          <Star x={184} y={120} r={5} className="p3" />
        </g>
      )}
      {on("notes") && (
        <g>
          <Note x={164} y={58} className="n1" />
          <Note x={24} y={66} className="n2" />
        </g>
      )}
      {on("confetti") && (
        <g className="fx-confetti">
          {CONFETTI.map(([x, y, c], i) => (
            <rect key={i} className={`confetti ${c} k${i}`} x={x} y={y} width="5" height="8" rx="1.2" />
          ))}
        </g>
      )}
      {on("shock") && <path className="fx-shock" d={`M${mouth.x - 30} ${top - 8} l-7 -12 M${mouth.x} ${top - 14} v-14 M${mouth.x + 30} ${top - 8} l7 -12`} />}
      {on("sweat") && <path className="fx-sweat" d="M158 62 Q165 74 158 79 Q151 74 158 62 Z" />}
      {on("question") && <path className="fx-think" d="M168 36 Q168 26 176 26 Q184 26 184 34 Q184 40 176 42 L176 48" />}
      {on("dots") && (
        <g className="fx-dots">
          <circle className="o1" cx="168" cy="46" r="2.6" />
          <circle className="o2" cx="177" cy="46" r="2.6" />
          <circle className="o3" cx="186" cy="46" r="2.6" />
        </g>
      )}
      {on("dust") && (
        <g className="fx-dust">
          <ellipse className="o1" cx="58" cy="204" rx="9" ry="4.5" />
          <ellipse className="o2" cx="138" cy="204" rx="9" ry="4.5" />
        </g>
      )}
    </>
  );
}

/** Mouths in place of the picture's own small one, which is hidden then. */
export function Mouth({ shape, at }: { shape: MouthShape; at: Pt }) {
  const { x, y } = at;
  switch (shape) {
    case "smile":
      return <path className="girl-mouth" d={`M${x - 4.5} ${y - 0.5} Q${x} ${y + 4} ${x + 4.5} ${y - 0.5}`} />;
    case "open":
      return <path className="girl-mouth-open" d={`M${x - 5} ${y - 1.5} Q${x} ${y - 0.5} ${x + 5} ${y - 1.5} Q${x + 4} ${y + 6} ${x} ${y + 6.4} Q${x - 4} ${y + 6} ${x - 5} ${y - 1.5} Z`} />;
    case "grin":
      return <path className="girl-mouth-open" d={`M${x - 5.5} ${y - 1} Q${x} ${y + 1} ${x + 5.5} ${y - 1} Q${x} ${y + 5.5} ${x - 5.5} ${y - 1} Z`} />;
    case "o":
      return <ellipse className="girl-mouth-open" cx={x} cy={y + 1} rx="2.6" ry="3.3" />;
    case "cat":
      return <path className="girl-mouth" d={`M${x - 5} ${y} q2.5 3.5 5 0 q2.5 3.5 5 0`} />;
    case "wave":
      return <path className="girl-mouth" d={`M${x - 5} ${y + 1} q1.7 -2.6 3.3 0 q1.7 2.6 3.4 0 q1.7 -2.6 3.3 0`} />;
    case "sad":
      return <path className="girl-mouth" d={`M${x - 4.5} ${y + 2.5} Q${x} ${y - 2.5} ${x + 4.5} ${y + 2.5}`} />;
    default:
      return null;
  }
}

export function Water() {
  // 汐汐 stands in a little pool: rings spread from her feet; drops fly when she kicks.
  return (
    <g className="tide-water">
      <ellipse className="tide-pool" cx="100" cy="202" rx="74" ry="11" />
      <ellipse className="tide-ring r1" cx="100" cy="201" rx="24" ry="4.5" />
      <ellipse className="tide-ring r2" cx="100" cy="201" rx="24" ry="4.5" />
      <g className="tide-drops">
        <circle className="tide-drop d1" cx="52" cy="196" r="3.4" />
        <circle className="tide-drop d2" cx="148" cy="196" r="3" />
        <circle className="tide-drop d3" cx="62" cy="198" r="2.6" />
        <circle className="tide-drop d4" cx="140" cy="198" r="2.8" />
      </g>
    </g>
  );
}

/** These stay upright however the hand is turned. */
export const UPRIGHT: Prop[] = ["paper", "questionpaper", "watch", "tea"];

/** In a hand: drawn around the wrist, so it turns with the hand. */
export function HandProps({ prop, hand }: { prop: Prop | null; hand: "L" | "R" }) {
  switch (prop) {
    case "lights":
      return (
        <g>
          <rect className="prop-grip" x="-3" y="-16" width="6" height="18" rx="3" />
          <rect className={`prop-light ${hand === "L" ? "l1" : "l2"}`} x="-4" y="-44" width="8" height="30" rx="4" />
        </g>
      );
    case "wand":
      return hand === "R" ? (
        <g>
          <path className="prop-stick" d="M0 2 L0 -36" />
          <Star x={0} y={-42} r={9} className="wand" />
        </g>
      ) : null;
    case "mic":
      return hand === "R" ? (
        <g>
          <rect className="prop-grip" x="-3" y="-18" width="6" height="22" rx="3" />
          <circle className="prop-mic" cx="0" cy="-23" r="7" />
        </g>
      ) : null;
    case "paper":
    case "questionpaper":
      return hand === "R" ? (
        <g className="prop-held" transform="translate(-16 -46)">
          <rect className="prop-paper-sheet" width="38" height="48" rx="3" />
          {prop === "questionpaper" ? (
            <>
              <path className="prop-line prop-thick" d="M12 18 Q19 9 26 16 Q30 23 20 27 L20 33" />
              <circle className="prop-dot" cx="20" cy="40" r="2.4" />
            </>
          ) : (
            <path className="prop-line" d="M8 14 L30 14 M8 22 L30 22 M8 30 L24 30" />
          )}
        </g>
      ) : null;
    case "tea":
      return hand === "L" ? (
        <g className="prop-tea" transform="translate(-90 -152)">
          <path className="prop-cup" d="M84 132 L106 132 L103 158 Q95 161 87 158 Z" />
          <path className="prop-drink" d="M85 140 L105 140 L103 158 Q95 161 87 158 Z" />
          <circle className="prop-pearl" cx="91" cy="154" r="1.9" />
          <circle className="prop-pearl" cx="96" cy="156" r="1.9" />
          <circle className="prop-pearl" cx="100" cy="153" r="1.9" />
          <path className="prop-straw" d="M97 140 L101 121" />
        </g>
      ) : null;
    case "watch":
      return hand === "L" ? (
        <g>
          <circle className="prop-paper-sheet" cx="0" cy="-14" r="9" />
          <path className="prop-line" d="M0 -14 L0 -20 M0 -14 L4.5 -12" />
        </g>
      ) : null;
    case "desk":
      return hand === "R" ? (
        <g className="prop-pencil">
          <rect className="prop-pencil-body" x="-3" y="-14" width="6" height="30" rx="2" transform="rotate(24)" />
        </g>
      ) : null;
    default:
      return null;
  }
}

/** In front of the body. */
export function BodyProps({ prop }: { prop: Prop | null }) {
  if (prop === "book")
    return (
      <g className="prop-book">
        <path className="prop-paper-sheet" d="M66 158 Q81 150 96 159 L96 184 Q81 176 66 183 Z" />
        <path className="prop-paper-sheet prop-page" d="M126 158 Q111 150 96 159 L96 184 Q111 176 126 183 Z" />
        <path className="prop-line" d="M72 164 Q82 160 90 165 M72 171 Q82 167 90 172 M102 165 Q111 160 120 164" />
      </g>
    );
  if (prop === "desk") return <path className="prop-paper-sheet" d="M58 182 L134 182 L140 196 L52 196 Z" />;
  return null;
}

export function Speaker({ on }: { on: boolean }) {
  return (
    <g className="fx-speaker">
      <circle className="fx-speaker-disc" cx="100" cy="12" r="11" />
      <path className="fx-speaker-icon" d="M93 9 L96 9 L100 5.5 L100 18.5 L96 15 L93 15 Z" />
      {on ? <path className="fx-speaker-wave" d="M103 8.5 Q106 12 103 15.5 M105.5 6 Q110 12 105.5 18" /> : <path className="fx-speaker-wave" d="M103 8 L109 16 M109 8 L103 16" />}
    </g>
  );
}
