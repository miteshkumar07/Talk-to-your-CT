import assert from "node:assert/strict";
import { test } from "node:test";
import { greeting } from "./greeting.ts";

test("greeting follows the time of day", () => {
  assert.equal(greeting(7), "Good morning");
  assert.equal(greeting(12), "Good afternoon");
  assert.equal(greeting(19), "Good evening");
  assert.equal(greeting(23), "Good night");
  assert.equal(greeting(3), "Good night");
  assert.equal(greeting(5), "Good morning");
});
