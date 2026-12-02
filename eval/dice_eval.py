"""Dice of TotalSegmentator (fast, mps) vs AMOS2 ground-truth labels, per shared organ.

For each case: use data/sessions/<id>/seg.nii.gz if present, else preprocess + segment the AMOS2
image into data/processed/dice_eval/<id>/. Ground truth is canonicalized to RAS (same as ct.nii.gz).

- Kidney Dice unions TotalSegmentator's kidney + kidney_cyst labels (AMOS kidneys include cysts).
- AMOS label 15 "prostate/uterus" is skipped (TotalSegmentator has prostate only, sex unknown).
- Organs absent in both GT and prediction are skipped, not scored 1.0.
- `dice_zcrop` restricts both masks to the GT organ's axial (z) slice range; it shows how much
  of a low raw Dice comes from GT annotations stopping earlier (e.g. aorta/esophagus in chest).

    python -m eval.dice_eval [--cases amos_0155 amos_0001 ...]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import nibabel as nib
import numpy as np

from backend.app.ct.preprocess import preprocess_ct
from backend.app.ct.segment import class_map_total, segment_ct

ROOT = Path(__file__).resolve().parents[1]
AMOS2 = ROOT / "data" / "raw" / "AMOS2" / "amos22"
OUT = ROOT / "data" / "processed" / "dice_eval"
DEFAULT_CASES = ["amos_0155", "amos_0001", "amos_0004", "amos_0005", "amos_0006"]

# AMOS2 label id -> (organ name, TotalSegmentator keys to union)
AMOS_TO_TS = {
    1: ("spleen", ["spleen"]),
    2: ("kidney_right", ["kidney_right", "kidney_cyst_right"]),
    3: ("kidney_left", ["kidney_left", "kidney_cyst_left"]),
    4: ("gallbladder", ["gallbladder"]),
    5: ("esophagus", ["esophagus"]),
    6: ("liver", ["liver"]),
    7: ("stomach", ["stomach"]),
    8: ("aorta", ["aorta"]),  # dataset.json typo "arota"
    9: ("inferior_vena_cava", ["inferior_vena_cava"]),  # AMOS "postcava"
    10: ("pancreas", ["pancreas"]),
    11: ("adrenal_gland_right", ["adrenal_gland_right"]),
    12: ("adrenal_gland_left", ["adrenal_gland_left"]),
    13: ("duodenum", ["duodenum"]),
    14: ("urinary_bladder", ["urinary_bladder"]),
}


def dice(a: np.ndarray, b: np.ndarray) -> float:
    s = int(a.sum()) + int(b.sum())
    return 2.0 * int(np.logical_and(a, b).sum()) / s if s else float("nan")


def _find(sub: str, case: str) -> Path:
    for split in ("Tr", "Va"):
        p = AMOS2 / f"{sub}{split}" / f"{case}.nii.gz"
        if p.exists():
            return p
    raise FileNotFoundError(f"{case} not in AMOS2 {sub}Tr/{sub}Va")


def get_prediction(case: str) -> nib.Nifti1Image:
    session_seg = ROOT / "data" / "sessions" / case / "seg.nii.gz"
    if session_seg.exists():
        return nib.load(str(session_seg))
    d = OUT / case
    seg = d / "seg.nii.gz"
    if not seg.exists():
        d.mkdir(parents=True, exist_ok=True)
        preprocess_ct(_find("images", case), d / "ct.nii.gz")
        print(f"  segmenting {case} ... {segment_ct(d / 'ct.nii.gz', seg)['wall_s']}s")
    return nib.load(str(seg))


def eval_case(case: str, name_to_id: dict[str, int]) -> dict[str, dict]:
    pred_img = get_prediction(case)
    gt_img = nib.as_closest_canonical(nib.load(str(_find("labels", case))))
    if gt_img.shape != pred_img.shape or not np.allclose(gt_img.affine, pred_img.affine, atol=1e-3):
        raise RuntimeError(f"{case}: GT and prediction grids differ")
    gt = np.asanyarray(gt_img.dataobj).astype(np.uint8)
    pred = np.asanyarray(pred_img.dataobj).astype(np.uint8)

    rows = {}
    for amos_id, (organ, ts_keys) in AMOS_TO_TS.items():
        g = gt == amos_id
        p = np.isin(pred, [name_to_id[k] for k in ts_keys])
        if not g.any() and not p.any():
            continue
        row = {"dice": dice(g, p), "dice_zcrop": float("nan"), "gt_vox": int(g.sum()), "pred_vox": int(p.sum())}
        if g.any():
            z = np.where(g.any(axis=(0, 1)))[0]
            row["dice_zcrop"] = dice(g[..., z[0] : z[-1] + 1], p[..., z[0] : z[-1] + 1])
        rows[organ] = row
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="+", default=DEFAULT_CASES)
    args = ap.parse_args()

    name_to_id = {v: k for k, v in class_map_total().items()}
    results = {}
    for case in args.cases:
        print(f"[{case}]")
        results[case] = eval_case(case, name_to_id)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dice.json").write_text(json.dumps(results, indent=2))

    def fmt(x: float) -> str:
        return "–" if np.isnan(x) else f"{x:.3f}"

    print(f"\n| Organ | {' | '.join(args.cases)} | Mean | Median | Mean (z-crop) |")
    print("|---|" + "---:|" * (len(args.cases) + 3))
    for organ, _ in AMOS_TO_TS.values():
        vals = [results[c].get(organ, {}).get("dice", float("nan")) for c in args.cases]
        zvals = [results[c].get(organ, {}).get("dice_zcrop", float("nan")) for c in args.cases]
        print(
            f"| {organ} | {' | '.join(fmt(v) for v in vals)} | **{fmt(np.nanmean(vals))}** | {fmt(np.nanmedian(vals))} | "
            f"{fmt(np.nanmean(zvals))} |"
        )
    print(f"\nSaved {OUT / 'dice.json'}")


if __name__ == "__main__":
    main()
