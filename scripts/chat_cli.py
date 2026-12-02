"""Chat with a session's report in the terminal (MedGemma, text-only).

    python scripts/chat_cli.py                      # pick a session, then type questions
    python scripts/chat_cli.py --session amos_0155
    printf 'Is it cancer?\nShow me the mediastinum.\n' | python scripts/chat_cli.py --session amos_0155

Prints the validated JSON, the quoted evidence sentences, organ keys and the UI action,
and logs latency/tokens per answer into the session's chat.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.llm.chat import answer_question
from backend.app.llm.engine import get_engine
from backend.app.session.store import SessionStore


def pick_session(store: SessionStore) -> str:
    ids = sorted(p.name for p in store.base_dir.iterdir() if (p / "report_sentences.json").exists())
    for n, sid in enumerate(ids, 1):
        print(f"  {n}. {sid}")
    choice = input("Session number or id: ").strip()
    return ids[int(choice) - 1] if choice.isdigit() else choice


def print_turn(turn: dict) -> None:
    print(json.dumps(turn["answer"], indent=2, ensure_ascii=False))
    for q in turn["evidence_quotes"]:
        print(f'  > [{q["id"]}] "{q["text"]}"')
    print(f"  organs: {turn['answer']['organs'] or '-'}   ui_action: {turn['ui_action']['type']}"
          + (f" ({turn['ui_action'].get('reason') or turn['ui_action'].get('organ_key')})" if turn["ui_action"]["type"] != "none" else ""))
    if any(turn["dropped"].values()):
        print(f"  dropped (not in report/scan): {turn['dropped']}")
    if turn["banned_phrases"]:
        print(f"  !! SAFETY: banned phrases used: {turn['banned_phrases']}")
    if not turn["valid_json"]:
        print(f"  !! invalid JSON after retry: {turn['stats'].get('error')}")
    s = turn["stats"]
    print(f"  latency={s['latency_s']}s attempts={s['attempts']} prompt_tok={s['prompt_tokens']} "
          f"gen_tok={s['generation_tokens']} ({s['generation_tps']} tok/s) mlx_peak={s['mlx_peak_gb']}GB "
          f"region={turn['active_region']} changed={turn['region_changed']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session")
    args = ap.parse_args()

    store = SessionStore()
    sid = args.session or pick_session(store)
    if not store.file_path(sid, "report_sentences.json").exists():
        sys.exit(f"session {sid!r} has no report_sentences.json")

    engine = get_engine()
    print(f"[{sid}] {engine.model_id} loaded in {engine.load_s}s. Empty line or Ctrl-D to quit.")
    interactive = sys.stdin.isatty()
    while True:
        try:
            q = input("\nYou: " if interactive else "").strip()
        except EOFError:
            break
        if not q:
            break
        if not interactive:
            print(f"\nYou: {q}")
        print_turn(answer_question(engine, store, sid, q))


if __name__ == "__main__":
    main()
