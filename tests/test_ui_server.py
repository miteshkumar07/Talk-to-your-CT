"""Smoke test for the local UI & NiiVue static server."""

from fastapi.testclient import TestClient

from backend.app.main import app


def run() -> None:
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["niivue_installed"] is True

    r_index = client.get("/")
    assert r_index.status_code == 200
    # React build (web/dist) when it exists, else the classic page
    assert '<div id="root">' in r_index.text or "/vendor/niivue/niivue.umd.js" in r_index.text
    r_classic = client.get("/classic/")
    assert r_classic.status_code == 200 and "/vendor/niivue/niivue.umd.js" in r_classic.text

    r_nv = client.get("/vendor/niivue/niivue.umd.js")
    assert r_nv.status_code == 200
    assert len(r_nv.content) > 500_000

    r_sessions = client.get("/api/sessions")
    assert r_sessions.status_code == 200
    assert "sessions" in r_sessions.json()

    r_bad = client.get("/api/sessions/..%2Fclinical_private/status")
    assert r_bad.status_code in (400, 404)

    # Upload validation (fast: rejected before the pipeline starts, nothing is written)
    r_up = client.post("/api/sessions", files={"ct": ("scan.txt", b"x"), "report": ("r.txt", b"Chest: ok.")})
    assert r_up.status_code == 400 and "NIfTI" in r_up.json()["detail"]
    r_up = client.post("/api/sessions", files={"ct": ("scan.nii.gz", b"x"), "report": ("r.docx", b"x")})
    assert r_up.status_code == 400 and "Report" in r_up.json()["detail"]
    ready = [x["id"] for x in r_sessions.json()["sessions"] if x["stage"] == "ready"]
    if ready:  # a fresh copy of the project has no processed scan yet
        st = client.get(f"/api/sessions/{ready[0]}/status").json()
        assert st["stage"] == "ready" and {"preprocess", "segment", "organ_index", "report"} <= set(st["done_s"])  # + "findings" when VoxTell ran

    r_demo = client.get("/api/demo/amos_0155/meta")
    assert r_demo.status_code == 200
    meta = r_demo.json()
    assert len(meta["organs"]) == 15
    assert set(meta["report_sections"].keys()) == {"chest", "abdomen", "pelvis"}

    print(
        f"UI server smoke test OK: NiiVue={len(r_nv.content)//1024} KB, "
        f"demo_organs={len(meta['organs'])}, report_sections={list(meta['report_sections'].keys())}"
    )


if __name__ == "__main__":
    run()
