"""Negated parts of a sentence are removed, real findings stay. Sentences are invented or typical phrasings, no patient data.

    PYTHONPATH=. python -m tests.test_negation
"""
from backend.app.llm.summary import is_normal
from backend.app.report.negation import without_negated

NORMAL = ["Pericardial effusion was not detected.", "Pleural effusion-thickening was not observed.", "No mass, nodule or infiltration was detected.",
          "Nodular lesion, infiltration and consolidation area is not observed.", "As far as can be seen, the heart size is normal.",
          "Vertebral heights are preserved.", "The bone structures are natural.", "Free fluid could not be seen.",
          "There are no enlarged lymph nodes in the mediastinum or at the hila.", "The gallbladder is not enlarged.",
          "No focal consolidation, effusion, or pneumothorax.", "The lungs are clear of any focal consolidation, effusion or pneumothorax.",
          "The abdomen is free of fluid.", "No abnormal enhancement is seen on the enhancement scan.", "No dilatation, fluid accumulation, or gas-fluid level is seen in the bowel."]
FINDING = ["A nodule is seen in the right lung, pleural effusion was not detected.", "There is a cyst in the liver and ascites was not observed.",
           "No pleural effusion, a nodule in the right lung was observed.", "A nodule that was not seen on the previous scan is present.",
           "Malignancy could not be excluded for the mass.", "A nodule was observed, but effusion was not detected.",
           "The nodule was not observed in the previous examination.", "The airways are open, atelectasis in the left lower lobe.",
           "No abnormality in the size of the pancreas, small patchy calcifications are seen inside.",
           "The gallbladder is not enlarged, with no thickening, and small high-density foci are seen inside.",
           "No abnormality is seen in either kidney with multiple cysts in the left kidney.",
           "There is soft tissue density in the mediastinum which does not cause a mass effect.",
           "A lesion whose borders could not be distinguished from the gallbladder was observed.",
           "It could not be evaluated well due to lack of contrast and as far as can be observed; There are extensive plaques in the aorta.",
           "As far as can be seen, there is an increase in heart size.", "Aortic valve replacement was performed.", "Absence of the gallbladder is observed.",
           "No consolidation or effusion, small nodule in the left lung.", "The lungs are clear, calcified granuloma in the spleen.",
           "There is a nodule in the lung, a cyst in the liver, and ascites was not detected."]


def main() -> None:
    for t in NORMAL:
        assert is_normal(t), (t, without_negated(t))
    for t in FINDING:
        assert not is_normal(t), (t, without_negated(t))
    left = without_negated(FINDING[0])
    assert "nodule" in left and "effusion" not in left, left
    left = without_negated(FINDING[-1])
    assert "nodule" in left and "cyst" in left and "ascites" not in left, left
    print("PASSED negation:", len(NORMAL), "normal and", len(FINDING), "finding sentences")


if __name__ == "__main__":
    main()
