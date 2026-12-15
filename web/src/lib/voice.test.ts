import test from "node:test";
import assert from "node:assert/strict";
import { Recorder } from "./voice.ts";

// A fake microphone whose permission prompt is answered by calling allow().
function fakeMic() {
  const track = { live: true, stop() { this.live = false; } };
  let allow = () => {};
  let contexts = 0;
  const g = globalThis as Record<string, unknown>;
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: { mediaDevices: { getUserMedia: () => new Promise((r) => (allow = () => r({ getTracks: () => [track] }))) } },
  });
  const node = { connect() {}, disconnect() {}, onaudioprocess: null };
  g.AudioContext = class {
    sampleRate = 48000;
    destination = {};
    constructor() { contexts++; }
    createMediaStreamSource() { return node; }
    createScriptProcessor() { return node; }
    async close() {}
  };
  return { track, allow: () => allow(), contexts: () => contexts };
}

test("cancelled while the browser asks for permission: the microphone goes off and nothing is recorded", async () => {
  const mic = fakeMic();
  const r = new Recorder();
  const started = r.start();
  r.cancel();
  mic.allow();
  assert.equal(await started, false);
  assert.equal(mic.track.live, false);
  assert.equal(mic.contexts(), 0);
  assert.equal(r.active, false);
  assert.equal(r.snapshot(), null);
});

test("normal recording: on after permission, off after stop", async () => {
  const mic = fakeMic();
  const r = new Recorder();
  const started = r.start();
  mic.allow();
  assert.equal(await started, true);
  assert.equal(mic.track.live, true);
  assert.equal(r.active, true);
  await r.stop();
  assert.equal(mic.track.live, false);
  assert.equal(r.active, false);
});
