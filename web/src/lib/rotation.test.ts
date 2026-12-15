import { test } from "node:test";
import assert from "node:assert/strict";
import { rotateProgress, shouldRotate } from "./rotation.ts";

test("switches after 30 s of autoplay", () => {
  assert.equal(shouldRotate(29_000, 0, -Infinity), false);
  assert.equal(shouldRotate(30_000, 0, -Infinity), true);
});

test("waits while the user is playing, then switches 10 s after the last input", () => {
  assert.equal(shouldRotate(35_000, 0, 30_000), false);
  assert.equal(shouldRotate(40_000, 0, 30_000), true);
});

test("progress runs from 0 to 1", () => {
  assert.equal(rotateProgress(0, 0), 0);
  assert.equal(rotateProgress(15_000, 0), 0.5);
  assert.equal(rotateProgress(99_000, 0), 1);
});
