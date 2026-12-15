"""Findings stage: believable marks only, and a session still opens when VoxTell is missing.

Needs the amos_0144 session (scripts/run_pipeline.py ... --session-id amos_0144).
    PYTHONPATH=. python -m tests.test_findings_marks
"""
import json
import shutil
import tempfile
from pathlib import Path

import numpy as np

from backend.app.findings import marks

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "data/sessions/amos_0144"


def main() -> None:
    # 1. density rules (values measured on amos_0144 marks)
    assert marks.density_ok("cyst", np.array([5, 18, 59.0]), organ_median=79)          # liver cyst
    assert not marks.density_ok("diverticulum", np.array([-100, -80, -21, 33.0]), 22)  # bowel next to the bladder
    assert marks.density_ok("bulla", np.array([-612.0]), 0) and not marks.density_ok("bulla", np.array([30.0]), 0)
    assert not marks.density_ok("lung lesion", np.array([-668.0]), 0)                   # lung air, not a nodule
    assert not marks.density_ok("stone", np.array([40.0]), 0)

    assert marks.density_ok("lung lesion", np.array([-605.0]), 0, tiny=True) and not marks.density_ok("lung lesion", np.array([-668.0]), 0, tiny=True)
    assert marks.density_ok("atelectasis", np.array([-654.0]), 0) and not marks.density_ok("atelectasis", np.array([-850.0]), 0)

    # 1b. clean(): one lung block of 60x60x60 mm; a big wrong part (air) with a small dense rest is refused, 3 mm nodule may measure 7
    class Fake(marks.Scan):
        def __init__(self):
            self.ct, self.seg = np.full((60, 60, 60), -850, np.int16), np.ones((60, 60, 60), np.uint8)
            self.organs, self.zooms, self.ml = {"lung": {"label_id": 1}}, (1.0, 1.0, 1.0), 0.001
    sc, raw = Fake(), np.zeros((60, 60, 60), bool)
    raw[5:25, 5:25, 5:25] = True
    raw[40:44, 40:44, 40:44] = True
    sc.ct[40:44, 40:44, 40:44] = 0
    it = {"name": "atelectasis", "organs": ["lung"], "size_mm": None, "text": "mild atelectasis"}
    assert marks.clean(raw, it, sc)[1] == "only a small rest of the mark is believable"
    sc.ct[5:25, 5:25, 5:25] = -650
    assert marks.clean(raw, it, sc)[1] == "shown"
    ball = np.zeros_like(raw)
    ball[30:37, 30:37, 30:37] = True
    sc.ct[ball] = -600
    nod = {"name": "lung lesion", "organs": ["lung"], "size_mm": 3.0, "text": "a nodule of 3 mm"}
    assert marks.clean(ball, nod, sc)[1] == "shown" and "size" in marks.clean(ball, {**nod, "size_mm": 1.5}, sc)[1]

    bul, big = {"name": "bulla", "organs": ["lung"], "size_mm": None, "text": "a bulla"}, np.zeros_like(raw)
    big[5:35, 5:35, 5:15] = True
    sc.ct[:] = -850
    assert marks.clean(big, bul, sc)[1] == "it marked ordinary lung, not a bulla"
    sc.ct[big] = -980
    assert marks.clean(big, bul, sc)[1] == "shown"

    # 2. the real run: liver + kidney cyst shown, wrong TB and bladder marks NOT shown
    r = json.loads((S / "findings.json").read_text())
    by = {(it["name"], tuple(sorted(it["organs"]))): it for it in r["items"] if it["kind"] == "focal"}
    assert by[("cyst", ("liver",))].get("label"), "liver cyst should be shown"
    # MedGemma lists the findings: the kidney cysts are in "both kidneys", as the report says
    assert by[("cyst", ("kidney_left", "kidney_right"))].get("label"), "kidney cyst should be shown"
    for name in ("lung lesion", "diverticulum", "stone"):
        it = next(i for i in r["items"] if i["name"] == name)
        assert not it.get("label") and it["message"] == marks.NOT_MARKED, (name, it.get("status"))
    assert [c["title"] for c in r["cards"]][2] == "Multiple hepatic cysts."
    assert all(it.get("centre_vox") for it in r["items"] if it["kind"] != "text" and it["organs"])

    # 3. VoxTell missing -> no crash, every spot "could not mark", organs and cards still there
    d = Path(tempfile.mkdtemp())
    for f in ("ct.nii.gz", "seg.nii.gz"):
        shutil.copy(S / f, d / f)
    old, marks.VOXTELL_PY = marks.VOXTELL_PY, "/nonexistent/python"
    try:
        res = marks.build_findings(d, json.loads((S / "report_sentences.json").read_text()),
                                   json.loads((S / "report_impression.json").read_text()), json.loads((S / "organs.json").read_text()))
    finally:
        marks.VOXTELL_PY = old
    assert res["error"] and res["shown"] == 0 and (d / "findings.nii.gz").exists() and len(res["cards"]) == 10
    assert all(it["message"] == marks.NOT_MARKED for it in res["items"] if it["kind"] == "focal" and it["organs"])
    shutil.rmtree(d)
    print(f"PASSED findings: {r['shown']}/{r['spots']} spots shown on amos_0144, fallback without VoxTell works")


if __name__ == "__main__":
    main()
