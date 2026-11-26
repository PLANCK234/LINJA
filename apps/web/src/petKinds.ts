/* The five pets (DESIGN 五只桌宠与形态): who they are and how each one moves. Plain data; the
 * pictures are in Critter.tsx (and PetGirl.tsx for 莓莓 and 汐汐 grown up). */

import type { MotionId } from "./petMotions";

export const PETS = ["berry", "tide", "cream", "clock", "cube"] as const;
export type PetId = (typeof PETS)[number];
export type Form = 1 | 2 | 3 | 4;

/** From which level a form is reached (pet_growth.FORMS). */
export const FORM_AT: Record<Form, number> = { 1: 1, 2: 5, 3: 15, 4: 30 };
export const formOf = (level: number): Form => (level >= 30 ? 4 : level >= 15 ? 3 : level >= 5 ? 2 : 1);

/** The girls growing up (owner, 2026-11-26: a very little girl, a girl, a young teen, then as drawn):
 * their own pictures, smaller, with a shorter body and a head big for it. */
export const GROWTH: Record<Form, { size: number; tall: number; head: number }> = {
  1: { size: 0.58, tall: 0.8, head: 1.42 },
  2: { size: 0.7, tall: 0.88, head: 1.24 },
  3: { size: 0.86, tall: 0.96, head: 1.08 },
  4: { size: 1, tall: 1, head: 1 },
};

export type Temper = {
  /** How fast motions play (1 as written). */
  tempo: number;
  /** How much of a motion's swing and bounce there is. */
  swing: number;
  /** Cues it is fond of, weighted (petLife.ts). */
  likes: Partial<Record<string, number>>;
  /** Motions only it does. */
  own: MotionId[];
  /** Its voice, as a factor on every note (petSound.ts). */
  pitch: number;
};

export const TEMPER: Record<PetId, Temper> = {
  // Gentle and clingy: slower, soft, fond of being close.
  berry: { tempo: 0.95, swing: 0.9, likes: { "feel:touched": 2, "feel:happy": 1.5, "touch:pat": 2 }, own: ["bubble"], pitch: 1.12 },
  // Calm and composed: a little slower, smaller movements.
  tide: { tempo: 0.88, swing: 0.75, likes: { "feel:calm": 2, "feel:focused": 1.5, "time:evening": 1.5 }, own: ["splash"], pitch: 0.94 },
  // Easy-going and greedy: slow, heavy bounces, food first.
  cream: { tempo: 0.8, swing: 1.15, likes: { "feel:hungry": 3, "on:fed": 2, "feel:sleepy": 1.5 }, own: ["puff", "tailwag"], pitch: 0.82 },
  // Quick and curious: fast, springy, restless.
  clock: { tempo: 1.25, swing: 1.1, likes: { "feel:playful": 2, "on:sitting": 2, "touch:enter": 1.5 }, own: ["windup", "pounce"], pitch: 1.3 },
  // Precise: exact, stiffer, loves finished lists.
  cube: { tempo: 1.05, swing: 0.7, likes: { "on:quest_done": 2, "on:practice_finished": 2, "feel:focused": 1.5 }, own: ["scan", "assemble"], pitch: 1.0 },
};
