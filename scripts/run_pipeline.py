"""End-to-end session pipeline CLI (Phase 1: preprocess + report extraction/sentences).

Segmentation (P2) and findings extraction (P3) plug into this same entry point later.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.ct.preprocess import preprocess_ct, save_orientation_preview
from backend.app.report.extract import extract_report_text
from backend.app.report.sentences import split_report_sentences
from backend.app.session.store import SessionStore, peak_rss_gb


def run_pipeline(
    ct_path: str | Path,
    report_path: str | Path,
    session_id: str | None = None,
    sessions_dir: str | Path | None = None,
    preview_png: str | Path | None = None,
) -> dict:
    """Create a normalized session from a NIfTI CT and PDF/TXT/JSON report."""
    store = SessionStore(sessions_dir) if sessions_dir else SessionStore()
    sid, sdir = store.create(session_id)

    # 1. CT validation + RAS canonicalization + int16 save
    t0 = time.perf_counter()
    ct_out = store.file_path(sid, "ct.nii.gz")
    prep = preprocess_ct(ct_path, ct_out)
    prep_s = time.perf_counter() - t0
    store.record_timing(sid, "preprocess", prep_s, peak_rss_gb(), extra=prep.to_dict())

    if preview_png:
        save_orientation_preview(ct_out, preview_png)

    # 2. Segmentation (stub in Phase 1; implemented in Phase 2)
    # shortcut: segmentation stage is skipped in P1, wire ct/segment.py + ct/organ_index.py in P2

    # 3. Report text extraction + section-aware sentence splitting
    t1 = time.perf_counter()
    raw_text = extract_report_text(report_path)
    store.write_text(sid, "report.txt", raw_text)
    sentences = split_report_sentences(raw_text)
    store.write_json(sid, "report_sentences.json", sentences)
    rep_s = time.perf_counter() - t1

    section_counts: dict[str, int] = {}
    for s in sentences:
        section_counts[s["section"]] = section_counts.get(s["section"], 0) + 1
    store.record_timing(
        sid,
        "report_extract",
        rep_s,
        peak_rss_gb(),
        extra={"num_sentences": len(sentences), "sections": section_counts},
    )

    return {
        "session_id": sid,
        "session_dir": str(sdir),
        "preprocess": prep.to_dict(),
        "preprocess_s": round(prep_s, 3),
        "report_extract_s": round(rep_s, 3),
        "num_sentences": len(sentences),
        "sections": section_counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a Talk-to-Your-CT session from CT + report.")
    parser.add_argument("--ct", required=True, help="Path to input CT (.nii or .nii.gz)")
    parser.add_argument("--report", required=True, help="Path to report (.pdf, .txt, or .json)")
    parser.add_argument("--session-id", default=None, help="Optional explicit session id")
    parser.add_argument("--preview-png", default=None, help="Optional path to save 3-axis orientation PNG")
    args = parser.parse_args()

    summary = run_pipeline(
        ct_path=args.ct,
        report_path=args.report,
        session_id=args.session_id,
        preview_png=args.preview_png,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
