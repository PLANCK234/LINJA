import { useEffect, useState } from "react";
import { PetBody } from "../components/PetBody";
import { PETS, type Form, type PetId } from "../petKinds";
import { ONLY } from "../petLife";
import { MOTIONS, type MotionId } from "../petMotions";

/* Development only (#/dev/pet, only in the Vite dev server): every motion side by side, over and
 * over, for reviewing the design (DESIGN §6). ?only=tide shows one pet, ?form=2 that form (4 by
 * default), ?motions=huashou,wave only those, ?forms=1 all five pets in all four forms,
 * ?paint=2d the plain canvas instead of WebGL. */

export function PetGallery() {
  const params = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  const only = params.get("only") as PetId | null;
  const form = Number(params.get("form") ?? 4) as Form;
  const wanted = params.get("motions")?.split(",") as MotionId[] | undefined;
  if (params.get("forms")) return <Forms motion={wanted?.[0] ?? null} />;
  const pets = only ? [only] : (["berry", "tide"] as PetId[]);
  return (
    <>
      {pets.map((pet) => (
        <Sheet key={pet} pet={pet} form={form} wanted={wanted} />
      ))}
    </>
  );
}

function Forms({ motion }: { motion: MotionId | null }) {
  return (
    <div className="pet-gallery">
      {PETS.flatMap((pet) =>
        ([1, 2, 3, 4] as Form[]).map((form) => (
          <figure key={`${pet}-${form}`}>
            {motion ? <Again pet={pet} form={form} id={motion} /> : <PetBody pet={pet} form={form} motion={null} />}
            <figcaption className="mono small">
              {pet} {form}
            </figcaption>
          </figure>
        )),
      )}
    </div>
  );
}

function Sheet({ pet, form, wanted }: { pet: PetId; form: Form; wanted?: MotionId[] }) {
  const ids = (Object.keys(MOTIONS) as MotionId[]).filter((id) => (!wanted || wanted.includes(id)) && (!ONLY[id] || ONLY[id] === pet));
  return (
    <div className="pet-gallery">
      {!wanted && (
        <figure>
          <PetBody pet={pet} form={form} motion={null} />
          <figcaption className="mono small">standing</figcaption>
        </figure>
      )}
      {ids.map((id) => (
        <figure key={id}>
          <Again pet={pet} form={form} id={id} />
          <figcaption className="mono small">{id}</figcaption>
        </figure>
      ))}
    </div>
  );
}

function Again({ pet, form, id }: { pet: PetId; form: Form; id: MotionId }) {
  const [take, setTake] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setTake((n) => n + 1), MOTIONS[id].secs * 1000 + 400);
    return () => window.clearInterval(timer);
  }, [id]);
  return <PetBody pet={pet} form={form} motion={id} take={take} />;
}
