import { test } from "node:test";
import assert from "node:assert/strict";
import { gameColours } from "./theme.ts";

test("game colours exist for both themes and differ", () => {
  const d = gameColours("dark"), l = gameColours("light");
  assert.deepEqual(Object.keys(d), Object.keys(l));
  assert.notEqual(d.cardBg, l.cardBg);
  assert.equal(gameColours().accent, d.accent); // no document in node: dark
});
