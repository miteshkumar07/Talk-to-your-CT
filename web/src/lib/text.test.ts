import test from "node:test";
import assert from "node:assert/strict";
import { chatErrorText, HttpError, MAX_QUESTION, questionProblem, scanFromHash } from "./text.ts";

test("scan id from the address, also a malformed one", () => {
  assert.equal(scanFromHash("#amos_0144"), "amos_0144");
  assert.equal(scanFromHash("#a%20b"), "a b");
  assert.equal(scanFromHash(""), "");
  assert.equal(scanFromHash("#%E0%A4%A"), "");
  assert.equal(scanFromHash("#100%"), "");
});

test("questions over the limit get a friendly message", () => {
  assert.equal(questionProblem("Is my liver ok?"), null);
  assert.equal(questionProblem("a".repeat(MAX_QUESTION) + "  "), null);
  assert.match(questionProblem("a".repeat(MAX_QUESTION + 1))!, /too long \(1001 characters\)/);
});

test("the server's own explanation is shown, never [object Object]", () => {
  assert.equal(chatErrorText(new HttpError(409, { detail: "A scan is being processed." })), "A scan is being processed.");
  assert.equal(new HttpError(422, { detail: [{ msg: "too long" }] }).message, "HTTP 422");
  assert.match(chatErrorText(new HttpError(500, null)), /HTTP 500.*try again/);
  assert.match(chatErrorText(new TypeError("Failed to fetch")), /Failed to fetch/);
});
