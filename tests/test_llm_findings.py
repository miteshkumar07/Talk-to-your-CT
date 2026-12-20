"""MedGemma's finding list in the app: the checks and the plan form, with invented answers (no model is loaded).

    PYTHONPATH=. python -m tests.test_llm_findings
"""
from backend.app.report.finding_plan import plan_findings
from backend.app.report.llm_findings import PROMPT_HASH, impression_lines, parse, to_plan

S = [{"id": "A1", "section": "abdomen", "text": "A cyst of 12mm is seen in the right lobe of the liver."},
     {"id": "A2", "section": "abdomen", "text": "A little fluid is seen around the liver and spleen."},
     {"id": "A3", "section": "abdomen", "text": "Calcifications are seen in the wall of the abdominal aorta."},
     {"id": "A4", "section": "abdomen", "text": "The spleen is normal in size."},
     {"id": "C1", "section": "chest", "text": "A small pneumothorax is seen on the left side."},
     {"id": "C2", "section": "chest", "text": "A fracture of the right 6th rib is seen."},
     {"id": "A5", "section": "abdomen", "text": "A cyst is seen in the left kidney, and a stone in the gallbladder."}]
IMP = {"impression": ["Liver cyst.", "Left pneumothorax."]}


def main() -> None:
    assert PROMPT_HASH == "2d0481b3d7c8", "the measured prompt changed: measure again (eval/fx_score.py)"
    assert [x["id"] for x in impression_lines(IMP)] == ["I1", "I2"]
    answer = parse('[\n{"ids": ["A1", "I1"], "finding": "cyst", "places": ["right lower lobe", "liver"], "size_mm": 12},\n'
                   '{"ids": ["A2"], "finding": "fluid", "places": ["liver", "spleen"], "size_mm": null},\n'
                   '{"ids": ["A4"], "finding": "enlarged", "places": ["spleen"], "size_mm": null},\n'
                   '{"ids": ["C1", "I2"], "finding": "other", "places": ["left lung"], "size_mm": null},\n'
                   '{"ids": ["C2"], "finding": "other", "places": ["other place"], "size_mm": null},\n'
                   '{"ids": ["A5"], "finding": "cyst", "places": ["left kidney"], "size_mm": 30},\n'
                   '{"ids": ["A5"], "finding": "gallstone", "places": ["gallbladder"], "size_mm": null},\n'
                   '{"ids": ["X9"], "finding": "lesion", "places": ["liver"], "size_mm": null}\n]')
    rules = plan_findings(S)
    plan = to_plan(answer, S, IMP, rules)
    got = {(p["name"], p["kind"], tuple(p["organs"])): p for p in plan}
    print("\n".join(f"  {p['name']:14s} {p['kind']:5s} {p['organs']} {p['ids']} {p['source']} | {p['text']}" for p in plan))
    cyst = got[("cyst", "focal", ("liver",))]  # "right lobe of the liver" is the liver, not a lung lobe
    assert cyst["ids"] == ["A1", "I1"] and cyst["size_mm"] == 12 and cyst["prompt"] == "liver cyst"
    assert cyst["text"] == S[0]["text"]  # VoxTell reads the findings sentence, not the impression line
    assert ("fluid", "text", ()) in got  # fluid around the liver: free fluid, no organ outline
    assert not any(p["ids"] == ["A4"] for p in plan)  # a normal sentence gives nothing
    assert not any("X9" in p["ids"] for p in plan)  # an id that is not in the report gives nothing
    pt = next(p for p in plan if p["name"] == "pneumothorax")
    assert pt["kind"] == "organ" and pt["organs"] == ["lung_upper_lobe_left", "lung_lower_lobe_left"] and pt["ids"] == ["C1", "I2"]
    assert got[("fracture", "organ", ("rib_right_6",))]
    kc = got[("cyst", "focal", ("kidney_left",))]
    assert kc["size_mm"] is None and kc["text"] == "A cyst is seen in the left kidney"  # 30 mm is not written; the part about the kidney
    assert got[("gallstone", "focal", ("gallbladder",))]["text"] == "a stone in the gallbladder."
    calc = [p for p in plan if p["name"] == "calcification"]  # the model left it out: the rules add it
    assert calc and calc[0]["source"] == "rules" and calc[0]["organs"] == ["aorta"]
    print(f"PASSED MedGemma finding list: {len(plan)} plan items from {len(answer)} answers, checks and rules fallback")


if __name__ == "__main__":
    main()
