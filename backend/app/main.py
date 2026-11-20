"""Minimal local FastAPI server for Talk to Your CT UI and session files.

Serves the plain HTML/JS/CSS frontend and locally vendored NiiVue bundle (zero CDN calls),
lists processed sessions from data/sessions/, and exposes the public AMOS 0155 demo scan
so the viewer can be tested interactively immediately after Phase 0.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend"
NIIVUE_DIST = FRONTEND_DIR / "node_modules" / "@niivue" / "niivue" / "dist"
SESSIONS_DIR = ROOT / "data" / "sessions"

DEMO_CT = ROOT / "data" / "raw" / "AMOS-MM" / "imagesVa" / "amos_0155.nii.gz"
DEMO_SEG = ROOT / "data" / "raw" / "AMOS2" / "amos22" / "labelsVa" / "amos_0155.nii.gz"
DEMO_REPORTS_JSON = ROOT / "data" / "raw" / "AMOS-MM" / "report_generation_train_val.json"
AMOS2_DATASET_JSON = ROOT / "data" / "raw" / "AMOS2" / "amos22" / "dataset.json"

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

app = FastAPI(title="Talk to Your CT (Local)")


def _safe_session_dir(session_id: str) -> Path:
    if not SESSION_ID_RE.match(session_id):
        raise HTTPException(status_code=400, detail="Invalid session id")
    path = (SESSIONS_DIR / session_id).resolve()
    if SESSIONS_DIR.resolve() not in path.parents or not path.is_dir():
        raise HTTPException(status_code=404, detail="Session not found")
    return path


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "niivue_installed": (NIIVUE_DIST / "niivue.umd.js").exists()}


@app.get("/api/sessions")
def list_sessions() -> dict:
    if not SESSIONS_DIR.exists():
        return {"sessions": []}
    sessions = []
    for d in sorted(SESSIONS_DIR.iterdir()):
        if not d.is_dir() or not SESSION_ID_RE.match(d.name):
            continue
        stage = "ready" if (d / "organs.json").exists() else "partial"
        sessions.append({"id": d.name, "stage": stage})
    return {"sessions": sessions}


@app.get("/api/sessions/{session_id}/status")
def session_status(session_id: str) -> dict:
    d = _safe_session_dir(session_id)
    completed = []
    if (d / "ct.nii.gz").exists():
        completed.append("preprocess")
    if (d / "seg.nii.gz").exists() and (d / "organs.json").exists():
        completed.append("segment")
    if (d / "report_sentences.json").exists() or (d / "report.txt").exists():
        completed.append("report")
    if len(completed) == 3:
        completed.append("ready")
    summary = None
    timings_path = d / "timings.json"
    if timings_path.exists():
        stages = json.loads(timings_path.read_text()).get("stages", {})
        parts = [f"{k}: {v['wall_s']}s" for k, v in stages.items() if isinstance(v, dict) and "wall_s" in v]
        if parts:
            summary = "Timings — " + " · ".join(parts)
    return {
        "session_id": session_id,
        "has_ct": (d / "ct.nii.gz").exists(),
        "has_seg": (d / "seg.nii.gz").exists(),
        "completed_stages": completed,
        "summary": summary,
    }


@app.get("/api/sessions/{session_id}/ct")
def session_ct(session_id: str) -> FileResponse:
    p = _safe_session_dir(session_id) / "ct.nii.gz"
    if not p.exists():
        raise HTTPException(status_code=404, detail="ct.nii.gz not found")
    return FileResponse(p, media_type="application/gzip", filename="ct.nii.gz")


@app.get("/api/sessions/{session_id}/seg")
def session_seg(session_id: str) -> FileResponse:
    p = _safe_session_dir(session_id) / "seg.nii.gz"
    if not p.exists():
        raise HTTPException(status_code=404, detail="seg.nii.gz not found")
    return FileResponse(p, media_type="application/gzip", filename="seg.nii.gz")


@app.get("/api/sessions/{session_id}/organs")
def session_organs(session_id: str) -> dict:
    p = _safe_session_dir(session_id) / "organs.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text())


@app.get("/api/sessions/{session_id}/report")
def session_report(session_id: str) -> dict:
    d = _safe_session_dir(session_id)
    sent = d / "report_sentences.json"
    if sent.exists():
        return {"sentences": json.loads(sent.read_text())}
    raw = d / "report.txt"
    if raw.exists():
        return {"text": raw.read_text()}
    return {}


@app.get("/api/demo/amos_0155/meta")
def demo_amos_0155_meta() -> dict:
    if not DEMO_CT.exists() or not DEMO_SEG.exists():
        raise HTTPException(status_code=404, detail="AMOS 0155 demo files not found in data/raw/")

    organs: dict = {}
    if AMOS2_DATASET_JSON.exists():
        ds = json.loads(AMOS2_DATASET_JSON.read_text())
        for lid_str, name in ds.get("labels", {}).items():
            lid = int(lid_str)
            if lid == 0:
                continue
            # Fix typo in upstream AMOS2 dataset.json ("arota" -> "aorta")
            display = "aorta" if name == "arota" else name
            key = display.replace(" ", "_").replace("/", "_")
            organs[key] = {"label_id": lid, "display_name": display}

    report_sections: dict = {}
    if DEMO_REPORTS_JSON.exists():
        rg = json.loads(DEMO_REPORTS_JSON.read_text())
        for split in ("validation", "training"):
            for item in rg.get(split, []):
                if "amos_0155" in item.get("image", ""):
                    report_sections = item.get("labels", {}).get("report", {}).get("findings", {})
                    break
            if report_sections:
                break

    return {"id": "amos_0155", "organs": organs, "report_sections": report_sections}


@app.get("/api/demo/amos_0155/ct")
def demo_amos_0155_ct() -> FileResponse:
    if not DEMO_CT.exists():
        raise HTTPException(status_code=404, detail="AMOS 0155 CT not found")
    return FileResponse(DEMO_CT, media_type="application/gzip", filename="amos_0155.nii.gz")


@app.get("/api/demo/amos_0155/seg")
def demo_amos_0155_seg() -> FileResponse:
    if not DEMO_SEG.exists():
        raise HTTPException(status_code=404, detail="AMOS 0155 segmentation mask not found")
    return FileResponse(DEMO_SEG, media_type="application/gzip", filename="amos_0155_seg.nii.gz")


if NIIVUE_DIST.exists():
    app.mount("/vendor/niivue", StaticFiles(directory=str(NIIVUE_DIST)), name="niivue")

app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
