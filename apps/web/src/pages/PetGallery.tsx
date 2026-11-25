import { useEffect, useState } from "react";
import { PetGirl, type Character } from "../components/PetGirl";
import { ONLY } from "../petLife";
import { MOTIONS, type MotionId } from "../petMotions";

/* Development only (#/dev/pet, only in the Vite dev server): every motion of 莓莓 and 汐汐 side by
 * side, over and over, for reviewing the design (DESIGN §6). ?only=tide shows one character,
 * ?motions=huashou,wave only those, ?paint=2d the plain canvas instead of WebGL. */

export function PetGallery() {
  const params = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  const only = params.get("only");
  const wanted = params.get("motions")?.split(",") as MotionId[] | undefined;
  return (
    <>
      {only !== "tide" && <Sheet character="berry" wanted={wanted} />}
      {only !== "berry" && <Sheet character="tide" wanted={wanted} />}
    </>
  );
}

function Sheet({ character, wanted }: { character: Character; wanted?: MotionId[] }) {
  const ids = (Object.keys(MOTIONS) as MotionId[]).filter((id) => (!wanted || wanted.includes(id)) && (!ONLY[id] || ONLY[id] === character));
  return (
    <div className="pet-gallery">
      {!wanted && (
        <figure>
          <PetGirl character={character} motion={null} />
          <figcaption className="mono small">standing</figcaption>
        </figure>
      )}
      {ids.map((id) => (
        <Again key={id} character={character} id={id} />
      ))}
    </div>
  );
}

function Again({ character, id }: { character: Character; id: MotionId }) {
  const [take, setTake] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setTake((n) => n + 1), MOTIONS[id].secs * 1000 + 400);
    return () => window.clearInterval(timer);
  }, [id]);
  return (
    <figure>
      <PetGirl character={character} motion={id} take={take} />
      <figcaption className="mono small">{id}</figcaption>
    </figure>
  );
}
