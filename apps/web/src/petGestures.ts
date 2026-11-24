/* What the mouse does to the pet, worked out from where it has been (DESIGN §6 鼠标互动). Pure
 * numbers, so it is the same on every system and can be tested without one. */

type Sample = { x: number; y: number; t: number };

/** Follows the mouse around a point and notices rubbing, circling and shaking. */
export class Gestures {
  private trail: Sample[] = [];
  private turned = 0;
  private turnedSince = 0;
  private reversals: number[] = [];
  private lastDir = 0;
  private travelled = 0;

  /** ``x``/``y`` from the middle of the pet, in pixels; ``t`` in milliseconds. */
  move(x: number, y: number, t: number): "rub" | "circle" | null {
    const last = this.trail[this.trail.length - 1];
    this.trail.push({ x, y, t });
    if (this.trail.length > 40) this.trail.shift();
    if (!last || t - last.t > 400) {
      this.forget(t);
      return null;
    }
    const dx = x - last.x;

    // Circling: the angle around her adds up, always the same way.
    const r = Math.hypot(x, y);
    const lr = Math.hypot(last.x, last.y);
    if (r > 30 && lr > 30) {
      let da = Math.atan2(y, x) - Math.atan2(last.y, last.x);
      if (da > Math.PI) da -= Math.PI * 2;
      if (da < -Math.PI) da += Math.PI * 2;
      if (Math.sign(da) !== Math.sign(this.turned) && Math.abs(da) > 0.05) {
        this.turned = 0;
        this.turnedSince = t;
      }
      this.turned += da;
      if (t - this.turnedSince > 3200) {
        this.turned = 0;
        this.turnedSince = t;
      }
      if (Math.abs(this.turned) > Math.PI * 4) {
        this.forget(t);
        return "circle";
      }
    }

    // Rubbing: to and fro, each way some distance, several times in a row.
    if (Math.abs(dx) > 1) {
      const dir = Math.sign(dx);
      if (dir !== this.lastDir) {
        if (this.lastDir && this.travelled > 14) this.reversals.push(t);
        this.travelled = 0;
        this.lastDir = dir;
      }
      this.travelled += Math.abs(dx);
    }
    this.reversals = this.reversals.filter((at) => t - at < 1600);
    if (this.reversals.length >= 4) {
      this.reversals = [];
      return "rub";
    }
    return null;
  }

  private forget(t: number): void {
    this.turned = 0;
    this.turnedSince = t;
    this.reversals = [];
    this.lastDir = 0;
    this.travelled = 0;
  }
}

/** Turning the wheel: up spins her, down squashes her, too much makes her dizzy. */
export class Wheel {
  private at: number[] = [];
  private quietUntil = 0;

  turn(deltaY: number, t: number): "spin" | "squashed" | "dizzy" | null {
    if (t < this.quietUntil || Math.abs(deltaY) < 1) return null;
    this.at = [...this.at.filter((x) => t - x < 2600), t];
    // A touchpad sends dozens of tiny steps for one gesture.
    const gestures = this.at.filter((x, i) => i === 0 || x - this.at[i - 1]! > 140).length;
    if (gestures >= 6) {
      this.at = [];
      this.quietUntil = t + 3000;
      return "dizzy";
    }
    this.quietUntil = t + 260;
    return deltaY < 0 ? "spin" : "squashed";
  }
}

export type Throw = "rock" | "scissors" | "paperhand";
export const THROWS: Throw[] = ["rock", "scissors", "paperhand"];

/** Rock, paper, scissors: how it ends for the student. */
export function judge(mine: Throw, hers: Throw): "win" | "lose" | "draw" {
  if (mine === hers) return "draw";
  const beats: Record<Throw, Throw> = { rock: "scissors", scissors: "paperhand", paperhand: "rock" };
  return beats[mine] === hers ? "win" : "lose";
}
