"""'Show me X' requests and everyday body-part words, taken from a real test conversation.
No model: a stub engine answers, and records whether it was called.

    /opt/miniconda3/envs/ct/bin/python tests/test_show_request.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.llm.chat import answer_question  # noqa: E402
from backend.app.llm.engine import clean_transcript  # noqa: E402
from backend.app.report.organ_vocab import find_organ_mentions  # noqa: E402
from backend.app.session.store import SessionStore  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "data" / "sessions" / "amos_0155"


class StubEngine:
    def __init__(self):
        self.calls = 0

    def generate_json(self, prompt, model_cls, max_tokens=320):
        self.calls += 1  # MedGemma-like answer that says the report is silent and names no organ
        return model_cls.model_validate({"answer": "The report does not mention the hips.", "report_evidence": [],
                                         "organs": []}), {"latency_s": 0.0, "attempts": 1}


def keys(text):
    return [k for h in find_organ_mentions(text) for k in (h["organ_keys"] or [])]


def main() -> None:
    assert keys("show me my hips") == ["hip_left", "hip_right"]
    assert keys("my left hip") == ["hip_left"] and keys("right thigh bone") == ["femur_right"]
    assert keys("windpipe and gullet") == ["trachea", "esophagus"]
    assert find_organ_mentions("my womb")[0]["organ_keys"] is None
    assert clean_transcript("ate]. Hi, how are you doing?") == "Hi, how are you doing?"
    assert clean_transcript("<turn|>Show me my hips.<turn|>") == "Show me my hips."
    assert clean_transcript("Is my liver okay (really)?") == "Is my liver okay (really)?"

    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "amos_0155"
        d.mkdir()
        for f in ("report_sentences.json", "organs.json", "report_impression.json"):
            if (SRC / f).exists():
                shutil.copy(SRC / f, d / f)
        store = SessionStore(tmp)
        store.write_json("amos_0155", "chat.json", {"active_region": None, "summary": "", "turns": []})
        eng = StubEngine()

        def ask(q):
            before = eng.calls
            t = answer_question(eng, store, "amos_0155", q)
            print(f"{q!r}\n   model={'yes' if eng.calls > before else 'no '} shown={t['answer']['organs']}\n   {t['answer']['answer']}")
            return t, eng.calls > before

        t, model = ask("and how is my heart and my hips as well and just show me my hips in the scan.")
        assert model and t["answer"]["organs"] == ["hip_left", "hip_right"]
        t, model = ask("Okay, but can you please show me the hips in the scan?")
        assert not model and t["answer"]["organs"] == ["hip_left", "hip_right"] and "not find" in t["answer"]["answer"]
        t, model = ask("Can you please show me my left hip in the scan?")
        assert not model and t["answer"]["organs"] == ["hip_left"]
        t, model = ask("Yes, I know there is this is not in the report, but in the scan in the view you can show me.")
        assert not model and t["answer"]["organs"] == ["hip_left"]  # the part named in the previous question
        t, model = ask("Show me my liver")
        assert not model and t["answer"]["organs"] == ["liver"] and "report mentions it" in t["answer"]["answer"]
        t, model = ask("Can you show me my womb?")
        assert not model and t["answer"]["organs"] == [] and "can't show" in t["answer"]["answer"]
        t, model = ask("Is my liver okay?")  # not a show request: MedGemma as before
        assert model and t["show_request"] is None
    print("show request: OK")


if __name__ == "__main__":
    main()
