// Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { newNinja, stepNinja, pointerDown, pointerMove, pointerUp, segDist, IDLE_TO_DEMO, type NinjaState } from "./ninja.ts";
import { ORGANS } from "./game.ts";

function seeded(seed = 11) {
  return () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
}

test("segment distance", () => {
  assert.equal(segDist(0, 0, 10, 0, 5, 3), 3);
  assert.equal(segDist(0, 0, 10, 0, 13, 4), 5); // past the end: distance to the end point
});

test("the demo scans organs, shows facts and avoids the noise clouds", () => {
  const rand = seeded();
  const s = newNinja(800, 600);
  let clouds = 0, facts = 0;
  for (let i = 0; i < 60 * 60; i++) {
    stepNinja(s, 1 / 60, rand);
    clouds += s.popups.filter((p) => !p.good && p.t === 0).length;
    facts = Math.max(facts, s.facts.length);
  }
  assert.ok(s.score >= 20, `scanned ${s.score} in a minute`);
  assert.equal(clouds, 0);
  assert.ok(facts >= 1);
});

function place(s: NinjaState, organ: boolean) {
  s.things = [{ id: 99, organ: organ ? ORGANS[0] : null, x: 400, y: 300, vx: 0, vy: 0, rot: 0, vr: 0, r: 30, scanned: -1 }];
  s.spawnIn = 99;
}

test("a swipe through an organ scans it and shows its fact", () => {
  const s = newNinja(800, 600);
  pointerDown(s, 300, 300);
  place(s, true);
  stepNinja(s, 0.01);
  pointerMove(s, 500, 300);
  pointerUp(s);
  assert.equal(s.mode, "player");
  assert.equal(s.score, 1);
  assert.equal(s.facts[0].organ.name, ORGANS[0].name);
});

test("a noise cloud only resets the combo", () => {
  const s = newNinja(800, 600);
  pointerDown(s, 300, 300);
  s.score = 5;
  s.streak = 4;
  place(s, false);
  stepNinja(s, 0.01);
  pointerMove(s, 500, 300);
  assert.equal(s.score, 5);
  assert.equal(s.streak, 0);
});

test("idle hands control back to the demo", () => {
  const s = newNinja(800, 600);
  pointerDown(s, 10, 10);
  pointerUp(s);
  for (let i = 0; i < (IDLE_TO_DEMO + 1) * 60; i++) stepNinja(s, 1 / 60, seeded(i + 2));
  assert.equal(s.mode, "demo");
});
