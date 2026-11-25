import assert from "node:assert/strict";
import { test } from "node:test";
import { camera, drift, Follow, height, normal, ovalFalloff, shade, turner, wristOffset, type P3, type Relief } from "../src/petDepth.ts";

const HEAD: Relief = { kind: "dome", c: [500, 600], r: [300, 250, 200], z: 20, back: 210 };
const near = (a: number, b: number, d = 1e-6) => assert.ok(Math.abs(a - b) < d, `${a} is not ${b}`);

test("facing forward, the camera gives back the picture at every depth", () => {
  const c = camera([500, 700], 3000);
  for (const z of [-200, 0, 180])
    for (const [x, y] of [[410, 663], [900, 20]] as const) {
      const [sx, sy] = c.see(c.lift(x, y, z));
      near(sx, x);
      near(sy, y);
    }
  // What comes nearer is seen further out.
  assert.ok(c.see([600, 700, 300])[0] > c.see([600, 700, 0])[0]);
});

test("a dome is highest in the middle, on both sides, and level far outside", () => {
  assert.equal(height(HEAD, 500, 600, false), 220);
  assert.equal(height(HEAD, 500, 600, true), -190);
  assert.ok(height(HEAD, 700, 600, false) < 220 && height(HEAD, 700, 600, false) > 20);
  assert.ok(height(HEAD, 5000, 600, false) >= -30);
  assert.equal(height({ kind: "slab", z: 10, thick: 4 }, 0, 0, true), 8);
  near(height({ kind: "tube", c: 0, w: 10, r: 8, z: 1 }, 10, 99, false), 1);
  const [nx, , nz] = normal(HEAD, 640, 600, false);
  assert.ok(nx > 0 && nz > 0);
  assert.ok(normal(HEAD, 500, 600, true)[2] < 0);
});

test("turning her head moves the near side more than the far one; a full turn ends where it began", () => {
  const nape: P3 = [500, 700, -20];
  const right = turner(nape, 0.3, 0);
  assert.ok(right([500, 600, 220])[0] > right([500, 600, 60])[0]);
  assert.ok(right([500, 600, -200])[0] < 500);
  const round = turner(nape, Math.PI * 2, 0)([410, 663, 90]);
  near(round[0], 410);
  near(round[2], 90);
  assert.ok(turner(nape, 0, 0.3)([500, 700, 200])[1] > 700, "down is down");
});

test("the light only changes with a turn, and stays gentle", () => {
  const front: P3 = [0, 0, 1];
  const still = shade(front, front, false, false);
  assert.ok(Math.abs(still.mul - 1) < 0.02 && still.add < 0.01);
  for (const now of [[1, 0, 0], [-1, 0, 0], [0.7, 0, 0.7]] as P3[]) {
    const s = shade(front, now, false, false);
    assert.ok(s.mul > 0.75 && s.mul < 1.1 && s.add >= 0 && s.add < 0.1);
  }
  assert.ok(shade(front, [-0.7, 0, 0.7], false, false).mul > shade(front, [0.7, 0, 0.7], false, false).mul, "light from the left");
});

test("a follower arrives, draws back first when told to, and survives a pause", () => {
  const f = new Follow(0, 2, 0.7, -1.5);
  let least = 0;
  let most = 0;
  for (let i = 0; i < 180; i++) {
    f.step(1, 1 / 60);
    least = Math.min(least, f.v);
    most = Math.max(most, f.v);
  }
  near(f.v, 1, 0.01);
  assert.ok(least < -0.01, "it draws back before it sets off");
  assert.ok(most > 1.005 && most < 1.6, "it swings a little past");
  for (const dt of [0.1, 2, 30]) assert.ok(Number.isFinite(f.step(-1, dt)) && Math.abs(f.v) < 3);
  f.jump(0.4);
  assert.equal(f.v, 0.4);
  for (let t = 0; t < 500; t += 0.37) assert.ok(Math.abs(drift(t, 2)) <= 1);
});

test("the resting wrist is inside the cuff and the hand emerges smoothly", () => {
  assert.ok(wristOffset(0) < 0);
  assert.ok(wristOffset(1) > 0);
  assert.equal(wristOffset(0.5), (wristOffset(0) + wristOffset(1)) / 2);
  assert.ok(ovalFalloff(500, 700, 500, 700, 60, 40) > ovalFalloff(540, 700, 500, 700, 60, 40));
});
