"""Report anatomy term -> TotalSegmentator organ keys (class_map["total"], TotalSegmentator 2.18.0).

- A mapped term resolves to a LIST of organ keys ("right lung" -> its 3 lobes).
- A term mapped to None is a known structure with no segmentation (mediastinum, hilum,
  pleura, lymph nodes, bile ducts, ...): the UI must answer "not found" for it.
- Matching is case-insensitive, on word boundaries, longest term first, so
  "gallbladder" never matches "bladder" and "intrahepatic bile duct" beats "hepatic".

    python -m backend.app.report.organ_vocab "A cyst is seen in the right kidney."
"""

from __future__ import annotations

import re
import sys

SIDES = ("left", "right")

LUNG_LOBES = {
    "right": ["lung_upper_lobe_right", "lung_middle_lobe_right", "lung_lower_lobe_right"],
    "left": ["lung_upper_lobe_left", "lung_lower_lobe_left"],
}
ALL_LUNG = LUNG_LOBES["right"] + LUNG_LOBES["left"]
VERTEBRAE = [f"vertebrae_{v}" for v in ["C1", "C2", "C3", "C4", "C5", "C6", "C7"]] + [
    f"vertebrae_T{i}" for i in range(1, 13)
] + [f"vertebrae_L{i}" for i in range(1, 6)] + ["vertebrae_S1", "sacrum"]
RIBS = [f"rib_{s}_{i}" for s in SIDES for i in range(1, 13)]
BONES = VERTEBRAE + RIBS + ["sternum"] + [f"{b}_{s}" for b in ("hip", "femur", "humerus", "scapula", "clavicula") for s in SIDES]

VOCAB: dict[str, list[str] | None] = {
    # --- abdomen ---
    "liver": ["liver"], "hepatic": ["liver"],
    "spleen": ["spleen"], "splenic": ["spleen"],
    "gallbladder": ["gallbladder"], "gall bladder": ["gallbladder"],
    "pancreas": ["pancreas"], "pancreatic": ["pancreas"],
    "stomach": ["stomach"], "gastric": ["stomach"],
    "duodenum": ["duodenum"], "duodenal": ["duodenum"],
    "small bowel": ["small_bowel"], "small intestine": ["small_bowel"],
    "colon": ["colon"], "large intestine": ["colon"], "sigmoid colon": ["colon"],
    "ascending colon": ["colon"], "descending colon": ["colon"], "transverse colon": ["colon"],
    "intestine": ["small_bowel", "colon"], "intestines": ["small_bowel", "colon"],
    "intestinal": ["small_bowel", "colon"], "bowel": ["small_bowel", "colon"],
    "esophagus": ["esophagus"], "oesophagus": ["esophagus"],
    "kidney": ["kidney_right", "kidney_left"], "kidneys": ["kidney_right", "kidney_left"],
    "both kidneys": ["kidney_right", "kidney_left"], "bilateral kidneys": ["kidney_right", "kidney_left"],
    "adrenal gland": ["adrenal_gland_right", "adrenal_gland_left"],
    "adrenal glands": ["adrenal_gland_right", "adrenal_gland_left"],
    "bilateral adrenal glands": ["adrenal_gland_right", "adrenal_gland_left"],
    # --- pelvis ---
    "bladder": ["urinary_bladder"], "urinary bladder": ["urinary_bladder"],
    "prostate": ["prostate"], "prostate gland": ["prostate"],
    # --- chest ---
    "lung": ALL_LUNG, "lungs": ALL_LUNG, "both lungs": ALL_LUNG, "bilateral lungs": ALL_LUNG,
    "trachea": ["trachea"],
    "heart": ["heart"],
    "thyroid": ["thyroid_gland"], "thyroid gland": ["thyroid_gland"],
    # --- vessels / bones ---
    "aorta": ["aorta"], "abdominal aorta": ["aorta"], "thoracic aorta": ["aorta"],
    "inferior vena cava": ["inferior_vena_cava"], "postcava": ["inferior_vena_cava"],
    "superior vena cava": ["superior_vena_cava"],
    "portal vein": ["portal_vein_and_splenic_vein"], "splenic vein": ["portal_vein_and_splenic_vein"],
    "pulmonary vein": ["pulmonary_vein"], "pulmonary veins": ["pulmonary_vein"],
    "spine": VERTEBRAE, "vertebrae": VERTEBRAE, "vertebral bodies": VERTEBRAE, "sacrum": ["sacrum"],
    "ribs": RIBS, "sternum": ["sternum"],
    "lumbar spine": [f"vertebrae_L{i}" for i in range(1, 6)],
    "thoracic spine": [f"vertebrae_T{i}" for i in range(1, 13)],
    "cervical spine": [f"vertebrae_C{i}" for i in range(1, 8)],
    "pelvic bone": ["hip_left", "hip_right", "sacrum"], "pelvic bones": ["hip_left", "hip_right", "sacrum"],
    "bone": BONES, "bones": BONES,
    # --- known structures WITHOUT a segmentation -> "not found" ---
    "mediastinum": None, "mediastinal": None,
    "hilum": None, "hila": None, "hilus": None, "hilar": None,
    "pulmonary hila": None, "pulmonary hilum": None, "bilateral hilus": None,
    "pleura": None, "pleural": None, "pleural cavity": None, "subpleural": None,
    "chest cavity": None, "thoracic cavity": None, "chest wall": None,
    "bronchus": None, "bronchi": None, "bronchial": None,
    "great vessels": None, "pulmonary artery": None, "coronary artery": None, "coronary arteries": None,
    "lymph node": None, "lymph nodes": None,
    "peritoneum": None, "retroperitoneum": None, "retroperitoneal": None,
    "mesentery": None, "abdominal cavity": None, "pelvic cavity": None, "peritoneal cavity": None,
    "intraperitoneal": None, "perirenal": None, "peripancreatic": None, "intrahepatic duct": None,
    "bile duct": None, "bile ducts": None, "common bile duct": None,
    "intrahepatic bile duct": None, "intrahepatic bile ducts": None,
    "extrahepatic bile duct": None, "extrahepatic bile ducts": None, "pancreatic duct": None,
    "ureter": None, "ureters": None, "renal pelvis": None,
    "seminal vesicle": None, "seminal vesicles": None,
    "uterus": None, "uterine": None, "ovary": None, "ovaries": None, "adnexa": None, "adnexal": None, "ovarian": None, "vagina": None, "omentum": None, "omental": None, "mesenteric": None, "breast": None, "breasts": None, "axilla": None, "axillary": None,
    "rectum": None, "rectal": None, "appendix": None,
    # --- everyday words and structures that were missing (a patient asked "show me my hips") ---
    "hip": ["hip_left", "hip_right"], "hips": ["hip_left", "hip_right"], "both hips": ["hip_left", "hip_right"],
    "hip bone": ["hip_left", "hip_right"], "hip bones": ["hip_left", "hip_right"],
    "hip joint": ["hip_left", "hip_right"], "hip joints": ["hip_left", "hip_right"],
    "femur": ["femur_left", "femur_right"], "femurs": ["femur_left", "femur_right"],
    "thigh bone": ["femur_left", "femur_right"], "thigh bones": ["femur_left", "femur_right"],
    "thighbone": ["femur_left", "femur_right"], "thighbones": ["femur_left", "femur_right"],
    "femoral head": ["femur_left", "femur_right"], "femoral heads": ["femur_left", "femur_right"],
    "spinal cord": ["spinal_cord"], "backbone": VERTEBRAE,
    "windpipe": ["trachea"], "gullet": ["esophagus"], "food pipe": ["esophagus"], "breastbone": ["sternum"],
    "collarbone": ["clavicula_left", "clavicula_right"], "collarbones": ["clavicula_left", "clavicula_right"],
    "clavicle": ["clavicula_left", "clavicula_right"], "clavicles": ["clavicula_left", "clavicula_right"],
    "shoulder blade": ["scapula_left", "scapula_right"], "shoulder blades": ["scapula_left", "scapula_right"],
    "scapula": ["scapula_left", "scapula_right"], "humerus": ["humerus_left", "humerus_right"],
    "upper arm bone": ["humerus_left", "humerus_right"],
    "iliac artery": ["iliac_artery_left", "iliac_artery_right"], "iliac arteries": ["iliac_artery_left", "iliac_artery_right"],
    "iliac vein": ["iliac_vena_left", "iliac_vena_right"], "iliac veins": ["iliac_vena_left", "iliac_vena_right"],
    "carotid artery": ["common_carotid_artery_left", "common_carotid_artery_right"],
    "carotid arteries": ["common_carotid_artery_left", "common_carotid_artery_right"],
    "psoas": ["iliopsoas_left", "iliopsoas_right"], "iliopsoas": ["iliopsoas_left", "iliopsoas_right"],
    "womb": None, "back passage": None,
}

# Side-specific terms, generated so every phrasing variant maps the same way.
for _side in SIDES:
    VOCAB[f"{_side} kidney"] = [f"kidney_{_side}"]
    VOCAB[f"{_side} adrenal gland"] = [f"adrenal_gland_{_side}"]
    VOCAB[f"{_side} adrenal"] = [f"adrenal_gland_{_side}"]
    VOCAB[f"{_side} lung"] = LUNG_LOBES[_side]
    VOCAB[f"{_side} hilum"] = None
    VOCAB[f"{_side} ribs"] = [r for r in RIBS if f"_{_side}_" in r]
    for _word, _key in (("hip", "hip"), ("hip bone", "hip"), ("hip joint", "hip"), ("femur", "femur"),
                        ("thigh bone", "femur"), ("thighbone", "femur"), ("femoral head", "femur"),
                        ("collarbone", "clavicula"), ("clavicle", "clavicula"), ("shoulder blade", "scapula"),
                        ("humerus", "humerus"), ("iliac artery", "iliac_artery"), ("iliac vein", "iliac_vena"),
                        ("carotid artery", "common_carotid_artery"), ("psoas", "iliopsoas")):
        VOCAB[f"{_side} {_word}"] = [f"{_key}_{_side}"]
    for _lobe in ("upper", "middle", "lower", "low"):
        name = "lower" if _lobe == "low" else _lobe
        key = f"lung_{name}_lobe_{_side}"
        if key not in LUNG_LOBES[_side]:
            continue  # no left middle lobe
        for phrase in (
            f"{_side} lung {_lobe} lobe", f"{_side} {_lobe} lobe", f"{_side} {_lobe} lung lobe",
            f"{_lobe} lobe of the {_side} lung", f"{_lobe} lobe of {_side} lung",
        ):
            VOCAB[phrase] = [key]

# Unsegmentable terms that name the same structure share a concept id, so retrieval can match
# "hilum" in a question with "bilateral hilus" in the report. Terms not listed are their own concept.
_CONCEPT_GROUPS = {
    "mediastinum": ["mediastinum", "mediastinal"],
    "hilum": ["hilum", "hila", "hilus", "hilar", "pulmonary hila", "pulmonary hilum", "bilateral hilus",
              "left hilum", "right hilum"],
    "pleura": ["pleura", "pleural", "pleural cavity", "subpleural", "chest cavity", "thoracic cavity", "chest wall"],
    "bronchi": ["bronchus", "bronchi", "bronchial"],
    "lymph_node": ["lymph node", "lymph nodes"],
    "retroperitoneum": ["retroperitoneum", "retroperitoneal"],
    "peritoneum": ["peritoneum", "peritoneal cavity", "intraperitoneal", "abdominal cavity"],
    "bile_duct": ["bile duct", "bile ducts", "common bile duct", "intrahepatic bile duct", "intrahepatic bile ducts",
                  "extrahepatic bile duct", "extrahepatic bile ducts", "intrahepatic duct"],
    "ureter": ["ureter", "ureters"],
    "seminal_vesicle": ["seminal vesicle", "seminal vesicles"],
    "uterus": ["uterus", "uterine", "womb"],
    "adnexa": ["adnexa", "adnexal", "ovarian", "ovary", "ovaries"],
    "rectum": ["rectum", "rectal", "back passage"],
}
CONCEPT_OF = {t: c for c, terms in _CONCEPT_GROUPS.items() for t in terms}


def concepts(text: str) -> set[str]:
    """Anatomy concepts in text: 'organ:<key>' for segmentable organs, 'term:<concept>' otherwise."""
    out: set[str] = set()
    for h in find_organ_mentions(text):
        if h["organ_keys"]:
            out.update(f"organ:{k}" for k in h["organ_keys"])
        else:
            term = " ".join(h["term"].lower().split())
            out.add(f"term:{CONCEPT_OF.get(term, term)}")
    return out


_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(t).replace(r"\ ", r"\s+") for t in sorted(VOCAB, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def lookup(term: str) -> list[str] | None:
    """Exact term -> organ keys; None if unsegmentable. Raises KeyError if the term is unknown."""
    return VOCAB[" ".join(term.lower().split())]


def find_organ_mentions(text: str) -> list[dict]:
    """All anatomy mentions in text, in order: {term, start, end, organ_keys (None = not segmentable)}."""
    return [
        {"term": m.group(0), "start": m.start(), "end": m.end(), "organ_keys": lookup(m.group(0))}
        for m in _PATTERN.finditer(text)
    ]


if __name__ == "__main__":
    for hit in find_organ_mentions(" ".join(sys.argv[1:]) or "A cyst is in the right kidney."):
        print(f"{hit['term']!r:32} -> {hit['organ_keys'] or 'NOT SEGMENTABLE'}")
