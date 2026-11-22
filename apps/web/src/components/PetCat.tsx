/* 墨团 (DESIGN §6): LINJA's own desk pet, a chubby round ink-coloured cat with a white
 * muzzle and belly. Drawn here as SVG; every colour is a --pet-* token, every motion
 * a CSS animation keyed by the classes below. Original design, not based on any
 * existing character. */

export type CatPose = "idle" | "sleep" | "write" | "read" | "paper" | "watch" | "hop" | "nod" | "question" | "wave" | "think";
export type CatZone = "head" | "face" | "belly" | "tail" | "paw";
export type CatMicro = "blink" | "ear" | "wag" | "look" | "yawn" | "stretch" | null;

const TAIL = "M150 172 C 194 172, 202 132, 182 116";

export function Spark({ x, y, s = 1, className = "" }: { x: number; y: number; s?: number; className?: string }) {
  const r = 7 * s;
  return (
    <path
      className={`fx-spark ${className}`}
      d={`M${x} ${y - r} Q${x + r * 0.18} ${y - r * 0.18} ${x + r} ${y} Q${x + r * 0.18} ${y + r * 0.18} ${x} ${y + r} Q${x - r * 0.18} ${y + r * 0.18} ${x - r} ${y} Q${x - r * 0.18} ${y - r * 0.18} ${x} ${y - r} Z`}
    />
  );
}

export function Heart({ x, y, className = "" }: { x: number; y: number; className?: string }) {
  return (
    <path
      className={`fx-heart ${className}`}
      d={`M${x} ${y + 7} C ${x - 10} ${y}, ${x - 7} ${y - 8}, ${x} ${y - 3} C ${x + 7} ${y - 8}, ${x + 10} ${y}, ${x} ${y + 7} Z`}
    />
  );
}

export function Zed({ x, y, s, className }: { x: number; y: number; s: number; className: string }) {
  return <path className={`fx-zed ${className}`} d={`M${x} ${y} h${8 * s} l${-8 * s} ${8 * s} h${8 * s}`} />;
}

export function PetCat({
  pose,
  micro,
  zone,
  look,
  onZone,
}: {
  pose: CatPose;
  micro: CatMicro;
  zone: CatZone | null;
  look: { x: number; y: number };
  onZone: (z: CatZone | null) => void;
}) {
  const asleep = pose === "sleep";
  const happy = !asleep && (zone === "head" || pose === "hop" || pose === "nod");
  const down = pose === "write" || pose === "read";
  const lx = down ? 0 : Math.max(-1, Math.min(1, look.x)) * 3.5;
  const ly = down ? 4 : Math.max(-1, Math.min(1, look.y)) * 3;
  const cls = ["cat", `pose-${pose}`, micro ? `micro-${micro}` : "", zone ? `zone-${zone}` : ""].join(" ");
  const zoneProps = (z: CatZone) => ({
    className: "cat-zone",
    onPointerEnter: () => onZone(z),
    onPointerLeave: () => onZone(null),
  });

  return (
    <svg className={cls} viewBox="0 0 200 210" aria-hidden="true">
      <ellipse className="cat-shadow" cx="100" cy="197" rx="56" ry="7" />
      <g className="cat-all">
        <g className="cat-tail">
          <path className="cat-ink-line" d={TAIL} />
          <circle className="cat-white" cx="182" cy="116" r="7.5" />
        </g>
        <g className="cat-body">
          <g className="cat-ear cat-ear-l">
            <path className="cat-ink cat-round" d="M46 100 L54 50 L90 78 Z" />
            <path className="cat-ear-inner" d="M57 88 L60 63 L77 77 Z" />
          </g>
          <g className="cat-ear cat-ear-r">
            <path className="cat-ink cat-round" d="M154 100 L146 50 L110 78 Z" />
            <path className="cat-ear-inner" d="M143 88 L140 63 L123 77 Z" />
          </g>
          <ellipse className="cat-ink" cx="100" cy="132" rx="70" ry="60" />
          <path
            className="cat-white"
            d="M100 113 C 80 113, 62 123, 62 143 C 62 168, 80 189, 100 189 C 120 189, 138 168, 138 143 C 138 123, 120 113, 100 113 Z"
          />
          <g className="cat-eyes">
            {asleep ? (
              <>
                <path className="cat-lid" d="M68 112 Q78 119 88 112" />
                <path className="cat-lid" d="M112 112 Q122 119 132 112" />
              </>
            ) : happy ? (
              <>
                <path className="cat-lid" d="M68 115 Q78 104 88 115" />
                <path className="cat-lid" d="M112 115 Q122 104 132 115" />
              </>
            ) : (
              <>
                {[78, 122].map((cx) => (
                  <g key={cx} className="cat-eye">
                    <ellipse className="cat-white" cx={cx} cy="110" rx="12.5" ry="14.5" />
                    <circle className="cat-pupil" cx={cx + lx} cy={112 + ly} r="8.5" />
                    <circle className="cat-white" cx={cx + 3 + lx} cy={107 + ly} r="3" />
                    <circle className="cat-white" cx={cx - 3 + lx} cy={116 + ly} r="1.4" />
                  </g>
                ))}
              </>
            )}
          </g>
          <ellipse className="cat-blush" cx="73" cy="134" rx="9" ry="5" />
          <ellipse className="cat-blush" cx="127" cy="134" rx="9" ry="5" />
          <path className="cat-nose" d="M95.5 126 Q100 123.5 104.5 126 L100 131 Z" />
          {micro === "yawn" ? (
            <ellipse className="cat-mouth-open" cx="100" cy="139" rx="5.5" ry="7" />
          ) : (
            <path className="cat-mouth" d="M91 133 Q95.5 138.5 100 133 Q104.5 138.5 109 133" />
          )}

          {/* Props held in front of the body. */}
          {pose === "read" && (
            <g className="prop-book">
              <path className="cat-paper" d="M64 154 Q82 146 100 155 L100 184 Q82 176 64 183 Z" />
              <path className="cat-paper prop-page" d="M136 154 Q118 146 100 155 L100 184 Q118 176 136 183 Z" />
              <path className="cat-thin" d="M72 161 Q83 157 93 162 M72 168 Q83 164 93 169 M108 162 Q118 157 128 161" />
            </g>
          )}
          {pose === "write" && (
            <g>
              <path className="cat-paper" d="M66 176 L134 176 L140 190 L60 190 Z" />
              <g className="prop-pencil">
                <rect className="cat-pencil" x="122" y="148" width="7" height="30" rx="2" transform="rotate(25 125 163)" />
                <path className="cat-ink" d="M116.5 175 L121.5 178 L115 183 Z" />
              </g>
            </g>
          )}
          {(pose === "paper" || pose === "question") && (
            <g className="prop-paper">
              <rect className="cat-paper" x="128" y="112" width="42" height="52" rx="3" transform="rotate(-10 149 138)" />
              {pose === "question" ? (
                <>
                  <path className="cat-thin cat-thick" d="M142 129 Q149 120 156 127 Q160 134 150 138 L150 145" />
                  <circle className="cat-ink" cx="150" cy="152" r="2.4" />
                </>
              ) : (
                <path className="cat-thin" d="M137 128 L160 124 M138 136 L161 132 M139 144 L156 141" />
              )}
            </g>
          )}

          <g className="cat-paw cat-paw-l">
            <ellipse className="cat-white cat-outline" cx="80" cy="188" rx="13" ry="8.5" />
          </g>
          <g className="cat-paw cat-paw-r">
            <ellipse className="cat-white cat-outline" cx="120" cy="188" rx="13" ry="8.5" />
          </g>
          {/* The watch sits on the raised left paw, so it is drawn after the paws. */}
          {pose === "watch" && (
            <g className="prop-watch">
              <circle className="cat-paper" cx="71" cy="143" r="8.5" />
              <path className="cat-thin" d="M71 143 L71 137.5 M71 143 L75 145" />
            </g>
          )}
        </g>

        {/* Little effects around the cat. */}
        {asleep && (
          <g>
            <Zed x={146} y={66} s={1} className="z1" />
            <Zed x={160} y={48} s={1.3} className="z2" />
          </g>
        )}
        {zone === "head" && (
          <g>
            <Heart x={70} y={58} className="h1" />
            <Heart x={128} y={50} className="h2" />
            <Heart x={100} y={44} className="h3" />
          </g>
        )}
        {(pose === "hop" || pose === "think" || zone === "face") && (
          <g>
            <Spark x={36} y={88} className="s1" />
            <Spark x={166} y={70} s={0.8} className="s2" />
            <Spark x={30} y={146} s={0.6} className="s3" />
          </g>
        )}
        {pose === "watch" && <path className="fx-sweat" d="M146 86 Q153 98 146 103 Q139 98 146 86 Z" />}
      </g>

      {/* Where the mouse rests decides the reaction (DESIGN §6 鼠标互动); drawn last, invisible. */}
      <ellipse {...zoneProps("head")} cx="100" cy="86" rx="58" ry="26" />
      <path {...zoneProps("tail")} d={TAIL} className="cat-zone cat-zone-line" />
      <ellipse {...zoneProps("paw")} cx="80" cy="188" rx="15" ry="10" />
      <ellipse {...zoneProps("paw")} cx="120" cy="188" rx="15" ry="10" />
      <ellipse {...zoneProps("face")} cx="100" cy="124" rx="46" ry="16" />
      <ellipse {...zoneProps("belly")} cx="100" cy="164" rx="36" ry="18" />
    </svg>
  );
}
