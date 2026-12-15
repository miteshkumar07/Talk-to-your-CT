"""The viewing plan for amos_0144 must match a reviewed reference plan.

    PYTHONPATH=. python -m tests.test_finding_plan
"""
import json
from pathlib import Path

from backend.app.report.sentences import split_report_sentences
from backend.app.report.finding_plan import link_impression, plan_findings

ROOT = Path(__file__).resolve().parents[1]


def entry(pid: str) -> dict:
    data = json.loads((ROOT / "data/raw/AMOS-MM/report_generation_train_val.json").read_text())
    return next(e for e in data["training"] + data["validation"] if Path(e["image"]).name == f"{pid}.nii.gz")


def plan(pid: str) -> list[dict]:
    data = json.loads((ROOT / "data/raw/AMOS-MM/report_generation_train_val.json").read_text())
    e = next(e for e in data["training"] + data["validation"] if Path(e["image"]).name == f"{pid}.nii.gz")
    f = e["labels"]["report"]["findings"]
    return plan_findings(split_report_sentences("\n".join(f"{k.capitalize()}: {v}" for k, v in f.items() if v)))


def main() -> None:
    p = plan("amos_0144")
    got = {(i["kind"], i["prompt"] or i["name"]): i for i in p}
    focal = {k[1] for k in got if k[0] == "focal"}
    organ = {k[1] for k in got if k[0] == "organ"}
    assert focal == {"pulmonary bulla", "lung nodule", "liver cyst", "kidney cyst", "kidney stone", "bladder diverticulum"}, focal
    assert organ == {"emphysema", "airways", "pleura", "thickened wall", "position", "enlarged"}, organ
    assert got["focal", "lung nodule"]["organs"] == ["lung_upper_lobe_right", "lung_upper_lobe_left"]  # both upper lobes only
    assert got["focal", "liver cyst"]["size_mm"] == 26 and got["focal", "kidney cyst"]["size_mm"] == 10
    assert got["focal", "bladder diverticulum"]["size_mm"] == 31
    assert got["organ", "position"]["organs"] == ["kidney_right", "kidney_left"]
    assert got["organ", "thickened wall"]["organs"] == ["gallbladder"] and got["organ", "enlarged"]["organs"] == ["prostate"]
    assert [i["ids"] for i in p if i["kind"] == "text"] == [["P5"]]  # calcific foci in the pelvis: text only
    assert not any(set(i["ids"]) & {"C4", "C5", "C7", "A1", "A3", "A5", "A8", "A12", "P4", "P6"} for i in p)  # normal sentences
    cards = link_impression(entry("amos_0144")["labels"]["report"]["impression"], p)
    by = {c["title"]: {p[i]["prompt"] or p[i]["name"] for i in c["items"]} for c in cards if c["primary"]}
    assert len(by) == 8, by
    assert by["Chronic bronchitis, emphysema and pulmonary bulla."] == {"airways", "emphysema", "pulmonary bulla"}, by
    assert by["Lesions in both upper lungs, suspected secondary pulmonary tuberculosis with partial calcification."] == {"lung nodule"}, by
    assert by["Multiple hepatic cysts."] == {"liver cyst"} and by["Multiple renal cysts."] == {"kidney cyst"}, by
    assert by["Chronic cholecystitis."] == {"thickened wall"} and by["Bladder diverticulum."] == {"bladder diverticulum"}, by
    assert by["Prostatic hyperplasia with calcification."] == {"enlarged"}, by
    assert "kidney stone" in by["High-density foci in bilateral local renal pelvis and calyceal system, contrast agent retention or stone considered."], by
    second = [p[c["items"][0]]["name"] for c in cards if not c["primary"]]
    assert sorted(second) == ["pleura", "position"], second  # in findings only
    print("PASSED", len(p), "plan items and", len(cards), "cards for amos_0144")

    # other patients: a liver spot named in the chest section, liver "segment 8", gallstones, fibrosis
    q = {(i["kind"], i["name"]): i for i in plan("amos_5834")}
    assert ("focal", "lung lesion") not in q and q[("focal", "lesion")]["organs"] == ["liver"], q.keys()
    assert q[("focal", "lesion")]["size_mm"] == 19 and "A2" in q[("focal", "lesion")]["ids"]
    q = {(i["kind"], i["name"]): i for i in plan("amos_0071")}
    assert q[("focal", "gallstone")]["prompt"] == "gallbladder stone" and q[("organ", "fibrosis")]["organs"] == ["lung_lower_lobe_left"]
    print("PASSED amos_5834 and amos_0071 cases")


if __name__ == "__main__":
    main()
