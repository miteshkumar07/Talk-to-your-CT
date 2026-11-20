"""Split radiology report text into section-tagged sentences with stable IDs.

Output format (PLAN.md section 5):
  [{"id": "C1", "section": "chest", "text": "..."},
   {"id": "A1", "section": "abdomen", "text": "..."},
   {"id": "P1", "section": "pelvis", "text": "..."}]
"""

from __future__ import annotations

import re

SECTION_HEADER_RE = re.compile(
    r"^\s*(?:#+\s*)?(chest|thorax|abdomen|abdominal|pelvis|pelvic)\s*(?:findings?)?\s*[:\-]?\s*(.*)$",
    re.IGNORECASE,
)

SECTION_CANON = {
    "chest": ("chest", "C"),
    "thorax": ("chest", "C"),
    "abdomen": ("abdomen", "A"),
    "abdominal": ("abdomen", "A"),
    "pelvis": ("pelvis", "P"),
    "pelvic": ("pelvis", "P"),
    "general": ("general", "G"),
}

# Common medical abbreviations that should not trigger sentence breaks.
ABBREV_RE = re.compile(
    r"\b(Dr|Mr|Mrs|Ms|Prof|No|vs|approx|ca|cf|e\.g|i\.e|fig|st|lt|rt)\.$",
    re.IGNORECASE,
)


def _split_block_into_sentences(text: str) -> list[str]:
    """Split a paragraph into sentences without breaking decimals (6.5 mm) or abbreviations."""
    flat = re.sub(r"\s+", " ", text).strip()
    if not flat:
        return []

    sentences: list[str] = []
    start = 0
    # Match sentence-ending punctuation followed by whitespace and a non-digit/uppercase/quote start
    for m in re.finditer(r"([.!?])(?=\s+(?:[A-Z\"'(\[]|\d+\s+[A-Za-z]))", flat):
        end = m.end()
        candidate = flat[start:end].strip()
        if ABBREV_RE.search(candidate):
            continue
        # Guard against decimal like "6. 5" or single-letter initials like "A."
        if m.group(1) == "." and re.search(r"\b[A-Z]\.$", candidate):
            continue
        if candidate:
            sentences.append(candidate)
        start = end

    tail = flat[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def split_report_sentences(report_text: str) -> list[dict[str, str]]:
    """Parse raw report text into section-aware sentences with stable IDs (C1, A1, P1, G1...)."""
    section_buffers: list[tuple[str, str, list[str]]] = []
    current_sec, current_prefix = "general", "G"
    current_lines: list[str] = []

    def _flush() -> None:
        nonlocal current_lines
        block = " ".join(line.strip() for line in current_lines if line.strip()).strip()
        if block:
            section_buffers.append((current_sec, current_prefix, [block]))
        current_lines = []

    for raw_line in report_text.splitlines():
        line = raw_line.strip()
        if not line:
            _flush()
            continue

        m = SECTION_HEADER_RE.match(line)
        # Treat as section header if it's a standalone label ("ABDOMEN:") or starts with "Abdomen: ..."
        is_header = bool(m) and (
            line.endswith(":")
            or ":" in line[:22]
            or len(line.split()) <= 2
        )
        if is_header and m:
            _flush()
            key = m.group(1).lower()
            current_sec, current_prefix = SECTION_CANON[key]
            rest = m.group(2).strip()
            if rest:
                current_lines.append(rest)
        else:
            current_lines.append(line)

    _flush()

    counters: dict[str, int] = {}
    out: list[dict[str, str]] = []
    for sec, prefix, blocks in section_buffers:
        for block in blocks:
            for sent in _split_block_into_sentences(block):
                counters[prefix] = counters.get(prefix, 0) + 1
                out.append(
                    {
                        "id": f"{prefix}{counters[prefix]}",
                        "section": sec,
                        "text": sent,
                    }
                )
    return out
