import type { Form, PetId } from "../petKinds";
import { Critter, hasDrawing } from "./Critter";
import { PetGirl, type PetGirlProps } from "./PetGirl";

/* Whichever pet is out, in the form its level has reached (DESIGN 五只桌宠与形态): the drawn
 * ones (Critter.tsx), or 莓莓 and 汐汐 from the owner's pictures once they have grown up. In the
 * third form the girls are their younger selves: smaller, nearer the ground. */

export type PetBodyProps = Omit<PetGirlProps, "character"> & { pet: PetId; form: Form };

export function PetBody({ pet, form, ...rest }: PetBodyProps) {
  if (hasDrawing(pet, form) || (pet !== "berry" && pet !== "tide")) return <Critter pet={pet} form={hasDrawing(pet, form) ? form : 1} {...rest} />;
  if (form === 3)
    return (
      <div className="pet-young">
        <PetGirl character={pet} {...rest} />
      </div>
    );
  return <PetGirl character={pet} {...rest} />;
}
