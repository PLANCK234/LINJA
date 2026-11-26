/* When the pet does what (DESIGN §6 动作的时机, owner 2026-11-25): nobody has to look for a motion
 * in a menu, every one has moments of its own. The backend says what happened and how she feels
 * (pet_growth.py); this table says which motion answers it. Plain functions, no drawing.
 *
 * A cue is "<what>:<which>":
 *   on:     something has just happened (backend moments, and what the page notices)
 *   feel:   how she feels, while nothing else is going on
 *   time:   the time of day, the season, the weekend
 *   state:  how the student's assignments stand
 *   touch:  the mouse
 *   play:   games and the menu */

// With the extension, so Node runs it in tests as it is.
import { PETS, TEMPER, type PetId } from "./petKinds.ts";
import type { MotionId } from "./petMotions";

/** Only one pet does these: its own (petKinds.ts). */
export const ONLY: Partial<Record<MotionId, PetId>> = Object.fromEntries(PETS.flatMap((pet) => TEMPER[pet].own.map((id) => [id, pet])));

export const FEELINGS = ["proud", "excited", "caring", "grumpy", "happy", "touched", "focused", "sleepy", "hungry", "playful", "lonely", "fresh", "calm"] as const;
export type Feeling = (typeof FEELINGS)[number];

export const CUES: Record<MotionId, string[]> = {
  // dances
  huashou: ["feel:playful", "feel:excited", "on:level_up"],
  sway: ["feel:happy", "time:evening"],
  step: ["on:quest_done", "feel:playful"],
  bunny: ["feel:fresh", "time:weekend"],
  duck: ["on:fed", "feel:playful"],
  moonwalk: ["feel:proud", "time:weekend"],
  armwave: ["feel:happy", "on:spirit_friend"],
  headbang: ["feel:excited"],
  cheerdance: ["on:streak", "feel:excited"],
  twirl: ["on:dressed", "feel:happy"],
  disco: ["time:weekend", "feel:excited"],
  hipswing: ["feel:playful"],
  clapdance: ["on:practice_finished", "on:spirit_friend"],
  robot: ["on:learned", "on:update"],
  ribbon_dance: ["on:weekly_pack", "feel:happy"],
  encore: ["on:level_up", "on:spirit_master", "on:evolve"],
  // acts
  wave: ["on:new_day", "touch:enter"],
  bigwave: ["on:hello", "on:reunion", "on:back", "on:unlock_ready", "on:unlocked"],
  bow: ["on:connected", "on:new_term", "on:dressed"],
  salute: ["on:run_started", "time:morning"],
  kiss: ["feel:touched", "touch:coax"],
  heart: ["on:fed", "on:spirit_friend", "feel:touched", "feel:caring"],
  peace: ["on:battle_won", "feel:proud"],
  thumbs: ["on:run_done", "on:right", "feel:caring"],
  clap: ["on:streak", "on:right"],
  fistpump: ["on:battle_lost", "feel:caring", "play:lose", "on:battle_hit"],
  jump: ["on:level_up", "on:right", "on:spirit_friend", "on:evolve"],
  hop: ["feel:fresh", "touch:poke"],
  backflip: ["on:spirit_master", "on:battle_won"],
  cartwheel: ["on:practice_finished", "feel:excited"],
  spin: ["touch:wheel", "on:new_wear", "on:battle_hit"],
  run: ["on:deadline", "feel:excited"],
  march: ["on:sitting", "time:afternoon"],
  jumpingjack: ["on:sitting", "time:morning"],
  squat: ["on:sitting"],
  stretch: ["on:sitting", "time:morning", "feel:fresh"],
  yawn: ["feel:sleepy", "time:late"],
  sneeze: ["time:cold"],
  shiver: ["time:cold"],
  taichi: ["time:morning", "feel:calm"],
  kick: ["on:encounter", "on:battle_hit"],
  punch: ["on:battle_hit", "on:encounter"],
  hattip: ["on:hello", "touch:hat", "feel:calm"],
  peekaboo: ["feel:lonely", "feel:playful", "play:menu"],
  tea: ["time:afternoon", "feel:hungry", "play:menu"],
  magic: ["on:new_wear", "on:update", "time:weekend", "play:menu"],
  sing: ["time:evening", "feel:happy"],
  bubble: ["feel:calm", "time:afternoon"],
  splash: ["feel:calm", "time:afternoon"],
  puff: ["on:fed", "feel:playful", "feel:happy"],
  tailwag: ["feel:happy", "touch:pat", "on:hello"],
  windup: ["feel:fresh", "time:morning", "on:sitting"],
  pounce: ["feel:playful", "touch:poke", "on:encounter"],
  scan: ["on:new_material", "feel:focused", "on:new_assignment", "feel:calm"],
  assemble: ["on:level_up", "on:quest_done", "on:evolve", "feel:proud"],
  look: ["on:new_material", "feel:calm", "feel:lonely"],
  tilt: ["feel:calm", "feel:hungry"],
  hum: ["feel:calm", "time:evening"],
  study_bow: ["on:practice_finished", "feel:proud"],
  heart_spin: ["on:reunion", "feel:touched", "on:evolve", "on:unlocked"],
  // moods
  nod: ["on:explained", "on:learned", "on:right", "feel:focused", "feel:caring"],
  shake: ["feel:grumpy", "play:lose"],
  question: ["state:submission", "on:run_blocked"],
  think: ["on:quiz", "feel:focused", "on:run_partial"],
  coy: ["touch:poke", "feel:touched"],
  pout: ["touch:poke", "feel:grumpy", "feel:hungry"],
  stomp: ["touch:poked", "feel:grumpy"],
  cry: ["play:win"],
  laugh: ["play:draw", "feel:playful"],
  shy: ["touch:poke", "on:new_wear", "feel:touched"],
  surprised: ["on:encounter", "on:new_assignment", "on:run_failed", "on:battle_hurt"],
  dizzy: ["touch:circle", "touch:shake"],
  love: ["on:fed", "feel:happy", "feel:touched"],
  angry: ["feel:grumpy"],
  sleep: ["feel:sleepy", "state:night"],
  // what the assignments ask for
  write: ["state:working", "feel:focused"],
  read: ["state:working", "time:evening", "feel:focused"],
  paper: ["state:new_assignment", "state:needs_you"],
  watch: ["state:deadline", "on:deadline"],
  cheer: ["on:run_done", "on:weekly_pack", "on:right"],
  // the mouse and games
  pat: ["touch:pat"],
  tickle: ["touch:belly"],
  pinch: ["touch:face"],
  adore: ["touch:head"],
  blushing: ["touch:face"],
  earflick: ["touch:ear"],
  hairsway: ["touch:hair"],
  highfive: ["touch:hand"],
  skirt: ["touch:skirt"],
  foot: ["touch:foot"],
  dangle: ["touch:lift"],
  land: ["touch:lift"],
  squashed: ["touch:wheel", "on:battle_hurt"],
  attention: ["state:done", "on:new_material", "touch:near"],
  rpsready: ["play:rps"],
  rock: ["play:rps"],
  scissors: ["play:rps"],
  paperhand: ["play:rps"],
  walk: ["play:stroll", "on:back"],
};

/** Motions too big for a quiet corner: while the student concentrates she only does the others. */
const SMALL = new Set<MotionId>(["scan", "look", "tilt", "nod", "think", "hum", "yawn", "attention", "read", "hairsway", "blushing", "taichi", "stretch"]);

export type Context = {
  character: PetId;
  feeling: Feeling;
  learned: readonly string[];
  learns: Readonly<Record<string, number>>;
  seen: readonly string[];
  /** Focus mode, or asked to be quiet. */
  hush: boolean;
  at: Date;
};

const cuesOf = new Map<string, MotionId[]>();
for (const id of Object.keys(CUES) as MotionId[])
  for (const cue of CUES[id]) cuesOf.set(cue, [...(cuesOf.get(cue) ?? []), id]);

export function motionsAt(cue: string): MotionId[] {
  return cuesOf.get(cue) ?? [];
}
export const ALL_CUES: readonly string[] = [...cuesOf.keys()].sort();

/** Dances and bows she has to learn first (pet_growth.LEARNED). */
export function canPlay(id: MotionId, c: Pick<Context, "learned" | "learns" | "character">): boolean {
  if (ONLY[id] && ONLY[id] !== c.character) return false;
  return !(id in c.learns) || c.learned.includes(id);
}

/** The time of day, the weekend, the cold months: what they call for right now. */
export function timeCues(at: Date): string[] {
  const h = at.getHours();
  const out: string[] = [];
  if (h >= 6 && h < 10) out.push("time:morning");
  if (h >= 14 && h < 17) out.push("time:afternoon");
  if (h >= 18 && h < 22) out.push("time:evening");
  if (h >= 22 || h < 3) out.push("time:late");
  const day = at.getDay();
  if ((day === 5 && h >= 17) || day === 6 || day === 0) out.push("time:weekend");
  const month = at.getMonth();
  if (month === 11 || month <= 1) out.push("time:cold");
  return out;
}

// How long until she does something by herself again, in seconds.
const PACE: Record<Feeling, [number, number]> = {
  excited: [9, 18], playful: [10, 20], proud: [12, 22], happy: [14, 28], fresh: [14, 26], touched: [16, 28], hungry: [22, 40],
  lonely: [22, 40], calm: [22, 42], grumpy: [18, 34], caring: [20, 36], focused: [70, 120], sleepy: [40, 80],
}; // prettier-ignore

/** Chooses, and remembers what she has just done. */
export class Life {
  private last = new Map<MotionId, number>();
  private recent: MotionId[] = [];
  private random: () => number;
  constructor(random: () => number = Math.random) {
    this.random = random;
  }

  pace(c: Context): number {
    const [lo, hi] = PACE[c.feeling];
    // A quick one does something sooner, an easy-going one later (petKinds.ts TEMPER).
    return ((lo + this.random() * (hi - lo)) * (c.hush ? 3 : 1) * 1000) / TEMPER[c.character].tempo;
  }

  did(id: MotionId, at: Date): void {
    this.last.set(id, at.getTime());
    this.recent = [...this.recent.filter((x) => x !== id), id].slice(-5);
  }

  /** A motion for this cue. One not seen yet comes first; the same one not twice in a row. */
  choose(cue: string, c: Context): MotionId | null {
    let list = motionsAt(cue).filter((id) => canPlay(id, c));
    if (c.hush) list = list.filter((id) => SMALL.has(id));
    const rested = list.filter((id) => !this.recent.includes(id));
    const open = rested.length ? rested : list;
    if (!open.length) return null;
    const seen = new Set(c.seen);
    const weigh = (id: MotionId) => {
      const ago = (c.at.getTime() - (this.last.get(id) ?? 0)) / 60_000;
      // Its own motions are its favourites.
      return (seen.has(id) ? 1 : 3) * Math.min(1, 0.15 + ago / 15) * (ONLY[id] ? 2 : 1);
    };
    const id = draw(open, weigh, this.random);
    return id;
  }

  /** Something of her own accord, when nothing is going on: mostly how she feels, partly the hour. */
  idle(c: Context): { id: MotionId; cue: string } | null {
    const cues: [string, number][] = [[`feel:${c.feeling}`, 5]];
    // Someone sleepy, cross or concentrating does not start dancing because it is Saturday.
    if (!["sleepy", "grumpy", "focused", "caring", "hungry"].includes(c.feeling)) for (const cue of timeCues(c.at)) cues.push([cue, cue === "time:cold" ? 0.5 : 1.5]);
    else if (c.feeling === "sleepy" && timeCues(c.at).includes("time:late")) cues.push(["time:late", 2]);
    // What each pet is fond of comes up more often (petKinds.ts TEMPER.likes).
    const likes = TEMPER[c.character].likes;
    const left = cues.map(([cue, w]): [string, number] => [cue, w * (likes[cue] ?? 1)]);
    while (left.length) {
      const picked = draw(left, ([, w]) => w, this.random);
      left.splice(left.indexOf(picked), 1);
      const id = this.choose(picked[0], c);
      if (id) return { id, cue: picked[0] };
    }
    return null;
  }
}

function draw<T>(list: readonly T[], weigh: (x: T) => number, random: () => number): T {
  const total = list.reduce((sum, x) => sum + weigh(x), 0);
  let r = random() * total;
  for (const x of list) {
    r -= weigh(x);
    if (r <= 0) return x;
  }
  return list[list.length - 1] as T;
}

// Several things at once: the most important one is answered.
const IMPORTANCE = [
  "evolve", "unlock_ready", "unlocked", "level_up", "spirit_master", "spirit_friend", "reunion", "hello", "new_wear", "dressed", "fed", "battle_won", "battle_lost", "streak",
  "quest_done", "run_done", "run_failed", "run_blocked", "run_partial", "weekly_pack", "practice_finished", "deadline", "new_assignment",
  "new_day", "encounter", "connected", "new_term", "learned", "explained", "new_material", "run_started", "update",
]; // prettier-ignore

export function foremost<T extends { moment: string }>(moments: readonly T[]): T | null {
  const rank = (m: T) => {
    const i = IMPORTANCE.indexOf(m.moment);
    return i < 0 ? IMPORTANCE.length : i;
  };
  return moments.reduce<T | null>((best, m) => (best === null || rank(m) <= rank(best) ? m : best), null);
}

/** Moments the backend may send (a test compares them with the backend's). */
export const MOMENTS: readonly string[] = IMPORTANCE;

/** Notices long sitting and coming back, from when the mouse was last seen moving. */
export class Presence {
  private since = 0; // active without a real break since
  private lastSeen = 0;
  private sitMs = 50 * 60_000;
  private breakMs = 5 * 60_000;
  private awayMs = 12 * 60_000;

  moved(at: number): "back" | null {
    const gap = this.lastSeen ? at - this.lastSeen : 0;
    this.lastSeen = at;
    if (!this.since || gap > this.breakMs) this.since = at;
    return gap > this.awayMs ? "back" : null;
  }

  /** True once every time the student has sat long enough without a break. */
  satLong(at: number): boolean {
    if (!this.since || at - this.lastSeen > this.breakMs || at - this.since < this.sitMs) return false;
    this.since = at;
    return true;
  }
}
