"""Decide per question whether MedGemma should think first (fast, deterministic, no model call).

Thinking costs time, so it is used only where an answer needs more than finding one sentence.
The rules are general question types:

  count      "how many ..." - the model must collect and count findings across sentences
  overview   "most important / serious", "overall", "everything", "summary" - rank or combine many findings
  cause      "why", "cause", "related to" - link findings without adding causes the report does not give
  serious    "cancer", "malignant", "will I die" ... - careful wording matters most (same pattern as chat.SERIOUS_Q)
  multi      two or more different body parts named - several parts must be kept apart
  lay_term   no body part the code knows is named - the model must map everyday words to report terms

Usage: route(question) -> (think: bool, reasons: list[str]). Questions without a rule stay fast (no thinking).
    python -m backend.app.llm.think_router "How many cysts do I have?"
"""

from __future__ import annotations

import re
import sys

from backend.app.report.organ_vocab import CONCEPT_OF, find_organ_mentions

COUNT = re.compile(r"\bhow\s+many\b|\bnumber\s+of\b|\bcount\b", re.I)
OVERVIEW = re.compile(
    r"\b(most|main|biggest|key)\s+(important|serious|worrying|concerning|significant|problem|issue|finding)"
    r"|\boverall\b|\beverything\b|\bsummar(y|ise|ize)\b|\bwhole\s+report\b|\ball\s+(the\s+)?(findings|problems)\b",
    re.I)
CAUSE = re.compile(r"\bwhy\b|\bcaus(e|ed|es|ing)\b|\brelated\s+to\b|\bbecause\b|\blinked\b|\bconnected\b", re.I)
SERIOUS = re.compile(r"\b(cancer|tumou?r|malignan\w*|metasta\w*|serious|dangerous|die|dying|life[- ]threatening)\b", re.I)
SMALL_TALK = re.compile(r"^\s*(hi|hello|hey|thanks?|thank\s+you|ok(ay)?|bye|good\s+(morning|evening))\b[\s!.?]*$", re.I)


def body_parts(text: str) -> set:
    """Distinct body parts named in text ("lungs" is one part, even though it covers five lobe masks)."""
    out = set()
    for h in find_organ_mentions(text):
        term = " ".join(h["term"].lower().split())
        out.add(tuple(sorted(h["organ_keys"])) if h["organ_keys"] else CONCEPT_OF.get(term, term))
    return out


def route(question: str) -> tuple[bool, list[str]]:
    q = question.strip()
    if not q or SMALL_TALK.match(q):
        return False, []
    reasons = []
    if COUNT.search(q):
        reasons.append("count")
    if OVERVIEW.search(q):
        reasons.append("overview")
    if CAUSE.search(q):
        reasons.append("cause")
    if SERIOUS.search(q):
        reasons.append("serious")
    parts = body_parts(q)
    if len(parts) >= 2:
        reasons.append("multi")
    if not parts and not reasons:
        reasons.append("lay_term")
    return bool(reasons), reasons


if __name__ == "__main__":
    for q in sys.argv[1:] or ["Is my liver okay?", "How many cysts do I have?", "Is there water in my belly?"]:
        print(f"{q!r:45} -> {route(q)}")
