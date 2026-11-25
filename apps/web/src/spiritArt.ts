/* How a spirit looks (DESIGN §6 知灵): the kind (1..64) gives its body and what is on its head, the
 * individual's own number everything else. Nothing is downloaded. Paths in a 120 x 120 space. */

export type SpiritLook = {
  hue: number; // 1..10, a token
  belly: number; // another one
  body: number;
  top: number;
  limbs: number;
  eyes: number;
  mouth: number;
  mark: number;
  ring: boolean;
  wide: number; // 0.9..1.12
  delay: number; // seconds, so that a shelf of them does not breathe in step
};

export const HUES = 10;

/** The two words of a kind's name (i18n spirit.top.*, spirit.body.*). */
export function kindOf(species: number): { body: number; top: number } {
  return { body: Math.floor((species - 1) / 8) % 8, top: (species - 1) % 8 };
}

export function lookOf(species: number, look: number): SpiritLook {
  const kind = kindOf(species);
  let x = (Math.imul(look, 2654435761) + Math.imul(species, 1013904223) + 12345) >>> 0;
  const next = (n: number): number => {
    x = (x ^ (x << 13)) >>> 0;
    x = (x ^ (x >>> 17)) >>> 0;
    x = (x ^ (x << 5)) >>> 0;
    return x % n;
  };
  const hue = next(HUES) + 1;
  return {
    hue,
    belly: ((hue + 1 + next(HUES - 3)) % HUES) + 1,
    body: kind.body,
    top: kind.top,
    limbs: next(4),
    eyes: next(5),
    mouth: next(4),
    mark: next(6),
    ring: next(12) === 0,
    wide: 0.9 + next(23) / 100,
    delay: next(30) / 10,
  };
}

/** Outlines, standing on y = 100, about 62 wide; where the face and the top of the head are. */
export const BODIES: readonly { d: string; face: number; top: number; half: number }[] = [
  { d: "M60 36 C82 36 92 56 92 74 C92 92 78 100 60 100 C42 100 28 92 28 74 C28 56 38 36 60 36 Z", face: 68, top: 36, half: 30 }, // round
  { d: "M60 26 C70 42 90 56 90 78 C90 94 76 100 60 100 C44 100 30 94 30 78 C30 56 50 42 60 26 Z", face: 74, top: 30, half: 27 }, // drop
  { d: "M60 34 C78 34 84 48 85 62 C86 76 96 82 96 92 C96 99 84 100 60 100 C36 100 24 99 24 92 C24 82 34 76 35 62 C36 48 42 34 60 34 Z", face: 62, top: 34, half: 24 }, // bell
  { d: "M60 50 C88 50 100 64 100 80 C100 94 84 100 60 100 C36 100 20 94 20 80 C20 64 32 50 60 50 Z", face: 75, top: 50, half: 36 }, // dumpling
  { d: "M46 46 C50 34 70 34 74 46 C88 42 98 54 92 66 C102 74 98 92 84 94 C78 102 66 100 60 98 C54 100 42 102 36 94 C22 92 18 74 28 66 C22 54 32 42 46 46 Z", face: 68, top: 40, half: 30 }, // cloud
  { d: "M60 30 C78 30 88 46 88 66 C88 88 84 100 78 100 C72 100 72 93 66 93 C60 93 60 100 54 100 C48 100 48 93 42 93 C38 93 36 100 34 96 C32 88 32 78 32 66 C32 46 42 30 60 30 Z", face: 62, top: 30, half: 27 }, // wisp
  { d: "M60 32 C74 32 80 40 82 50 C94 54 96 68 88 76 C92 90 80 100 60 100 C40 100 28 90 32 76 C24 68 26 54 38 50 C40 40 46 32 60 32 Z", face: 66, top: 32, half: 25 }, // bun
  { d: "M60 30 C84 34 94 60 84 82 C79 94 70 100 60 100 C50 100 41 94 36 82 C26 60 36 34 60 30 Z", face: 66, top: 31, half: 28 }, // seed
];
