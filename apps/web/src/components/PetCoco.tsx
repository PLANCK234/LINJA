/* 可可 (DESIGN §6 形象：可可): an original chibi girl, the second look the student can
 * pick for the desk pet. Same poses, small actions and mouse zones as 墨团, mapped to her
 * parts: ear → the ahoge, tail → the twin tails, paw → her hands, belly → the skirt.
 * Every colour is a --coco-* token; every motion is CSS keyed by the root's classes.
 * Original design: no company's name, logo or mascot. */

import { Heart, Spark, Zed, type CatMicro, type CatPose, type CatZone } from "./PetCat";

const TAIL_L = "M56 92 C 34 100, 30 134, 42 156 C 46 140, 52 124, 62 108 Z";
const TAIL_R = "M144 92 C 166 100, 170 134, 158 156 C 154 140, 148 124, 138 108 Z";

export function PetCoco({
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
  const lx = down ? 0 : Math.max(-1, Math.min(1, look.x)) * 3;
  const ly = down ? 3.5 : Math.max(-1, Math.min(1, look.y)) * 2.5;
  const cls = ["coco", `pose-${pose}`, micro ? `micro-${micro}` : "", zone ? `zone-${zone}` : ""].join(" ");
  const zoneProps = (z: CatZone) => ({
    className: "cat-zone",
    onPointerEnter: () => onZone(z),
    onPointerLeave: () => onZone(null),
  });

  return (
    <svg className={cls} viewBox="0 0 200 210" aria-hidden="true">
      <ellipse className="cat-shadow" cx="100" cy="198" rx="46" ry="7" />
      <g className="coco-all">
        {/* Twin tails behind the head (the "tail" zone). */}
        <g className="coco-tail coco-tail-l">
          <path className="coco-hair" d={TAIL_L} />
        </g>
        <g className="coco-tail coco-tail-r">
          <path className="coco-hair" d={TAIL_R} />
        </g>

        <g className="coco-body">
          {/* Shoes and dress. */}
          <ellipse className="coco-shoe" cx="88" cy="191" rx="10" ry="6" />
          <ellipse className="coco-shoe" cx="112" cy="191" rx="10" ry="6" />
          <g className="coco-skirt">
            <path className="coco-dress" d="M76 138 L124 138 L140 184 Q100 194 60 184 Z" />
            <path className="coco-fold" d="M86 156 L82 184 M100 158 L100 188 M114 156 L118 184" />
          </g>
          <path className="coco-collar" d="M84 138 L100 150 L116 138" />
          <g className="coco-bow">
            <path className="coco-ribbon" d="M100 147 L88 141 L89 153 Z M100 147 L112 141 L111 153 Z" />
            <circle className="coco-ribbon" cx="100" cy="147" r="3.2" />
          </g>

          {/* Head: back hair, face, bangs, ahoge, hair bow. */}
          <ellipse className="coco-hair" cx="100" cy="88" rx="58" ry="54" />
          <ellipse className="coco-skin" cx="100" cy="98" rx="49" ry="44" />
          {/* Bangs: filled without an outline (it would show as a seam across the hair);
              only the scalloped edge against the face is drawn. */}
          <path
            className="coco-hair-plain"
            d="M50 100 Q48 46 100 42 Q152 46 150 100 Q144 80 130 78 Q124 66 110 76 Q100 64 90 76 Q76 66 70 78 Q56 80 50 100 Z"
          />
          <path
            className="coco-hair-edge"
            d="M50 100 Q56 80 70 78 Q76 66 90 76 Q100 64 110 76 Q124 66 130 78 Q144 80 150 100"
          />
          <g className="coco-ahoge">
            <path className="coco-hair" d="M100 44 Q92 24 116 16 Q103 28 106 44 Z" />
          </g>
          <g className="coco-clip">
            <path className="coco-ribbon" d="M140 58 L128 50 L130 64 Z M140 58 L152 50 L150 64 Z" />
            <circle className="coco-ribbon-dark" cx="140" cy="58" r="3" />
          </g>

          <g className="coco-eyes">
            {asleep ? (
              <>
                <path className="coco-lid" d="M70 106 Q80 113 90 106" />
                <path className="coco-lid" d="M110 106 Q120 113 130 106" />
              </>
            ) : happy ? (
              <>
                <path className="coco-lid" d="M70 109 Q80 97 90 109" />
                <path className="coco-lid" d="M110 109 Q120 97 130 109" />
              </>
            ) : (
              [80, 120].map((cx) => (
                <g key={cx} className="coco-eye">
                  <ellipse className="coco-eye-dark" cx={cx} cy="105" rx="10" ry="12.5" />
                  <ellipse className="coco-iris" cx={cx + lx * 0.6} cy={108 + ly} rx="7" ry="8" />
                  <circle className="coco-eye-dark" cx={cx + lx * 0.6} cy={109 + ly} r="3.4" />
                  <circle className="coco-shine" cx={cx + 3 + lx} cy={100 + ly} r="3.2" />
                  <circle className="coco-shine" cx={cx - 3 + lx} cy={112 + ly} r="1.4" />
                </g>
              ))
            )}
          </g>
          <ellipse className="cat-blush" cx="70" cy="122" rx="8" ry="4.5" />
          <ellipse className="cat-blush" cx="130" cy="122" rx="8" ry="4.5" />
          {micro === "yawn" ? (
            <ellipse className="coco-mouth-open" cx="100" cy="126" rx="4" ry="5" />
          ) : (
            <path className="coco-mouth" d={happy ? "M94 123 Q100 130 106 123" : "M96 125 Q100 128 104 125"} />
          )}

          {/* Props held in front, the same as 墨团's. */}
          {pose === "read" && (
            <g className="prop-book">
              <path className="cat-paper" d="M66 152 Q83 144 100 153 L100 180 Q83 172 66 179 Z" />
              <path className="cat-paper prop-page" d="M134 152 Q117 144 100 153 L100 180 Q117 172 134 179 Z" />
              <path className="cat-thin" d="M73 159 Q84 155 93 160 M73 166 Q84 162 93 167 M108 160 Q118 155 127 159" />
            </g>
          )}
          {pose === "write" && (
            <g>
              <path className="cat-paper" d="M68 172 L132 172 L138 186 L62 186 Z" />
              <g className="prop-pencil">
                <rect className="cat-pencil" x="120" y="146" width="6" height="28" rx="2" transform="rotate(25 123 160)" />
                <path className="coco-line-fill" d="M114.5 171 L119 174 L113 179 Z" />
              </g>
            </g>
          )}
          {(pose === "paper" || pose === "question") && (
            <g className="prop-paper">
              <rect className="cat-paper" x="128" y="106" width="40" height="50" rx="3" transform="rotate(-10 148 131)" />
              {pose === "question" ? (
                <>
                  <path className="cat-thin cat-thick" d="M141 122 Q148 113 155 120 Q159 127 149 131 L149 138" />
                  <circle className="coco-line-fill" cx="149" cy="145" r="2.4" />
                </>
              ) : (
                <path className="cat-thin" d="M136 121 L159 117 M137 129 L160 125 M138 137 L155 134" />
              )}
            </g>
          )}

          {/* Hands (the "paw" zone). */}
          <g className="coco-hand coco-hand-l">
            <path className="coco-sleeve" d="M80 142 Q70 150 70 162" />
            <circle className="coco-skin coco-outline" cx="70" cy="166" r="7" />
          </g>
          <g className="coco-hand coco-hand-r">
            <path className="coco-sleeve" d="M120 142 Q130 150 130 162" />
            <circle className="coco-skin coco-outline" cx="130" cy="166" r="7" />
          </g>
          {pose === "watch" && (
            <g className="prop-watch">
              <circle className="cat-paper" cx="62" cy="128" r="8" />
              <path className="cat-thin" d="M62 128 L62 122.5 M62 128 L66 130" />
            </g>
          )}
        </g>

        {asleep && (
          <g>
            <Zed x={146} y={52} s={1} className="z1" />
            <Zed x={160} y={34} s={1.3} className="z2" />
          </g>
        )}
        {zone === "head" && (
          <g>
            <Heart x={64} y={40} className="h1" />
            <Heart x={134} y={34} className="h2" />
            <Heart x={100} y={24} className="h3" />
          </g>
        )}
        {(pose === "hop" || pose === "think" || zone === "face") && (
          <g>
            <Spark x={30} y={80} className="s1" />
            <Spark x={170} y={74} s={0.8} className="s2" />
            <Spark x={28} y={140} s={0.6} className="s3" />
          </g>
        )}
        {pose === "watch" && <path className="fx-sweat" d="M152 72 Q159 84 152 89 Q145 84 152 72 Z" />}
      </g>

      {/* Mouse zones (DESIGN §6 鼠标互动), drawn last and invisible. */}
      <ellipse {...zoneProps("head")} cx="100" cy="62" rx="52" ry="22" />
      <path {...zoneProps("tail")} d={TAIL_L} />
      <path {...zoneProps("tail")} d={TAIL_R} />
      <circle {...zoneProps("paw")} cx="70" cy="166" r="10" />
      <circle {...zoneProps("paw")} cx="130" cy="166" r="10" />
      <ellipse {...zoneProps("face")} cx="100" cy="112" rx="42" ry="18" />
      <ellipse {...zoneProps("belly")} cx="100" cy="170" rx="26" ry="16" />
    </svg>
  );
}
