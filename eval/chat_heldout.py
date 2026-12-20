"""Run the held-out chat questions (eval/chat_heldout_questions.json) as real conversations and check what code can check.

The questions were written by someone who had not seen the chat code, before any change was tried on them.
Automatic: organs shown, marked spots shown, cited sentences. The wording (must_say / must_not_say) needs a reader.

    PYTHONPATH=. python eval/chat_heldout.py run OUT.json      (env ct; loads MedGemma, close the app first)
    PYTHONPATH=. python eval/chat_heldout.py score OUT.json [OTHER.json]
To run older code on the same questions: PYTHONPATH=<old checkout> python eval/chat_heldout.py run OLD.json
QUESTIONS=chat_heldout_questions_2.json uses the second set (24 questions, written after the first round of fixes).
Works on copies of the sessions; data/sessions is not changed.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "eval" / os.environ.get("QUESTIONS", "chat_heldout_questions.json")
FILES = ("report_sentences.json", "report_impression.json", "organs.json", "findings.json")


def run(out: Path) -> None:
    from backend.app.llm import chat
    from backend.app.llm.engine import get_engine
    from backend.app.session.store import SessionStore

    print("code:", chat.__file__)
    qs = json.loads(QUESTIONS.read_text())
    engine, res = get_engine(), {}
    with tempfile.TemporaryDirectory() as tmp:
        store = SessionStore(tmp)
        for conv in dict.fromkeys((q["session"], q["conv"]) for q in qs):
            sid = conv[0]
            d = Path(tmp) / sid
            d.mkdir(exist_ok=True)
            for f in FILES:
                if (ROOT / "data/sessions" / sid / f).exists():
                    shutil.copy(ROOT / "data/sessions" / sid / f, d / f)
            store.write_json(sid, "chat.json", {"active_region": None, "summary": "", "turns": []})
            for q in sorted((q for q in qs if (q["session"], q["conv"]) == conv), key=lambda q: q["turn"]):
                t = chat.answer_question(engine, store, sid, q["question"], selected_region=q["selected_region"])
                res[q["id"]] = {"answer": t["answer"]["answer"], "evidence": t["answer"]["report_evidence"], "ui": t["ui_action"],
                                "valid_json": t["valid_json"], "latency_s": t["stats"].get("latency_s"),
                                "model_call": t["stats"].get("model_call", True), "banned": t["banned_phrases"]}
                print(q["id"], res[q["id"]]["latency_s"], flush=True)
    out.write_text(json.dumps(res, indent=1))


def viewer_ok(q: dict, r: dict, spots: set[int]) -> bool:
    v, ui = q["expect"]["viewer"], r["ui"]
    keys = set(ui.get("organ_keys") or []) if ui["type"] == "focus_organ" else set()
    if v["mode"] in ("none", "unchanged_or_none"):
        return not keys
    if v["mode"] == "any" and not keys:
        return True
    if v["mode"] == "organs" and not keys or v["organs"] and not keys <= set(v["organs"]):
        return False
    items = ui.get("finding_items")
    shown = spots if items is None else spots & set(items)
    return not (shown - set(v["findings"] or []))


def score(files: list[str]) -> None:
    qs = {q["id"]: q for q in json.loads(QUESTIONS.read_text())}
    for f in files:
        res = json.loads(Path(f).read_text())
        bad, cited, right, wanted, hit = [], 0, 0, 0, 0
        for i, q in qs.items():
            r = res[i]
            fj = ROOT / "data/sessions" / q["session"] / "findings.json"
            items = json.loads(fj.read_text())["items"] if fj.exists() else []
            here = set(r["ui"].get("organ_keys") or [])
            spots = {n for n, it in enumerate(items) if it.get("label") and set(it["organs"]) & here}
            if not viewer_ok(q, r, spots):
                bad.append(i)
            good = set(q["expect"]["evidence_ids"])
            cited, right = cited + len(r["evidence"]), right + len(set(r["evidence"]) & good)
            wanted, hit = wanted + bool(good), hit + bool(good & set(r["evidence"]))
        lat = sorted(r["latency_s"] for r in res.values())
        print(f"{Path(f).name}: viewer right {len(qs) - len(bad)}/{len(qs)} (wrong: {' '.join(bad)})\n"
              f"   cited sentences that support the answer {right}/{cited} = {right / max(cited, 1):.0%}; at least one right source {hit}/{wanted}\n"
              f"   median {lat[len(lat) // 2]} s; without model {sum(not r['model_call'] for r in res.values())}; banned words in {sum(bool(r['banned']) for r in res.values())}")


if __name__ == "__main__":
    run(Path(sys.argv[2])) if sys.argv[1] == "run" else score(sys.argv[2:])
