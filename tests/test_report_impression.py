"""The impression is read apart from the findings (AMOS-MM JSON, demo JSON, text).

    PYTHONPATH=. python -m tests.test_report_impression
"""
import json
import tempfile
from pathlib import Path

from backend.app.report.extract import extract_impression, extract_report_text

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    d = Path(tempfile.mkdtemp())
    data = json.loads((ROOT / "data/raw/AMOS-MM/report_generation_train_val.json").read_text())
    e = next(x for x in data["training"] + data["validation"] if x["image"].endswith("amos_0144.nii.gz"))
    (d / "a.json").write_text(json.dumps(e))
    imp = extract_impression(d / "a.json")
    assert list(imp) == ["chest", "abdomen", "pelvis"] and imp["abdomen"][0] == "Multiple hepatic cysts.", imp
    assert "hepatic cysts" not in extract_report_text(d / "a.json")  # findings text has no impression in it

    rep = e["labels"]["report"]
    (d / "b.json").write_text(json.dumps({"findings": rep["findings"], "impression": rep["impression"]}))  # demo button
    assert extract_impression(d / "b.json") == imp and extract_report_text(d / "b.json") == extract_report_text(d / "a.json")
    (d / "c.json").write_text(json.dumps(rep["findings"]))  # old format: findings only
    assert extract_impression(d / "c.json") == {}

    (d / "c.txt").write_text("CHEST:\nThe lungs are clear.\n\nIMPRESSION:\n1. Multiple hepatic cysts.\n2. Renal cysts.\n")
    assert extract_report_text(d / "c.txt") == "CHEST:\nThe lungs are clear."
    assert extract_impression(d / "c.txt") == {"impression": ["Multiple hepatic cysts.", "Renal cysts."]}
    (d / "d.txt").write_text("CHEST:\nThe lungs are clear.")
    assert extract_impression(d / "d.txt") == {}
    print("PASSED impression read from AMOS JSON, demo JSON and text;", sum(map(len, imp.values())), "lines for amos_0144")


def report_endpoint() -> None:
    """The Report tab gets the impression with the same ids (I1, I2...) the chat cites."""
    if not (ROOT / "data/sessions/amos_0155/report_impression.json").exists():
        return print("SKIPPED report endpoint (no amos_0155 session)")
    from fastapi.testclient import TestClient

    from backend.app.llm.chat import impression_lines
    from backend.app.main import app
    from backend.app.session.store import SessionStore

    r = TestClient(app).get("/api/sessions/amos_0155/report").json()
    chat_ids = [(x["id"], x["text"]) for x in impression_lines(SessionStore(ROOT / "data/sessions"), "amos_0155")]
    assert [(x["id"], x["text"]) for x in r["impression"]] == chat_ids and r["sentences"], r
    print("PASSED report endpoint:", len(r["impression"]), "impression lines,", len(r["sentences"]), "findings sentences")


if __name__ == "__main__":
    main()
    report_endpoint()
