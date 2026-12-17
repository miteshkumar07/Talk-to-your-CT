"""Silent or noisy mic recordings are refused before MedGemma hears them; its private notes never
reach the text box. No model is loaded.

    PYTHONPATH=. /opt/miniconda3/envs/ct/bin/python tests/test_vad.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

from backend.app import main  # noqa: E402
from backend.app.llm.engine import clean_transcript  # noqa: E402
from backend.app.voice.speech import wav_bytes  # noqa: E402
from backend.app.voice.vad import has_speech  # noqa: E402

SR = 16000
rng = np.random.default_rng(1)
t = np.arange(SR * 3) / SR
SPEECH = (np.sin(2 * np.pi * 4 * t) > 0) * np.sin(2 * np.pi * 180 * t) * 6000 + rng.normal(0, 200, SR * 3)


def main_test() -> None:
    assert not has_speech(np.zeros(SR * 3), SR)
    assert not has_speech(rng.normal(0, 250, SR * 3), SR)  # room hiss (the user's silent recording)
    assert not has_speech(rng.normal(0, 900, SR * 3), SR)  # loud hiss after auto gain
    assert not has_speech(rng.normal(0, 200, SR * 3) + np.where(np.abs(t - 1.5) < 0.04, 12000, 0), SR)  # a click
    assert has_speech(SPEECH, SR) and has_speech(SPEECH * 0.1, SR)  # also quiet speech

    assert clean_transcript("thought * Audio content: \"and\" * Constraint: only the transcript. \"and\" and") == ""
    assert clean_transcript("<|channel>thought\n* notes<channel|>Is my liver okay?") == "Is my liver okay?"
    assert clean_transcript("I thought about it, is my liver okay?") == "I thought about it, is my liver okay?"

    c = TestClient(main.app)
    loaded = []
    main_engine = __import__("backend.app.llm.engine", fromlist=["get_engine"])
    real = main_engine.get_engine
    main_engine.get_engine = lambda *a, **k: loaded.append(1) or real(*a, **k)
    try:
        for name, s in (("hiss", rng.normal(0, 400, SR * 2)), ("silence", np.zeros(SR * 2))):
            r = c.post("/api/transcribe", files={"audio": ("q.wav", wav_bytes(s / 32768, SR), "audio/wav")})
            assert r.status_code == 422 and "could not hear" in r.json()["detail"], (name, r.status_code, r.text)
    finally:
        main_engine.get_engine = real
    assert not loaded, "MedGemma must not be loaded for a silent recording"
    print("vad: silence, hiss and clicks refused; speech kept; thinking notes dropped. OK")


if __name__ == "__main__":
    main_test()
