"""Is there speech in a recording? A small energy check, no model.

On silence or room noise MedGemma makes up text (for example "ate]." or its own notes), so such
recordings are refused before it hears them.
Speech = 30 ms frames clearly louder than the recording's own background (its quietest frames)
and than a fixed minimum; a recording needs about 0.3 s of them. A click or a cough is too short.

    /opt/miniconda3/envs/ct/bin/python -m backend.app.voice.vad
"""

from __future__ import annotations

import numpy as np

FRAME_S = 0.03
MIN_RMS = 350  # 16-bit samples; quieter frames are never speech
OVER_FLOOR = 3.0  # speech frames are this many times louder than the background
MIN_SPEECH_S = 0.3


def speech_seconds(samples: np.ndarray, rate: int) -> float:
    """Seconds of speech-loud frames in 16-bit mono samples."""
    n = int(rate * FRAME_S)
    x = np.asarray(samples, dtype=np.float64)
    frames = x[: len(x) // n * n].reshape(-1, n) if len(x) >= n else x.reshape(1, -1)
    rms = np.sqrt((frames**2).mean(axis=1))
    floor = np.percentile(rms, 20)
    threshold = max(MIN_RMS, min(OVER_FLOOR * floor, 3 * MIN_RMS))
    return float((rms > threshold).sum() * FRAME_S)


def has_speech(samples: np.ndarray, rate: int) -> bool:
    return speech_seconds(samples, rate) >= MIN_SPEECH_S


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    sr = 16000
    t = np.arange(sr * 3) / sr
    syllables = (np.sin(2 * np.pi * 4 * t) > 0) * np.sin(2 * np.pi * 180 * t) * 6000  # voiced bursts
    cases = {
        "silence": np.zeros(sr * 3),
        "room hiss": rng.normal(0, 250, sr * 3),
        "loud hiss": rng.normal(0, 900, sr * 3),
        "hiss + click": rng.normal(0, 200, sr * 3) + np.where(np.abs(t - 1.5) < 0.04, 12000, 0),
        "speech": syllables + rng.normal(0, 200, sr * 3),
    }
    for name, s in cases.items():
        print(f"{name:14} speech={speech_seconds(s, sr):.2f}s -> {'speech' if has_speech(s, sr) else 'refused'}")
