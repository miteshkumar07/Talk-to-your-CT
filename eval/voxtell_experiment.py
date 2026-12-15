"""VoxTell experiment: which way of segmenting organs and report findings is best? (the app is not changed)

Prompts were written from the report sentences before the runs. "trap" = the report says this is normal/absent, so the mask should be empty.

    PYTHONPATH=. python eval/voxtell_experiment.py            (env ct; starts each model in its own process)
same / crop_same = the bank's short prompts but with the 4-bit Qwen vectors: the fair bank-vs-Qwen comparison.
Runs per scan: bank = findings, ready-made vectors, whole body | qwen = findings, 4-bit Qwen vectors, whole body
               all = 18 organs + findings in ONE pass, Qwen vectors | crop_bank / crop_qwen = only around the organ
Output: data/processed/voxtell/<scan>/<run>/
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed" / "voxtell"
VOX = "/opt/miniconda3/envs/voxtell/bin/python"
R_LUNG = ["lung_upper_lobe_right", "lung_middle_lobe_right", "lung_lower_lobe_right"]
L_LUNG = ["lung_upper_lobe_left", "lung_lower_lobe_left"]
LUNGS = R_LUNG + L_LUNG
SPINE = [f"vertebrae_L{i}" for i in range(1, 6)] + ["hip_left", "hip_right", "sacrum"]
# finding -> (report sentence id or "trap", organs to look around, {variant: bank prompt}, {variant: free text})
FINDINGS = {
    "amos_0155": {
        "lung_mass": ("C1", R_LUNG, ["lung tumor", "lung mass", "lung cancer"],
                      ["large soft tissue mass in the right lung upper lobe", "lung tumor in the right upper lobe"]),
        "pleural_nodules": ("C3", LUNGS, ["pleural nodule", "pleural metastasis", "pleural tumor"], ["nodular lesions under the pleura of both lungs"]),
        "fluid": ("C4", R_LUNG, ["pleural effusion"], ["large pleural effusion on the right side"]),
        "consolidation": ("C5", R_LUNG, [], ["patchy consolidation in the right lung"]),
        "lymph_nodes": ("C9", ["trachea", "aorta", "esophagus"], ["enlarged mediastinal lymph node"], ["multiple enlarged lymph nodes in the mediastinum"]),
        "kidney_cyst": ("A7", ["kidney_right"], ["right kidney cyst", "kidney cyst"], ["small cyst in the right kidney"]),
        "adrenal_nodule": ("A7", ["adrenal_gland_left"], ["left adrenal mass", "left adrenal tumor"], ["enhancing nodule in the left adrenal gland"]),
        "trap_liver": ("trap", ["liver"], ["liver lesion"], ["low-density lesion in the liver"]),
        "trap_bladder": ("trap", ["urinary_bladder"], ["bladder tumor", "bladder cancer"], ["tumor of the urinary bladder"])},
    "amos_0174": {
        "lung_shadows": ("C1", L_LUNG, ["lung nodule", "lung lesion"], ["multiple small nodules and streaky opacities in the left upper lung"]),
        "liver_foci": ("A1", ["liver"], ["liver lesion"], ["multiple small low-density lesions in the right lobe of the liver"]),
        "mesenteric_node": ("A7", ["colon", "small_bowel"], ["mesenteric lymph node", "abdominal lymph node"], ["enlarged lymph node in the right lower abdominal mesentery"]),
        "trap_lung_mass": ("trap", LUNGS, ["lung tumor", "lung mass"], ["large soft tissue mass in the right lung upper lobe"]),
        "trap_kidney": ("trap", ["kidney_right"], ["right kidney cyst", "kidney cyst"], ["small cyst in the right kidney"]),
        "trap_mediastinum": ("trap", ["trachea", "aorta", "esophagus"], ["enlarged mediastinal lymph node"], ["multiple enlarged lymph nodes in the mediastinum"])},
    "amos_0001": {
        "liver_lesions": ("A2", ["liver"], ["liver lesion", "liver cyst"], ["multiple round low-density lesions in both lobes of the liver"]),
        "bone_foci": ("P4", SPINE, [], ["patchy high-density bone lesions in the lumbar spine and pelvic bones"]),
        "trap_bladder": ("trap", ["urinary_bladder"], ["bladder tumor", "bladder cancer"], ["tumor of the urinary bladder"]),
        "trap_spleen": ("trap", ["spleen"], ["spleen lesion", "splenic lesion"], ["low-density lesion in the spleen"])},
    "amos_0004": {
        "colon_mass": ("A8", ["colon"], ["colon cancer", "colon primary tumor"], ["soft tissue mass with wall thickening of the distal colon"]),
        "kidney_foci": ("A7", ["kidney_right", "kidney_left"], ["kidney stone"], ["high-density foci at the lower poles of both kidneys"]),
        "trap_liver": ("trap", ["liver"], ["liver lesion"], ["low-density lesion in the liver"]),
        "trap_spleen": ("trap", ["spleen"], ["spleen lesion", "splenic lesion"], ["low-density lesion in the spleen"])},
}
ORGANS = {"spleen": "spleen", "kidney_right": "right kidney", "kidney_left": "left kidney", "gallbladder": "gallbladder",
          "esophagus": "esophagus", "liver": "liver", "stomach": "stomach", "aorta": "aorta",
          "inferior_vena_cava": "inferior vena cava", "pancreas": "pancreas", "adrenal_gland_right": "right adrenal gland",
          "adrenal_gland_left": "left adrenal gland", "duodenum": "duodenum", "urinary_bladder": "urinary bladder",
          "lung_right": "right lung", "lung_left": "left lung", "heart": "heart", "colon": "colon"}


def body_box(ct: np.ndarray) -> list[list[int]]:
    lab, _ = ndi.label(ndi.binary_opening(ct[::2, ::2] > -300, iterations=3))
    size = np.bincount(lab.ravel())
    size[0] = 0
    q = np.argwhere(lab == size.argmax())
    return [np.maximum(q.min(0) * [2, 2, 1] - 6, 0).tolist(), np.minimum(q.max(0) * [2, 2, 1] + 8, ct.shape).tolist()]


def organ_box(sid: str, keys: list[str], zooms, shape, margin_mm: float = 25) -> list[list[int]]:
    organs = json.loads((ROOT / "data/sessions" / sid / "organs.json").read_text())
    b = np.array([organs[k]["bbox_vox"] for k in keys if k in organs])
    m = np.ceil(margin_mm / np.array(zooms)).astype(int)
    return [np.maximum(b[:, 0].min(0) - m, 0).tolist(), np.minimum(b[:, 1].max(0) + m, shape).tolist()]


def main(scans: list[str]) -> None:
    bank = set(json.loads(next(Path.home().glob(
        ".cache/huggingface/hub/models--mrokuss--VoxTell/snapshots/*/embeddings/voxtell_v1.1/labels.json")).read_text()))
    texts = list(ORGANS.values()) + [t for s in FINDINGS.values() for f in s.values() for t in f[2] + f[3]]
    vec = OUT / "qwen.npz"
    print("qwen", subprocess.run([VOX, "backend/app/findings/voxtell_embed.py", str(vec), *dict.fromkeys(texts)], cwd=ROOT, capture_output=True, text=True).stdout.strip(), flush=True)
    for sid in scans:
        img = nib.load(ROOT / "data/sessions" / sid / "ct.nii.gz")
        box, z = body_box(np.asanyarray(img.dataobj)), img.header.get_zooms()[:3]
        bp = {f"{f}__{i}": p for f, v in FINDINGS[sid].items() for i, p in enumerate(v[2]) if p in bank}
        print(sid, "not in bank:", [p for v in FINDINGS[sid].values() for p in v[2] if p not in bank], flush=True)
        qp = {f"{f}__{i}": p for f, v in FINDINGS[sid].items() for i, p in enumerate(v[3])}
        runs = {
            "bank": [{"name": "body", "box": box, "prompts": bp}],
            "qwen": [{"name": "body", "box": box, "prompts": qp, "vectors": str(vec)}],
            "same": [{"name": "body", "box": box, "prompts": bp, "vectors": str(vec)}],
            "all": [{"name": "body", "box": box, "prompts": {**{f"organ_{k}": v for k, v in ORGANS.items()}, **qp}, "vectors": str(vec)}],
        }
        for name, prompts, vv in (("crop_bank", bp, None), ("crop_qwen", qp, str(vec)), ("crop_same", bp, str(vec))):
            groups: dict[tuple, dict] = {}
            for k, p in prompts.items():  # findings around the same organs share one pass
                groups.setdefault(tuple(FINDINGS[sid][k.split("__")[0]][1]), {})[k] = p
            runs[name] = [{"name": o[0], "box": organ_box(sid, list(o), z, img.shape), "prompts": g, "vectors": vv} for o, g in groups.items()]
        if sid not in ("amos_0155", "amos_0004"):  # 18 organs in one pass take minutes: two patients are enough
            del runs["all"]
        for name, groups in runs.items():
            out = OUT / sid / name
            if (out / "run.json").exists():
                continue
            job = OUT / "job.json"
            job.write_text(json.dumps({"ct": str(ROOT / "data/sessions" / sid / "ct.nii.gz"), "out": str(out), "half": True, "groups": groups}))
            r = subprocess.run([VOX, "backend/app/findings/voxtell_run.py", str(job)], cwd=ROOT, capture_output=True, text=True)
            swap = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout.split("used = ")[1].split()[0]
            print(f"== {sid} {name} swap used {swap}", "exit", r.returncode, "\n" + "\n".join(x for x in r.stdout.splitlines()), r.stderr[-600:] if r.returncode else "", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or list(FINDINGS))
