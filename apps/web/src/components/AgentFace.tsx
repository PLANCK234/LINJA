import type { ReactElement } from "react";
import type { Role } from "../api";
import { MainFace } from "./MainFace";

/* Five original pixel faces (DESIGN "工作台"). 12x12 grids:
 * H head (role colour), A accessory, W shine, Y gold, E eye, M mouth, . empty. */
const FACES: Record<Role, string[]> = {
  // Main, the dispatcher: antenna and a visor.
  main: [
    ".....AA.....",
    ".....A......",
    "..HHHHHHHH..",
    ".HHHHHHHHHH.",
    ".HAAAAAAAAH.",
    ".HAEAAAAEAH.",
    ".HHHHHHHHHH.",
    ".HHHHHHHHHH.",
    ".HHHMMMMHHH.",
    ".HHHHHHHHHH.",
    "..HHHHHHHH..",
    "............",
  ],
  // Solver, the maker: goggles pushed up on the forehead.
  solver: [
    "............",
    ".AAAAAAAAAA.",
    ".AWWAAAAWWA.",
    "..HHHHHHHH..",
    ".HHHHHHHHHH.",
    ".HHEHHHHEHH.",
    ".HHHHHHHHHH.",
    ".HHHHHHHHHH.",
    ".HHHMMMMHHH.",
    "..HHHHHHHH..",
    "...HHHHHH...",
    "............",
  ],
  // Coach, the trainer: a cap with a brim and a whistle.
  coach: [
    "..AAAAAAA...",
    ".AAAAAAAAA..",
    ".HHHHHHHAAAA",
    ".HHHHHHHHHH.",
    ".HHEHHHHEHH.",
    ".HHHHHHHHHH.",
    ".HHHHHHHHHH.",
    ".HHMMMMMHHH.",
    ".HHHHHHHHHH.",
    "..HHHHHHHH..",
    "....Y.......",
    "...YYY......",
  ],
  // Translator, the go-between: headphones, and a mouth in two colours.
  translator: [
    "...AAAAAA...",
    "..A......A..",
    "..HHHHHHHH..",
    ".HHHHHHHHHH.",
    "AAHEHHHHEHAA",
    "AAHHHHHHHHAA",
    "AAHHHHHHHHAA",
    ".HHHHHHHHHH.",
    ".HHHMMYYHHH.",
    ".HHHHHHHHHH.",
    "..HHHHHHHH..",
    "............",
  ],
  // Searcher, the scout (2026-11-26): a magnifying glass held up to one eye.
  searcher: [
    "............",
    "..HHHHHHHH..",
    ".HHHHHHHAAA.",
    ".HHHHHHAWWWA",
    ".HHEHHHAWEWA",
    ".HHHHHHAWWWA",
    ".HHHHHHHAAA.",
    ".HHHHHHHHHA.",
    ".HHHMMMHHHHA",
    "..HHHHHHHH.A",
    "............",
    "............",
  ],
};

const FILL: Record<string, string> = {
  A: "var(--agent-gear)",
  W: "var(--agent-shine)",
  Y: "var(--agent-gold)",
  E: "var(--agent-ink)",
  M: "var(--agent-ink)",
};

export function AgentFace({ role, mood, size = 72 }: { role: Role; mood: "working" | "idle" | "sleeping" | "stuck"; size?: number }) {
  // Main is the student's pet (owner, 2026-11-26); too small to recognise, it stays a pixel face.
  if (role === "main" && size >= 24) return <MainFace size={size} mood={mood} />;
  const cells: ReactElement[] = [];
  // Rows of the usage table can name things that are not agents (the model check-up): a blank face.
  (FACES[role] ?? []).forEach((row, y) =>
    [...row].forEach((c, x) => {
      if (c === ".") return;
      // Eyes close (a thin line at the bottom of the cell) while dozing; they blink otherwise.
      const eye = c === "E";
      const shut = eye && mood === "sleeping";
      cells.push(
        <rect
          key={`${x}-${y}`}
          className={eye ? "face-eye" : c === "M" ? "face-mouth" : undefined}
          x={x}
          y={shut ? y + 0.7 : y}
          width={1.02}
          height={shut ? 0.3 : 1.02}
          fill={c === "H" ? `var(--agent-${role})` : FILL[c]}
        />,
      );
    }),
  );
  return (
    <svg className={`face face-${mood}`} viewBox="0 0 12 12" width={size} height={size} shapeRendering="crispEdges" aria-hidden="true">
      {cells}
    </svg>
  );
}
