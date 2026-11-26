import { GROWTH, type Form, type PetId } from "../petKinds";
import { Critter, hasDrawing } from "./Critter";
import { PetGirl, type PetGirlProps } from "./PetGirl";

/* Whichever pet is out, in the form its level has reached (DESIGN 五只桌宠与形态): the drawn
 * ones (Critter.tsx), or 莓莓 and 汐汐 from the owner's pictures, younger in the earlier forms. */

export type PetBodyProps = Omit<PetGirlProps, "character"> & { pet: PetId; form: Form };

export function PetBody({ pet, form, ...rest }: PetBodyProps) {
  if (pet !== "berry" && pet !== "tide") return <Critter pet={pet} form={hasDrawing(pet, form) ? form : 1} {...rest} />;
  // The girls in every form are themselves, younger (GROWTH).
  return <PetGirl character={pet} growth={GROWTH[form]} {...rest} />;
}
