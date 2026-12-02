"""End-to-end session pipeline CLI: preprocess -> segment -> organ index -> report sentences -> findings.

Segmentation runs in a child process so its memory is released before any LLM is loaded.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.ct.organ_index import write_organs_json
from backend.app.ct.preprocess import preprocess_ct, save_orientation_preview
from backend.app.ct.segment import segment_ct
from backend.app.findings.marks import build_findings
from backend.app.report.llm_findings import run_child
from backend.app.report.extract import extract_impression, extract_report_text
from backend.app.report.sentences import split_report_sentences
from backend.app.session.store import SessionStore, peak_rss_gb

INTERRUPTED = "The processing was interrupted. Please start it again."
STAGES = ["preprocess", "segment", "organ_index", "report", "findings", "ready"]


def set_status(store: SessionStore, sid: str, stage: str, error: str | None = None) -> None:
    """status.json: the stage that is running now (the UI polls it); 'ready' or 'error' at the end."""
    store.write_json(sid, "status.json", {"stage": stage, "stage_started": time.time(), "error": error})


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
    store.write_text(sid, "pipeline.pid", str(os.getpid()))  # lets the server see that this scan is alive
    try:
        result = _run_stages(store, sid, sdir, ct_path, report_path, preview_png)
        set_status(store, sid, "ready")
        return result
    except BaseException as e:  # also Ctrl+C and SIGTERM: the UI shows the error instead of waiting forever
        stopped = isinstance(e, (KeyboardInterrupt, SystemExit))
        record_failed(store, sid, INTERRUPTED if stopped else f"{type(e).__name__}: {e}")
        raise
    finally:
        (sdir / "pipeline.pid").unlink(missing_ok=True)


def record_failed(store: SessionStore, sid: str, error: str) -> None:
    """Error status for the UI, and the failed stage with its time in timings.json."""
    status = store.read_json(sid, "status.json") if store.file_path(sid, "status.json").exists() else {}
    set_status(store, sid, "error", error)
    if status.get("stage") in STAGES[:-1]:
        stage = "report_extract" if status["stage"] == "report" else status["stage"]
        store.record_timing(sid, stage, time.time() - status["stage_started"], error=error)


def _stop(signum, frame) -> None:
    """SIGTERM (the server stops) and Ctrl+C: end like an interruption, once."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raise KeyboardInterrupt


def _run_stages(store: SessionStore, sid: str, sdir: Path, ct_path, report_path, preview_png) -> dict:
    # 1. CT validation + RAS canonicalization + int16 save
    set_status(store, sid, "preprocess")
    t0 = time.perf_counter()
    ct_out = store.file_path(sid, "ct.nii.gz")
    prep = preprocess_ct(ct_path, ct_out)
    prep_s = time.perf_counter() - t0
    store.record_timing(sid, "preprocess", prep_s, peak_rss_gb(), extra=prep.to_dict())

    if preview_png:
        save_orientation_preview(ct_out, preview_png)

    # 2. TotalSegmentator in a child process (wall time + the child's own peak RSS)
    set_status(store, sid, "segment")
    t_seg = time.perf_counter()
    seg_out = store.file_path(sid, "seg.nii.gz")
    seg_stats = segment_ct(ct_out, seg_out)
    seg_s = time.perf_counter() - t_seg
    store.record_timing(sid, "segment", seg_s, seg_stats["peak_rss_gb"], extra=seg_stats, memory="child process peak")

    # 3. Organ index -> organs.json
    set_status(store, sid, "organ_index")
    t_idx = time.perf_counter()
    organs = write_organs_json(seg_out, store.file_path(sid, "organs.json"))
    idx_s = time.perf_counter() - t_idx
    store.record_timing(sid, "organ_index", idx_s, peak_rss_gb(), extra={"num_organs": len(organs)})

    # 4. Report text extraction + section-aware sentence splitting
    set_status(store, sid, "report")
    t1 = time.perf_counter()
    raw_text = extract_report_text(report_path)
    store.write_text(sid, "report.txt", raw_text)
    sentences = split_report_sentences(raw_text)
    store.write_json(sid, "report_sentences.json", sentences)
    impression = extract_impression(report_path)  # the doctor's conclusions, kept apart from the findings
    store.write_json(sid, "report_impression.json", impression)
    rep_s = time.perf_counter() - t1

    section_counts: dict[str, int] = {}
    for s in sentences:
        section_counts[s["section"]] = section_counts.get(s["section"], 0) + 1
    store.record_timing(
        sid,
        "report_extract",
        rep_s,
        peak_rss_gb(),
        extra={"num_sentences": len(sentences), "sections": section_counts,
               "impression_lines": sum(len(v) for v in impression.values())},
    )

    # 5a. MedGemma lists the findings (child process: its memory is free again before VoxTell). If it fails, the word rules do.
    set_status(store, sid, "findings")
    t_l = time.perf_counter()
    (sdir / "report_findings_llm.json").unlink(missing_ok=True)  # never an answer about an earlier report
    try:
        llm_stats, llm_error = run_child(sdir), None
    except Exception as e:  # the scan, the organs and the report stay usable
        llm_stats, llm_error = {}, f"{type(e).__name__}: {str(e)[:300]}"
    store.record_timing(sid, "report_findings", time.perf_counter() - t_l, llm_stats.get("mlx_peak_gb"), memory="MedGemma child process, MLX peak",
                        extra=llm_stats, error=llm_error)

    # 5. Findings: report plan -> VoxTell spots near their organs -> only believable marks (child processes)
    set_status(store, sid, "findings")
    t_f = time.perf_counter()
    found = build_findings(sdir, sentences, impression, organs)
    find_s = time.perf_counter() - t_f
    voxtell_peak = found["times"].get("voxtell_peak_rss_gb")  # missing when VoxTell did not run or failed
    store.record_timing(sid, "findings", find_s, voxtell_peak,
                        memory="child process peak (VoxTell)" if voxtell_peak else "process peak so far",
                        extra={**found["times"], "spots": found["spots"], "shown": found["shown"], "error": found["error"]})

    return {
        "session_id": sid,
        "session_dir": str(sdir),
        "preprocess": prep.to_dict(),
        "preprocess_s": round(prep_s, 3),
        "segment_s": round(seg_s, 3),
        "segment_peak_rss_gb": seg_stats["peak_rss_gb"],
        "organ_index_s": round(idx_s, 3),
        "num_organs": len(organs),
        "report_extract_s": round(rep_s, 3),
        "num_sentences": len(sentences),
        "sections": section_counts,
        "findings_s": round(find_s, 3),
        "spots_shown": f"{found['shown']}/{found['spots']}",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a Talk-to-Your-CT session from CT + report.")
    parser.add_argument("--ct", required=True, help="Path to input CT (.nii or .nii.gz)")
    parser.add_argument("--report", required=True, help="Path to report (.pdf, .txt, or .json)")
    parser.add_argument("--session-id", default=None, help="Optional explicit session id")
    parser.add_argument("--sessions-dir", default=None, help="Optional other folder for the sessions")
    parser.add_argument("--preview-png", default=None, help="Optional path to save 3-axis orientation PNG")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    try:
        summary = run_pipeline(
            ct_path=args.ct,
            report_path=args.report,
            session_id=args.session_id,
            sessions_dir=args.sessions_dir,
            preview_png=args.preview_png,
        )
    except KeyboardInterrupt:
        sys.exit("interrupted")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
