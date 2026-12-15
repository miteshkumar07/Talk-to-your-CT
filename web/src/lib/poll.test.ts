import test from "node:test";
import assert from "node:assert/strict";
import { followStatus, LostContact, processingSession } from "./poll.ts";

type St = { stage: string; error: string | null };
// plays a list of answers; "x" = the request fails
function server(answers: string[]) {
  let i = 0;
  return async (): Promise<St> => {
    const a = answers[Math.min(i++, answers.length - 1)];
    if (a === "x") throw new Error("HTTP 500");
    return { stage: a, error: a === "error" ? "bad CT" : null };
  };
}
const opts = (seen: string[]) => ({ onStatus: (s: St) => void seen.push(s.stage), alive: () => true, wait: async () => {}, maxFailures: 3 });

test("a few failed checks are retried, and the count starts again after a good one", async () => {
  const seen: string[] = [];
  assert.equal(await followStatus(server(["segment", "x", "x", "report", "x", "x", "ready"]), opts(seen)), true);
  assert.deepEqual(seen, ["segment", "report", "ready"]);
});

test("several failures in a row: contact lost", async () => {
  await assert.rejects(followStatus(server(["segment", "x"]), opts([])), LostContact);
});

test("an error reported by the server fails at once", async () => {
  const seen: string[] = [];
  await assert.rejects(followStatus(server(["error", "ready"]), opts(seen)), (e: Error) => !(e instanceof LostContact) && e.message === "bad CT");
  assert.deepEqual(seen, ["error"]);
});

test("stops when nobody is watching", async () => {
  assert.equal(await followStatus(server(["segment"]), { ...opts([]), alive: () => false }), false);
});

test("which session to follow after a reload", () => {
  const s = [{ id: "a", stage: "ready" }, { id: "b", stage: "segment" }, { id: "c", stage: "findings" }, { id: "d", stage: "error" }];
  assert.equal(processingSession(s, ""), "b");
  assert.equal(processingSession(s, "c"), "c");
  assert.equal(processingSession(s, "a"), "b");
  assert.equal(processingSession([s[0], s[3], { id: "e", stage: "partial" }], "e"), null);
});
