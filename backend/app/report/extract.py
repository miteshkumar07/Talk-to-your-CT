"""Extract plain report text from PDF (PyMuPDF), TXT, or structured section JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf


def extract_report_text(path: str | Path) -> str:
    """Read a radiology report from .pdf, .txt, or .json ({chest, abdomen, pelvis}) into clean text."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Report file not found: {p}")

    suffix = p.suffix.lower()
    if suffix == ".pdf":
        with pymupdf.open(str(p)) as doc:
            pages = [page.get_text("text").strip() for page in doc]
        text = "\n\n".join(pg for pg in pages if pg)
    elif suffix == ".json":
        obj = json.loads(p.read_text(encoding="utf-8"))
        # Support either raw {chest, abdomen, pelvis} dict or nested AMOS-MM report entry
        findings = obj.get("labels", {}).get("report", {}).get("findings", obj)
        if not isinstance(findings, dict):
            raise ValueError(f"Unsupported JSON report format in {p}")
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
        text = p.read_text(encoding="utf-8")
    else:
        raise ValueError(f"Unsupported report file type: {suffix} (expected .pdf, .txt, or .json)")

    # Normalize Windows line endings and trailing whitespace
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    cleaned = "\n".join(lines).strip()
    if not cleaned:
        raise ValueError(f"Extracted report text is empty: {p}")
    return cleaned
