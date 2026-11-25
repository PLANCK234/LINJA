import { useId } from "react";
import { t } from "../i18n";
import { BODIES, kindOf, lookOf } from "../spiritArt";

/* A spirit (DESIGN §6 知灵). Not met yet, it is only its shape. */

export type SpiritState = "unknown" | "met" | "friend" | "mastered";

export function spiritName(species: number): string {
  const k = kindOf(species);
  return t("spirit.name", { top: t(`spirit.top.${k.top}`), body: t(`spirit.body.${k.body}`) });
}

export function Spirit({ id, look, state = "friend", mood = "" }: { id: number; look: number; state?: SpiritState; mood?: "" | "hit" | "attack" | "happy" | "faint" }) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const L = lookOf(id, look);
  const B = BODIES[L.body]!;
  const e = B.half * 0.48;
  const fy = B.face;
  return (
    <svg className={`spirit spirit-h${L.hue} spirit-b${L.belly} is-${state}${mood ? ` is-${mood}` : ""}`} viewBox="0 0 120 120" aria-hidden="true" style={{ "--spirit-delay": `${-L.delay}s` } as React.CSSProperties}>
      <defs>
        <radialGradient id={`b${uid}`} cx="0.36" cy="0.28" r="0.85">
          <stop offset="0" className="sp-hi" />
          <stop offset="0.45" className="sp-mid" />
          <stop offset="1" className="sp-lo" />
        </radialGradient>
        <radialGradient id={`c${uid}`} cx="0.45" cy="0.35" r="0.7">
          <stop offset="0" className="sp-belly" />
          <stop offset="1" className="sp-belly-edge" />
        </radialGradient>
      </defs>
      <ellipse className="sp-shadow" cx="60" cy="104" rx={B.half + 4} ry="5" />
      <g className="sp-play">
      <g transform={`translate(60 100) scale(${L.wide} 1) translate(-60 -100)`}>
        <g className="sp-breathe">
          {L.ring && <path className="sp-ring" d="M14 78 A46 13 0 0 0 106 78 A46 13 0 0 0 14 78" />}
          <Limbs kind={L.limbs} half={B.half} fill={`url(#b${uid})`} />
          <g className="sp-top">
            <Top kind={L.top} y={B.top} fill={`url(#b${uid})`} />
          </g>
          <path className="sp-body" d={B.d} fill={`url(#b${uid})`} />
          <ellipse cx="60" cy="86" rx={B.half * 0.56} ry="11" fill={`url(#c${uid})`} />
          <Mark kind={L.mark} />
          <ellipse className="sp-gloss" cx={60 - B.half * 0.5} cy={B.top + 14} rx="7" ry="4.5" transform={`rotate(-32 ${60 - B.half * 0.5} ${B.top + 14})`} />
          <g className="sp-face">
            <g className="sp-eyes">
              <Eye kind={L.eyes} x={60 - e} y={fy} />
              <Eye kind={L.eyes} x={60 + e} y={fy} />
            </g>
            <ellipse className="sp-cheek" cx={60 - e - 6} cy={fy + 8} rx="4.2" ry="2.6" />
            <ellipse className="sp-cheek" cx={60 + e + 6} cy={fy + 8} rx="4.2" ry="2.6" />
            <Mouth kind={L.mouth} y={fy + 8} />
          </g>
          {L.ring && <path className="sp-ring" d="M14 78 A46 13 0 0 0 106 78" />}
        </g>
      </g>
      </g>
      {state === "mastered" && (
        <g className="sp-sparks">
          {[[18, 34, 5], [102, 30, 6], [96, 62, 4]].map(([x, y, r], i) => (
            <path key={i} className={`s${i}`} d={`M${x} ${y! - r!} Q${x} ${y} ${x! + r!} ${y} Q${x} ${y} ${x} ${y! + r!} Q${x} ${y} ${x! - r!} ${y} Q${x} ${y} ${x} ${y! - r!} Z`} />
          ))}
        </g>
      )}
    </svg>
  );
}

function Top({ kind, y, fill }: { kind: number; y: number; fill: string }) {
  const t = (d: string, cls = "sp-body") => <path className={cls} d={d} fill={fill} />;
  switch (kind) {
    case 0: // a leaf
      return <>{t(`M60 ${y + 4} C59 ${y - 6} 62 ${y - 10} 60 ${y - 12}`, "sp-stem")}{t(`M60 ${y - 11} C66 ${y - 24} 82 ${y - 22} 84 ${y - 14} C78 ${y - 8} 68 ${y - 6} 60 ${y - 11} Z`, "sp-accent")}</>;
    case 1: // round ears
      return <>{t(`M38 ${y + 14} C28 ${y + 2} 30 ${y - 12} 40 ${y - 10} C50 ${y - 8} 50 ${y + 4} 50 ${y + 8} Z`)}{t(`M82 ${y + 14} C92 ${y + 2} 90 ${y - 12} 80 ${y - 10} C70 ${y - 8} 70 ${y + 4} 70 ${y + 8} Z`)}</>;
    case 2: // long soft ears
      return <>{t(`M50 ${y + 6} C40 ${y - 8} 36 ${y - 26} 44 ${y - 27} C52 ${y - 27} 55 ${y - 8} 57 ${y + 4} Z`)}{t(`M70 ${y + 6} C80 ${y - 8} 92 ${y - 18} 88 ${y - 24} C80 ${y - 30} 66 ${y - 10} 63 ${y + 4} Z`)}</>;
    case 3: // a horn
      return t(`M52 ${y + 5} C54 ${y - 8} 60 ${y - 18} 66 ${y - 22} C68 ${y - 12} 69 ${y - 2} 68 ${y + 5} Z`, "sp-accent");
    case 4: // two feelers
      return <>{t(`M52 ${y + 4} C50 ${y - 8} 44 ${y - 14} 40 ${y - 16}`, "sp-stem")}{t(`M68 ${y + 4} C70 ${y - 8} 76 ${y - 14} 80 ${y - 16}`, "sp-stem")}<circle className="sp-accent" cx="39" cy={y - 17} r="4.5" /><circle className="sp-accent" cx="81" cy={y - 17} r="4.5" /></>;
    case 5: // a little flame
      return t(`M60 ${y + 6} C46 ${y + 2} 48 ${y - 10} 56 ${y - 16} C56 ${y - 10} 60 ${y - 10} 61 ${y - 24} C72 ${y - 14} 76 ${y + 2} 60 ${y + 6} Z`, "sp-accent");
    case 6: // fins
      return <>{t(`M34 ${y + 30} C16 ${y + 20} 14 ${y + 6} 20 ${y + 2} C30 ${y + 4} 38 ${y + 14} 40 ${y + 24} Z`, "sp-accent")}{t(`M86 ${y + 30} C104 ${y + 20} 106 ${y + 6} 100 ${y + 2} C90 ${y + 4} 82 ${y + 14} 80 ${y + 24} Z`, "sp-accent")}</>;
    default: // a curl
      return t(`M60 ${y + 4} C52 ${y - 12} 66 ${y - 22} 73 ${y - 14} C77 ${y - 8} 70 ${y - 3} 67 ${y - 8}`, "sp-stem");
  }
}

function Limbs({ kind, half, fill }: { kind: number; half: number; fill: string }) {
  const l = 60 - half;
  const r = 60 + half;
  switch (kind) {
    case 0: // feet
      return <><ellipse className="sp-body" cx="48" cy="100" rx="8" ry="5" fill={fill} /><ellipse className="sp-body" cx="72" cy="100" rx="8" ry="5" fill={fill} /></>;
    case 1: // hands
      return <><path className="sp-body" d={`M${l + 4} 78 C${l - 10} 78 ${l - 12} 88 ${l - 6} 91 C${l} 93 ${l + 6} 88 ${l + 6} 84 Z`} fill={fill} /><path className="sp-body" d={`M${r - 4} 78 C${r + 10} 78 ${r + 12} 88 ${r + 6} 91 C${r} 93 ${r - 6} 88 ${r - 6} 84 Z`} fill={fill} /></>;
    case 2: // a tail
      return <path className="sp-body" d={`M${r - 6} 88 C${r + 10} 92 ${r + 20} 82 ${r + 15} 72 C${r + 12} 66 ${r + 6} 70 ${r + 9} 76 C${r + 10} 82 ${r + 2} 82 ${r - 6} 76 Z`} fill={fill} />;
    default: // little wings
      return <><path className="sp-accent sp-wing" d={`M${l + 4} 70 C${l - 14} 56 ${l - 20} 66 ${l - 14} 74 C${l - 18} 80 ${l - 8} 84 ${l + 5} 79 Z`} /><path className="sp-accent sp-wing" d={`M${r - 4} 70 C${r + 14} 56 ${r + 20} 66 ${r + 14} 74 C${r + 18} 80 ${r + 8} 84 ${r - 5} 79 Z`} /></>;
  }
}

function Eye({ kind, x, y }: { kind: number; x: number; y: number }) {
  if (kind === 1) return <path className="sp-line" d={`M${x - 5} ${y + 1} Q${x} ${y - 6} ${x + 5} ${y + 1}`} />;
  if (kind === 2) return <><circle className="sp-ink" cx={x} cy={y} r="3.6" /><circle className="sp-white" cx={x - 1.2} cy={y - 1.3} r="1.2" /></>;
  const ry = kind === 3 ? 5 : kind === 4 ? 7.5 : 6.4;
  return (
    <>
      <ellipse className="sp-ink" cx={x} cy={y} rx={kind === 3 ? 5.4 : 4.8} ry={ry} />
      <circle className="sp-white" cx={x - 1.6} cy={y - ry * 0.4} r="1.9" />
      <circle className="sp-white" cx={x + 1.6} cy={y + ry * 0.45} r="0.9" />
    </>
  );
}

function Mouth({ kind, y }: { kind: number; y: number }) {
  if (kind === 0) return <path className="sp-line" d={`M55 ${y} Q60 ${y + 5} 65 ${y}`} />;
  if (kind === 1) return <path className="sp-ink" d={`M56 ${y} Q60 ${y + 8} 64 ${y} Z`} />;
  if (kind === 2) return <path className="sp-line" d={`M54 ${y} Q57 ${y + 4} 60 ${y} Q63 ${y + 4} 66 ${y}`} />;
  return <ellipse className="sp-ink" cx="60" cy={y + 2} rx="2.2" ry="2.8" />;
}

function Mark({ kind }: { kind: number }) {
  const d = [
    "M60 80 a6 6 0 1 1 -0.1 0 M60 83 a3 3 0 1 1 -0.1 0", "M60 80 L67 92 L53 92 Z", "M52 86 Q56 81 60 86 T68 86 M52 91 Q56 86 60 91 T68 91",
    "M60 79 L62 84 L67 84 L63 88 L65 93 L60 90 L55 93 L57 88 L53 84 L58 84 Z", "M60 86 m-6 0 a6 6 0 1 1 6 6 a4 4 0 1 1 -4 -4", "M54 82 v9 M60 80 v12 M66 82 v9",
  ][kind]!;
  return <path className="sp-mark" d={d} />;
}
