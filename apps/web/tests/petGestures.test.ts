import assert from "node:assert/strict";
import { test } from "node:test";
import { Gestures, judge, THROWS, Wheel } from "../src/petGestures.ts";

test("two quick circles around her are noticed, half a circle is not", () => {
  const g = new Gestures();
  const seen: (string | null)[] = [];
  for (let i = 0; i <= 80; i++) seen.push(g.move(90 * Math.cos(i * 0.2), 90 * Math.sin(i * 0.2), i * 16));
  assert.ok(seen.includes("circle"));
  const h = new Gestures();
  for (let i = 0; i <= 16; i++) assert.equal(h.move(90 * Math.cos(i * 0.2), 90 * Math.sin(i * 0.2), i * 16), null);
});

test("slow circling does not make anyone dizzy", () => {
  const g = new Gestures();
  for (let i = 0; i <= 160; i++) assert.notEqual(g.move(90 * Math.cos(i * 0.1), 90 * Math.sin(i * 0.1), i * 120), "circle");
});

test("rubbing to and fro is noticed, passing over is not", () => {
  const g = new Gestures();
  let seen = false;
  for (let i = 0; i < 60; i++) seen ||= g.move(24 * Math.sin(i * 0.55), -80 + i * 0.1, i * 16) === "rub";
  assert.ok(seen);
  const h = new Gestures();
  for (let i = 0; i < 60; i++) assert.equal(h.move(-150 + i * 5, -80, i * 16), null);
});

test("a pause starts over", () => {
  const g = new Gestures();
  for (let i = 0; i < 200; i++) assert.equal(g.move(24 * (i % 2 ? 1 : -1), -80, i * 900), null);
});

test("the wheel spins, squashes and overdoes it, also from a touchpad", () => {
  const w = new Wheel();
  assert.equal(w.turn(-100, 0), "spin");
  assert.equal(w.turn(100, 400), "squashed");
  let dizzy = false;
  for (let i = 0; i < 8; i++) dizzy ||= w.turn(-100, 800 + i * 300) === "dizzy";
  assert.ok(dizzy);
  const pad = new Wheel();
  let spins = 0;
  for (let i = 0; i < 30; i++) if (pad.turn(-3, i * 8) === "spin") spins++;
  assert.equal(spins, 1); // one swipe is one turn
});

test("rock, paper, scissors", () => {
  assert.equal(judge("rock", "scissors"), "win");
  assert.equal(judge("paperhand", "rock"), "win");
  assert.equal(judge("scissors", "rock"), "lose");
  for (const x of THROWS) assert.equal(judge(x, x), "draw");
});
