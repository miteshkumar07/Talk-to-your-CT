"""VoxTell against real ground truth: one ReXGroundingCT scan (MICCAI 2026 val, masks newer than VoxTell's weights).

Two ways, one after the other (never two models at once), plus a third with --air:
  app       = the app's own pipeline: CT + report -> organs -> VoxTell near the organ -> believable marks only
  raw       = the exact ground-truth sentence as prompt, whole chest, scan as delivered
  air       = (--air) same as raw, but the padding outside the scan circle (-8192) set to air (-1024)
Nothing is written to data/sessions.

    PYTHONPATH=. python eval/voxtell_rexgrounding.py train_2617_b_2 [more scans] [--air]     (env ct)
Output: data/processed/rexgrounding/<scan>/{app,raw,air}/, gt.nii.gz (4D, RAS)
"""

import json
import subprocess
import sys
from pathlib import Path

import nibabel as nib
import numpy as np

from backend.app.findings.marks import VOXTELL_PY
from eval.voxtell_experiment import ROOT, body_box
from scripts.run_pipeline import run_pipeline


def child(*args: str) -> None:
    r = subprocess.run([VOXTELL_PY, *args], cwd=ROOT, capture_output=True, text=True)
    print(r.stdout.strip(), flush=True)
    if r.returncode:
        raise SystemExit(r.stderr[-1500:])


def main(scan: str, with_air: bool = False) -> None:
    src, out = ROOT / "data/raw/ReXGroundingCT" / scan, ROOT / "data/processed/rexgrounding" / scan
    out.mkdir(parents=True, exist_ok=True)
    rep = json.loads((src / "report.json").read_text())
    txt = out / "report_input.txt"
    txt.write_text(f"CHEST:\n{rep['Findings_EN'].strip()}\n\nIMPRESSION:\n" + rep["Impressions_EN"].strip().replace(".  ", ".\n") + "\n")
    if not (out / "app" / "findings.json").exists():
        print(json.dumps(run_pipeline(src / "ct_raw.nii.gz", txt, session_id="app", sessions_dir=out), indent=1), flush=True)

    raw = nib.load(src / "ct_raw.nii.gz")
    ct_file = out / "app" / "ct.nii.gz"
    img = nib.load(ct_file)
    ct = np.asanyarray(img.dataobj)
    gt = np.moveaxis(np.asanyarray(nib.load(src / "gt_raw.nii.gz").dataobj), 0, -1)  # mask has no affine: same grid as the raw CT
    gt = nib.as_closest_canonical(nib.Nifti1Image(gt, raw.affine))
    assert gt.shape[:3] == ct.shape and np.allclose(gt.affine, img.affine)
    nib.save(gt, out / "gt.nii.gz")
    air_file = out / "ct_air.nii.gz"
    nib.save(nib.Nifti1Image(np.maximum(ct, -1024).astype(np.int16), img.affine, img.header), air_file)

    texts = json.loads((src / "findings.json").read_text())["findings"]
    vec, box = out / "qwen.npz", body_box(ct)
    child("backend/app/findings/voxtell_embed.py", str(vec), *texts.values())
    for name, f in (("raw", ct_file), ("air", air_file))[: 2 if with_air else 1]:
        job = out / f"job_{name}.json"
        job.write_text(json.dumps({"ct": str(f), "out": str(out / name), "half": True, "groups": [
            {"name": "body", "box": box, "prompts": {f"f{k}": t for k, t in texts.items()}, "vectors": str(vec)}]}))
        print("==", name, flush=True)
        child("backend/app/findings/voxtell_run.py", str(job))


if __name__ == "__main__":
    for scan_name in [a for a in sys.argv[1:] if not a.startswith("--")]:
        print("#####", scan_name, flush=True)
        main(scan_name, "--air" in sys.argv)
