"""Phase 1 tests: CT preprocessing sanity, PDF/TXT report extraction, sentence splitting, and 3-case pipeline."""

from __future__ import annotations

import json
import tempfile
import textwrap
from pathlib import Path

import nibabel as nib
import numpy as np

from backend.app.ct.preprocess import preprocess_ct, save_orientation_preview
from backend.app.report.extract import extract_report_text
from backend.app.report.sentences import split_report_sentences
from backend.app.session.store import SessionStore
from scripts.run_pipeline import run_pipeline

ROOT = Path(__file__).resolve().parents[1]
AMOS_JSON = ROOT / "data" / "raw" / "AMOS-MM" / "report_generation_train_val.json"
PREVIEW_DIR = ROOT / "data" / "processed" / "p1_sanity"

# 3 diverse AMOS cases: int16 with -2048 FOV padding, float32 768x768, and full 3-section amos_0155
TEST_CASES = ["amos_0155", "amos_0001", "amos_0004"]


def _load_amos_cases(case_ids: list[str]) -> list[tuple[str, Path, dict]]:
    rg = json.loads(AMOS_JSON.read_text(encoding="utf-8"))
    wanted = set(case_ids)
    found: dict[str, tuple[Path, dict]] = {}
    for split in ("training", "validation"):
        for item in rg.get(split, []):
            stem = Path(item["image"]).name.replace(".nii.gz", "")
            if stem in wanted and stem not in found:
                ct_path = ROOT / "data" / "raw" / "AMOS-MM" / item["image"].lstrip("./")
                findings = item["labels"]["report"]["findings"]
                found[stem] = (ct_path, findings)
    assert len(found) == len(case_ids), f"Missing AMOS cases: {wanted - set(found)}"
    return [(cid, found[cid][0], found[cid][1]) for cid in case_ids]


def write_pdf(path: Path, text: str) -> None:
    """A plain one-page PDF, lines wrapped at 90 characters (matplotlib, so no extra package is needed)."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    lines = [w for ln in text.split("\n") for w in (textwrap.wrap(ln, 90) or [""])]
    fig = Figure(figsize=(8.3, 11.7))
    for i, ln in enumerate(lines):
        fig.text(0.08, 0.95 - i * 0.018, ln, fontsize=9)
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        fig.savefig(path, format="pdf")


def test_pdf_and_sentence_splitter() -> None:
    sample_txt = (
        "CHEST:\n"
        "A 6.5 mm nodule is noted in the right upper lobe. No pleural effusion is seen.\n\n"
        "ABDOMEN:\n"
        "The liver is normal in size (approx. 14.2 cm). A 6.5 mm low-density cystic lesion is observed "
        "in the right kidney. Dr. Smith noted no free fluid.\n\n"
        "PELVIS:\n"
        "A soft tissue mass is observed, approx. 52mm×58mm×57mm with 47HU. Bladder wall is unremarkable.\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "sample_report.pdf"
        write_pdf(pdf_path, sample_txt)

        extracted = extract_report_text(pdf_path)
        sents = split_report_sentences(extracted)

    ids = [s["id"] for s in sents]
    assert ids == ["C1", "C2", "A1", "A2", "A3", "P1", "P2"], f"Unexpected sentence IDs: {ids} -> {sents}"
    assert "6.5 mm" in sents[0]["text"]
    assert "14.2 cm" in sents[2]["text"]
    assert "Dr. Smith" in sents[4]["text"]
    print(f"PDF & sentence splitter OK: {len(sents)} sentences ({ids})")


def test_three_amos_sessions() -> None:
    cases = _load_amos_cases(TEST_CASES)
    store = SessionStore()

    for cid, ct_path, findings in cases:
        with tempfile.TemporaryDirectory() as tmp:
            rep_txt = Path(tmp) / f"{cid}_report.txt"
            parts = [f"{sec.upper()}:\n{txt.strip()}" for sec, txt in findings.items() if txt and txt.strip()]
            rep_txt.write_text("\n\n".join(parts) + "\n", encoding="utf-8")

            preview_png = PREVIEW_DIR / f"{cid}_orientation.png"
            summary = run_pipeline(
                ct_path=ct_path,
                report_path=rep_txt,
                session_id=cid,
                preview_png=preview_png,
            )

        # Verify output files & orientation/HU invariants
        ct_out = store.file_path(cid, "ct.nii.gz")
        img = nib.load(str(ct_out))
        ax = nib.aff2axcodes(img.affine)
        assert ax == ("R", "A", "S"), f"{cid}: expected RAS, got {ax}"
        assert img.get_data_dtype() == np.int16, f"{cid}: expected int16, got {img.get_data_dtype()}"

        prep = summary["preprocess"]
        assert prep["hu_p01"] <= -800.0, f"{cid}: implausible air HU p01={prep['hu_p01']}"
        assert prep["hu_p99"] >= 150.0, f"{cid}: implausible high HU p99={prep['hu_p99']}"
        assert preview_png.exists() and preview_png.stat().st_size > 10_000

        sents = store.read_json(cid, "report_sentences.json")
        timings = store.read_json(cid, "timings.json")
        assert len(sents) > 0
        assert {"preprocess", "segment", "organ_index", "report_extract"} <= set(timings["stages"])
        assert store.file_path(cid, "seg.nii.gz").exists() and summary["num_organs"] > 0

        print(
            f"[{cid}] {prep['orig_orientation']}->{prep['orientation']} | "
            f"shape={prep['shape']} spacing={prep['spacing_mm']} | "
            f"{prep['orig_dtype']}->{prep['dtype']} | "
            f"HU=[{prep['hu_min']}, {prep['hu_max']}] (p01={prep['hu_p01']}, p99={prep['hu_p99']}) | "
            f"sents={len(sents)} {summary['sections']} | "
            f"prep={summary['preprocess_s']}s | preview={preview_png.name}"
        )


def run() -> None:
    test_pdf_and_sentence_splitter()
    test_three_amos_sessions()
    print("Phase 1 sanity tests PASSED.")


if __name__ == "__main__":
    run()
