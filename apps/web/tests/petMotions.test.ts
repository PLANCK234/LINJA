/* Run with `npm test` (Node's own test runner; no dependency). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { frameAt, MOTIONS, motionsOf, REST, type MotionId } from "../src/petMotions.ts";

const ids = Object.keys(MOTIONS) as MotionId[];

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

test("the flower-hand dance: both wrists circle together, the hands close inside and open outside", () => {
  const shapes = new Set<string>();
  const outs: number[] = [];
  for (let s = 0.1; s < 9; s += 0.05) {
    const f = frameAt("huashou", 0, s);
    assert.equal(f.handL, f.handR);
    assert.equal(f.armLturn, -f.armRturn);
    assert.ok(Math.abs(f.armLturn) < 1, "no wrist bends further than a wrist");
    shapes.add(f.handL!);
    outs.push((f.armLout + f.armRout) / 2);
    if (f.handL === "cup") assert.ok((f.armLout + f.armRout) / 2 < 0.46);
    if (f.handL === "open") assert.ok((f.armLout + f.armRout) / 2 > 0.45);
  }
  assert.deepEqual([...shapes].sort(), ["cup", "open", "relax"]);
  assert.ok(Math.max(...outs) - Math.min(...outs) > 0.2);
});

test("no motion turns a wrist round and round", () => {
  for (const id of ids)
    for (let s = 0; s < MOTIONS[id].secs; s += 0.1) {
      const f = frameAt(id, s, s);
      assert.ok(Math.abs(f.armLturn) <= 1.6 && Math.abs(f.armRturn) <= 1.6, `${id} at ${s.toFixed(1)}`);
    }
});
