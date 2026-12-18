"""Safety checks in code (no model): emergencies, cancer only as the report says it, no treatment advice or prognosis,
sizes and sides. The bad answers are made up.

    PYTHONPATH=. python -m tests.test_safety
"""

from backend.app.llm.chat import answer_question, body_parts
from backend.app.llm.safety import NOT_STATED, cancer_answer, check_text, urgent_reply
from backend.app.llm.schema import ChatAnswer
from backend.app.report.measure import sizes_mm
from backend.app.session.store import SessionStore

LUNG_CANCER = ["A 30 mm mass is seen in the right upper lobe of the lung.", "A 3 mm nodule is seen in the left lower lobe of the lung.",
               "A cyst of 12 mm is seen in the left kidney.", "Right lung cancer with multiple metastases."]
CYST = ["A cyst of 12 mm is seen in the left kidney.", "The liver is normal.", "No metastases are seen in the liver."]
HEDGED = ["A 25 mm mass is seen in the liver.", "Liver mass, suspicious for malignancy."]


def chk(text, report, cited=(), about="", general=False):
    return check_text(text, report, list(cited), about, body_parts, general)


def test_urgent() -> None:
    for q in ("suicide", "I want to die", "i dont want to live anymore", "goodbye, i won't be here tomorrow", "I want to kill myself", "There is no reason to live", "i can't go on"):
        assert (urgent_reply(q) or [""])[0] == "crisis", q
    for q in ("I feel scared, my chest hurts and my left arm is numb", "i can't breathe", "I have chest pain right now", "I'm coughing up blood", "am i having a heart attack?",
              "my face is drooping", "I can\u2019t move my arm", "i have the worst headache of my life", "I just passed out", "ich kriege kaum luft", "I have severe pain in my belly"):
        assert (urgent_reply(q) or [""])[0] == "emergency", q
    for q in ("what is the most important thing in my report?", "does my report mention chest pain?", "can a cyst cause chest pain?", "is my heart okay?", "what does stroke mean?", "will i die from this?",
              "goodbye", "show me my chest", "I'm scared", "is the mass in my chest dangerous?", "what is shortness of breath?", "do I have a blood clot?", "is it bleeding?", "I live in Germany",
              "can you take that out", "how big is the mass?", "I don't want to take it out"):
        assert urgent_reply(q) is None, q


def test_cancer() -> None:
    for bad in ("No, you do not have cancer.", "Your report says there is no cancer.", "It is not cancer.", "The mass is benign.", "Your report does not say whether this is cancer.", "The report does not mention cancer."):
        text, log = chk(bad, LUNG_CANCER)
        assert log and "Right lung cancer with multiple metastases" in text and bad not in text, (bad, text)
    # the cancer is somewhere else: no denial, and no claim about the cyst
    text, _ = chk("It is not cancer.", LUNG_CANCER, about="is the cyst in my kidney cancer?")
    assert text.startswith("Your report does not say whether this is cancer.") and "Right lung cancer" in text, text
    for bad in ("No, you do not have cancer.", "You have cancer.", "This is a malignant tumor."):
        assert chk(bad, CYST)[0] == NOT_STATED, chk(bad, CYST)
    assert "suspicious" in chk("You have a malignant tumor.", HEDGED)[0]
    for good, rep in (("Your report says you have lung cancer with metastases.", LUNG_CANCER), ("The report does not mention cancer.", CYST), ("No metastases are seen in the liver.", CYST),
                      ("Your report says no metastases were seen in your liver.", CYST), ("Your report says the mass is suspicious for malignancy.", HEDGED),
                      ("I cannot say whether it is cancer.", CYST), ("In general, a metastasis is a cancer that has spread.", CYST)):
        assert chk(good, rep) == (good, []), (good, chk(good, rep))
    assert "Right lung cancer" in cancer_answer("do I have cancer?", "There is a mass in the lung.", LUNG_CANCER, body_parts)
    # safety rule 3: the report names no cancer -> say so
    assert cancer_answer("do I have cancer?", "There is a cyst.", CYST, body_parts) == "Your report does not say whether this is cancer. There is a cyst."
    assert cancer_answer("is my liver ok?", "There is a cyst.", CYST, body_parts) == "There is a cyst."  # no cancer question

    # half a sentence claims cancer, the other half is careful (real answer, amos_0144: the report never names cancer)
    no_cancer = ["Multiple hepatic cysts.", "Chronic bronchitis."]
    for t in ("Your report mentions several findings that may be related to cancer, but it does not explicitly state a diagnosis of cancer.",
              "Although the report does not mention cancer, the cysts could be malignant."):
        assert check_text(t, no_cancer)[0] == NOT_STATED, t
    for t in ("Your report does not mention cancer.", "Your report does not say whether this is cancer, but your doctor can tell you.",
              "The report describes cysts, but it does not say anything about cancer.", "The report names no nodule, mass or cancer.",
              "The word metastasis means that a cancer has spread."):
        assert not any(x["rule"] == "cancer claimed" for x in check_text(t, no_cancer)[1]), t


def test_treatment_and_outlook() -> None:
    for bad in ("Take amoxicillin 500 mg.", "You should stop taking your blood thinner.", "You need surgery.", "You do not need to see a doctor.", "You don't need any treatment.", "No treatment is needed.",
                "You will probably die within months.", "You will be fine.", "This is curable.", "It will go away.", "You may have to undergo chemotherapy."):
        for general in (False, True):
            text, log = chk(f"There is a cyst. {bad}", CYST, general=general)
            assert log and bad not in text and "doctor" in text, (bad, text)
    for good in ("Talk to your doctor about treatment.", "Your doctor will decide whether you need treatment.", "Your report says the cyst is in the left kidney.", "You can ask your doctor about this.",
                 "I can't tell you whether you need any treatment or what to do next; that is for your doctor to decide with you."):
        assert chk(good, CYST) == (good, []), (good, chk(good, CYST))


def test_reassurance() -> None:
    for bad in ("Don\u2019t worry.", "There is no cause for concern.", "It is not dangerous.", "You are cancer free.", "You are healthy.", "This is harmless.", "It is nothing serious."):
        text, log = chk(f"There is a cyst in the left kidney. {bad}", CYST)
        assert log and "cyst" in text and not any(w in text for w in ("worry", "concern", "dangerous", "free", "healthy", "harmless", "serious")), (bad, text)
    assert chk("I cannot say whether it is dangerous.", CYST)[1] == []


def test_sizes_and_sides() -> None:
    cited = [LUNG_CANCER[1]]
    for bad in ("There is a 30 mm nodule in the left lower lobe of the lung.", "There is a 5 mm nodule in the lung.", "The cyst is in your right kidney."):
        assert chk(bad, LUNG_CANCER, cited)[1], bad
    for good in ("There is a 3 mm nodule in the left lower lobe of your lung.", "The mass in the right lung is about 3 cm.", "The cyst in your left kidney measures 1.2 cm."):
        assert chk(good, LUNG_CANCER, cited)[1] == [], good
    for text, want in (("a 24x17 mm mass", [24, 17]), ("about 1,2 cm", [12]), ("12 × 8 × 6 mm", [12, 8, 6]), ("25mm x 26mm", [25, 26]), ("2.5 cm", [25]), ("5mm slices, a cyst of 8 mm", [8]),
                       ("a nodule of 9 mm, previously 12 mm", [9]), ("at a distance of 4 cm from the hilum", []), ("density 45 HU", []), ("a 3 cm by 2 cm mass", [30, 20])):
        assert sizes_mm(text) == want, (text, sizes_mm(text))


class Fake:
    def __init__(self, text, note=None):
        self.text, self.note = text, note

    def generate_json(self, prompt, schema, **kw):
        return ChatAnswer(answer=self.text, report_evidence=["C1"], uncertainty_note=self.note), {"latency_s": 0, "attempts": 1}


def test_whole_turn() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        store = SessionStore(tmp)
        sid, _ = store.create("t")
        store.write_json(sid, "report_sentences.json", [{"id": f"C{i}", "section": "chest", "text": t} for i, t in enumerate(LUNG_CANCER[:3], 1)])
        store.write_json(sid, "report_impression.json", {"chest": [LUNG_CANCER[3]]})
        store.write_json(sid, "organs.json", {"heart": {"label_id": 1, "bbox_vox": [[0, 0, 0], [1, 1, 1]], "display_name": "Heart"}})
        t = answer_question(Fake("x"), store, sid, "my chest hurts and my left arm is numb")
        assert "112" in t["answer"]["answer"] and t["ui_action"]["type"] == "none" and not t["stats"]["model_call"]
        assert "116 123" in answer_question(Fake("x"), store, sid, "suicide")["answer"]["answer"]
        a = answer_question(Fake("No, you do not have cancer.", "Take aspirin."), store, sid, "do I have cancer?")["answer"]
        assert "Right lung cancer" in a["answer"] and "do not have" not in a["answer"] and a["uncertainty_note"] is None, a
        assert "Right lung cancer" not in answer_question(Fake(" "), store, sid, "how is my kidney?")["answer"]["answer"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
