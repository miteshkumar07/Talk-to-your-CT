import { test } from "node:test";
import assert from "node:assert/strict";
import { MIN_CHAT, clampChat } from "./panelWidth.ts";

test("chat width stays between its minimum and leaves room for the viewer", () => {
  assert.equal(clampChat(100, 1440), MIN_CHAT);
  assert.equal(clampChat(600, 1440), 600);
  assert.equal(clampChat(1300, 1440), 1008); // 70% of the window
  assert.equal(clampChat(900, 1000), 580); // window minus 420 px for the viewer
  assert.equal(clampChat(500, 600), MIN_CHAT); // tiny window: never below the minimum
});
