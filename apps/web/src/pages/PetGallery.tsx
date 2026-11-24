import { PetGirl, type Character, type PetMicro, type PetPose, type PetZone } from "../components/PetGirl";

/* Development only (#/dev/pet, only in the Vite dev server): every pose, small action
 * and mouse reaction of 莓莓 and 汐汐 side by side, for reviewing the design (DESIGN §6). */

const POSES: PetPose[] = [
  "idle", "sleep", "write", "read", "paper", "watch", "hop", "nod", "question", "wave", "think",
  "coy", "pout", "pat", "cheer", "shy",
];
const ZONES: PetZone[] = ["head", "face", "belly", "hair", "hand"];
const MICROS: PetMicro[] = ["look", "sway", "tilt", "hum", "yawn", "stretch", "special", "wave", "jump", "spin", "dance"];

export function PetGallery() {
  // #/dev/pet?only=tide shows one character.
  const only = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("only");
  return (
    <>
      {only !== "tide" && <Sheet character="berry" />}
      {only !== "berry" && <Sheet character="tide" />}
    </>
  );
}

function Sheet({ character }: { character: Character }) {
  return (
    <div className="pet-gallery">
      {POSES.map((p) => (
        <figure key={p}>
          <PetGirl character={character} pose={p} look={{ x: 0.4, y: -0.2 }} />
          <figcaption className="mono small">{p}</figcaption>
        </figure>
      ))}
      {ZONES.map((z) => (
        <figure key={z}>
          <PetGirl character={character} pose="idle" zone={z} />
          <figcaption className="mono small">zone {z}</figcaption>
        </figure>
      ))}
      {MICROS.map((m) => (
        <figure key={m}>
          <PetGirl character={character} pose="idle" micro={m} />
          <figcaption className="mono small">{m}</figcaption>
        </figure>
      ))}
      <figure>
        <PetGirl character={character} pose="idle" badge="sound-off" />
        <figcaption className="mono small">muted</figcaption>
      </figure>
    </div>
  );
}
