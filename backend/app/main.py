"""Minimal local FastAPI server for Talk to Your CT UI and session files.

Serves the React frontend (web/dist, built with `npm run build` in web/) at /, the older plain
HTML/JS/CSS frontend at /classic/, and the locally vendored NiiVue bundle (zero CDN calls);
lists processed sessions from data/sessions/, and exposes the public AMOS 0155 demo scan
so the viewer can be tested interactively immediately after Phase 0.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend"
WEB_DIST = ROOT / "web" / "dist"  # React build; when missing, the classic frontend is served at /
NIIVUE_DIST = FRONTEND_DIR / "node_modules" / "@niivue" / "niivue" / "dist"
SESSIONS_DIR = ROOT / "data" / "sessions"
UPLOADS_DIR = ROOT / "data" / "uploads"  # the files as uploaded; the pipeline writes the session folder
PIPELINE_SCRIPT = ROOT / "scripts" / "run_pipeline.py"
PIPELINE_STAGES = ["preprocess", "segment", "organ_index", "report", "findings"]
CT_SUFFIXES = (".nii.gz", ".nii")
REPORT_SUFFIXES = (".txt", ".pdf", ".json", ".md")

DEMO_CT = ROOT / "data" / "raw" / "AMOS-MM" / "imagesVa" / "amos_0155.nii.gz"
DEMO_SEG = ROOT / "data" / "raw" / "AMOS2" / "amos22" / "labelsVa" / "amos_0155.nii.gz"
DEMO_REPORTS_JSON = ROOT / "data" / "raw" / "AMOS-MM" / "report_generation_train_val.json"
AMOS2_DATASET_JSON = ROOT / "data" / "raw" / "AMOS2" / "amos22" / "dataset.json"

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # use fullmatch: "$" alone also accepts a line break at the end

SCAN_RUNNING = "A scan is being processed right now. Please ask again when it is ready."
INTERRUPTED = "The processing was interrupted. Please start it again."
UNREADABLE = "The files of this scan are damaged and cannot be read."


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """When the server stops (Ctrl+C, start.sh, or a --reload restart), the scan it started stops too."""
    yield
    _stop_scans()


app = FastAPI(title="Talk to Your CT (Local)", lifespan=lifespan)


def _is_local_origin(origin: str) -> bool:
    try:
        return urlsplit(origin).hostname in ("localhost", "127.0.0.1", "::1")
    except ValueError:
        return False


@app.middleware("http")
async def local_requests_only(request: Request, call_next):
    """Another website open in the browser must not start or delete anything here (browsers send Origin with POST
    and DELETE). And the browser must ask again before it reuses an API answer: marks change after an update."""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None and not _is_local_origin(origin):
        return JSONResponse({"detail": "Requests from other websites are refused."}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# Only these names in the address bar ("testserver" is Starlette's TestClient)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"], www_redirect=False)


def _safe_session_dir(session_id: str) -> Path:
    if not SESSION_ID_RE.fullmatch(session_id):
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
        if not d.is_dir() or not SESSION_ID_RE.fullmatch(d.name):
            continue
        sessions.append({"id": d.name, "stage": _pipeline_state(d)["stage"]})
    return {"sessions": sessions}


def _pipeline_state(d: Path) -> dict:
    """{stage, error, running_s}. Sessions made before status.json existed count as ready if complete."""
    running = _scan_running(d)  # asked before the file is read: a scan that ends in between is then seen as ready
    status_p = d / "status.json"
    if status_p.exists():
        try:
            st = json.loads(status_p.read_text())
            stage, error = st["stage"], st.get("error")
            running_s = round(time.time() - st.get("stage_started", time.time()), 1)
        except (ValueError, KeyError, TypeError, AttributeError, OSError):  # one damaged file must not break the list
            return {"stage": "error", "error": UNREADABLE, "running_s": 0.0}
        if stage not in ("ready", "error") and not running:
            stage, error = "error", INTERRUPTED
        return {"stage": stage, "error": error, "running_s": running_s}
    if running:
        return {"stage": "starting", "error": None, "running_s": 0.0}
    if (d / "pipeline.pid").exists():  # the process ended before it could write anything
        return {"stage": "error", "error": INTERRUPTED, "running_s": 0.0}
    done = all((d / f).exists() for f in ("ct.nii.gz", "seg.nii.gz", "organs.json", "report_sentences.json"))
    return {"stage": "ready" if done else "partial", "error": None, "running_s": 0.0}


@app.get("/api/sessions/{session_id}/status")
def session_status(session_id: str) -> dict:
    d = _safe_session_dir(session_id)
    state = _pipeline_state(d)
    try:
        stages = json.loads((d / "timings.json").read_text())["stages"]
    except (ValueError, KeyError, TypeError, OSError):  # none yet, or damaged: only the times are missing then
        stages = {}
    # report_extract is recorded under its own name; the UI step is called "report"
    done = {("report" if k == "report_extract" else k): v.get("wall_s") for k, v in stages.items()
            if isinstance(v, dict) and "wall_s" in v and "error" not in v}
    return {
        "session_id": session_id,
        "stage": state["stage"],
        "error": state["error"],
        "stage_running_s": state["running_s"],
        "stages": PIPELINE_STAGES,
        "done_s": {k: done[k] for k in PIPELINE_STAGES if k in done},
        "segment_peak_rss_gb": stages.get("segment", {}).get("peak_rss_gb"),
        "num_organs": stages.get("organ_index", {}).get("meta", {}).get("num_organs"),
        "has_ct": (d / "ct.nii.gz").exists(),
        "has_seg": (d / "seg.nii.gz").exists(),
        "has_findings": (d / "findings.json").exists() and (d / "findings.nii.gz").exists(),
    }


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str) -> dict:
    """Remove a failed or incomplete scan: its session folder and its uploaded files."""
    with _start_lock:  # no scan can start in this folder meanwhile
        d = _safe_session_dir(session_id)
        if _scan_running(d):
            raise HTTPException(status_code=409, detail="This scan is still being processed.")
        if _pipeline_state(d)["stage"] == "ready":
            raise HTTPException(status_code=409, detail="Finished scans are not deleted here.")
        _remove_scan_files(session_id)
    return {"deleted": session_id}


# ---- Upload: run the whole pipeline on a new scan, as a separate process ----
_running: dict[str, subprocess.Popen] = {}  # session id -> pipeline process started by this server
_start_lock = threading.Lock()  # held from the busy check until the process runs: one scan at a time on 16 GB
_llm_lock = threading.Lock()  # one model call at a time; a scan starts only while it holds this lock too


def _scan_running(d: Path) -> bool:
    """Is the pipeline of this session alive? Also known after a server restart, from pipeline.pid."""
    proc = _running.get(d.name)
    if proc is not None and proc.poll() is None:
        return True
    try:
        pid = int((d / "pipeline.pid").read_text())
    except (OSError, ValueError):
        return False
    if proc is not None and proc.pid == pid:
        return False  # our own process, and it has ended
    # The number may belong to another program by now, so look at the command, not only at the number.
    command = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    if PIPELINE_SCRIPT.name not in command:
        return False
    sid = re.search(r"--session-id[= ](\S+)", command)
    return sid is None or sid.group(1) == d.name  # started by hand without an id: the script name must do


def _running_scan() -> str | None:
    """The id of the session that is being processed, or None."""
    for sid, proc in list(_running.items()):
        if proc.poll() is None:
            return sid
    folders = SESSIONS_DIR.iterdir() if SESSIONS_DIR.exists() else []
    return next((d.name for d in folders if (d / "pipeline.pid").exists() and _scan_running(d)), None)


def _check_no_scan() -> None:
    """For everything that needs a model: never next to a scan (16 GB). Call it again after getting _llm_lock."""
    if _running_scan():
        raise HTTPException(status_code=409, detail=SCAN_RUNNING)


def _remove_scan_files(sid: str) -> None:
    for folder in (SESSIONS_DIR / sid, UPLOADS_DIR / sid):
        if folder.exists():
            shutil.rmtree(folder)


def _new_session_id(filename: str) -> str:
    stem = re.sub(r"(\.nii)?(\.gz)?$", "", Path(filename).name, flags=re.I)
    base = (re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_") or "scan")[:48]
    sid, n = base, 2
    while (SESSIONS_DIR / sid).exists() or (UPLOADS_DIR / sid).exists():
        sid, n = f"{base}_{n}", n + 1
    return sid


def _new_upload_dir(sid: str) -> Path:
    """An empty upload folder; its name is the session id. A name that is taken gets a number."""
    while True:
        if (SESSIONS_DIR / sid).exists() or (UPLOADS_DIR / sid).exists():
            sid = _new_session_id(sid)
        try:
            (UPLOADS_DIR / sid).mkdir(parents=True)
            return UPLOADS_DIR / sid
        except FileExistsError:  # another upload took the name just now
            continue


def _check_not_busy() -> None:
    if busy := _running_scan():
        raise HTTPException(status_code=409, detail=f"Another scan is still processing ({busy}). Please wait.")


@contextmanager
def _scan_start():
    """Start a scan inside this block: no other scan runs or starts, no answer is being written, no model is loaded."""
    if not _start_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another scan is just being started. Please wait.")
    try:
        _check_not_busy()
        from backend.app.llm.engine import release_engine
        from backend.app.voice.speech import release_tts

        with _llm_lock:  # waits for a running answer, then frees ~6 GB (MedGemma) and ~2 GB (voice)
            release_engine()
            release_tts()
            yield
    finally:
        _start_lock.release()


def _start_pipeline(sid: str, ct_path: Path, rep_path: Path) -> None:
    """Only inside _scan_start()."""
    session = SESSIONS_DIR / sid
    session.mkdir(parents=True, exist_ok=True)
    with (UPLOADS_DIR / sid / "pipeline.log").open("w") as log:
        proc = subprocess.Popen(
            [sys.executable, str(PIPELINE_SCRIPT), "--ct", str(ct_path), "--report", str(rep_path),
             f"--session-id={sid}", "--sessions-dir", str(SESSIONS_DIR)],
            cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True)  # own process group: _stop_scans() reaches its children too
    _running[sid] = proc
    (session / "pipeline.pid").write_text(str(proc.pid))  # the pipeline writes the same number and removes it at the end


def _stop_scans() -> None:
    """Stop the scans this server started, with their children (segmentation, VoxTell)."""
    for proc in _running.values():
        if proc.poll() is not None:
            continue
        try:
            os.killpg(proc.pid, signal.SIGTERM)  # the pipeline writes "interrupted" into its status
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                pass
            os.killpg(proc.pid, signal.SIGKILL)  # whatever is left of the group
            proc.wait(3)
        except (ProcessLookupError, PermissionError):  # nothing left (macOS says "not permitted" for ended ones)
            pass


def _check_report(path: Path) -> None:
    """Read the report as the pipeline will; raise ValueError with a plain message."""
    from backend.app.report.extract import extract_impression, extract_report_text

    try:
        extract_report_text(path)
        extract_impression(path)
    except Exception as e:
        reason = str(e).rstrip(".")
        # The extractor's own ValueErrors are written for people; library errors and file paths are not.
        if type(e) is ValueError and str(path) not in reason:
            raise ValueError(f"The report could not be read: {reason}.") from None
        raise ValueError("The report could not be read. Please choose a PDF with selectable text, a .txt or a .json file.") from None


@app.post("/api/sessions")
def create_session(ct: UploadFile = File(...), report: UploadFile = File(...),
                   session_id: str | None = Form(None)) -> dict:
    """Save the uploaded CT + report and start scripts/run_pipeline.py in its own process.

    TotalSegmentator therefore never shares a process with MedGemma (which may be loaded here).
    The UI polls GET /api/sessions/{id}/status until stage is "ready" or "error".
    """
    from backend.app.ct.preprocess import check_ct_file, is_gzip

    _check_not_busy()  # quick answer before the files are copied; _scan_start() checks again
    ct_name, rep_name = (ct.filename or "").lower(), (report.filename or "").lower()
    if not ct_name.endswith(CT_SUFFIXES):
        raise HTTPException(status_code=400, detail="CT must be a NIfTI file (.nii or .nii.gz)")
    if not rep_name.endswith(REPORT_SUFFIXES):
        raise HTTPException(status_code=400, detail="Report must be .txt, .pdf or .json")

    wanted = session_id if session_id and SESSION_ID_RE.fullmatch(session_id) else _new_session_id(ct.filename or "scan")
    up = _new_upload_dir(wanted)
    sid = up.name
    started = False
    try:
        t0 = time.perf_counter()
        ct_path, rep_path = up / "ct.nii", up / ("report" + Path(rep_name).suffix)
        with ct_path.open("wb") as f:
            shutil.copyfileobj(ct.file, f)
        with rep_path.open("wb") as f:
            shutil.copyfileobj(report.file, f)
        if is_gzip(ct_path):  # the content decides, not the name: some files are only called .gz (or not)
            ct_path = ct_path.rename(up / "ct.nii.gz")
        upload_s = round(time.perf_counter() - t0, 2)
        try:  # find a bad file now, not after 25 s of segmentation
            _check_report(rep_path)
            check_ct_file(ct_path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        with _scan_start():
            _start_pipeline(sid, ct_path, rep_path)
        started = True
    finally:
        if not started:
            _remove_scan_files(sid)
    return {"session_id": sid, "upload_s": upload_s, "ct_mb": round(ct_path.stat().st_size / 1e6, 1)}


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


@app.get("/api/sessions/{session_id}/findings_mask")
def session_findings_mask(session_id: str) -> FileResponse:
    """Spots VoxTell marked and the checks kept (label = plan item index + 1)."""
    p = _safe_session_dir(session_id) / "findings.nii.gz"
    if not p.exists():
        raise HTTPException(status_code=404, detail="findings.nii.gz not found")
    return FileResponse(p, media_type="application/gzip", filename="findings.nii.gz")


@app.get("/api/sessions/{session_id}/findings")
def session_findings(session_id: str) -> dict:
    """Finding cards (impression first) with their organs, spots and 'could not mark' messages; {} for old sessions."""
    p = _safe_session_dir(session_id) / "findings.json"
    return json.loads(p.read_text()) if p.exists() else {}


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
        out = {"sentences": json.loads(sent.read_text())}
        imp = d / "report_impression.json"
        if imp.exists():  # the radiologist's conclusions, ids I1, I2... as in the chat (same order as impression_lines)
            lines = [(region, ln) for region, lns in json.loads(imp.read_text()).items() for ln in lns]
            out["impression"] = [{"id": f"I{i}", "region": r, "text": t} for i, (r, t) in enumerate(lines, 1)]
        return out
    raw = d / "report.txt"
    if raw.exists():
        return {"text": raw.read_text()}
    return {}


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    active_region: str | None = None


@app.post("/api/sessions/{session_id}/chat")
def session_chat(session_id: str, req: ChatRequest) -> dict:
    """Text-only MedGemma answer grounded in the session.

    Sync def: FastAPI runs it in a worker thread, so the event loop stays free while MLX generates.
    MedGemma is loaded on the first question; segmentation never runs in this process.
    """
    from backend.app.llm.chat import answer_question
    from backend.app.llm.engine import get_engine
    from backend.app.session.store import SessionStore

    d = _safe_session_dir(session_id)
    if not (d / "report_sentences.json").exists():
        raise HTTPException(status_code=409, detail="Session has no report yet")
    _check_no_scan()
    store = SessionStore(SESSIONS_DIR)
    with _llm_lock:
        _check_no_scan()  # one may have started while this question waited
        store.repair_chat(session_id)
        engine = get_engine()
        turn = answer_question(engine, store, session_id, req.question, req.active_region)
    return {**turn, "model_load_s": engine.load_s}


@app.get("/api/sessions/{session_id}/summary")
def session_summary(session_id: str) -> dict:
    """Plain-language summary of the whole report, cached in summary.json (generated on first request)."""
    from backend.app.llm.summary import get_summary, read_cached
    from backend.app.session.store import SessionStore

    d = _safe_session_dir(session_id)
    if not (d / "report_sentences.json").exists():
        raise HTTPException(status_code=409, detail="Session has no report yet")
    store = SessionStore(SESSIONS_DIR)
    if (cached := read_cached(store, session_id)) is not None:
        return cached  # no model load for an already summarized report
    from backend.app.llm.engine import get_engine

    _check_no_scan()
    with _llm_lock:
        _check_no_scan()
        engine = get_engine()
        return {**get_summary(engine, store, session_id), "model_load_s": engine.load_s}


@app.post("/api/warmup")
def warmup() -> dict:
    """Load MedGemma when a processed scan is opened, so the first question
    (typed or spoken, with live transcription) does not wait for the model. Skipped while a scan is processing."""
    from backend.app.llm import engine as eng

    if _running_scan():
        return {"loading": False, "reason": "a scan is processing"}
    if eng._engine is not None:
        return {"loaded": True, "load_s": 0}
    # Loaded here, in FastAPI's worker thread, like every other model call: MLX keeps a GPU stream per
    # thread, and a model loaded in a short-lived thread fails later ("no Stream(gpu, 1) in current thread").
    # The browser does not wait for this reply.
    with _llm_lock:
        if _running_scan():  # a scan started meanwhile
            return {"loaded": False, "reason": "a scan is processing"}
        engine = eng.get_engine()
    return {"loaded": True, "load_s": engine.load_s}


MAX_AUDIO_S = 30  # one spoken question; longer recordings are refused


@app.post("/api/transcribe")
def transcribe(audio: UploadFile = File(...)) -> dict:
    """Push-to-talk: a recorded question (WAV from the browser) -> text, heard by MedGemma 2 itself (no other model).

    Nothing leaves this Mac; the recording is deleted right after it is read.
    """
    import io
    import tempfile
    import wave

    import numpy as np

    from backend.app.llm.engine import get_engine
    from backend.app.voice.vad import has_speech

    _check_no_scan()
    data = audio.file.read(4_000_000)
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate = w.getframerate()
            seconds = w.getnframes() / float(rate)
            pcm = w.readframes(w.getnframes()) if w.getsampwidth() == 2 else b""
    except (wave.Error, EOFError, ZeroDivisionError):
        raise HTTPException(status_code=400, detail="The recording must be a WAV file")
    if seconds < 0.3:
        raise HTTPException(status_code=422, detail="The recording was too short. Hold the button while you speak.")
    if seconds > MAX_AUDIO_S:
        raise HTTPException(status_code=413, detail=f"Please keep a spoken question under {MAX_AUDIO_S} seconds.")
    # On silence or room noise MedGemma makes up words ("ate].", or its private notes), so a recording
    # without about 0.3 s of speech is refused before it hears it (backend/app/voice/vad.py).
    if pcm and not has_speech(np.frombuffer(pcm, dtype="<i2"), rate):
        raise HTTPException(status_code=422, detail="I could not hear anything. Check the microphone and try again.")
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        f.write(data)
        f.flush()
        with _llm_lock:
            _check_no_scan()
            engine = get_engine()
            text, stats = engine.transcribe(f.name)
    if not text:
        raise HTTPException(status_code=422, detail="I could not hear a question. Please try again.")
    return {"text": text, "audio_s": round(seconds, 2), "stats": stats, "model_load_s": engine.load_s}


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    voice: str | None = None


@app.get("/api/voices")
def voices() -> dict:
    from backend.app.voice.speech import DEFAULT_VOICE, VOICES

    return {"default": DEFAULT_VOICE, "voices": [{"id": k, "label": v[0]} for k, v in VOICES.items()]}


@app.post("/api/speak")
def speak(req: SpeakRequest) -> Response:
    """Read a checked answer aloud with the local Kokoro voice. Returns audio/wav; timings in X-Voice-Stats."""
    from backend.app.voice.speech import DEFAULT_VOICE, speak as tts

    _check_no_scan()
    with _llm_lock:
        _check_no_scan()
        data, stats = tts(req.text, req.voice or DEFAULT_VOICE)
    return Response(content=data, media_type="audio/wav", headers={"X-Voice-Stats": json.dumps(stats)})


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
    impression: dict = {}
    if DEMO_REPORTS_JSON.exists():
        rg = json.loads(DEMO_REPORTS_JSON.read_text())
        for split in ("validation", "training"):
            for item in rg.get(split, []):
                if "amos_0155" in item.get("image", ""):
                    report_sections = item.get("labels", {}).get("report", {}).get("findings", {})
                    impression = item.get("labels", {}).get("report", {}).get("impression", {})
                    break
            if report_sections:
                break

    return {"id": "amos_0155", "organs": organs, "report_sections": report_sections, "impression": impression}


@app.post("/api/demo/amos_0155/process")
def demo_amos_0155_process() -> dict:
    """Demo button: process AMOS 0155 from scratch. Replaces the earlier amos_0155 session (mask, summary, chat)."""
    meta = demo_amos_0155_meta()  # 404 if the raw demo files are missing
    sections = meta["report_sections"]
    if not sections:
        raise HTTPException(status_code=404, detail="AMOS 0155 report not found in data/raw/")
    sid = "amos_0155"
    with _scan_start():  # a running answer about the old session ends first; only then is it deleted
        t0 = time.perf_counter()
        _remove_scan_files(sid)
        up = UPLOADS_DIR / sid
        up.mkdir(parents=True)
        ct_path, rep_path = up / "ct.nii.gz", up / "report.json"
        shutil.copyfile(DEMO_CT, ct_path)
        rep_path.write_text(json.dumps({"findings": sections, "impression": meta["impression"]}, ensure_ascii=False))
        copy_s = round(time.perf_counter() - t0, 2)
        _start_pipeline(sid, ct_path, rep_path)
    return {"session_id": sid, "upload_s": copy_s, "ct_mb": round(ct_path.stat().st_size / 1e6, 1)}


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

app.mount("/classic", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="classic")
app.mount("/", StaticFiles(directory=str(WEB_DIST if (WEB_DIST / "index.html").exists() else FRONTEND_DIR), html=True), name="frontend")
