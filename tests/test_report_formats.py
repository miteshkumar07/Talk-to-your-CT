"""Reports without chest/abdomen/pelvis headings, other file layouts, and which finding the viewer may show.
Report texts are invented.

    PYTHONPATH=. python -m tests.test_report_formats
"""
import json
import tempfile
from pathlib import Path

from backend.app.report.extract import extract_impression, extract_report_text
from backend.app.report.finding_plan import asked_findings, impression_only, link_impression, lung_lobes, plan_findings
from backend.app.report.sentences import split_report_sentences

PLAIN = ("Heart size is normal. Pericardial effusion was not detected. There is atelectasis in the left lower lobe. "
         "An air cyst was observed in the lower lobe of the left lung. Ground-glass infiltration is observed in the right lower lobe. "
         "A nodule with a diameter of 4 mm was observed in the lower lobe of the left lung. There is a cyst in the liver. It is well defined.")


def main() -> None:
    d = Path(tempfile.mkdtemp())
    # 1. one paragraph, no headings: the region comes from the words, "It is well defined" follows the sentence before
    s = split_report_sentences(PLAIN)
    assert [x["section"] for x in s] == ["chest"] * 6 + ["abdomen"] * 2 and s[0]["id"] == "G1", s
    plan = plan_findings(s)
    got = {(i["name"], i["kind"]): i["organs"] for i in plan}
    left = ["lung_lower_lobe_left"]
    assert got[("atelectasis", "focal")] == left and got[("lung lesion", "focal")] == left, got
    assert got[("lung opacity", "organ")] == ["lung_lower_lobe_right"] and not any("heart" in n for n, _ in got), got

    # 2. the same findings in every layout: text with technique etc., sections as a list, table-style keys
    imp = "Atelectasis in the left lower lobe. Small nodule in the left lung."
    (d / "a.txt").write_text(f"CLINICAL INFORMATION: pneumonia?\nTECHNIQUE: 1.5 mm sections.\n\nFINDINGS:\n{PLAIN}\n\nIMPRESSION: {imp}\n")
    (d / "b.json").write_text(json.dumps({"Findings": {"Lungs/Airways/Pleura": PLAIN.split(". ")[:1] + [PLAIN[22:]], "Bones": []}, "Impressions": imp}))
    (d / "c.json").write_text(json.dumps({"ClinicalInformation_EN": "pneumonia?", "Technique_EN": "1.5 mm", "Findings_EN": PLAIN, "Impressions_EN": imp}))
    for f in ("a.txt", "c.json", "b.json"):
        x = split_report_sentences(extract_report_text(d / f))
        assert {(i["name"], i["kind"]) for i in plan_findings(x)} == set(got), (f, x)
        assert not any("pneumonia?" in y["text"] or "1.5 mm" in y["text"] for y in x), (f, x)
        assert extract_impression(d / f) == {"impression": ["Atelectasis in the left lower lobe.", "Small nodule in the left lung."]}, f

    # 3. the lingula is on the left; two findings in one sentence both count
    assert lung_lobes("right middle lobe and the lingular segment of the left lung") == ["lung_middle_lobe_right", "lung_upper_lobe_left"]
    both = plan_findings([{"id": "C1", "section": "chest", "text": "Right pleural effusion and right lung atelectasis are seen."}])
    assert {i["name"] for i in both} == {"fluid", "atelectasis"}, both

    one = lambda t: [i["name"] for i in plan_findings([{"id": "C1", "section": "chest", "text": t}])]
    assert one("Except for the nodules described, there was no finding in favor of infiltration in both lungs.") == []
    assert one("Except for a 5 mm nodule in the right lung, both lungs are clear.") == ["lung lesion"]  # a new finding, not a pointer

    # one effusion told in three sentences; a nodule that only the impression names; no kidney stone from a bladder stone
    fl = plan_findings([{"id": f"C{n}", "section": "chest", "text": t} for n, t in enumerate(
        ["Small pleural effusions are seen on both sides.", "A new right pleural effusion is present.", "The left pleural effusion is larger than on the last scan."], 1)])
    assert [i["name"] for i in fl] == ["fluid"] and fl[0]["ids"] == ["C1", "C2", "C3"] and len(fl[0]["organs"]) == 5, fl
    only = lambda line, p=(): [(i["name"], i["organs"], i["ids"]) for i in impression_only({"impression": ["Emphysema.", line]}, list(p))]
    assert only("No significant difference was detected in the nodule of 2 mm in the right lung upper lobe.") == [("lung lesion", ["lung_upper_lobe_right"], ["I2"])]
    assert only("Nodule in the left lower lobe.", plan) == []  # the findings have it already
    assert only("The bladder stone suspected.") == [] and only("Nodule in the right lung?") == []
    b = plan_findings([{"id": "C2", "section": "chest", "text": "A round lung texture-free area about 3-4mm is seen in the right upper lobe."}])
    assert [(i["name"], i["size_mm"], i["organs"]) for i in b] == [("bulla", 4.0, ["lung_upper_lobe_right"])], b
    assert one("No significant change was observed in the liver.") == []

    # 4. the viewer shows only the finding asked about
    f = {"items": plan, "cards": link_impression({"impression": ["Atelectasis in the left lower lobe.", "Small nodule in the left lung."]}, plan)}
    names = lambda q, ev: (lambda r: None if r is None else {plan[i]["name"] for i in r})(asked_findings(q, ev, ["I1", "I2"], f, left))
    assert names("what does atelectasis mean?", ["G3", "G6"]) == {"atelectasis"}  # over-cited sentences do not matter
    assert names("what is the collapsed part?", []) == {"atelectasis"}
    assert names("can you explain the air cyst?", ["G4"]) == {"cyst"}
    assert names("cyst and nodule, show me", ["I2"]) == {"cyst", "lung lesion"}
    assert names("what does this mean?", ["I2"]) == {"lung lesion"}  # only the impression line is cited
    assert names("is there a fracture?", ["G1"]) == set()  # cited, but no finding behind it: organ only
    assert names("show me my left lung", []) is None  # the organ in general
    print("PASSED report formats:", len(plan), "findings in 4 layouts, viewer picks the asked finding")


if __name__ == "__main__":
    main()
