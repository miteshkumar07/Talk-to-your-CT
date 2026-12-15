"""Checked plain-language definitions (glossary.json), so a small model does not have to define medical terms itself.

Each entry: key, kind (finding | organ | anatomy | scan_word), patterns (regex parts), text ("In general ..."), source_url.
Order matters: "tumor thrombus" stands before "thrombus" and "tumor", and a longer match wins over one inside it.

    PYTHONPATH=. python -m backend.app.report.glossary "what is a tumor thrombus?"
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from backend.app.report.negation import without_negated

ENTRIES: list[dict] = json.loads((Path(__file__).parent / "glossary.json").read_text(encoding="utf-8"))
for _e in ENTRIES:
    _e["rx"] = re.compile(r"\b(?:" + "|".join(_e["patterns"]) + r")\b", re.I)


def find_terms(text: str) -> list[dict]:
    """Glossary entries named in the text, in text order, each with "span". A match inside an earlier entry's match is skipped."""
    taken: list[tuple[int, int]] = []
    out = []
    for e in ENTRIES:
        for m in e["rx"].finditer(text):
            if any(m.start() < b and a < m.end() for a, b in taken):
                continue
            taken.append(m.span())
            if not any(o["key"] == e["key"] for o in out):
                out.append({**e, "span": m.span()})
    return sorted(out, key=lambda e: e["span"])


def in_report(entry: dict, sentences: list[dict]) -> tuple[list[dict], list[dict]]:
    """(sentences that report the term, sentences that only rule it out)."""
    named = [s for s in sentences if entry["rx"].search(s["text"])]  # "effusion" also finds "pleural effusion"
    seen = [s for s in named if entry["rx"].search(without_negated(s["text"]))]
    return seen, [s for s in named if s not in seen]


if __name__ == "__main__":
    for t in find_terms(" ".join(sys.argv[1:])):
        print(f"{t['key']} ({t['kind']}): {t['text']}  [{t['source_url']}]")
