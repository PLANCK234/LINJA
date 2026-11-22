/* The desk pet's short sound effects (DESIGN §6 声音): made with Web Audio in the page,
 * so LINJA ships no audio files. Browsers only allow sound after the user has touched the
 * page once; until then play() does nothing rather than queueing a burst of sounds. */

export type PetSound = "poke" | "pat" | "cheer" | "right" | "wrong" | "toggle" | "hello";

// Each sound is a few short notes: [frequency Hz, start s, length s, wave].
const NOTES: Record<PetSound, [number, number, number, OscillatorType][]> = {
  poke: [
    [880, 0, 0.07, "sine"],
    [1320, 0.06, 0.09, "sine"],
  ],
  pat: [
    [660, 0, 0.18, "triangle"],
    [990, 0.12, 0.22, "triangle"],
  ],
  cheer: [
    [523, 0, 0.12, "triangle"],
    [659, 0.1, 0.12, "triangle"],
    [784, 0.2, 0.12, "triangle"],
    [1047, 0.3, 0.26, "triangle"],
  ],
  right: [
    [784, 0, 0.1, "sine"],
    [1175, 0.09, 0.18, "sine"],
  ],
  wrong: [
    [440, 0, 0.14, "sine"],
    [370, 0.12, 0.22, "sine"],
  ],
  toggle: [[1000, 0, 0.05, "square"]],
  hello: [
    [740, 0, 0.08, "sine"],
    [988, 0.08, 0.12, "sine"],
  ],
};

let ctx: AudioContext | null = null;

/** Call from a user gesture (pointerdown): creates or resumes the audio context. */
export function unlockSound(): void {
  try {
    ctx ??= new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
  } catch {
    ctx = null; // no Web Audio here: the pet stays silent
  }
}

/** volume: 0-100 (the pet.volume setting). */
export function playSound(kind: PetSound, volume: number): void {
  if (!ctx || ctx.state !== "running" || volume <= 0) return;
  const now = ctx.currentTime;
  const peak = 0.18 * Math.min(1, volume / 100);
  for (const [freq, at, len, wave] of NOTES[kind]) {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = wave;
    osc.frequency.setValueAtTime(freq, now + at);
    gain.gain.setValueAtTime(0.0001, now + at);
    gain.gain.exponentialRampToValueAtTime(peak, now + at + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + at + len);
    osc.connect(gain).connect(ctx.destination);
    osc.start(now + at);
    osc.stop(now + at + len + 0.02);
  }
}
