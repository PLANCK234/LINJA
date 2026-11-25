/* Run with `npm test` (Node's own test runner; no dependency). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { canPlay, frameAt, idlePool, MOTIONS, motionsOf, ONLY, REST, type MotionId } from "../src/petMotions.ts";

const ids = Object.keys(MOTIONS) as MotionId[];
const catalog = (name: string): Record<string, string> =>
  JSON.parse(readFileSync(new URL(`../src/i18n/${name}.json`, import.meta.url), "utf8"));

test("trained motions require their own unlock and never enter the default idle pool", () => {
  const trained = ids.filter((id) => !canPlay(id, []));
  assert.equal(trained.length, 4);
  for (const id of trained) {
    assert.ok(canPlay(id, [id]));
    assert.ok(!idlePool("berry").includes(id) && !idlePool("tide").includes(id));
  }
  assert.ok(canPlay("huashou", []));
});

test("there are far more than thirty motions, and a dozen dances with a beat", () => {
  assert.ok(ids.length >= 60, String(ids.length));
  const dances = motionsOf("dance");
  assert.ok(dances.length >= 12);
  assert.ok(dances.includes("huashou"));
  for (const id of dances) assert.ok(MOTIONS[id].bpm && MOTIONS[id].secs >= 6, id);
});

test("every moment of every motion is finite and within reach", () => {
  for (const id of ids) {
    const m = MOTIONS[id];
    for (const side of [1, -1] as const)
      for (let s = 0; s <= m.secs; s += 1 / 30) {
        const f = frameAt(id, s + 3, s, side);
        for (const key of Object.keys(REST) as (keyof typeof REST)[]) assert.ok(Number.isFinite(f[key]), `${id} ${key} at ${s}`);
        assert.ok(f.sx > 0.6 && f.sx < 1.5 && f.sy > 0.6 && f.sy < 1.5, `${id} squash at ${s}`);
        assert.ok(Math.abs(f.x) <= 48 && f.y <= 1 && f.y >= -60, `${id} leaves the window at ${s}: ${f.x}, ${f.y}`);
        for (const arm of ["L", "R"] as const) {
          const reach = Math.hypot(f[`arm${arm}out`], f[`arm${arm}up`]);
          assert.ok(f[`arm${arm}w`] >= -0.001 && f[`arm${arm}w`] <= 1.001, `${id} arm${arm} weight`);
          if (f[`arm${arm}w`] > 0.5) assert.ok(reach <= 1.4, `${id} arm${arm} reaches ${reach.toFixed(2)} at ${s.toFixed(2)}`);
        }
      }
  }
});

test("nothing jumps: neighbouring moments are close, except where a motion jerks on purpose", () => {
  const jerky = new Set<MotionId>(["robot", "duck", "disco", "hipswing", "cheerdance", "huashou", "punch", "clapdance"]);
  for (const id of ids) {
    if (jerky.has(id)) continue;
    const m = MOTIONS[id];
    for (let s = 1 / 60; s <= m.secs; s += 1 / 60) {
      const a = frameAt(id, s, s - 1 / 60);
      const b = frameAt(id, s, s);
      assert.ok(Math.abs(a.y - b.y) < 9, `${id} y at ${s.toFixed(2)}`);
      assert.ok(Math.abs(a.x - b.x) < 7, `${id} x at ${s.toFixed(2)}`);
    }
  }
});

test("turns and flips end where they began", () => {
  for (const id of ids) {
    const m = MOTIONS[id];
    const end = frameAt(id, 10, m.secs);
    for (const key of ["spin", "roll"] as const) {
      const turns = end[key] / (Math.PI * 2);
      assert.ok(Math.abs(turns - Math.round(turns)) < 0.02, `${id} ${key} ends at ${turns} turns`);
    }
  }
});

test("motions that end by themselves end standing on the ground", () => {
  for (const id of ids) {
    const m: { secs: number; loop?: boolean; kind: string } = MOTIONS[id];
    if (m.loop || m.kind === "dance") continue;
    assert.ok(Math.abs(frameAt(id, 0, m.secs).y) < 8, `${id} ends in the air`);
  }
});

test("the hands of the flower-hand dance circle in opposite phase", () => {
  const first = frameAt("huashou", 0, 1);
  const middle = first.armLout + first.armRout; // neither hand drags the other along
  for (let s = 0.1; s < 9; s += 0.13) {
    const f = frameAt("huashou", 0, s);
    assert.ok(Math.abs(f.armLout + f.armRout - middle) < 1e-6);
    assert.equal(f.handL, "open");
  }
  const turned = frameAt("huashou", 0, 2).armRturn - frameAt("huashou", 0, 1).armRturn;
  assert.ok(Math.abs(turned) > Math.PI, "the wrists keep rolling");
});

test("each character only does what it can", () => {
  assert.ok(idlePool("berry").includes("bubble") && !idlePool("berry").includes("splash"));
  assert.ok(idlePool("tide").includes("splash") && !idlePool("tide").includes("bubble"));
  assert.ok(new Set(idlePool("berry")).size >= 30);
});

test("every motion the menu shows has a name in both languages", () => {
  for (const name of ["en", "zh-CN"]) {
    const c = catalog(name);
    for (const id of [...motionsOf("dance"), ...motionsOf("act"), ...motionsOf("mood")]) assert.ok(c[`pet.motion.${id}`], `${name}: pet.motion.${id}`);
  }
  assert.ok(Object.keys(ONLY).every((id) => id in MOTIONS));
});
