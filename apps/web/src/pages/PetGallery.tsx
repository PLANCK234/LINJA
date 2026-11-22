import { PetCat, type CatPose, type CatZone } from "../components/PetCat";
import { PetCoco } from "../components/PetCoco";

/* Development only (#/dev/pet, only in the Vite dev server): every pose and
 * mouse reaction of 墨团 and 可可 side by side, for reviewing the design (DESIGN §6). */

const POSES: CatPose[] = ["idle", "sleep", "write", "read", "paper", "watch", "hop", "nod", "question", "wave", "think"];
const ZONES: CatZone[] = ["head", "face", "belly", "tail", "paw"];

export function PetGallery() {
  return (
    <>
      <Sheet Figure={PetCat} />
      <Sheet Figure={PetCoco} />
    </>
  );
}

function Sheet({ Figure }: { Figure: typeof PetCat }) {
  const PetCat = Figure; // the sheet below draws whichever figure it is given
  return (
    <div className="pet-gallery">
      {POSES.map((p) => (
        <figure key={p}>
          <PetCat pose={p} micro={null} zone={null} look={{ x: 0.4, y: -0.2 }} onZone={() => undefined} />
          <figcaption className="mono small">{p}</figcaption>
        </figure>
      ))}
      {ZONES.map((z) => (
        <figure key={z}>
          <PetCat pose="idle" micro={null} zone={z} look={{ x: 0, y: 0 }} onZone={() => undefined} />
          <figcaption className="mono small">zone {z}</figcaption>
        </figure>
      ))}
      <figure>
        <PetCat pose="idle" micro="yawn" zone={null} look={{ x: 0, y: 0 }} onZone={() => undefined} />
        <figcaption className="mono small">yawn</figcaption>
      </figure>
    </div>
  );
}
