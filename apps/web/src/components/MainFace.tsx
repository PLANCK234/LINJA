import rigBoxes from "../assets/pet/rig.json";
import { api } from "../api";
import type { PetId } from "../petKinds";
import { useData } from "../useData";
import { Critter, hasDrawing } from "./Critter";

/* Main's face is the student's pet (REQUIREMENTS §8.1, owner 2026-11-26): on the workbench, in the
 * chats, wherever Main speaks. A still picture, so a page with many messages stays light: the girls
 * from the layers of their own pictures, the drawn pets as one frame of their drawing. */

const PICTURES = import.meta.glob<string>("../assets/pet/*.webp", { eager: true, query: "?url", import: "default" });
// The head and what sits on it, back to front, and the part of the picture around it.
const HEAD: Record<"berry" | "tide", { layers: string[]; view: string }> = {
  berry: { layers: ["hairL", "hairR", "beret", "head", "clipL", "clipR", "bowL", "bowR"], view: "100 40 900 880" },
  tide: { layers: ["hairL", "hairR", "head", "hat"], view: "75 10 650 650" },
};

function GirlHead({ pet }: { pet: "berry" | "tide" }) {
  const boxes = (rigBoxes as unknown as Record<string, { boxes: Record<string, number[]> }>)[pet]!.boxes;
  const h = HEAD[pet];
  return (
    <svg viewBox={h.view} className="main-face-svg" aria-hidden="true">
      {h.layers.map((layer) => {
        const b = boxes[layer];
        const url = PICTURES[`../assets/pet/${pet}-${layer}.webp`];
        if (!b || !url) return null;
        const [x0, y0, x1, y1] = b as [number, number, number, number];
        return <image key={layer} href={url} x={x0} y={y0} width={x1 - x0} height={y1 - y0} />;
      })}
    </svg>
  );
}

export function MainFace({ size, mood }: { size: number; mood: string }) {
  const { data } = useData(api.petGrowth, []);
  if (!data) return <span className="main-face" style={{ width: size, height: size }} aria-hidden="true" />;
  const pet = data.pet as PetId;
  const girl = (pet === "berry" || pet === "tide") && !hasDrawing(pet, data.form);
  return (
    <span className={`main-face face-${mood}`} style={{ width: size, height: size }} aria-hidden="true">
      {girl ? (
        <GirlHead pet={pet as "berry" | "tide"} />
      ) : (
        <span className="main-face-critter">
          <Critter pet={pet} form={hasDrawing(pet, data.form) ? data.form : 1} motion={null} still crop />
        </span>
      )}
    </span>
  );
}
