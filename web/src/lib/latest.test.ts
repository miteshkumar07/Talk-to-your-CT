import test from "node:test";
import assert from "node:assert/strict";
import { latestOnly } from "./latest.ts";

const tick = () => new Promise((r) => setTimeout(r, 5));

test("one job at a time, only the newest is shown", async () => {
  const started: string[] = [];
  const shown: string[] = [];
  let running = 0;
  let most = 0;
  const open = latestOnly<string, string>(async (id, signal) => {
    started.push(id);
    most = Math.max(most, ++running);
    await tick();
    running--;
    if (!signal.aborted) shown.push(id);
    return id;
  });
  const a = open.request("a");
  await Promise.resolve();
  await Promise.resolve(); // a is running now
  const results = await Promise.all([a, open.request("b"), open.request("c")]);
  assert.deepEqual(started, ["a", "c"]); // b was replaced while it waited
  assert.deepEqual(shown, ["c"]);
  assert.deepEqual(results, [null, null, "c"]);
  assert.equal(most, 1);
});

test("a failed job does not block the next one, and cancel drops the running one", async () => {
  const open = latestOnly<string, string>(async (id) => {
    await tick();
    if (id === "bad") throw new Error("broken");
    return id;
  });
  await assert.rejects(open.request("bad"), /broken/);
  assert.equal(await open.request("good"), "good");
  const dropped = open.request("x");
  open.cancel();
  assert.equal(await dropped, null);
});
