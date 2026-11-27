/* What she can wear (DESIGN §6 打扮), in the 200 x 220 space around an anchor at 0, 0. Where the
 * anchors are, and how they turn with her, is PetGirl's and petRig's business. */

export type WearId = "sprout" | "starpin" | "glasses" | "flower" | "scarf" | "headphones" | "shades" | "bell" | "wings" | "crown" | "halo" | "aura";

const star = (r: number, n = 5, k = 0.45): string =>
  Array.from({ length: n * 2 }, (_, i) => {
    const a = (i * Math.PI) / n - Math.PI / 2;
    const q = i % 2 ? r * k : r;
    return `${i ? "L" : "M"}${(q * Math.cos(a)).toFixed(2)} ${(q * Math.sin(a)).toFixed(2)}`;
  }).join(" ") + " Z";

/** ``half``: of something that goes round her, the part behind or the part in front. */
export function Wear({ id, gap = 31, half }: { id: string; gap?: number; half?: "front" | "behind" }) {
  switch (id as WearId) {
    case "sprout":
      return (
        <g className="wear wear-sway">
          <path className="wear-stem" d="M0 2 C-1 -4 1 -8 0 -12" />
          <path className="wear-leaf" d="M0 -11 C5 -21 16 -20 18 -14 C13 -8 6 -7 0 -11 Z" />
          <path className="wear-leaf" d="M0 -11 C-4 -18 -13 -19 -15 -14 C-11 -8 -5 -7 0 -11 Z" />
        </g>
      );
    case "starpin":
      return <path className="wear wear-gold" d={star(9)} />;
    case "flower":
      return (
        <g className="wear">
          {[0, 1, 2, 3, 4].map((i) => (
            <ellipse key={i} className="wear-petal" cx="0" cy="-6.5" rx="4.6" ry="6" transform={`rotate(${i * 72})`} />
          ))}
          <circle className="wear-gold" r="3.6" />
        </g>
      );
    case "crown":
      return (
        <g className="wear">
          <path className="wear-gold" d="M-17 2 L-20 -13 L-9 -5 L0 -18 L9 -5 L20 -13 L17 2 Q0 6 -17 2 Z" />
          <circle className="wear-gem" cx="0" cy="-3" r="2.6" />
          <circle className="wear-gem" cx="-10" cy="-2" r="1.8" />
          <circle className="wear-gem" cx="10" cy="-2" r="1.8" />
        </g>
      );
    case "halo":
      return (
        <g className="wear wear-float">
          <ellipse className="wear-halo" cx="0" cy="-14" rx="25" ry="7" />
        </g>
      );
    case "headphones":
      return (
        <g className="wear">
          <path className="wear-band" d={`M${-gap * 1.55} 6 C${-gap * 1.7} -66 ${gap * 1.7} -66 ${gap * 1.55} 6`} />
          <rect className="wear-dark" x={-gap * 1.55 - 7} y="-4" width="13" height="22" rx="6" />
          <rect className="wear-dark" x={gap * 1.55 - 6} y="-4" width="13" height="22" rx="6" />
        </g>
      );
    case "glasses":
      return (
        <g className="wear">
          <circle className="wear-rim" cx={-gap / 2} cy="0" r="11.5" />
          <circle className="wear-rim" cx={gap / 2} cy="0" r="11.5" />
          <path className="wear-rim" d={`M${-gap / 2 + 11.5} -1 Q0 -4 ${gap / 2 - 11.5} -1`} />
        </g>
      );
    case "shades":
      return (
        <g className="wear">
          <path className="wear-lens" d={`M${-gap / 2 - 13} -8 H${gap / 2 + 13} L${gap / 2 + 9} 5 Q${gap / 2} 11 ${gap / 2 - 9} 5 L4 -3 H-4 L${-gap / 2 + 9} 5 Q${-gap / 2} 11 ${-gap / 2 - 9} 5 Z`} />
          <path className="wear-glint" d={`M${-gap / 2 - 7} -4 l5 0 l-5 7 Z M${gap / 2 - 7} -4 l5 0 l-5 7 Z`} />
        </g>
      );
    case "scarf":
      return (
        <g className="wear">
          <path className="wear-wool" d="M-20 -4 Q0 7 20 -4 L21 4 Q0 15 -21 4 Z" />
          <path className="wear-wool wear-sway" d="M9 6 L17 5 L19 26 L11 27 Z" />
          <path className="wear-fringe" d="M11 27 v4 M14 27 v4 M18 26 v4" />
        </g>
      );
    case "bell":
      return (
        <g className="wear">
          <path className="wear-ribbon" d="M-19 -5 Q0 5 19 -5 L19 -1 Q0 9 -19 -1 Z" />
          <circle className="wear-gold" cx="0" cy="8" r="6.2" />
          <path className="wear-slit" d="M-3.5 9 H3.5 M0 9 V13" />
        </g>
      );
    case "wings":
      return (
        <g className="wear" transform="scale(1.45)">
          <path className="wear-feather" d="M-8 0 C-22 -32 -56 -36 -60 -18 C-54 -14 -56 -6 -48 -4 C-50 4 -42 8 -36 6 C-32 14 -18 12 -8 8 Z" />
          <path className="wear-feather" d="M8 0 C22 -32 56 -36 60 -18 C54 -14 56 -6 48 -4 C50 4 42 8 36 6 C32 14 18 12 8 8 Z" />
        </g>
      );
    case "aura":
      return (
        <g className="wear wear-orbit">
          {half !== "front" && <path className="wear-halo" d="M-84 0 A84 22 0 0 1 84 0" />}
          {half !== "behind" && <path className="wear-halo" d="M-84 0 A84 22 0 0 0 84 0" />}
          {[20, 92, 164, 236, 308].filter((a) => !half || (half === "front") === a < 180).map((a) => (
            <path key={a} className="wear-gold" d={star(a % 144 ? 4.5 : 6)} transform={`translate(${(84 * Math.cos((a * Math.PI) / 180)).toFixed(1)} ${(22 * Math.sin((a * Math.PI) / 180)).toFixed(1)})`} />
          ))}
        </g>
      );
    default:
      return null;
  }
}

/** How a thing follows her: ``card`` turns like something flat on her, ``pin`` always shows its front. */
export const WEAR_AT: Record<WearId, { on: "crown" | "side" | "eyes" | "ears" | "neck" | "back"; as: "card" | "pin"; behind?: boolean; round?: boolean }> = {
  sprout: { on: "crown", as: "pin" },
  starpin: { on: "side", as: "card" },
  flower: { on: "side", as: "card" },
  crown: { on: "crown", as: "pin" },
  halo: { on: "crown", as: "pin" },
  headphones: { on: "ears", as: "pin" },
  glasses: { on: "eyes", as: "card" },
  shades: { on: "eyes", as: "card" },
  scarf: { on: "neck", as: "card" },
  bell: { on: "neck", as: "card" },
  wings: { on: "back", as: "pin", behind: true },
  aura: { on: "back", as: "pin", round: true },
};
