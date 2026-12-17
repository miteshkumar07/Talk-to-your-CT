"""Voice: spoken-text rules (fast) and a real round trip through both endpoints (loads Kokoro and MedGemma).

    PYTHONPATH=. python tests/test_voice.py          # rules + round trip
    PYTHONPATH=. python tests/test_voice.py --fast   # rules only
"""

import io
import re
import sys
import time
import wave

from backend.app.voice.speech import spoken_text


def test_spoken_text():
    assert spoken_text("a cyst of about 6.5mm") == "a cyst of about 6.5 millimetres"
    assert spoken_text("measures about 25mm×26mm") == "measures about 25 by 26 millimetres"
    assert spoken_text("6.4cm × 6.8cm × 6.5cm") == "6.4 by 6.8 by 6.5 centimetres"
    assert spoken_text("about 7-8mm in diameter") == "about 7 to 8 millimetres in diameter"
    assert spoken_text("a CT value of 23 Hu") == "a CT value of 23 Hounsfield units"
    assert spoken_text("in the upper right lobe (S8).") == "in the upper right lobe (segment 8)."
    assert "[" not in spoken_text("Your report says [A7] there is a cyst.")
    print("PASSED spoken_text")


def _resample_16k(wav: bytes) -> bytes:
    import numpy as np

    from backend.app.voice.speech import wav_bytes

    with wave.open(io.BytesIO(wav)) as w:
        rate, pcm = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32767
    n = int(len(pcm) * 16000 / rate)
    return wav_bytes(np.interp(np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm), 16000)


def _words(t: str) -> list[str]:
    return re.findall(r"[a-z]+", t.lower())


def test_round_trip():
    """Kokoro says a question, MedGemma hears it: the endpoints work and the words come back."""
    from fastapi.testclient import TestClient

    from backend.app.main import app

    c = TestClient(app)
    assert c.get("/api/voices").json()["default"] == "af_heart"
    for q in ["How big is the cyst in my right kidney?",
              "Is there fluid around my lungs?",
              "What does the bladder diverticulum mean?"]:
        t0 = time.perf_counter()
        r = c.post("/api/speak", json={"text": q})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav", r.text
        speak_s = time.perf_counter() - t0
        r2 = c.post("/api/transcribe", files={"audio": ("q.wav", _resample_16k(r.content), "audio/wav")})
        assert r2.status_code == 200, r2.text
        heard = r2.json()["text"]
        want, got = _words(q), set(_words(heard))
        hit = sum(w in got for w in want) / len(want)
        print(f"  said {q!r} -> heard {heard!r} ({hit:.0%} words; speak {speak_s:.1f} s, hear {r2.json()['stats']['stt_s']} s)")
        assert hit >= 0.8, (q, heard)
    bad = c.post("/api/transcribe", files={"audio": ("x.wav", b"not audio", "audio/wav")})
    assert bad.status_code == 400
    from backend.app.voice.speech import wav_bytes
    import numpy as np
    quiet = c.post("/api/transcribe", files={"audio": ("q.wav", wav_bytes(np.zeros(32000), 16000), "audio/wav")})
    assert quiet.status_code == 422 and "hear" in quiet.json()["detail"], quiet.text
    print("PASSED voice round trip")


if __name__ == "__main__":
    test_spoken_text()
    if "--fast" not in sys.argv:
        test_round_trip()
