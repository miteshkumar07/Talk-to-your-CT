"""Pick ReXGroundingCT scans by a fixed random rule and download CT, ground truth and report.

The rule was written before any result was seen: MICCAI 2026 "val" scans (masks released June 2026, after VoxTell's
weights), at most 400 slices (memory of a 16 GB Mac), one scan per patient, not train_2617 (already used). Seeded draw of
2 scans with atelectasis, 1 with an effusion, 1 with a cyst or bulla, 1 with a nodule.

    PYTHONPATH=. python eval/voxtell_rex_fetch.py          (env ct; --list only prints the choice)
Needs accepted access to CT-RATE and ReXGroundingCT on Hugging Face. Research use only; data stays in data/raw.
"""

import csv
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/raw/ReXGroundingCT"
SEED, MAX_SLICES, USED = 20261220, 400, {"train_2617"}
GROUPS = [("atelectasis", r"atelecta", 2), ("effusion", r"effusion", 1), ("cyst or bulla", r"\bcyst|bulla", 1), ("nodule", r"nodul", 1)]
if "--c4" in sys.argv:  # second draw, rule fixed before the draw: 10 new patients
    SEED, USED = 20261221, {"train_2617", "train_13035", "train_13082", "train_13292", "train_19341", "train_19767"}
    GROUPS = [("atelectasis", r"atelecta", 3), ("nodule", r"nodul", 3), ("opacity", r"consolidat|ground|opacit", 2),
              ("effusion", r"effusion", 1), ("cyst or bulla", r"\bcyst|bulla", 1)]
if "--demo" in sys.argv:  # one new scan for data/demo_inputs: every patient downloaded so far is excluded
    SEED, USED = 20261222, {p.name.rsplit("_", 2)[0] for p in DATA.glob("train_*") if p.is_dir()}
    GROUPS = [("opacity", r"consolidat|ground", 1)]  # all 3 small effusion scans are used


def patient(name: str) -> str:
    return "_".join(name.split("_")[:2])


def choose() -> list[tuple[str, dict]]:
    val = json.loads((DATA / "MICCAI_challenge_dataset.json").read_text())["val"]
    rng, taken, out = random.Random(SEED), set(USED), []
    for group, pattern, n in GROUPS:
        for _ in range(n):
            pool = sorted((e for e in val if patient(e["name"]) not in taken and e["shape"][2] <= MAX_SLICES
                           and any(re.search(pattern, t, re.I) for t in e["findings"].values())), key=lambda e: e["name"])
            e = rng.choice(pool)
            taken.add(patient(e["name"]))
            out.append((group, e))
    return out


def main() -> None:
    chosen = choose()
    for group, e in chosen:
        print(f"{group:14s} {e['name']}  {e['shape'][2]} slices, {len(e['findings'])} findings")
    if "--list" in sys.argv:
        return
    from huggingface_hub import hf_hub_download
    csv.field_size_limit(10**8)
    names = {e["name"] for _, e in chosen}
    with open(DATA / "train_reports.csv") as f:
        reports = {r["VolumeName"]: r for r in csv.DictReader(f) if r["VolumeName"] in names}
    for _, e in chosen:
        name, scan = e["name"], e["name"].removesuffix(".nii.gz")
        d = DATA / scan
        d.mkdir(exist_ok=True)
        series = scan.rsplit("_", 1)[0]
        for repo, path, target in (
            ("ibrahimhamamci/CT-RATE", f"dataset/train_fixed/{patient(name)}/{series}/{name}", "ct_raw.nii.gz"),
            ("rajpurkarlab/ReXGroundingCT", f"segmentations/{name}", "gt_raw.nii.gz")):
            if not (d / target).exists():
                got = Path(hf_hub_download(repo, path, repo_type="dataset", local_dir=d / "download"))
                got.rename(d / target)
        (d / "report.json").write_text(json.dumps(reports[name], indent=1))
        (d / "findings.json").write_text(json.dumps(e, indent=1))
        print("saved", scan, f"{(d / 'ct_raw.nii.gz').stat().st_size / 1e6:.0f} MB", flush=True)


if __name__ == "__main__":
    main()
