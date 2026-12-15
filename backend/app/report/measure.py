"""Sizes in a report sentence, in mm. Shared by the findings plan and the answer check.

    PYTHONPATH=. python -m backend.app.report.measure "a 24x17 mm mass, previously 1,2 cm"
"""

from __future__ import annotations

import re
import sys

_NUM = r"\d+(?:[.,]\d{1,2})?"
_UNIT = r"(?:mm|cm|millimet(?:er|re)s?|centimet(?:er|re)s?)"
SIZE = re.compile(rf"(?<![\d.,]){_NUM}\s*{_UNIT}?(?:\s*(?:[×x*]|by)\s*{_NUM}\s*{_UNIT}?){{0,2}}(?<=[a-z])\b", re.I)
_PART = re.compile(rf"({_NUM})\s*({_UNIT})?", re.I)
# numbers with a unit that are not the size of the finding today
_OLD = r"(?:previous(?:ly)?|former(?:ly)?|prior|earlier|before|old|last)"
NOT_A_SIZE = re.compile(
    rf"\b{_OLD}\b[^.;,\d]{{0,30}}{_NUM}(?:\s*[×x*]\s*{_NUM})*\s*{_UNIT}"
    rf"|{_NUM}(?:\s*[×x*]\s*{_NUM})*\s*{_UNIT}\s+(?:(?:in|on|at)\s+the\s+)?{_OLD}\b"
    rf"|\bdistance\b[^.;,\d]{{0,30}}{_NUM}\s*{_UNIT}|{_NUM}\s*{_UNIT}\s+(?:away|from|distal|proximal|above|below|cranial|caudal)\b"
    rf"|\b(?:slice|section)\s+(?:thickness|interval|gap)\b[^.;\d]{{0,15}}{_NUM}\s*{_UNIT}|{_NUM}[- ]?{_UNIT}[- ](?:slices?|sections?)\b", re.I)


def all_sizes_mm(text: str) -> list[float]:
    """Every number with a length unit; the unit of "24x17 mm" counts for both numbers, "1,2 cm" is 12 mm."""
    out = []
    for m in SIZE.finditer(text):
        parts = [(float(v.replace(",", ".")), u) for v, u in _PART.findall(m.group(0))]
        last = next((u for _, u in reversed(parts) if u), None)
        if last:
            out += [round(v * (10 if (u or last).lower().startswith("c") else 1), 2) for v, u in parts]
    return out


def sizes_mm(text: str) -> list[float]:
    """Sizes of what the sentence describes now: without earlier sizes, distances and slice thickness."""
    return all_sizes_mm(NOT_A_SIZE.sub(" ", text))


if __name__ == "__main__":
    print(sizes_mm(" ".join(sys.argv[1:])))
