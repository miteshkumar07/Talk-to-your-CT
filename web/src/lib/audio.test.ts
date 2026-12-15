import assert from "node:assert/strict";
import { test } from "node:test";
import { encodeWav, level, toPcm16 } from "./audio.ts";

test("48 kHz is resampled to 16 kHz with the same duration", () => {
  const sec = new Float32Array(48000).map((_, i) => Math.sin((2 * Math.PI * 440 * i) / 48000) * 0.5);
  const pcm = toPcm16([sec.subarray(0, 20000), sec.subarray(20000)], 48000);
  assert.equal(pcm.length, 16000);
  assert.ok(Math.max(...pcm) > 15000 && Math.max(...pcm) <= 16384, "amplitude kept (0.5 -> ~16383)");
});

test("samples are clipped to 16 bit", () => {
  const pcm = toPcm16([new Float32Array([2, -2, 0])], 16000);
  assert.deepEqual([...pcm], [32767, -32768, 0]);
});

test("empty recording gives no samples", () => {
  assert.equal(toPcm16([], 48000).length, 0);
});

test("WAV header is a valid 16 kHz mono PCM file", () => {
  const wav = encodeWav(new Int16Array([1, -1, 300]));
  const v = new DataView(wav.buffer);
  const txt = (a: number) => String.fromCharCode(...wav.slice(a, a + 4));
  assert.equal(txt(0), "RIFF");
  assert.equal(txt(8), "WAVE");
  assert.equal(txt(36), "data");
  assert.equal(v.getUint32(24, true), 16000);
  assert.equal(v.getUint16(22, true), 1);
  assert.equal(v.getUint32(40, true), 6);
  assert.equal(v.getInt16(48, true), 300);
  assert.equal(wav.length, 50);
});

test("level is 0 for silence and grows with loudness", () => {
  assert.equal(level(new Float32Array(100)), 0);
  assert.ok(level(new Float32Array(100).fill(0.05)) < level(new Float32Array(100).fill(0.1)));
});
