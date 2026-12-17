"""Read answers aloud with Kokoro-82M (local, via mlx-audio). Notes for mlx-audio 0.6.4:

- `mlx_audio.tts.utils.load(path)` returns the model; `model.generate(text, voice, speed, lang_code)` yields results
  with `.audio` (mx.array, 24 kHz mono); Kokoro needs `misaki[en]` (+ spaCy's en_core_web_sm) for text -> sounds.
- Weights: `prince-canuma/Kokoro-82M` (mlx-audio's Kokoro REPO_ID), loaded from the local cache only.

The voice reads the same checked answer the chat shows: no second model writes anything.
`spoken_text` only changes how units and ids are pronounced.
"""

from __future__ import annotations

import io
import os
import re
import threading
import time
import wave

from backend.app.mlx_thread import on_mlx

TTS_REPO = "prince-canuma/Kokoro-82M"
VOICES = {  # id -> (label, Kokoro lang code: a = American, b = British English)
    "af_heart": ("Heart (warm, US)", "a"),
    "af_bella": ("Bella (bright, US)", "a"),
    "bf_emma": ("Emma (calm, UK)", "b"),
    "af_nicole": ("Nicole (soft, US)", "a"),
}
DEFAULT_VOICE = "af_heart"
SPEED = 0.95  # a little slower than normal: calmer, easier to follow
SAMPLE_RATE = 24000
MAX_CHARS = 1500

_UNITS = {"mm": "millimetres", "cm": "centimetres", "ml": "millilitres", "hu": "Hounsfield units"}
_NUM = r"\d+(?:\.\d+)?"


def spoken_text(text: str) -> str:
    """How a person would read the answer: '6.5mm' -> '6.5 millimetres', '25mm×26mm' -> '25 by 26 millimetres'."""
    t = re.sub(r"\[[A-Z]\d+\]", "", text)  # sentence ids such as [A7]
    t = re.sub(rf"({_NUM})\s*(?:mm|cm)?\s*[x×*]\s*(?=\d)", r"\1 by ", t)  # sizes: '6.4cm × 6.8cm'
    t = re.sub(rf"({_NUM})\s*(mm|cm|ml|hu)\b", lambda m: f"{m.group(1)} {_UNITS[m.group(2).lower()]}", t, flags=re.I)
    t = re.sub(rf"({_NUM})\s*-\s*({_NUM})", r"\1 to \2", t)  # '7-8 millimetres'
    t = re.sub(r"\bS(\d)\b", r"segment \1", t)  # liver segments: 'S8'
    return re.sub(r"\s+", " ", t).strip()


_model = None
_lock = threading.Lock()


def _load():
    global _model
    if _model is None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from huggingface_hub import snapshot_download
        from mlx_audio.tts.utils import load

        _model = load(snapshot_download(TTS_REPO, local_files_only=True), model_type="kokoro")  # folder name is a hash
    return _model


def release_tts() -> bool:
    """Free the voice model (before a scan is processed). The next speak() loads it again (about 1 s)."""
    return on_mlx(_release_tts)


def _release_tts() -> bool:
    global _model
    with _lock:
        if _model is None:
            return False
        import gc

        import mlx.core as mx

        _model = None
        gc.collect()
        mx.clear_cache()
        return True


def speak(text: str, voice: str = DEFAULT_VOICE) -> tuple[bytes, dict]:
    """Answer text -> 16-bit mono WAV bytes (24 kHz) and timing stats. Runs on the MLX thread."""
    return on_mlx(_speak, text, voice)


def _speak(text: str, voice: str) -> tuple[bytes, dict]:
    import mlx.core as mx
    import numpy as np

    if voice not in VOICES:
        voice = DEFAULT_VOICE
    said = spoken_text(text)[:MAX_CHARS]
    with _lock:
        t0 = time.perf_counter()
        model = _load()
        load_s = time.perf_counter() - t0
        parts = [np.array(r.audio, dtype=np.float32) for r in model.generate(said, voice=voice, speed=SPEED, lang_code=VOICES[voice][1])]
        audio = np.concatenate(parts) if parts else np.zeros(1, np.float32)
        stats = {"tts_s": round(time.perf_counter() - t0, 2), "load_s": round(load_s, 2),
                 "audio_s": round(len(audio) / SAMPLE_RATE, 2), "peak_gb": round(mx.get_peak_memory() / 1e9, 2),
                 "voice": voice}
    return wav_bytes(audio, SAMPLE_RATE), stats


def wav_bytes(audio, rate: int) -> bytes:
    import numpy as np

    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


if __name__ == "__main__":
    import sys

    text = " ".join(sys.argv[1:]) or "Your report says there is a small cyst of about 6.5mm in the right kidney."
    print(spoken_text(text))
    data, s = speak(text)
    print(s, len(data), "bytes")
