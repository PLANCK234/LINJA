/* The desk pet's short sounds and the beats she dances to (DESIGN §6 声音): made with Web Audio in
 * the page, so LINJA ships no audio files. Browsers only allow sound after the user has touched
 * the page once; until then nothing is played rather than queued. */

export type PetSound = "poke" | "pat" | "cheer" | "right" | "wrong" | "toggle" | "hello" | "boing" | "clap" | "giggle" | "land" | "pop" | "win" | "lose";

// Each sound is a few short notes: [frequency Hz, start s, length s, wave].
const NOTES: Record<PetSound, [number, number, number, OscillatorType][]> = {
  poke: [[880, 0, 0.07, "sine"], [1320, 0.06, 0.09, "sine"]],
  pat: [[660, 0, 0.18, "triangle"], [990, 0.12, 0.22, "triangle"]],
  cheer: [[523, 0, 0.12, "triangle"], [659, 0.1, 0.12, "triangle"], [784, 0.2, 0.12, "triangle"], [1047, 0.3, 0.26, "triangle"]],
  right: [[784, 0, 0.1, "sine"], [1175, 0.09, 0.18, "sine"]],
  wrong: [[440, 0, 0.14, "sine"], [370, 0.12, 0.22, "sine"]],
  toggle: [[1000, 0, 0.05, "square"]],
  hello: [[740, 0, 0.08, "sine"], [988, 0.08, 0.12, "sine"]],
  boing: [[220, 0, 0.1, "sine"], [330, 0.05, 0.1, "sine"], [494, 0.1, 0.12, "sine"]],
  clap: [[1800, 0, 0.03, "square"], [900, 0.01, 0.04, "square"]],
  giggle: [[988, 0, 0.06, "triangle"], [1175, 0.08, 0.06, "triangle"], [988, 0.16, 0.06, "triangle"], [1319, 0.24, 0.09, "triangle"]],
  land: [[130, 0, 0.12, "sine"], [98, 0.03, 0.14, "sine"]],
  pop: [[620, 0, 0.04, "sine"], [1240, 0.02, 0.05, "sine"]],
  win: [[659, 0, 0.1, "triangle"], [784, 0.1, 0.1, "triangle"], [988, 0.2, 0.2, "triangle"]],
  lose: [[494, 0, 0.12, "triangle"], [392, 0.12, 0.12, "triangle"], [330, 0.24, 0.22, "triangle"]],
};

let ctx: AudioContext | null = null;
/** Each pet has a voice of its own: every note is this much higher or lower (petKinds.ts). */
let voice = 1;
export function setVoice(pitch: number): void {
  voice = pitch;
}

function makeContext(): AudioContext {
  // WebKit before Safari 14.1 only has the prefixed name.
  const Old = (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  const Make = window.AudioContext ?? Old;
  if (!Make) throw new Error("no Web Audio");
  return new Make();
}

/** Call from a user gesture (pointerdown): creates or resumes the audio context. */
export function unlockSound(): void {
  try {
    ctx ??= makeContext();
    // "interrupted" is WebKit's word for suspended by the system.
    if (ctx.state !== "running") void ctx.resume();
  } catch {
    ctx = null; // no Web Audio here: the pet stays silent
  }
}

function ready(volume: number): AudioContext | null {
  return ctx && ctx.state === "running" && volume > 0 ? ctx : null;
}

function note(audio: AudioContext, to: AudioNode, freq: number, start: number, len: number, peak: number, wave: OscillatorType, slide = 0): void {
  const osc = audio.createOscillator();
  const gain = audio.createGain();
  osc.type = wave;
  osc.frequency.setValueAtTime(freq, start);
  if (slide) osc.frequency.exponentialRampToValueAtTime(slide, start + len);
  gain.gain.setValueAtTime(0.0001, start);
  gain.gain.exponentialRampToValueAtTime(peak, start + 0.012);
  gain.gain.exponentialRampToValueAtTime(0.0001, start + len);
  osc.connect(gain);
  gain.connect(to);
  osc.start(start);
  osc.stop(start + len + 0.02);
}

/** volume: 0-100 (the pet.volume setting). */
export function playSound(kind: PetSound, volume: number): void {
  const audio = ready(volume);
  if (!audio) return;
  const peak = 0.18 * Math.min(1, volume / 100);
  for (const [freq, at, len, wave] of NOTES[kind]) note(audio, audio.destination, freq * voice, audio.currentTime + at, len, peak, wave);
}

// A cheerful loop of sixteen eighths: two bars, bass and tune, steps of the major scale.
const SCALE = [0, 2, 4, 5, 7, 9, 11, 12];
const TUNES = [
  [4, -1, 4, 5, 4, -1, 2, -1, 4, -1, 5, 6, 7, -1, 5, -1],
  [0, 2, 4, -1, 4, 2, 0, -1, 5, 4, 2, -1, 4, -1, -1, -1],
  [7, -1, 5, 4, 5, -1, 4, 2, 4, -1, 2, 0, 2, -1, -1, -1],
  [0, -1, 0, 4, -1, 4, 2, -1, 5, -1, 5, 4, -1, 2, 0, -1],
];
const BASS = [0, 0, 5, 5, 3, 3, 4, 4];

/** The beat of a dance, until the returned function is called. ``which`` picks the tune. */
export function playBeat(bpm: number, volume: number, which: number): () => void {
  const audio = ready(volume);
  if (!audio) return () => undefined;
  const out = audio.createGain();
  out.gain.value = 0.55 * Math.min(1, volume / 100);
  out.connect(audio.destination);
  const eighth = 30 / bpm;
  const tune = TUNES[which % TUNES.length]!;
  const root = 261.63 * Math.pow(2, (which % 5) / 12);
  const pitch = (stepOfScale: number, octave: number) => root * Math.pow(2, octave + SCALE[stepOfScale % 8]! / 12);
  let i = 0;
  let next = audio.currentTime + 0.05;
  const plan = () => {
    // A little ahead of time: the page's timers are not exact, the audio clock is.
    while (next < audio.currentTime + 0.25) {
      const k = i % 16;
      if (k % 4 === 0) note(audio, out, 150, next, 0.14, 0.5, "sine", 48);
      if (k % 4 === 2) note(audio, out, 2400, next, 0.05, 0.1, "square", 900);
      if (k % 2 === 1) note(audio, out, 6000, next, 0.025, 0.05, "square");
      if (k % 2 === 0) note(audio, out, pitch(BASS[(i >> 1) % 8]!, -1), next, eighth * 1.6, 0.16, "triangle");
      const step = tune[k]!;
      if (step >= 0) note(audio, out, pitch(step, 0), next, eighth * 0.95, 0.12, "triangle");
      i += 1;
      next += eighth;
    }
  };
  plan();
  const timer = window.setInterval(plan, 90);
  return () => {
    window.clearInterval(timer);
    const end = audio.currentTime;
    out.gain.setTargetAtTime(0.0001, end, 0.06);
    window.setTimeout(() => out.disconnect(), 400);
  };
}
