import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ALL_CUES, canPlay, CUES, FEELINGS, foremost, Life, MOMENTS, motionsAt, ONLY, Presence, timeCues, type Context, type Feeling } from "../src/petLife.ts";
import { PETS } from "../src/petKinds.ts";
import { MOTIONS, motionsOf, type MotionId } from "../src/petMotions.ts";

const ids = Object.keys(MOTIONS) as MotionId[];
const backend = readFileSync(new URL("../../../backend/linja/pet_growth.py", import.meta.url), "utf8");
const catalog = (name: string): Record<string, string> => JSON.parse(readFileSync(new URL(`../src/i18n/${name}.json`, import.meta.url), "utf8"));
const learns: Record<string, number> = Object.fromEntries(
  [.../LEARNED = \{([\s\S]*?)\}/.exec(backend)![1]!.matchAll(/(\d+): "(\w+)"/g)].map((m) => [m[2]!, Number(m[1])]),
);
const context = (more: Partial<Context> = {}): Context => ({
  character: "berry", feeling: "calm", learned: Object.keys(learns), learns, seen: [], hush: false, at: new Date(2026, 10, 25, 12), ...more,
}); // prettier-ignore
const seeded = (seed = 5) => () => (seed = (seed * 16807) % 2147483647) / 2147483647;

test("every motion has a moment of its own, and every moment is explained in both languages", () => {
  for (const id of ids) assert.ok(CUES[id]?.length, id);
  assert.equal(Object.keys(CUES).length, ids.length);
  for (const name of ["en", "zh-CN"]) {
    const c = catalog(name);
    for (const cue of ALL_CUES) assert.ok(c[`pet.cue.${cue.replace(":", ".")}`], `${name}: ${cue}`);
    for (const id of ids) assert.ok(c[`pet.motion.${id}`], `${name}: pet.motion.${id}`);
  }
});

test("every feeling of the backend has motions, and every moment an answer", () => {
  const feelings = new Set([...backend.replace(/state\["\w+"\]/g, "state").matchAll(/feel\(("\w+"(?: if [^,]+ else "\w+")?)/g)].flatMap((m) => [...m[1]!.matchAll(/"(\w+)"/g)].map((x) => x[1]!)));
  assert.deepEqual([...feelings].sort(), [...FEELINGS].sort());
  for (const f of FEELINGS) assert.ok(motionsAt(`feel:${f}`).length >= 2, f);
  const spirits = readFileSync(new URL("../../../backend/linja/pet_spirits.py", import.meta.url), "utf8");
  const sent = new Set([...`${backend}${spirits}`.matchAll(/moment\(conn, "(\w+)"/g)].map((m) => m[1]!));
  for (const m of /_EVENTS = \{([\s\S]*?)\}/.exec(backend)![1]!.matchAll(/: "(\w+)"/g)) sent.add(m[1]!);
  for (const m of backend.matchAll(/"(run_\w+)"/g)) if (m[1] !== "run_started") sent.add(m[1]!);
  for (const m of sent) {
    if (m === "run_finished") continue;
    assert.ok(MOMENTS.includes(m), `${m} has no rank`);
    assert.ok(motionsAt(`on:${m}`).length, `on:${m} has no motion`);
  }
});

test("what she has to learn is a motion, and cannot be played before", () => {
  for (const id of Object.keys(learns)) assert.ok(id in MOTIONS, id);
  for (const id of motionsOf("dance")) if (!(id in learns)) assert.ok(["sway", "step", "huashou"].includes(id), id);
  assert.ok(!canPlay("encore", context({ learned: [] })));
  assert.ok(canPlay("huashou", context({ learned: [] })));
  assert.ok(Object.keys(ONLY).every((id) => id in MOTIONS));
  assert.ok(!canPlay("splash", context()) && canPlay("bubble", context()));
  assert.ok(canPlay("windup", context({ character: "clock" })) && !canPlay("windup", context({ character: "cube" })));
  for (const pet of PETS) assert.ok(Object.values(ONLY).includes(pet), `${pet} has nothing of its own`);
  // Early on there is still an answer to everything that can happen.
  const life = new Life(seeded());
  for (const character of PETS)
    for (const m of MOMENTS) assert.ok(life.choose(`on:${m}`, context({ learned: [], character })), m);
});

test("over a few days of ordinary use she shows nearly everything by herself", () => {
  const life = new Life(seeded(11));
  const seen = new Set<MotionId>();
  const at = new Date(2026, 11, 4, 7);
  for (let i = 0; i < 4000; i++) {
    at.setMinutes(at.getMinutes() + 3);
    const feeling = FEELINGS[Math.floor(i / 40) % FEELINGS.length] as Feeling;
    const c = context({ feeling, seen: [...seen], at: new Date(at) });
    const got = life.idle(c);
    if (got) {
      seen.add(got.id);
      life.did(got.id, c.at);
    }
  }
  const own = ids.filter((id) => (!ONLY[id] || ONLY[id] === "berry") && CUES[id].some((x) => x.startsWith("feel:") || x.startsWith("time:")) && id !== "sleep");
  assert.deepEqual(own.filter((id) => !seen.has(id)), []);
});

test("she does not repeat herself, prefers what was not seen, and keeps quiet when asked", () => {
  const life = new Life(seeded(3));
  let before: MotionId | null = null;
  for (let i = 0; i < 300; i++) {
    const c = context({ feeling: "playful", at: new Date(2026, 10, 25, 12, i) });
    const got = life.idle(c)!;
    assert.notEqual(got.id, before);
    before = got.id;
    life.did(got.id, c.at);
  }
  const counts = { kiss: 0, others: 0 };
  for (let i = 0; i < 400; i++) counts[new Life(seeded(i + 2)).choose("feel:touched", context({ seen: ids.filter((x) => x !== "kiss") })) === "kiss" ? "kiss" : "others"]++;
  assert.ok(counts.kiss > 100, String(counts.kiss));
  for (let i = 0; i < 100; i++) {
    const got = new Life(seeded(i + 2)).idle(context({ feeling: "calm", hush: true }));
    assert.ok(got === null || ["look", "tilt", "hum", "taichi"].includes(got.id), got?.id);
  }
  assert.ok(new Life(seeded()).pace(context({ feeling: "focused" })) >= 70_000);
});

test("a sleepy or cross pet does not start dancing because it is the weekend", () => {
  const saturday = new Date(2026, 10, 28, 15);
  for (const feeling of ["sleepy", "grumpy", "focused", "caring"] as const)
    for (let i = 0; i < 60; i++) {
      const got = new Life(seeded(i * 7 + 2)).idle(context({ feeling, at: saturday }));
      assert.ok(!got || got.cue === `feel:${feeling}`, `${feeling}: ${got?.cue}`);
    }
});

test("the hour, the weekend, the season", () => {
  assert.deepEqual(timeCues(new Date(2026, 10, 25, 8)), ["time:morning"]);
  assert.deepEqual(timeCues(new Date(2026, 10, 25, 23)), ["time:late"]);
  assert.ok(timeCues(new Date(2026, 10, 27, 18)).includes("time:weekend"));
  assert.ok(timeCues(new Date(2026, 0, 6, 15)).includes("time:cold"));
  assert.deepEqual(timeCues(new Date(2026, 10, 25, 12)), []);
});

test("the most important of several moments is answered, the later of two alike", () => {
  assert.equal(foremost([]), null);
  assert.equal(foremost([{ moment: "new_material" }, { moment: "level_up" }, { moment: "streak" }])!.moment, "level_up");
  assert.equal(foremost([{ moment: "streak", n: 3 }, { moment: "streak", n: 5 }] as { moment: string; n: number }[])!.n, 5);
  assert.equal(foremost([{ moment: "unheard_of" }])!.moment, "unheard_of");
});

test("long sitting is noticed once, a break starts it over, coming back is noticed", () => {
  const p = new Presence();
  const minute = 60_000;
  let warned = 0;
  let t = minute;
  for (; t < 56 * minute; t += minute) {
    assert.equal(p.moved(t), null);
    warned += Number(p.satLong(t));
  }
  assert.equal(warned, 1);
  assert.equal(p.moved(t + 20 * minute), "back");
  assert.ok(!p.satLong(t + 21 * minute));
  assert.equal(p.moved(t + 28 * minute), null); // a short break is not an absence
});

test("each pet has a temper of its own: what it likes comes up more, a quick one moves sooner", () => {
  const evening = (character: (typeof PETS)[number]) => {
    let n = 0;
    for (let i = 0; i < 600; i++) if (new Life(seeded(i * 7919 + 104729)).idle(context({ character, feeling: "happy", at: new Date(2026, 10, 25, 19) }))?.cue === "time:evening") n++;
    return n;
  };
  assert.ok(evening("tide") > evening("berry") * 1.2, "汐汐 is fond of evenings");
  const pace = (character: (typeof PETS)[number]) => new Life(seeded(9)).pace(context({ character, feeling: "happy" }));
  assert.ok(pace("clock") < pace("berry") && pace("berry") < pace("cream"));
  let own = 0;
  for (let i = 0; i < 300; i++) if (new Life(seeded(i * 7919 + 104729)).choose("feel:playful", context({ character: "clock", seen: Object.keys(MOTIONS) })) === "pounce") own++;
  let other = 0;
  for (let i = 0; i < 300; i++) if (new Life(seeded(i * 7919 + 104729)).choose("feel:playful", context({ character: "clock", seen: Object.keys(MOTIONS) })) === "hipswing") other++;
  assert.ok(own > other, `${own} vs ${other}`);
});
