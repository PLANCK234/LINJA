import { useId } from "react";

/* 莓莓 and 汐汐 (DESIGN §6 形象, owner 2026-11-22): the desk pet, redrawn as SVG from the two
 * AI-generated pictures the owner supplied. "2.5D": the figure is drawn in layers (back
 * hair, body, face, bangs, hat, hands) that the page shifts by different amounts as the
 * mouse moves, while the whole picture turns a little towards it in 3D. Every colour is a
 * --girl-* / --berry-* / --tide-* token; every motion is CSS keyed by the root's classes. */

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
  | "coy" // 撒娇: hands on her cheeks, hearts
  | "pout" // 委屈: a tear, a wobbly mouth
  | "pat" // being patted: eyes shut, swaying, hearts
  | "cheer" // done / right answer: jump with confetti
  | "shy"; // poked: 莓莓 hides in her scarf, 汐汐 pulls her cap down
export type PetZone = "head" | "face" | "belly" | "hair" | "hand";
export type PetMicro = "blink" | "look" | "sway" | "tilt" | "hum" | "yawn" | "stretch" | "special" | null;

type Pt = { x: number; y: number };
const HAPPY: PetPose[] = ["hop", "nod", "pat", "coy", "cheer"];
const DOWN: PetPose[] = ["write", "read"];

/** Where the hands are for each pose; the sleeves are drawn from the shoulders to them. */
function handsFor(pose: PetPose, ch: Character, zone: PetZone | null): [Pt, Pt] {
  switch (pose) {
    case "wave":
      return [rest(ch)[0], { x: 146, y: 112 }];
    case "paper":
    case "question":
      return [rest(ch)[0], { x: 146, y: 150 }];
    case "watch":
      return [{ x: 64, y: 132 }, rest(ch)[1]];
    case "read":
      return [{ x: 76, y: 170 }, { x: 124, y: 170 }];
    case "write":
      return [{ x: 74, y: 178 }, { x: 122, y: 172 }];
    case "coy":
      return [{ x: 66, y: 118 }, { x: 134, y: 118 }];
    case "cheer":
      return [{ x: 52, y: 104 }, { x: 148, y: 104 }];
    case "hop":
      return [{ x: 62, y: 134 }, { x: 138, y: 134 }];
    case "think":
      return [rest(ch)[0], { x: 110, y: 136 }];
    case "pout":
      return [{ x: 80, y: 176 }, { x: 120, y: 176 }];
    case "shy":
      return ch === "berry" ? [{ x: 88, y: 132 }, { x: 112, y: 132 }] : [{ x: 90, y: 128 }, { x: 110, y: 128 }];
    default:
      return zone === "hand" ? [rest(ch)[0], { x: 140, y: 116 }] : rest(ch);
  }
}

function rest(ch: Character): [Pt, Pt] {
  // 莓莓 holds her scarf with both sleeves; 汐汐 has one hand at her mouth (as in the pictures).
  return ch === "berry" ? [{ x: 88, y: 144 }, { x: 112, y: 144 }] : [{ x: 94, y: 136 }, { x: 134, y: 172 }];
}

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
  [40, 70, "c1"],
  [62, 50, "c2"],
  [88, 40, "c3"],
  [114, 44, "c4"],
  [140, 52, "c5"],
  [162, 72, "c6"],
  [52, 96, "c3"],
  [150, 96, "c1"],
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
  const id = (name: string) => `${name}${uid}`;
  const asleep = pose === "sleep";
  const happy = !asleep && (HAPPY.includes(pose) || zone === "head");
  const down = DOWN.includes(pose);
  const lx = down ? 0 : Math.max(-1, Math.min(1, look.x));
  const ly = down ? 0.6 : pose === "think" ? -0.8 : Math.max(-1, Math.min(1, look.y));
  const [hl, hr] = handsFor(pose, character, zone);
  const berry = character === "berry";
  const cls = ["girl", `girl-${character}`, `pose-${pose}`, micro ? `micro-${micro}` : "", zone ? `zone-${zone}` : ""].join(" ");
  // 2.5D: nearer layers move further with the mouse; the whole figure turns towards it.
  const layer = (depth: number) => ({ transform: `translate(${(lx * depth).toFixed(2)}px, ${(ly * depth * 0.6).toFixed(2)}px)` });
  const turn = { transform: `perspective(520px) rotateY(${(lx * 9).toFixed(2)}deg) rotateX(${(-ly * 5).toFixed(2)}deg)` };
  const zoneProps = (z: PetZone) => ({
    className: "girl-zone",
    "data-zone": z,
    onPointerEnter: () => onZone?.(z),
    onPointerLeave: () => onZone?.(null),
  });
  const shoulders: [Pt, Pt] = berry ? [{ x: 76, y: 152 }, { x: 124, y: 152 }] : [{ x: 74, y: 150 }, { x: 126, y: 150 }];

  return (
    <svg className={cls} viewBox="0 0 200 220" aria-hidden="true" style={turn}>
      <defs>
        <linearGradient id={id("hair")} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="st-hair-hi" />
          <stop offset="1" className="st-hair-lo" />
        </linearGradient>
        <radialGradient id={id("skin")} cx="0.5" cy="0.62" r="0.62">
          <stop offset="0.6" className="st-skin" />
          <stop offset="1" className="st-skin-lo" />
        </radialGradient>
        <linearGradient id={id("iris")} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="st-iris-lo" />
          <stop offset="1" className="st-iris-hi" />
        </linearGradient>
        <linearGradient id={id("hat")} x1="0" y1="0" x2="0.3" y2="1">
          <stop offset="0" className="st-hat-hi" />
          <stop offset="1" className="st-hat-lo" />
        </linearGradient>
        <linearGradient id={id("cloth")} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="st-cloth-hi" />
          <stop offset="1" className="st-cloth-lo" />
        </linearGradient>
        <linearGradient id={id("water")} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="st-water-hi" />
          <stop offset="1" className="st-water-lo" />
        </linearGradient>
        <clipPath id={id("sweater")}>
          <path d="M70 148 L130 148 L138 188 Q100 196 62 188 Z" />
        </clipPath>
        <clipPath id={id("scarf")}>
          <path d="M62 132 Q100 148 138 132 Q144 143 138 154 Q100 166 62 154 Q56 143 62 132 Z" />
        </clipPath>
      </defs>

      {berry ? <ellipse className="girl-shadow" cx="100" cy="206" rx="44" ry="6" /> : <Water id={id} />}

      <g className="girl-all">
        {/* Back hair. */}
        <g style={layer(-3)}>
          <g className="girl-back-hair">
            <circle className="girl-hair" fill={`url(#${id("hair")})`} cx="100" cy="90" r="50" />
            {berry ? (
              <path
                className="girl-hair"
                fill={`url(#${id("hair")})`}
                d="M54 84 C32 114 28 162 36 202 Q48 198 56 190 Q62 200 72 196 L76 150 L124 150 L128 196 Q138 200 144 190 Q152 198 164 202 C172 162 168 114 146 84 Z"
              />
            ) : (
              <path
                className="girl-hair"
                fill={`url(#${id("hair")})`}
                d="M52 80 C28 100 32 132 38 150 Q44 162 56 156 Q58 168 70 164 Q78 170 86 162 L114 162 Q122 170 130 164 Q142 168 144 156 Q156 162 162 150 C168 132 172 100 148 80 Z"
              />
            )}
          </g>
        </g>

        {/* Body. */}
        <g style={layer(-1)}>
          <g className="girl-body">{berry ? <BerryBody id={id} /> : <TideBody id={id} />}</g>
        </g>

        {/* Face. */}
        <g style={layer(1.5)}>
          <g className="girl-head">
            <ellipse className="girl-skin" fill={`url(#${id("skin")})`} cx="100" cy="103" rx="43" ry="38" />
            {/* The bangs' soft shadow on the forehead. */}
            <path className="girl-shade" d="M60 96 Q100 84 140 96 Q138 108 130 104 Q100 98 70 106 Q62 106 60 96 Z" />
            <Eyes state={asleep ? "sleep" : happy ? "happy" : "open"} lx={lx * 2.6} ly={ly * 2.2} iris={`url(#${id("iris")})`} />
            {(pose === "pout" || pose === "question" || pose === "watch") && (
              <path className="girl-brow" d="M72 88 Q80 84 88 87 M112 87 Q120 84 128 88" />
            )}
            <ellipse className="girl-blush" cx="70" cy="122" rx="9" ry="4.5" />
            <ellipse className="girl-blush" cx="130" cy="122" rx="9" ry="4.5" />
            <Mouth pose={pose} micro={micro} happy={happy} berry={berry} />
            {pose === "pout" && <path className="fx-tear" d="M128 114 Q133 123 128 127 Q123 123 128 114 Z" />}
          </g>
        </g>

        {/* Bangs and side locks. */}
        <g style={layer(2.5)}>
          <g className="girl-front-hair">
            <path
              className="girl-hair girl-lock girl-lock-l"
              fill={`url(#${id("hair")})`}
              d={berry ? "M56 94 Q44 126 50 158 Q60 146 62 122 Q62 106 60 96 Z" : "M57 94 Q46 112 50 132 Q53 140 50 146 Q60 140 62 122 Q62 106 60 96 Z"}
            />
            <path
              className="girl-hair girl-lock girl-lock-r"
              fill={`url(#${id("hair")})`}
              d={berry ? "M144 94 Q156 126 150 158 Q140 146 138 122 Q138 106 140 96 Z" : "M143 94 Q154 112 150 132 Q147 140 150 146 Q140 140 138 122 Q138 106 140 96 Z"}
            />
            <path
              className="girl-hair girl-bangs"
              fill={`url(#${id("hair")})`}
              d={
                berry
                  ? "M54 110 C50 72 70 54 100 54 C130 54 150 72 146 110 Q142 98 136 92 Q132 100 126 104 Q124 92 116 84 Q112 96 104 100 Q104 88 98 80 Q92 94 84 98 Q84 90 78 86 Q72 96 64 100 Q60 102 54 110 Z"
                  : "M54 112 C48 70 72 52 100 52 C130 52 152 72 146 112 Q140 96 132 90 Q130 104 120 108 Q122 92 112 84 Q108 98 100 104 Q100 88 92 82 Q88 96 80 100 Q80 90 72 88 Q68 100 60 104 Q56 106 54 112 Z"
              }
            />
            <path className="girl-hair-shine" d="M70 72 Q100 60 132 72" />
            {berry && (
              <>
                <Heart x={57} y={102} s={0.85} className="berry-clip" />
                <Heart x={143} y={100} s={0.85} className="berry-clip" />
              </>
            )}
          </g>
        </g>

        {/* Hat. */}
        <g style={layer(3.5)}>
          <g className="girl-hat">{berry ? <Beret id={id} /> : <Cap id={id} />}</g>
        </g>

        {/* Props and hands, in front of everything. */}
        <g style={layer(1)}>
          <Props pose={pose} />
          {[hl, hr].map((h, i) => {
            const s = shoulders[i] as Pt;
            const cx = (s.x + h.x) / 2 + (i === 0 ? -6 : 6);
            const cy = Math.max(s.y, h.y) + 4;
            return (
              <g key={i} className={`girl-hand girl-hand-${i === 0 ? "l" : "r"}`}>
                <path className="girl-sleeve-edge" d={`M${s.x} ${s.y} Q${cx} ${cy} ${h.x} ${h.y}`} />
                <path className="girl-sleeve" d={`M${s.x} ${s.y} Q${cx} ${cy} ${h.x} ${h.y}`} />
                {/* 莓莓's sleeves cover her hands, as in her picture. */}
                {!berry && <circle className="girl-skin girl-palm" cx={h.x} cy={h.y} r="4.6" />}
              </g>
            );
          })}
        </g>

        {/* Effects. */}
        {asleep && (
          <g>
            <Zed x={146} y={52} s={1} className="z1" />
            <Zed x={160} y={34} s={1.3} className="z2" />
          </g>
        )}
        {(zone === "head" || pose === "pat" || pose === "coy") && (
          <g>
            <Heart x={58} y={44} className="h1" />
            <Heart x={142} y={36} className="h2" />
            <Heart x={100} y={20} className="h3" />
          </g>
        )}
        {(pose === "hop" || pose === "think" || zone === "face") && (
          <g>
            <Spark x={30} y={80} className="s1" />
            <Spark x={172} y={74} s={0.8} className="s2" />
            <Spark x={28} y={140} s={0.6} className="s3" />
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
            <Note x={150} y={70} className="n1" />
            <Note x={40} y={78} className="n2" />
          </g>
        )}
        {micro === "special" && berry && (
          <g>
            <circle className="fx-bubble b1" cx="112" cy="122" r="7" />
            <circle className="fx-bubble b2" cx="118" cy="112" r="4" />
            <circle className="fx-bubble b3" cx="106" cy="114" r="3" />
          </g>
        )}
        {pose === "watch" && <path className="fx-sweat" d="M152 72 Q159 84 152 89 Q145 84 152 72 Z" />}
        {pose === "think" && <path className="fx-think" d="M150 54 Q150 44 158 44 Q166 44 166 52 Q166 58 158 60 L158 64" />}
        {badge && <Speaker on={badge === "sound-on"} />}
      </g>

      {/* Mouse zones (DESIGN §6 鼠标互动): drawn last, invisible. "head" is the hat. */}
      <path {...zoneProps("hair")} d="M40 110 Q30 160 40 200 L62 190 L62 110 Z M160 110 Q170 160 160 200 L138 190 L138 110 Z" />
      <ellipse {...zoneProps("face")} cx="100" cy="114" rx="36" ry="20" />
      <ellipse {...zoneProps("belly")} cx="100" cy="176" rx="30" ry="16" />
      <circle {...zoneProps("hand")} cx={hr.x} cy={hr.y} r="10" />
      <circle {...zoneProps("hand")} cx={hl.x} cy={hl.y} r="10" />
      <ellipse {...zoneProps("head")} cx="100" cy="58" rx="62" ry="36" />
    </svg>
  );
}

function Eyes({ state, lx, ly, iris }: { state: "open" | "happy" | "sleep"; lx: number; ly: number; iris: string }) {
  if (state === "sleep")
    return (
      <g className="girl-eyes">
        <path className="girl-lash" d="M71 108 Q81 115 91 108 M109 108 Q119 115 129 108" />
      </g>
    );
  if (state === "happy")
    return (
      <g className="girl-eyes">
        <path className="girl-lash" d="M71 110 Q81 98 91 110 M109 110 Q119 98 129 110" />
      </g>
    );
  return (
    <g className="girl-eyes">
      {[81, 119].map((cx) => (
        <g key={cx} className="girl-eye">
          <ellipse className="girl-eye-white" cx={cx} cy="107" rx="9.5" ry="11.5" />
          <ellipse fill={iris} cx={cx + lx * 0.7} cy={108.5 + ly} rx="7.6" ry="9.6" />
          <ellipse className="girl-pupil" cx={cx + lx * 0.7} cy={109.5 + ly} rx="3.4" ry="4.4" />
          <circle className="girl-shine" cx={cx + 3 + lx} cy={103 + ly} r="3" />
          <circle className="girl-shine" cx={cx - 3 + lx} cy={113 + ly} r="1.4" />
          <path className="girl-lash girl-lash-top" d={`M${cx - 10.5} ${cx < 100 ? 103 : 101} Q${cx} ${94.5} ${cx + 10.5} ${cx < 100 ? 101 : 103}`} />
        </g>
      ))}
    </g>
  );
}

function Mouth({ pose, micro, happy, berry }: { pose: PetPose; micro: PetMicro; happy: boolean; berry: boolean }) {
  if (micro === "yawn" || micro === "hum") return <ellipse className="girl-mouth-open" cx="100" cy="126" rx="3.6" ry={micro === "yawn" ? 5 : 3} />;
  if (pose === "pout") return <path className="girl-mouth" d="M94 127 Q97 124 100 127 Q103 130 106 127" />;
  if (pose === "coy") return <path className="girl-mouth" d="M93 124 Q96.5 128 100 124 Q103.5 128 107 124" />;
  if (pose === "hop" || pose === "cheer") return <path className="girl-mouth-open" d="M93 122 Q100 132 107 122 Z" />;
  if (pose === "think") return <circle className="girl-mouth-open" cx="104" cy="126" r="2" />;
  if (happy) return <path className="girl-mouth" d="M94 123 Q100 129 106 123" />;
  // 汐汐 keeps her lips a little open, as in her picture.
  return berry ? <path className="girl-mouth" d="M96 125 Q100 128 104 125" /> : <path className="girl-mouth-open" d="M97 123.5 Q100 128 103 123.5 Z" />;
}

function BerryBody({ id }: { id: (n: string) => string }) {
  return (
    <>
      <rect className="girl-sock" x="86" y="184" width="11" height="14" rx="3" />
      <rect className="girl-sock" x="103" y="184" width="11" height="14" rx="3" />
      <ellipse className="berry-shoe" cx="90" cy="200" rx="9.5" ry="5.5" />
      <ellipse className="berry-shoe" cx="110" cy="200" rx="9.5" ry="5.5" />
      <g className="girl-skirt">
        <path className="girl-cloth" fill={`url(#${id("cloth")})`} d="M70 148 L130 148 L138 188 Q100 196 62 188 Z" />
        <g clipPath={`url(#${id("sweater")})`}>
          <path className="berry-stripe" d="M76 146 L70 194 M88 146 L85 196 M100 146 L100 198 M112 146 L115 196 M124 146 L130 194" />
        </g>
        <path className="girl-cloth-edge" d="M64 184 Q100 192 136 184" />
      </g>
      <g className="berry-scarf">
        <path className="girl-cloth girl-cloth-flat" d="M62 132 Q100 148 138 132 Q144 143 138 154 Q100 166 62 154 Q56 143 62 132 Z" />
        <g clipPath={`url(#${id("scarf")})`}>
          <path className="berry-stripe" d="M66 128 L66 162 M78 128 L78 166 M90 128 L90 168 M102 128 L102 168 M114 128 L114 168 M126 128 L126 166 M138 128 L138 162" />
        </g>
        <path className="girl-cloth girl-cloth-flat" d="M118 152 L132 152 L134 180 L118 178 Z" />
        <path className="berry-stripe" d="M119 160 L133 160 M119 168 L133 168" />
        <path className="girl-cloth-edge" d="M118 178 L120 184 M124 179 L125 185 M130 179 L131 185" />
      </g>
    </>
  );
}

function TideBody({ id }: { id: (n: string) => string }) {
  const pearls = Array.from({ length: 9 }, (_, i) => {
    const x = 72 + i * 7;
    return { x, y: 147 + 0.006 * (x - 100) ** 2 };
  });
  return (
    <>
      <rect className="girl-leg" x="89" y="182" width="9" height="20" rx="3" />
      <rect className="girl-leg" x="102" y="182" width="9" height="20" rx="3" />
      <g className="girl-skirt">
        <path className="girl-cloth" fill={`url(#${id("cloth")})`} d="M62 146 Q100 132 138 146 L150 186 Q100 198 50 186 Z" />
        <path className="tide-panel" d="M102 152 L110 152 L116 190 Q109 192 102 192 Z" />
        <path className="girl-cloth-edge" d="M54 184 Q100 196 146 184" />
      </g>
      {pearls.map((p) => (
        <circle key={p.x} className="tide-pearl" cx={p.x} cy={p.y} r="2.6" />
      ))}
      <path className="tide-bow" d="M100 145 L90 139 L91 151 Z M100 145 L110 139 L109 151 Z" />
      <circle className="tide-bow" cx="100" cy="145" r="2.6" />
    </>
  );
}

function Water({ id }: { id: (n: string) => string }) {
  // 汐汐 stands in a little pool: rings spread from her feet; drops fly when she kicks.
  return (
    <g className="tide-water">
      <ellipse className="tide-pool" fill={`url(#${id("water")})`} cx="100" cy="204" rx="78" ry="12" />
      <ellipse className="tide-ring r1" cx="100" cy="203" rx="26" ry="5" />
      <ellipse className="tide-ring r2" cx="100" cy="203" rx="26" ry="5" />
      <g className="tide-drops">
        <circle className="tide-drop d1" cx="80" cy="198" r="2.4" />
        <circle className="tide-drop d2" cx="122" cy="198" r="2" />
        <circle className="tide-drop d3" cx="92" cy="200" r="1.6" />
        <circle className="tide-drop d4" cx="110" cy="200" r="1.8" />
      </g>
    </g>
  );
}

function Beret({ id }: { id: (n: string) => string }) {
  return (
    <>
      <g className="berry-bow">
        <path className="berry-bow-cloth" d="M96 46 C82 16 58 22 66 48 C72 58 88 54 96 46 Z" />
        <path className="berry-bow-cloth" d="M100 44 C110 12 136 14 130 42 C126 54 110 54 100 44 Z" />
        <circle className="berry-dot" cx="76" cy="36" r="3.2" />
        <circle className="berry-dot" cx="84" cy="46" r="2.4" />
        <circle className="berry-dot" cx="72" cy="46" r="2" />
        <circle className="berry-dot" cx="118" cy="28" r="3.2" />
        <circle className="berry-dot" cx="114" cy="42" r="2.4" />
        <circle className="berry-dot" cx="124" cy="38" r="2" />
      </g>
      <ellipse className="girl-hat-cloth" fill={`url(#${id("hat")})`} cx="104" cy="64" rx="60" ry="24" transform="rotate(-9 104 64)" />
      <path className="berry-beret-rim" d="M48 80 Q100 94 156 66" />
      <Heart x={98} y={49} s={0.9} className="berry-knot" />
    </>
  );
}

function Cap({ id }: { id: (n: string) => string }) {
  return (
    <>
      <path className="girl-hat-cloth" fill={`url(#${id("hat")})`} d="M42 66 C38 36 80 20 110 22 C142 24 166 38 160 60 Q104 74 42 66 Z" />
      <path className="tide-hat-shine" d="M70 38 Q100 28 132 34" />
      <path className="tide-band" d="M46 62 Q104 72 158 56 L158 68 Q104 84 46 74 Z" />
      <path className="tide-visor" d="M58 74 Q104 90 150 70 Q144 84 104 88 Q70 88 58 74 Z" />
      <circle className="tide-badge" cx="106" cy="64" r="6.5" />
      <path className="tide-anchor" d="M106 60 L106 68.5 M102.5 65.5 Q106 70 109.5 65.5 M104 61.5 L108 61.5" />
    </>
  );
}

function Props({ pose }: { pose: PetPose }) {
  if (pose === "read")
    return (
      <g className="prop-book">
        <path className="prop-paper-sheet" d="M70 156 Q85 148 100 157 L100 182 Q85 174 70 181 Z" />
        <path className="prop-paper-sheet prop-page" d="M130 156 Q115 148 100 157 L100 182 Q115 174 130 181 Z" />
        <path className="prop-line" d="M76 162 Q86 158 94 163 M76 169 Q86 165 94 170 M106 163 Q115 158 124 162" />
      </g>
    );
  if (pose === "write")
    return (
      <g>
        <path className="prop-paper-sheet" d="M66 176 L134 176 L140 190 L60 190 Z" />
        <g className="prop-pencil">
          <rect className="prop-pencil-body" x="119" y="146" width="6" height="28" rx="2" transform="rotate(25 122 160)" />
        </g>
      </g>
    );
  if (pose === "paper" || pose === "question")
    return (
      <g className="prop-held">
        <rect className="prop-paper-sheet" x="132" y="112" width="40" height="50" rx="3" transform="rotate(-10 152 137)" />
        {pose === "question" ? (
          <>
            <path className="prop-line prop-thick" d="M145 128 Q152 119 159 126 Q163 133 153 137 L153 144" />
            <circle className="prop-dot" cx="153" cy="151" r="2.4" />
          </>
        ) : (
          <path className="prop-line" d="M140 127 L163 123 M141 135 L164 131 M142 143 L159 140" />
        )}
      </g>
    );
  if (pose === "watch")
    return (
      <g className="prop-watch">
        <circle className="prop-paper-sheet" cx="58" cy="124" r="8" />
        <path className="prop-line" d="M58 124 L58 118.5 M58 124 L62 126" />
      </g>
    );
  return null;
}

function Speaker({ on }: { on: boolean }) {
  return (
    <g className="fx-speaker">
      <circle className="fx-speaker-disc" cx="100" cy="14" r="11" />
      <path className="fx-speaker-icon" d="M93 11 L96 11 L100 7.5 L100 20.5 L96 17 L93 17 Z" />
      {on ? <path className="fx-speaker-wave" d="M103 10.5 Q106 14 103 17.5 M105.5 8 Q110 14 105.5 20" /> : <path className="fx-speaker-wave" d="M103 10 L109 18 M109 10 L103 18" />}
    </g>
  );
}
