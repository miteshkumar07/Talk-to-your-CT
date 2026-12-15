"""Split radiology report text into section-tagged sentences with stable IDs.

Output format:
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

# Reports without chest/abdomen/pelvis headings (many hospitals): the body region comes from the sentence's own words.
REGION_WORDS = {
    "chest": r"lungs?\b|pulmon|lingul|pleura|bronch|trache|hemithora|thora|chest|mediastin|pericard|heart|cardi|coronar|hilar|hilum|hilus"
             r"|esophag|axilla|breast|sternum|ribs?\b|emphysem|pneumo|atelecta|aortic arch|ascending aorta",
    "abdomen": r"abdom|liver|hepat|spleen|splenic|gall ?bladder|biliary|bile|cholecyst|pancrea|kidney|renal|adrenal|surrenal|stomach|gastr"
               r"|duoden|bowel|colon|intestin|periton|mesent|ascites|ureter",
    "pelvis": r"pelvi[cs]|urinary bladder|(?<!gall)(?<!gall )bladder|prostat|uter(?:us|ine)|ovar|adnex|rect(?:um|al)|seminal|iliac",
}
REGION_RE = re.compile("|".join(rf"(?P<{k}>\b(?:{v}))" for k, v in REGION_WORDS.items()), re.I)
LOBE = re.compile(r"\b(?:upper|middle|lower)\s+lobes?\b", re.I)
FINDINGS_HEADER = re.compile(r"^\s*(?:#+\s*)?(?:findings?|report|results?)\s*:\s*(.*)$", re.I)
# parts of a report that describe no finding: skipped up to the next empty line or heading
OTHER_HEADER = re.compile(r"^\s*(?:#+\s*)?(?:clinical (?:information|history|indication|question|data)|indications?|history|reason for (?:exam\w*|study)"
                          r"|technique|comparison|procedure|protocol|contrast|exam(?:ination)?(?: type)?)\s*:\s*(.*)$", re.I)
LABEL_LINE = re.compile(r"^[A-Za-z][^.:;]{1,45}:$")  # "Lungs/Airways/Pleura:" alone on a line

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


KEEPS_HYPHEN = re.compile(r"\b(?:low|high|non|well|ill|post|pre|ground|follow|soft|semi|sub|cord|strip|wedge|band|space|contrast|half|long|short|thin|thick|tree|in|mass|fluid|air|gas)-$", re.I)


def join_wrapped(first: str, second: str) -> str:
    """Undo a line break: "nod-" + "ule" = "nodule", "low-" + "density" = "low-density"."""
    if re.search(r"[a-z]-$", first) and re.match(r"[a-z]", second):
        return first + second if KEEPS_HYPHEN.search(first) else first[:-1] + second
    return f"{first} {second}"


def region_of(text: str) -> str | None:
    """Body region a sentence talks about (the first one named), or None. "right lower lobe" alone means the lung."""
    m = REGION_RE.search(text)
    if m and not (m.lastgroup == "pelvis" and re.search(r"renal pelvis", text, re.I)):
        return m.lastgroup
    if m:
        return "abdomen"
    return "chest" if LOBE.search(text) else None


def split_report_sentences(report_text: str) -> list[dict[str, str]]:
    """Parse raw report text into section-aware sentences with stable IDs (C1, A1, P1, G1...).

    Sentences under no chest/abdomen/pelvis heading keep G ids; their section is read from their words, else it is
    the section of the sentence before ("The mass is lobulated."), else "general"."""
    return _split(report_text, skip_other=True) or _split(report_text, skip_other=False)


def _split(report_text: str, skip_other: bool) -> list[dict[str, str]]:
    section_buffers: list[tuple[str, str, list[str]]] = []
    current_sec, current_prefix = "general", "G"
    current_lines: list[str] = []
    skipping = False

    def _flush() -> None:
        nonlocal current_lines
        block = ""
        for line in current_lines:
            block = join_wrapped(block, line.strip()) if block else line.strip()
        if block:
            section_buffers.append((current_sec, current_prefix, [block]))
        current_lines = []

    for raw_line in report_text.splitlines():
        line = raw_line.strip()
        if not line:
            _flush()
            skipping = False
            continue

        if skip_other and OTHER_HEADER.match(line):
            _flush()
            skipping = True
            continue
        if f := FINDINGS_HEADER.match(line):
            _flush()
            skipping = False
            line = f.group(1).strip()
            if not line:
                continue
        m = SECTION_HEADER_RE.match(line)
        # Treat as section header if it's a standalone label ("ABDOMEN:") or starts with "Abdomen: ..."
        is_header = bool(m) and (
            line.endswith(":")
            or ":" in line[:22]
            # "CHEST" alone; "abdominal aorta." or "pelvic" after an unfinished line is wrapped text
            or (not m.group(2).strip() and line[0].isupper() and (not current_lines or current_lines[-1].rstrip().endswith((".", ":", "!", "?"))))
        )
        if is_header and m:
            _flush()
            skipping = False
            key = m.group(1).lower()
            current_sec, current_prefix = SECTION_CANON[key]
            rest = m.group(2).strip()
            if rest:
                current_lines.append(rest)
        elif skipping:
            continue
        elif current_sec == "general" and LABEL_LINE.match(line):
            _flush()
            section_buffers.append(("label", "", [line]))
        else:
            if re.match(r"[-*\u2022\u2013]\s+\S|\d{1,2}[.)]\s+[A-Z]", line):  # each list item is its own sentence, also without a full stop
                _flush()
                line = re.sub(r"^(?:[-*\u2022\u2013]|\d{1,2}[.)])\s+", "", line)
            current_lines.append(line)

    _flush()

    counters: dict[str, int] = {}
    out: list[dict[str, str]] = []
    last = "general"
    for sec, prefix, blocks in section_buffers:
        if sec == "label":
            last = region_of(blocks[0]) or last
            continue
        for block in blocks:
            for sent in _split_block_into_sentences(block):
                counters[prefix] = counters.get(prefix, 0) + 1
                if sec == "general":
                    last = region_of(sent) or last
                out.append(
                    {
                        "id": f"{prefix}{counters[prefix]}",
                        "section": last if sec == "general" else sec,
                        "text": sent,
                    }
                )
    return out
