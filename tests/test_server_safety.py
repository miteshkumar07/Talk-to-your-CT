"""Server safety: one scan at a time, interrupted scans, upload checks, damaged files, other websites.

    PYTHONPATH=. /opt/miniconda3/envs/ct/bin/python -m tests.test_server_safety [test names]

Everything runs in a temporary folder with a fake organ step (it sleeps) and fake models: nothing is segmented,
no model is loaded, and the real data/sessions and data/uploads are never touched. The last test starts a real
server on port 8774 (PORT_TEST changes it) to check that stopping it also stops the scan.
"""

from __future__ import annotations

import gzip
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import nibabel as nib
import numpy as np
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.ct.preprocess import CT_UNREADABLE, check_ct_file, preprocess_ct
from backend.app.ct.segment import segment_ct
from backend.app.llm import chat, engine, summary
from backend.app.session.store import SessionStore
from backend.app.voice import speech

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("PORT_TEST", 8774))
REPORT = b"FINDINGS:\nChest: The lungs are clear.\n\nIMPRESSION:\nNormal chest."

# The real run_pipeline.py, but the organ step starts a sleeping child and waits for the file "go" ("ok" or "fail").
FAKE_PIPELINE = f'''
import subprocess, sys, time
sys.path.insert(0, {str(ROOT)!r})
import nibabel as nib, numpy as np
from scripts import run_pipeline as rp

def fake_segment(ct, seg):
    child = subprocess.Popen(["sleep", "300"])
    (ct.parent / "child.pid").write_text(str(child.pid))
    go = ct.parent / "go"
    while not go.exists():
        time.sleep(0.05)
    child.kill()
    if go.read_text() == "fail":
        raise RuntimeError("fake organ step failed")
    nib.save(nib.Nifti1Image(np.ones(nib.load(str(ct)).shape, np.uint8), np.eye(4)), str(seg))
    return {{"peak_rss_gb": 3.5}}

rp.segment_ct = fake_segment
rp.write_organs_json = lambda seg, out: out.write_text("{{}}") and {{}}
rp.build_findings = lambda *a: {{"times": {{"voxtell_peak_rss_gb": 5.5}}, "spots": 0, "shown": 0, "error": None}}
rp.main()
'''


def ct_bytes(shape=(40, 40, 12), zipped=True, constant=False) -> bytes:
    data = np.full(shape, 7, np.int16) if constant else np.random.default_rng(0).integers(-1000, 1000, shape).astype(np.int16)
    raw = nib.Nifti1Image(data, np.diag([2.0, 2.0, 3.0, 1.0])).to_bytes()
    return gzip.compress(raw) if zipped else raw


def wait_for(check, what: str, seconds: float = 30):
    end = time.time() + seconds
    while time.time() < end:
        if value := check():
            return value
        time.sleep(0.05)
    raise AssertionError(f"waited {seconds} s for: {what}")


def alive(pid: int) -> bool:
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


@contextmanager
def server():
    """A TestClient on temporary folders. The scans it started are stopped at the end."""
    with tempfile.TemporaryDirectory(dir=ROOT / "data" / "processed" / "test_server") as tmp:
        t = Path(tmp)
        script = t / "run_pipeline.py"
        script.write_text(FAKE_PIPELINE)
        (t / "sessions").mkdir(), (t / "uploads").mkdir()
        with patch.multiple(main, SESSIONS_DIR=t / "sessions", UPLOADS_DIR=t / "uploads", PIPELINE_SCRIPT=script, _running={}), \
                patch.object(engine, "release_engine", lambda: True), patch.object(speech, "release_tts", lambda: True):
            try:
                yield TestClient(main.app), t
            finally:
                main._stop_scans()


def upload(c: TestClient, name="scan.nii.gz", ct=None, report=REPORT, rep_name="r.txt", **form):
    return c.post("/api/sessions", files={"ct": (name, ct or ct_bytes()), "report": (rep_name, report)}, data=form)


def stage(c: TestClient, sid: str) -> str:
    return c.get(f"/api/sessions/{sid}/status").json()["stage"]


def segmenting(c, t, sid):
    wait_for(lambda: (t / "sessions" / sid / "child.pid").exists(), "the organ step")
    assert stage(c, sid) == "segment"
    return int((t / "sessions" / sid / "child.pid").read_text())


def make_session(t: Path, sid: str, **files: str) -> Path:
    d = t / "sessions" / sid
    d.mkdir(parents=True)
    for name, text in files.items():
        (d / name.replace("__", ".")).write_text(text)
    return d


def test_one_scan_and_no_model():
    """two uploads at once start one scan; nothing loads a model while it runs, also after a server restart."""
    loads = []
    fake = SimpleNamespace(load_s=0, transcribe=lambda f: ("hi", {}))
    with server() as (c, t), patch.object(engine, "get_engine", lambda: loads.append(1) or fake), patch.object(engine, "_engine", None), \
            patch.object(speech, "speak", lambda *a: loads.append(1) or (b"", {})), \
            patch.object(chat, "answer_question", lambda *a: {"answer": "x"}), patch.object(summary, "read_cached", lambda *a: None):
        make_session(t, "old", report_sentences__json="[]")
        answers = []
        threads = [threading.Thread(target=lambda: answers.append(upload(c))) for _ in range(4)]
        [x.start() for x in threads], [x.join() for x in threads]
        assert sorted(a.status_code for a in answers) == [200, 409, 409, 409], [a.text for a in answers]
        sid = next(a for a in answers if a.status_code == 200).json()["session_id"]
        assert [p.name for p in (t / "uploads").iterdir()] == [sid], "refused uploads are cleaned up"
        segmenting(c, t, sid)

        def all_refused():
            wav = subprocess.run([sys.executable, "-c", "import wave,sys;w=wave.open(sys.stdout.buffer,'wb');w.setnchannels(1);"
                                  "w.setsampwidth(2);w.setframerate(16000);w.writeframes(b'\\0'*32000);w.close()"], capture_output=True).stdout
            for r in (c.post("/api/sessions/old/chat", json={"question": "hi"}), c.get("/api/sessions/old/summary"),
                      c.post("/api/speak", json={"text": "hi"}), c.post("/api/transcribe", files={"audio": ("a.wav", wav)})):
                assert r.status_code == 409 and r.json()["detail"] == main.SCAN_RUNNING, r.text
            assert c.post("/api/warmup").json()["reason"] == "a scan is processing"
            assert upload(c).status_code == 409 and c.delete(f"/api/sessions/{sid}").status_code == 409

        all_refused()
        ours = dict(main._running)
        main._running.clear()  # as after a server restart: only pipeline.pid is left
        assert stage(c, sid) == "segment"
        all_refused()
        # the same number in another session, or of another program, does not count
        d = make_session(t, "other", pipeline__pid=str(ours[sid].pid), status__json='{"stage": "segment"}')
        assert stage(c, "other") == "error"
        (d / "pipeline.pid").write_text(str(os.getpid()))
        assert stage(c, "other") == "error"
        main._running.update(ours)
        assert not loads
        (t / "sessions" / sid / "go").write_text("ok")
        wait_for(lambda: ours[sid].poll() is not None, "the end of the scan")
        assert stage(c, sid) == "ready" and not (t / "sessions" / sid / "pipeline.pid").exists()
        assert c.post("/api/sessions/old/chat", json={"question": "hi"}).status_code == 200 and loads
        assert c.delete(f"/api/sessions/{sid}").json()["detail"] == "Finished scans are not deleted here."
        stages = json.loads((t / "sessions" / sid / "timings.json").read_text())["stages"]
        assert stages["segment"]["peak_rss_gb"] == 3.5 and stages["findings"]["peak_rss_gb"] == 5.5
        assert "child" in stages["segment"]["peak_rss_is"] and stages["organ_index"]["peak_rss_is"] == "process peak so far"


def test_question_waiting_for_the_lock():
    """a question that waited behind another one is refused when a scan started meanwhile."""
    with server() as (c, t), patch.object(engine, "get_engine", lambda: 1 / 0):
        make_session(t, "old", report_sentences__json="[]")
        answer, real, calls = [], main._running_scan, []
        with patch.object(main, "_running_scan", lambda: calls.append(1) or real()):
            main._llm_lock.acquire()
            try:
                th = threading.Thread(target=lambda: answer.append(c.post("/api/sessions/old/chat", json={"question": "hi"})))
                th.start()
                wait_for(lambda: calls, "the first check")
                sleeper = subprocess.Popen(["sleep", "60"], start_new_session=True)
                main._running["x"] = sleeper
            finally:
                main._llm_lock.release()
            th.join()
        assert answer[0].status_code == 409 and len(calls) == 2


def test_interrupted():
    """D2 + F4: SIGTERM, kill -9 and a failing stage end as "error"; the children stop; timings name the stage."""
    with server() as (c, t):
        sid = upload(c).json()["session_id"]
        child = segmenting(c, t, sid)
        main._stop_scans()
        wait_for(lambda: not alive(child), "the end of the child", 5)
        status = json.loads((t / "sessions" / sid / "status.json").read_text())
        assert status["stage"] == "error" and status["error"] == main.INTERRUPTED  # written by the pipeline itself
        failed = json.loads((t / "sessions" / sid / "timings.json").read_text())["stages"]["segment"]
        assert failed["error"] == main.INTERRUPTED and failed["wall_s"] >= 0
        assert "segment" not in c.get(f"/api/sessions/{sid}/status").json()["done_s"]
        assert c.delete(f"/api/sessions/{sid}").json() == {"deleted": sid}
        assert not (t / "sessions" / sid).exists() and not (t / "uploads" / sid).exists()

        sid = upload(c).json()["session_id"]
        segmenting(c, t, sid)
        os.killpg(main._running[sid].pid, signal.SIGKILL)  # nothing can be written now
        main._running[sid].wait()
        for _ in range(2):  # the second time as after a server restart
            st = c.get(f"/api/sessions/{sid}/status").json()
            assert (st["stage"], st["error"]) == ("error", main.INTERRUPTED)
            assert {"id": sid, "stage": "error"} in c.get("/api/sessions").json()["sessions"]
            main._running.clear()

        sid = upload(c).json()["session_id"]
        segmenting(c, t, sid)
        (t / "sessions" / sid / "go").write_text("fail")
        main._running[sid].wait()
        assert stage(c, sid) == "error"
        assert "fake organ step" in json.loads((t / "sessions" / sid / "timings.json").read_text())["stages"]["segment"]["error"]

        d = make_session(t, "old", organs__json="{}", report_sentences__json="[]")  # before status.json existed
        assert stage(c, "old") == "partial"
        (d / "ct.nii.gz").touch(), (d / "seg.nii.gz").touch()
        assert stage(c, "old") == "ready"


def test_segment_timeout():
    """the organ step has a time limit and its child is killed (a sleeping stand-in for Python)."""
    with tempfile.TemporaryDirectory(dir=ROOT / "data" / "processed" / "test_server") as tmp:
        fake, pid = Path(tmp) / "python", Path(tmp) / "pid"
        fake.write_text(f"#!/bin/sh\necho $$ > {pid}\nexec sleep 60\n")
        fake.chmod(0o755)
        for limit in ("1", "5", "20"):  # on a busy Mac the stand-in may need longer than 1 s to start
            with patch.object(sys, "executable", str(fake)), patch.dict(os.environ, SEGMENT_TIMEOUT_S=limit):
                try:
                    segment_ct("a", "b")
                    raise AssertionError("no time limit")
                except RuntimeError as e:
                    assert f"longer than {limit} s" in str(e)
            if pid.exists() and pid.read_text():
                break
        assert not alive(int(pid.read_text()))


def test_no_cache():
    """the browser asks again for every file. FileResponse itself never answers 304, so it gets the file again."""
    with server() as (c, t):
        d = make_session(t, "s", organs__json="{}", findings__json="{}", report_sentences__json="[]", status__json='{"stage": "ready"}')
        for f in ("ct", "seg", "findings"):
            (d / f"{f}.nii.gz").write_bytes(b"x")
        for part in ("ct", "seg", "findings_mask", "findings", "organs", "report", "status"):
            r = c.get(f"/api/sessions/s/{part}")
            assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", part
        with patch.multiple(main, DEMO_CT=d / "ct.nii.gz", DEMO_SEG=d / "seg.nii.gz"):
            for part in ("ct", "seg"):
                assert c.get(f"/api/demo/amos_0155/{part}").headers["cache-control"] == "no-cache"
        first = c.get("/api/sessions/s/ct")
        assert c.get("/api/sessions/s/ct", headers={"If-None-Match": first.headers["etag"]}).status_code == 200


def test_damaged_files():
    """one damaged file breaks only itself; writing is all or nothing."""
    with server() as (c, t):
        make_session(t, "good", status__json='{"stage": "ready"}')
        for i, bad in enumerate(("{", "[]", "{}", '{"stage": "ready", "stage_started": "x"}')):
            make_session(t, f"bad{i}", status__json=bad)
            st = c.get(f"/api/sessions/bad{i}/status").json()
            assert st["stage"] == "error" and st["error"] == main.UNREADABLE
        listed = {x["id"]: x["stage"] for x in c.get("/api/sessions").json()["sessions"]}
        assert listed == {"good": "ready", **{f"bad{i}": "error" for i in range(4)}}

        store = SessionStore(t / "sessions")
        d = make_session(t, "talk", report_sentences__json="[]", chat__json='{"turns": [')
        with patch.object(engine, "get_engine", lambda: SimpleNamespace(load_s=0)), \
                patch.object(chat, "answer_question", lambda e, s, sid, *a: {"turns": len(s.read_json(sid, "chat.json")["turns"])}):
            assert c.post("/api/sessions/talk/chat", json={"question": "hi"}).json()["turns"] == 0
            assert (d / "chat.json.damaged").read_text() == '{"turns": ['
            store.write_json("talk", "chat.json", {"turns": [1]})
            assert c.post("/api/sessions/talk/chat", json={"question": "hi"}).json()["turns"] == 1  # a good one is kept

        with patch("backend.app.session.store.os.replace", side_effect=OSError("disk full")):
            try:
                store.write_json("talk", "chat.json", {"turns": []})
                raise AssertionError("the error is hidden")
            except OSError:
                pass
        assert store.read_json("talk", "chat.json") == {"turns": [1]} and not list(d.glob("*.tmp")) + list(d.glob(".*.tmp"))


def test_upload_checks():
    """a bad CT or report is refused at once, in plain words, and leaves nothing behind."""
    good = ct_bytes()
    cases = [
        (dict(ct=b"hello"), CT_UNREADABLE),
        (dict(ct=gzip.compress(b"hello")), CT_UNREADABLE),
        (dict(ct=good[: len(good) // 2]), "damaged or not complete"),
        (dict(ct=ct_bytes(zipped=False)[:5000], name="a.nii"), "damaged or not complete"),
        (dict(ct=ct_bytes((40, 40, 12, 2))), "4 dimensions"),
        (dict(ct=ct_bytes((40, 40, 12, 1))), "4 dimensions"),
        (dict(ct=ct_bytes((40, 40, 2))), "40 x 40 x 2"),
        (dict(ct=ct_bytes(constant=True)), "same value"),
        (dict(report=b" \n "), "no text"),
        (dict(report=b"{", rep_name="r.json"), "could not be read"),
        (dict(report=b"[1]", rep_name="r.json"), "could not be read"),
        (dict(report=b"no pdf", rep_name="r.pdf"), "could not be read"),
    ]
    with server() as (c, t):
        for args, words in cases:
            r = upload(c, **args)
            assert r.status_code == 400 and words in r.json()["detail"], (args.keys(), words, r.text)
            assert "/" not in r.json()["detail"].replace(".nii/", "") and "Error" not in r.json()["detail"], r.text
            assert not list((t / "uploads").iterdir()) and not list((t / "sessions").iterdir()), words

        (t / "uploads" / "scan").mkdir()  # left from an earlier try: the new one gets another name
        r = upload(c, ct=ct_bytes(zipped=False), session_id="scan")  # named .nii.gz but not zipped
        assert r.status_code == 200 and r.json()["session_id"] == "scan_2", r.text
        assert (t / "uploads" / "scan_2" / "ct.nii").exists()
        segmenting(c, t, "scan_2")
        main._stop_scans()
        zipped = t / "ct.nii.gz"
        zipped.write_bytes(good)
        check_ct_file(zipped)
        r = upload(c, name="zipped.nii", ct=good)
        assert r.status_code == 200 and (t / "uploads" / "zipped" / "ct.nii.gz").exists()


def test_demo_reset():
    """the old demo session is deleted only after the running answer has ended; a second click gives 409."""
    with server() as (c, t):
        (t / "demo.nii.gz").write_bytes(ct_bytes())
        d = make_session(t, "amos_0155", status__json='{"stage": "ready"}', chat__json="{}")
        meta = {"report_sections": {"chest": "Clear lungs."}, "impression": {}}
        with patch.object(main, "DEMO_CT", t / "demo.nii.gz"), patch.object(main, "demo_amos_0155_meta", lambda: meta):
            answers = []
            main._llm_lock.acquire()  # an answer is being written
            try:
                th = threading.Thread(target=lambda: answers.append(c.post("/api/demo/amos_0155/process")))
                th.start()
                wait_for(main._start_lock.locked, "the first click")
                assert c.post("/api/demo/amos_0155/process").status_code == 409
                assert (d / "chat.json").exists(), "deleted while an answer was running"
            finally:
                main._llm_lock.release()
            th.join()
            assert answers[0].status_code == 200 and not ((d / "chat.json").exists() and (d / "chat.json").read_text() == "{}"), "old chat kept"
            assert c.post("/api/demo/amos_0155/process").status_code == 409
            segmenting(c, t, "amos_0155")


def test_other_websites_and_ids():
    """D8 + ids: only local names and local pages; an id with a line break is refused."""
    with server() as (c, t):
        for host, code in (("localhost:8000", 200), ("127.0.0.1", 200), ("[::1]:8000", 200), ("evil.com", 400)):
            assert c.get("/api/health", headers={"Host": host}).status_code == code, host
        make_session(t, "s")
        for origin in ("https://evil.com", "null", "http://localhost.evil.com", "http://["):
            for r in (c.delete("/api/sessions/s", headers={"Origin": origin}), c.post("/api/warmup", headers={"Origin": origin})):
                assert r.status_code == 403, origin
        assert c.delete("/api/sessions/s", headers={"Origin": "http://localhost:5173"}).status_code == 200
        assert c.delete("/api/sessions/s").status_code == 404
        assert c.get("/api/sessions/s%0A/status").status_code == 400
        try:
            SessionStore(t).validate_id("s\n")
            raise AssertionError("line break accepted")
        except ValueError:
            pass


def test_position_in_header():
    """a header whose qform and sform differ: the saved CT has one position, whoever reads it."""
    with tempfile.TemporaryDirectory(dir=ROOT / "data" / "processed" / "test_server") as tmp:
        src, dst = Path(tmp) / "a.nii.gz", Path(tmp) / "b.nii.gz"
        img = nib.Nifti1Image(np.random.default_rng(0).integers(-1000, 1000, (40, 40, 12)).astype(np.int16), np.diag([-2.0, 2, 3, 1]))
        img.set_sform(np.diag([-2.0, 2, 3, 1]), 1)
        img.header.set_qform(np.array([[1.0, 0, 0, 50], [0, 1, 0, 60], [0, 0, 1, 70], [0, 0, 0, 1]]), 2)  # wins in NiiVue
        nib.save(img, src)
        assert preprocess_ct(src, dst).spacing_mm == [2.0, 2.0, 3.0]
        h = nib.load(dst).header
        assert np.allclose(h.get_qform(), h.get_sform()) and h["qform_code"] == h["sform_code"] > 0
        assert np.allclose(h.get_zooms(), [2, 2, 3])
        sheared = np.array([[2.0, 0, 0, 0], [0, 2, 1, 0], [0, 0, 3, 0], [0, 0, 0, 1]])
        nib.save(nib.Nifti1Image(np.asanyarray(img.dataobj), sheared), src)
        assert any("sheared" in w for w in preprocess_ct(src, dst).warnings)
        h = nib.load(dst).header
        assert h["qform_code"] == 0 and h["sform_code"] > 0 and np.allclose(h.get_sform(), sheared)


SERVER_MODULE = '''
from pathlib import Path
from backend.app import main
from backend.app.llm import engine
from backend.app.voice import speech
here = Path(__file__).parent
main.SESSIONS_DIR, main.UPLOADS_DIR, main.PIPELINE_SCRIPT = here / "sessions", here / "uploads", here / "run_pipeline.py"
engine.release_engine = speech.release_tts = lambda: True
app = main.app
'''


def test_stop_server():
    """SIGTERM to a real uvicorn (as start.sh sends it), with and without --reload, also stops the scan."""
    import httpx

    for extra in ([], ["--reload"]):
        with server() as (_, t):
            (t / "safety_app.py").write_text(SERVER_MODULE)
            with (t / "server.log").open("w") as log:
                proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "safety_app:app", "--app-dir", str(t), "--port", str(PORT),
                                         "--timeout-graceful-shutdown", "5", *extra, *(["--reload-dir", str(t / "uploads")] if extra else [])],
                                        cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=log, stderr=log)
            try:
                url = f"http://127.0.0.1:{PORT}"

                def up():
                    assert proc.poll() is None, (t / "server.log").read_text()[-1500:]
                    try:
                        return httpx.get(f"{url}/api/health").status_code == 200
                    except httpx.TransportError:
                        return False

                wait_for(up, "the server")
                sid = httpx.post(f"{url}/api/sessions", files={"ct": ("scan.nii.gz", ct_bytes()), "report": ("r.txt", REPORT)}, timeout=30).json()["session_id"]
                d = t / "sessions" / sid
                wait_for(lambda: (d / "child.pid").exists() and (d / "child.pid").read_text(), "the organ step")
                pids = [int((d / f).read_text()) for f in ("child.pid", "pipeline.pid")]
                assert all(map(alive, pids))
            finally:
                proc.terminate()
                proc.wait(20)
            assert not any(map(alive, pids)), "the scan survived the server"
            assert json.loads((d / "status.json").read_text())["error"] == main.INTERRUPTED


if __name__ == "__main__":
    (ROOT / "data" / "processed" / "test_server").mkdir(parents=True, exist_ok=True)
    real = [sorted(p.name for p in d.iterdir()) if d.exists() else [] for d in (main.SESSIONS_DIR, main.UPLOADS_DIR)]
    tests = [(k, f) for k, f in list(globals().items()) if k.startswith("test_") and (k in sys.argv[1:] or not sys.argv[1:])]
    for name, test in tests:
        t0 = time.perf_counter()
        test()
        print(f"ok  {name}  ({time.perf_counter() - t0:.1f} s)  {test.__doc__.splitlines()[0]}", flush=True)
    assert real == [sorted(p.name for p in d.iterdir()) if d.exists() else [] for d in (main.SESSIONS_DIR, main.UPLOADS_DIR)]
    print(f"PASSED {len(tests)} server safety tests")
