"""Extract plain report text from PDF (pypdf), TXT, or structured section JSON.

extract_report_text  -> the FINDINGS text (sections chest/abdomen/pelvis); the impression is cut off.
extract_impression   -> the IMPRESSION (the doctor's conclusions) as {section: [lines]}, {} when there is none.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pypdf import PdfReader

from backend.app.report.sentences import FINDINGS_HEADER, OTHER_HEADER, SECTION_HEADER_RE, _split_block_into_sentences, join_wrapped, split_report_sentences


def pdf_pages(p: Path) -> list[str]:
    """The selectable text of every page."""
    with PdfReader(p) as pdf:
        return [page.extract_text() for page in pdf.pages]


def extract_report_text(path: str | Path) -> str:
    """Read a radiology report from .pdf, .txt, or .json ({chest, abdomen, pelvis}) into clean text."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Report file not found: {p}")

    suffix = p.suffix.lower()
    if suffix == ".pdf":
        text = "\n\n".join(pg.strip() for pg in pdf_pages(p) if pg.strip())
        if not text:
            raise ValueError("this PDF has no readable text (it may be a scanned page). Please use a PDF with selectable text, or a .txt file")
    elif suffix == ".json":
        obj = json.loads(p.read_text(encoding="utf-8"))
        # Support either raw {chest, abdomen, pelvis} dict or nested AMOS-MM report entry
        report = _report_obj(obj)
        findings = _field(report, "finding") or {k: v for k, v in report.items() if not k.lower().startswith(NOT_FINDINGS)}
        if isinstance(findings, (str, list)):
            findings = {"findings": findings}
        if not isinstance(findings, dict):
            raise ValueError(f"Unsupported JSON report format in {p}")
        findings = {k: " ".join(x if x.endswith((".", "!", "?")) else x + "." for x in map(str.strip, map(str, v)) if x) if isinstance(v, list) else v for k, v in findings.items()}
        parts = []
        for sec in ("chest", "abdomen", "pelvis"):
            val = str(findings.get(sec, "")).strip()
            if val:
                parts.append(f"{sec.upper()}:\n{val}")
        for sec, val in findings.items():
            if sec not in ("chest", "abdomen", "pelvis") and str(val).strip():
                parts.append(f"{sec.upper()}:\n{str(val).strip()}")
        text = "\n\n".join(parts)
    elif suffix in (".txt", ".md"):
        text = read_plain(p)
    else:
        raise ValueError(f"Unsupported report file type: {suffix} (expected .pdf, .txt, or .json)")

    # Normalize Windows line endings and trailing whitespace
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    cleaned = "\n".join(lines).strip()
    if suffix != ".json":
        findings, conclusions = split_impression(cleaned)
        cleaned = findings or conclusions  # a report that is only an impression: its lines are all there is
    if not cleaned:
        raise ValueError("the report has no text")
    return cleaned


# "IMPRESSION:", "Conclusion: Renal cysts.", "## Impressions" at the start of a line: the doctor's conclusions follow
IMPRESSION_HEADER = re.compile(r"^[ \t]*(?:#+[ \t]*)?(?:(?:final|overall|radiological)[ \t]+)?(?:impressions?|conclusions?|opinion|summary|assessment|interpretation)"
                               r"(?:[ \t]*(?:and|&|/)[ \t]*(?:recommendations?|plan|conclusions?))?[ \t]*(?::[ \t]*|$)", re.I | re.M)


def read_plain(p: Path) -> str:
    """Text file in UTF-8, or in the older Windows/Latin encoding some hospital systems export."""
    data = p.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def split_impression(text: str) -> tuple[str, str]:
    """(findings text, impression text). The impression may stand first, last or in the middle; it ends at the next heading."""
    m = IMPRESSION_HEADER.search(text)
    if not m:
        return text.strip(), ""
    before, rest = text[: m.start()], text[m.end():]
    starts_with_it = not any(True for _ in split_report_sentences(before)) if before.strip() and not OTHER_HEADER.match(before.strip()) else True
    end, pos, saw_text = len(rest), 0, False
    for line in rest.splitlines(keepends=True):
        s = line.strip()
        # chest/abdomen/pelvis headings inside the impression belong to it, unless the findings have not come yet
        section = starts_with_it and saw_text and SECTION_HEADER_RE.match(s) and (s.endswith(":") or ":" in s[:22]) and not re.search(r"^[ \t]*(?:#+\s*)?findings?\s*:", rest, re.I | re.M)
        if FINDINGS_HEADER.match(s) or OTHER_HEADER.match(s) or section:
            end = pos
            break
        saw_text = saw_text or bool(s)
        pos += len(line)
    return (before + "\n" + rest[end:]).strip(), rest[:end].strip()


SIGNATURE = re.compile(r"^\s*(?:(?:electronically |digitally )?(?:signed|verified|approved|dictated|reported|transcribed)\b|dr\.? (?:med\.? )?[A-Z]|(?:consultant |attending )?radiologist\b)", re.I)
PAGE_LINE = re.compile(r"^\s*(?:page\s+)?\d+\s*(?:(?:/|of)\s*\d+)?\s*$", re.I)
BULLET = re.compile(r"^\s*(?:\d{1,2}[.)](?=\s)|[-*\u2022\u2013](?=\s))\s*")


def joined_lines(text: str) -> list[str]:
    """Impression lines with PDF line breaks undone: a line that goes on in lower case, or after a comma or "and", belongs to the line before."""
    out: list[str] = []
    for ln in text.split("\n"):
        if SIGNATURE.match(ln):
            break
        if not ln.strip() or PAGE_LINE.match(ln):
            continue
        goes_on = out and not BULLET.match(ln) and not out[-1].endswith((".", "!", "?", ":")) and (
            re.match(r"\s*[a-z(]", ln) or re.search(r"(?:[,-]|\b(?:and|or|of|the|in|with|a|an|to|at|left|right))$", out[-1]))
        if goes_on:
            out[-1] = join_wrapped(out[-1], ln.strip())
        else:
            out.append(BULLET.sub("", ln).strip())
    return [x for x in out if x]
NOT_FINDINGS = ("impression", "conclusion", "technique", "clinical", "history", "indication", "comparison")


def _field(obj: dict, start: str):
    """Value of the first key that starts with the word, whatever the spelling: findings, Findings, Findings_EN."""
    return next((v for k, v in obj.items() if k.lower().startswith(start) and v), None)


def _report_obj(obj: dict) -> dict:
    """The {findings, impression} dict of an AMOS-MM entry, or the object itself."""
    return obj.get("labels", {}).get("report", obj) if isinstance(obj, dict) else {}


def extract_impression(path: str | Path) -> dict[str, list[str]]:
    """The impression as {section: [lines]} in the report's order; {} if the report has none."""
    p = Path(path)
    if p.suffix.lower() == ".json":
        rep = _report_obj(json.loads(p.read_text(encoding="utf-8")))
        imp = _field(rep, "impression") or _field(rep, "conclusion") or {}
        if isinstance(imp, str):
            imp = {"impression": _split_block_into_sentences(imp)}
        if isinstance(imp, list):
            imp = {"impression": imp}
        return {sec: [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x).strip()]
                for sec, v in imp.items() if v}
    if p.suffix.lower() == ".pdf":
        text = "\n".join(pdf_pages(p))
    else:
        text = read_plain(p)
    impression = split_impression(text.replace("\r\n", "\n").replace("\r", "\n"))[1]
    lines = [x for ln in joined_lines(impression) for x in _split_block_into_sentences(ln)]  # one conclusion per line
    lines = [re.sub(r"^(?:chest|thorax|abdomen|pelvis)\s*:\s*", "", x, flags=re.I) for x in lines]
    return {"impression": [x for x in lines if x]} if any(lines) else {}
