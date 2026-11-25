import assert from "node:assert/strict";
import { test } from "node:test";
import { ovalFalloff, projection, wristOffset } from "../src/petDepth.ts";

test("the forward view preserves the source pixels at every depth", () => {
  const forward = projection([500, 700], 0, 0);
  for (const depth of [-90, 0, 180]) assert.deepEqual(forward(410, 663, depth), [410, 663]);
});

test("face relief and hair behind it move in opposite directions when turning", () => {
  const right = projection([500, 700], 0.25, 0.1);
  const left = projection([500, 700], -0.25, 0.1);
  const face = right(500, 700, 160);
  const hair = right(500, 700, -70);
  assert.ok(face[0] > 500 && hair[0] < 500);
  assert.ok(face[1] > 700 && hair[1] < 700);
  assert.ok(left(500, 700, 160)[0] < 500);
  assert.ok(ovalFalloff(500, 700, 500, 700, 60, 40) > ovalFalloff(540, 700, 500, 700, 60, 40));
});

test("the resting wrist is inside the cuff and the hand emerges smoothly", () => {
  assert.ok(wristOffset(0) < 0);
  assert.ok(wristOffset(1) > 0);
  assert.equal(wristOffset(0.5), (wristOffset(0) + wristOffset(1)) / 2);
});
