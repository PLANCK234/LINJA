import assert from "node:assert/strict";
import { test } from "node:test";
import { BODIES, HUES, kindOf, lookOf } from "../src/spiritArt.ts";

test("64 kinds, each its own body and head; the individual decides the rest", () => {
  const kinds = new Set(Array.from({ length: 64 }, (_, i) => JSON.stringify(kindOf(i + 1))));
  assert.equal(kinds.size, 64);
  for (let s = 1; s <= 64; s++)
    for (const look of [1, 99, 2 ** 31 - 1]) {
      const l = lookOf(s, look);
      assert.deepEqual([l.body, l.top], [kindOf(s).body, kindOf(s).top]);
      assert.ok(BODIES[l.body] && l.hue >= 1 && l.hue <= HUES && l.belly >= 1 && l.belly <= HUES && l.hue !== l.belly);
      assert.deepEqual(l, lookOf(s, look));
    }
  const looks = new Set(Array.from({ length: 300 }, (_, i) => JSON.stringify(lookOf(7, i * 7919 + 1))));
  assert.ok(looks.size > 250, String(looks.size));
  const rings = Array.from({ length: 1200 }, (_, i) => lookOf((i % 64) + 1, i * 104729 + 3).ring).filter(Boolean).length;
  assert.ok(rings > 50 && rings < 170, String(rings));
});
