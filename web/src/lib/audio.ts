// Pure audio helpers for push-to-talk (no browser APIs, so they run in node tests).
// The browser records at its own rate (often 48 kHz); MedGemma's audio encoder wants 16 kHz mono.

export const TARGET_RATE = 16000;

/** Join recorded chunks and resample to 16 kHz with linear interpolation; returns 16-bit samples. */
export function toPcm16(chunks: Float32Array[], inRate: number, outRate = TARGET_RATE): Int16Array {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const src = new Float32Array(total);
  let o = 0;
  for (const c of chunks) {
    src.set(c, o);
    o += c.length;
  }
  if (total === 0) return new Int16Array(0);
  const n = Math.max(1, Math.round((total * outRate) / inRate));
  const out = new Int16Array(n);
  const step = n > 1 ? (total - 1) / (n - 1) : 0;
  for (let i = 0; i < n; i++) {
    const x = i * step;
    const j = Math.floor(x);
    const f = x - j;
    const v = src[j] * (1 - f) + (src[Math.min(j + 1, total - 1)] ?? 0) * f;
    out[i] = Math.max(-32768, Math.min(32767, Math.round(v * 32767)));
  }
  return out;
}

/** 16-bit mono PCM -> WAV file bytes (44-byte RIFF header). */
export function encodeWav(pcm: Int16Array, rate = TARGET_RATE): Uint8Array<ArrayBuffer> {
  const buf = new ArrayBuffer(44 + pcm.length * 2);
  const v = new DataView(buf);
  const str = (at: number, s: string) => [...s].forEach((ch, i) => v.setUint8(at + i, ch.charCodeAt(0)));
  str(0, "RIFF");
  v.setUint32(4, 36 + pcm.length * 2, true);
  str(8, "WAVE");
  str(12, "fmt ");
  v.setUint32(16, 16, true); // fmt chunk size
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); // byte rate
  v.setUint16(32, 2, true); // block align
  v.setUint16(34, 16, true); // bits per sample
  str(36, "data");
  v.setUint32(40, pcm.length * 2, true);
  pcm.forEach((s, i) => v.setInt16(44 + i * 2, s, true));
  return new Uint8Array(buf);
}

/** Loudness 0..1 of one chunk (root mean square, scaled), for the "listening" meter. */
export function level(chunk: Float32Array): number {
  if (!chunk.length) return 0;
  let s = 0;
  for (const x of chunk) s += x * x;
  return Math.min(1, Math.sqrt(s / chunk.length) * 6);
}
