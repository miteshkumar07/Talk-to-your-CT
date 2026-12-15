"""Findings plan: important findings and sentences with several findings. All report texts are invented.

    PYTHONPATH=. python -m tests.test_plan_rules
"""

import tempfile
from pathlib import Path

from backend.app.llm.summary import is_normal, missing_diagnoses
from backend.app.report.extract import extract_impression, extract_report_text
from backend.app.report.finding_plan import impression_only, lung_lobes, plan_findings
from backend.app.report.glossary import find_terms
from backend.app.report.sentences import split_report_sentences

L = {"RU": "lung_upper_lobe_right", "RM": "lung_middle_lobe_right", "RL": "lung_lower_lobe_right", "LU": "lung_upper_lobe_left", "LL": "lung_lower_lobe_left"}


def plan(text: str, section: str = "abdomen") -> list[dict]:
    sents = [x["text"] for x in split_report_sentences(text)]
    return plan_findings([{"id": f"S{i}", "section": section, "text": t} for i, t in enumerate(sents, 1)])


def names(text: str, section: str = "abdomen") -> list[tuple]:
    return [(i["name"], i["kind"], tuple(i["organs"])) for i in plan(text, section)]


def test_stones() -> None:
    def imp(line):
        return [(i["name"], i["organs"]) for i in impression_only({"abdomen": [line]}, [])]
    assert imp("Gallstones.") == [("gallstone", ["gallbladder"])] == imp("Cholelithiasis."), imp("Gallstones.")
    for other in ("Right ureteral stone.", "Stone in the left ureter.", "Bladder stone.", "Common bile duct stones.", "Stones."):
        assert not any(o for _, o in imp(other)), (other, imp(other))
    assert names("A 5 mm stone is seen in the left kidney.") == [("stone", "focal", ("kidney_left",))]
    assert names("A small stone is seen in the right renal pelvis.") == [("stone", "focal", ("kidney_right",))]
    assert names("Multiple stones are seen in both kidneys.") == [("stone", "focal", ("kidney_right", "kidney_left"))]
    assert names("Stones are seen in the gallbladder.")[0][0] == "gallstone"


def test_organ_without_mask() -> None:
    p = plan("A cyst is seen in the liver. An ovarian cyst of 4 cm is seen.")
    assert [(i["kind"], i["organs"], i["size_mm"]) for i in p] == [("focal", ["liver"], None), ("text", [], 40.0)] or p[1]["kind"] == "text" and p[0]["size_mm"] is None, p
    p = plan("A mass is seen in the liver. The mass measures 3 cm.")  # still a follow-up
    assert len(p) == 1 and p[0]["size_mm"] == 30, p


def test_lobes() -> None:
    for text, want in (("nodules in the left upper and right lower lobes", "RL LU"), ("the right and left upper lobes", "RU LU"), ("both lower lungs", "RL LL"), ("the upper lobe of the right lung", "RU"),
                       ("the upper and lower lobes of the left lung", "LU LL"), ("the upper lobe of the right lung and the lower lobe of the left lung", "RU LL"), ("right upper, middle and lower lobes", "RU RM RL"),
                       ("the right middle lobe and the left lung", "RM LU LL"), ("both lungs, the largest in the left lower lobe", "RU RM RL LU LL"), ("RUL and LLL", "RU LL"), ("both lungs", "RU RM RL LU LL"),
                       ("the middle lobe", "RM"), ("right upper lobe and both lower lobes", "RU RL LL"), ("the lingula and the right lower lobe", "RL LU"), ("the largest in the left lower lobe", "LL"),
                       ("the lower lobes of both lungs", "RL LL"), ("bilateral basal segments", "RL LL"), ("the apex of the right lung", "RU"),
                       ("the posterobasal segment of the lower lobe of the left lung", "LL"), ("the apical segment of the left lung upper lobe", "LU"), ("the base of the right lung middle lobe", "RM"),
                       ("the lower lobes of both lungs, a slight fluid in the left thoracic cavity", "RL LL"), ("the superior and basal segments of the right lung lower lobe", "RL")):
        assert lung_lobes(text) == [L[k] for k in want.split()], (text, lung_lobes(text))
    assert names("Atelectasis is seen in the right upper lobe, and the lower lobes.", "chest")[0][2] == (L["RU"], L["RL"], L["LL"]) or names("Atelectasis is seen in the right upper lobe, and the lower lobes.", "chest")[0][2] == (L["RU"], L["RL"])
    assert names("GGO is seen in the LLL.", "chest") == [("lung opacity", "organ", (L["LL"],))]


def test_sizes() -> None:
    for text, want in (("A 24x17 mm lesion is seen in the liver.", 24), ("A cyst of 1,2 cm is seen in the liver.", 12), ("A lesion of 12 × 8 × 6 mm is seen in the liver.", 12),
                       ("A liver cyst of 9 mm, previously 12 mm.", 9)):
        assert plan(text)[0]["size_mm"] == want, (text, plan(text))


def test_not_planned() -> None:
    for gone in ("The effusion on the right has resolved.", "The nodule in the left upper lobe is no longer seen.", "The left pleural effusion, which was seen before, has disappeared.", "No effusion, pneumothorax, consolidation.",
                 "Pleural effusion is absent."):
        assert not [i for i in plan(gone, "chest") if i["organs"]], (gone, plan(gone, "chest"))
    assert plan("The effusion on the right has not resolved.", "chest") and plan("The right effusion has partially resolved.", "chest")
    assert plan("No change in the nodule of the left upper lobe.", "chest")
    assert names("Multiple diverticula are seen in the sigmoid colon.") == [("diverticulum", "organ", ("colon",))]
    assert names("A diverticulum is seen at the bladder wall.")[0] == ("diverticulum", "focal", ("urinary_bladder",))
    p = plan("Ground-glass opacity is seen in the left lower lobe. The findings are typical of viral pneumonia.", "chest")
    assert [i["organs"] for i in p] == [[L["LL"]]] and p[0]["ids"] == ["S1", "S2"], p
    assert not [i for i in plan("The findings are typical of viral pneumonia.", "chest") if i["organs"]]


def test_layouts() -> None:
    def read(text, name="r.txt", raw=None):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / name
            p.write_bytes(raw if raw is not None else text.encode())
            return extract_report_text(p), [x for v in extract_impression(p).values() for x in v]
    for head in ("IMPRESSION:", "SUMMARY:", "Assessment:", "FINAL IMPRESSION", "Impression and Recommendation:"):
        f, i = read(f"{head}\n1. Liver cyst.\n2. Gallstones.\n\nFINDINGS:\nA cyst is seen in the liver.\nThe spleen is normal.")
        assert "spleen" in f and "Gallstones" not in f and i == ["Liver cyst.", "Gallstones."], (head, f, i)
    f, i = read("Impression:\nLiver cyst.\n\nAbdomen: A cyst is seen in the liver.")
    assert i == ["Liver cyst."] and f.startswith("Abdomen"), (f, i)
    f, i = read("Abdomen: A cyst is seen in the liver.\n\nImpression:\nChest: No nodule.\nAbdomen: Liver cyst.")
    assert len(i) == 2 and "No nodule" not in f, (f, i)
    f, i = read("IMPRESSION: Right kidney cyst.")
    assert f and i == ["Right kidney cyst."]
    _, i = read("Findings: A cyst.\nImpression:\n1. Cyst in the upper pole of the\nright kidney, no sus-\npicion.\n2. Gallstones\nPage 1 of 2\nElectronically signed by Dr. X")
    assert i == ["Cyst in the upper pole of the right kidney, no suspicion.", "Gallstones"], i
    assert "Zyste" in read("", raw="Findings: Zyste für Müller.".encode("latin-1"))[0]
    try:
        read("  ")
        raise SystemExit("an empty report must be refused")
    except ValueError as e:
        assert "/" not in str(e)  # no file paths in a message for the patient
    s = split_report_sentences("Chest: The heart is normal. Plaques are seen in the\nabdominal aorta.\nA nod-\nule of low-\ndensity is seen in the left lung.")
    assert [x["section"] for x in s] == ["chest"] * 3 and "nodule of low-density" in s[2]["text"], s
    s = split_report_sentences("- Liver cyst\n- Kidney stone\n- Normal spleen")
    assert [x["text"] for x in s] == ["Liver cyst", "Kidney stone", "Normal spleen"]


def test_summary_rules() -> None:
    for t in ("Right lung carcinoma, no effusion.", "No progression of the known liver metastases.", "Acute appendicitis, no abscess."):
        assert not is_normal(t), t
    for t in ("No significant change in the pancreas.", "The liver is normal.", "No pneumothorax is seen."):
        assert is_normal(t), t
    imp = [{"text": "Right lung cancer with metastases."}, {"text": "Liver cyst."}, {"text": "No fracture."}]
    assert missing_diagnoses("Your report says there is a large mass in the lung.", imp) == ["Right lung cancer with metastases."]
    assert missing_diagnoses("Your report says there is cancer in the right lung.", imp) == []


def test_b5_and_two_findings() -> None:
    """Review items B5 (important findings without a rule) and F2.3 (two findings in one sentence); invented sentences."""
    from backend.app.report.finding_plan import plan_findings

    def plan(text, section="abdomen"):
        return [(p["name"], p["kind"], p["organs"]) for p in plan_findings([{"id": "X1", "section": section, "text": text}])]

    assert plan("A small pneumothorax is seen on the left side.", "chest") == [("pneumothorax", "organ", ["lung_upper_lobe_left", "lung_lower_lobe_left"])]
    assert plan("There is no pneumothorax.", "chest") == []
    assert plan("Free air is seen under the diaphragm.") == [("free air", "text", [])]
    assert plan("An aneurysm of the abdominal aorta of 45mm is seen.") == [("aneurysm", "organ", ["aorta"])]
    assert plan("An aneurysm of the splenic artery is seen.") == [("aneurysm", "text", [])]  # no mask of that artery
    assert plan("A fracture of the right 4th to 6th ribs is seen.", "chest") == [("fracture", "organ", ["rib_right_4", "rib_right_5", "rib_right_6"])]
    assert plan("A compression fracture of L1 is seen.") == [("fracture", "organ", ["vertebrae_L1"])]
    assert plan("Fractures of several ribs are seen.", "chest") == [("fracture", "text", [])]  # no rib named
    got = plan("A cyst is seen in the liver and a stone in the gallbladder.")
    assert ("cyst", "focal", ["liver"]) in got and ("gallstone", "focal", ["gallbladder"]) in got, got
    got = plan("Multiple cysts and a stone are seen in the left kidney.")
    assert ("cyst", "focal", ["kidney_left"]) in got and ("stone", "focal", ["kidney_left"]) in got, got
    got = plan("A nodule in the right upper lobe and a bulla in the left upper lobe are seen.", "chest")
    assert ("lung lesion", "focal", ["lung_upper_lobe_right"]) in got and ("bulla", "focal", ["lung_upper_lobe_left"]) in got, got
    assert [n for n, _, _ in plan("A nodular high-density focus is seen in the gallbladder.")] == ["gallstone"]  # one finding, two words


def test_glossary() -> None:
    def key(t):
        return [x["key"] for x in find_terms(t)]
    assert key("what is the superior vena cava") == ["superior vena cava"] and key("vena cava") == ["inferior vena cava"]
    assert key("pneumonitis") == ["pneumonitis"] and key("cystic fibrosis") == ["cystic fibrosis"] and "portal vein" not in key("in the portal venous phase")


if __name__ == "__main__":
    import traceback

    bad = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("ok", name)
            except AssertionError:
                bad += 1
                print("FAIL", name, traceback.format_exc().splitlines()[-1][:600])
    raise SystemExit(bool(bad))
