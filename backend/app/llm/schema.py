"""Pydantic models: findings.json entries and the chat answer.

`extra="ignore"`: a 4B model sometimes adds stray keys; they should not make an answer invalid.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict, Field


class Finding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    sentence_id: str
    section: str
    organ_text: str | None = None
    organ_key: str | None = None  # None = not in the segmentation map
    finding: str
    size_mm: float | None = None
    negated: bool = False
    hedged: bool = False
    quote: str


class ChatAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    answer: str = Field(min_length=1)
    report_evidence: list[str] = []
    organs: list[str] = []
    general_knowledge_used: bool = False
    needs_image: bool = False
    uncertainty_note: str | None = None


def extract_json(text: str) -> dict:
    """Parse the first {...} object in model output (tolerates ```json fences and chatter)."""
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in model output")
    return json.loads(text[start : end + 1])


def repair_truncated_json(text: str) -> dict:
    """Recover an object cut off at max_tokens (e.g. a looping "organs" list).

    Cuts at the last comma outside a string (everything before it is complete) and closes the
    brackets still open there. Raises ValueError if nothing usable remains.
    """
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object found in model output")
    stack: list[str] = []
    in_str = esc = False
    cut: tuple[int, str] | None = None
    for i, ch in enumerate(text[start:], start):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]" and stack:
            stack.pop()
        elif ch == ",":
            cut = (i, "".join(reversed(stack)))
    if cut is None:
        raise ValueError("truncated JSON could not be repaired")
    return json.loads(text[start : cut[0]] + cut[1])
