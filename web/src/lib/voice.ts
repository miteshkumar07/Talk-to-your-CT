// Browser side of the voice feature. Everything goes to the local server only:
// recordings to /api/transcribe (MedGemma 2 hears them), answers to /api/speak (Kokoro voice).
// No browser speech services are used (Chrome's would send audio to a cloud server).

import { encodeWav, level, toPcm16 } from "./audio.ts";

/** Push-to-talk microphone recorder; gives a 16 kHz mono WAV. */
export class Recorder {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: ScriptProcessorNode | null = null;
  private chunks: Float32Array[] = [];
  private stopped = false; // stop() or cancel() was called, perhaps while the browser still asks for permission
  onLevel: (x: number) => void = () => {};

  get active() {
    return this.ctx !== null;
  }

  /** True once it records. False if it was stopped meanwhile: then the microphone is off again. One use per Recorder. */
  async start(): Promise<boolean> {
    // echo cancellation: the mic should not pick up the voice reading an answer
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    if (this.stopped) {
      stream.getTracks().forEach((t) => t.stop());
      return false;
    }
    this.stream = stream;
    try {
      this.listen(stream);
    } catch (e) {
      this.cancel(); // never leave the microphone on
      throw e;
    }
    return true;
  }

  private listen(stream: MediaStream) {
    this.ctx = new AudioContext();
    const src = this.ctx.createMediaStreamSource(stream);
    // ScriptProcessorNode is old but simple and supported everywhere; one small buffer per callback.
    this.node = this.ctx.createScriptProcessor(4096, 1, 1);
    this.node.onaudioprocess = (e) => {
      const data = new Float32Array(e.inputBuffer.getChannelData(0));
      this.chunks.push(data);
      this.onLevel(level(data));
    };
    src.connect(this.node);
    this.node.connect(this.ctx.destination); // needed for the callback to run; the output is silent
  }

  /** The recording so far as a WAV, without stopping (for live transcription). */
  snapshot(): { wav: Blob; seconds: number } | null {
    if (!this.ctx || !this.chunks.length) return null;
    const pcm = toPcm16(this.chunks, this.ctx.sampleRate);
    return { wav: new Blob([encodeWav(pcm)], { type: "audio/wav" }), seconds: pcm.length / 16000 };
  }

  /** Stops the microphone and returns the WAV and its length in seconds. */
  async stop(): Promise<{ wav: Blob; seconds: number }> {
    this.stopped = true;
    const rate = this.ctx?.sampleRate ?? 48000;
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close().catch(() => {});
    this.ctx = null;
    this.node = null;
    this.stream = null;
    const pcm = toPcm16(this.chunks, rate);
    this.chunks = [];
    return { wav: new Blob([encodeWav(pcm)], { type: "audio/wav" }), seconds: pcm.length / 16000 };
  }

  cancel() {
    void this.stop();
  }
}

type Listener = (key: string | null) => void;

/** Plays one answer at a time with the local Kokoro voice. `key` tells the UI which message is speaking. */
class Speaker {
  private audio: HTMLAudioElement | null = null;
  private url: string | null = null;
  private ticket = 0;
  private listeners = new Set<Listener>();
  current: string | null = null;

  subscribe(fn: Listener) {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  }

  private set(key: string | null) {
    this.current = key;
    this.listeners.forEach((fn) => fn(key));
  }

  async speak(key: string, text: string, voice?: string) {
    this.stop();
    const ticket = ++this.ticket;
    this.set(key); // show "speaking" while the voice is made (about 0.2-1 s)
    try {
      const r = await fetch("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, voice }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const blob = await r.blob();
      if (ticket !== this.ticket) return; // stopped or replaced meanwhile
      this.url = URL.createObjectURL(blob);
      this.audio = new Audio(this.url);
      this.audio.onended = () => ticket === this.ticket && this.stop();
      await this.audio.play();
    } catch {
      if (ticket === this.ticket) this.stop();
    }
  }

  stop() {
    this.ticket++;
    this.audio?.pause();
    this.audio = null;
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = null;
    if (this.current !== null) this.set(null);
  }
}

export const speaker = new Speaker();
