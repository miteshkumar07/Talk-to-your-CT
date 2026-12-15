// Run: npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import { newGame, step, playerInput, laneAt, laneCentre, IDLE_TO_DEMO, ORGANS, REGIONS } from "./game.ts";

// small seeded random, so runs repeat exactly
function seeded(seed = 7) {
  return () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
}

test("every organ belongs to one of the three bins", () => {
  for (const o of ORGANS) assert.ok(REGIONS.includes(o.region), o.name);
});

test("lanes split the field in three", () => {
  const s = { w: 300 };
  assert.equal(laneAt(s, 10), 0);
  assert.equal(laneAt(s, 150), 1);
  assert.equal(laneAt(s, 299), 2);
  assert.equal(laneAt(s, laneCentre(s, 2)), 2);
});

test("the demo sorts every organ into the right region", () => {
  const rand = seeded();
  const g = newGame(600, 400, rand);
  let hits = 0, misses = 0;
  for (let i = 0; i < 60 * 120 && hits + misses < 40; i++) {
    const r = step(g, 1 / 60, rand);
    if (r === "hit") hits++;
    if (r === "miss") misses++;
  }
  assert.equal(misses, 0);
  assert.equal(hits, 40);
  assert.equal(g.score, 40);
});

test("a click hands control to the player; idle hands it back", () => {
  const g = newGame(600, 400, seeded());
  g.score = 9;
  playerInput(g, 100);
  assert.equal(g.mode, "player");
  assert.equal(g.score, 0);
  for (let i = 0; i < (IDLE_TO_DEMO + 1) * 60; i++) step(g, 1 / 60, seeded(i + 1));
  assert.equal(g.mode, "demo");
});

test("a wrong bin resets the streak", () => {
  const g = newGame(600, 400, seeded());
  g.piece.organ = ORGANS.find((o) => o.region === "Pelvis")!;
  playerInput(g, 5); // steer to the Chest bin
  let r = null;
  for (let i = 0; i < 600 && !r; i++) r = step(g, 1 / 60);
  assert.equal(r, "miss");
  assert.equal(g.streak, 0);
});
