"""MedGemma reads the report and lists the findings; code checks every item.

On 40 unseen AMOS reports against reference answers: F1 0.78, against 0.67 for the word rules (eval/fx_score.py).
The prompt is the measured one (hash 2d0481b3d7c8); change it only with a new measurement. Runs as a child process during processing, so MedGemma's memory is free again before VoxTell starts:

    python -m backend.app.report.llm_findings <session folder>     -> report_findings_llm.json
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

from backend.app.llm.summary import is_normal
from backend.app.report.finding_plan import KEYWORDS, LUNGS, _side_set, bones_in, lung_lobes, organs_in
from backend.app.report.measure import sizes_mm

FAMILIES = ["cyst", "lesion", "lung lesion", "stone", "gallstone", "fluid", "heart fluid", "bulla", "emphysema", "atelectasis",
            "lung opacity", "fibrosis", "airways", "pleura", "calcification", "thickened wall", "enlarged", "dilated", "position",
            "diverticulum", "other", "lymph nodes"]

LOBES = {"right upper lobe": "lung_upper_lobe_right", "right middle lobe": "lung_middle_lobe_right", "right lower lobe": "lung_lower_lobe_right",
         "left upper lobe": "lung_upper_lobe_left", "left lower lobe": "lung_lower_lobe_left"}
PLACES = {**{k: [v] for k, v in LOBES.items()}, "right lung": LUNGS[:3], "left lung": LUNGS[3:], "both lungs": LUNGS,
          "liver": ["liver"], "gallbladder": ["gallbladder"], "spleen": ["spleen"], "pancreas": ["pancreas"], "stomach": ["stomach"],
          "duodenum": ["duodenum"], "small bowel": ["small_bowel"], "colon": ["colon"], "esophagus": ["esophagus"],
          "right kidney": ["kidney_right"], "left kidney": ["kidney_left"], "both kidneys": ["kidney_right", "kidney_left"], "right adrenal gland": ["adrenal_gland_right"],
          "left adrenal gland": ["adrenal_gland_left"], "both adrenal glands": ["adrenal_gland_right", "adrenal_gland_left"], "urinary bladder": ["urinary_bladder"], "prostate": ["prostate"], "heart": ["heart"],
          "aorta": ["aorta"], "iliac arteries": ["iliac_artery_left", "iliac_artery_right"], "portal vein": ["portal_vein_and_splenic_vein"],
          "inferior vena cava": ["inferior_vena_cava"], "trachea": ["trachea"], "thyroid": ["thyroid_gland"], "spine": [], "other place": []}
MEANING = {"cyst": "cyst", "lesion": "nodule, mass, tumour or spot outside the lungs", "lung lesion": "nodule, mass or spot in a lung",
           "stone": "stone in a kidney, ureter or bladder", "gallstone": "stone in the gallbladder", "fluid": "free fluid: pleural effusion, ascites, fluid in the pelvis (not hydronephrosis)",
           "heart fluid": "pericardial effusion", "bulla": "bulla, bleb", "emphysema": "emphysema, increased lung lucency",
           "atelectasis": "collapsed or incompletely expanded lung", "lung opacity": "ground glass, consolidation, patchy shadows, inflammation in a lung",
           "fibrosis": "stripes, streaks, linear shadows, scarring in a lung", "airways": "thickened bronchial walls, bronchiectasis",
           "pleura": "pleural thickening", "calcification": "calcification, calcified plaque", "thickened wall": "thickened wall of an organ",
           "enlarged": "enlarged organ", "dilated": "dilated duct, bowel or vessel, hydronephrosis", "position": "organ in an unusual position",
           "diverticulum": "diverticulum, pouch", "lymph nodes": "lymph nodes", "other": "anything else abnormal"}

PROMPT = """You read part of a CT report. List every abnormal finding that these sentences say is present now.

Rules:
- Skip normal findings and findings that are absent ("no ...", "not seen", "without ..."), resolved or unchanged.
- Use only what the sentences say. Do not guess.
- "finding": one of these names (meaning in brackets):
{families}
- "places": one or more of: {places}. Use "other place" for any other place (lymph nodes, uterus, adnexa, rectum, ureter, bile ducts, pelvic or abdominal cavity, mediastinum).
- "ids": the ids of the sentences that describe the finding.
- "size_mm": the largest size written for it, in millimetres (2 cm = 20); null if no size is written.
- Go through the sentences one by one and list ALL abnormal findings. Write each item only once: "multiple stones in both kidneys" is ONE item with the place "both kidneys".
- If nothing is abnormal, answer [].

Answer only with one JSON list, one item per line, for example:
[
{{"ids": ["A2"], "finding": "cyst", "places": ["liver"], "size_mm": 9}},
{{"ids": ["A4", "I2"], "finding": "stone", "places": ["left kidney"], "size_mm": null}},
{{"ids": ["C3"], "finding": "fluid", "places": ["right lung"], "size_mm": null}}
]

Sentences:
{sentences}
"""


def prompt(sentences: list[dict]) -> str:
    fam = "\n".join(f"  {k} ({v})" for k, v in MEANING.items())
    return PROMPT.format(families=fam, places=", ".join(PLACES), sentences="\n".join(f"{s['id']}: {s['text']}" for s in sentences))


PROMPT_HASH = hashlib.sha256(PROMPT.encode() + json.dumps([MEANING, list(PLACES)]).encode()).hexdigest()[:12]


def parse(text: str) -> list[dict] | None:
    """All JSON objects in the answer (the model sometimes writes several lists). None if there is no readable item and no []."""
    dec, out, i = json.JSONDecoder(), [], 0
    while (i := text.find("{", i)) >= 0:
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict) and obj not in out:  # the model sometimes repeats an item until the token limit
            out.append(obj)
        i = end
    return out if out or re.match(r"\s*\[\s*\]", text) else None


def place_keys(name: str) -> list[str]:
    """A place from the list, else what the app's organ words make of it ("right liver" = liver, "ureter" = none)."""
    n = name.lower().strip()
    if n in PLACES:
        return PLACES[n]
    if re.search(r"lung|lobe", n):
        return lung_lobes(n)
    return organs_in(n)


CHEST_WORDS = re.compile(r"\blungs?\b|pulmon|pleura|thora|chest|bronch|\blobes? of (?:the |both )?(?:right |left )?lungs?\b", re.I)
VESSELS = ("aorta", "iliac_artery_left", "iliac_artery_right", "portal_vein_and_splenic_vein", "inferior_vena_cava", "superior_vena_cava")
BONE_KEYS = ("vertebrae", "rib_", "sternum", "hip_", "femur_", "humerus_", "scapula_", "clavicula_", "sacrum")
# Important findings the measured prompt has no name for; the model calls them "other" or similar,
# so code names them from the cited sentence. Not part of the measured result.
B5 = {"pneumothorax": r"pneumothora\w*", "free air": r"free (?:air|gas)|pneumoperitone\w*|(?:sub|under the )diaphragm\w* (?:free )?(?:air|gas)",
      "aneurysm": r"aneurysm\w*", "fracture": r"fractur\w*"}


# a finding that becomes a VoxTell spot must be named in its sentences
OWN_WORDS = {"cyst": r"\bcyst|\bcystic", "stone": r"stone|calcul|lithiasis|high-density foc|hyperdens", "gallstone": r"stone|calcul|lithiasis|high-density foc|hyperdens",
             "diverticulum": r"diverticul|pouch", "bulla": r"bulla|lucid|lucen|translucen|cystic", "heart fluid": r"pericard",
             "fluid": r"effusion|fluid|liquid|ascites|hydrops",
             "lesion": r"lesion|nodul|mass|tumou?r|metasta|cancer|carcinom|malignan|foc(?:us|i)|absces|polyp|thromb|neoplas|spot|shadow",
             "lung lesion": r"lesion|nodul|mass|tumou?r|metasta|cancer|carcinom|malignan|foc(?:us|i)|absces|polyp|neoplas|spot|shadow"}


# organ words the vocabulary does not know ("prostatic", "cholecystitis"): the model's organ counts if its stem is written
STEMS = {"prostate": [r"prostat"], "gallbladder": [r"cholecyst"], "liver": [r"hepat"], "spleen": [r"splen"], "pancreas": [r"pancrea"],
         "stomach": [r"gastr"], "urinary_bladder": [r"vesic", r"cystitis"], "kidney_right": [r"\brenal|nephr"], "kidney_left": [r"\brenal|nephr"],
         "esophagus": [r"esophag|oesophag"], "duodenum": [r"duoden"], "colon": [r"colon|colitis|\bcolic"]}


def b5_family(fam: str, text: str) -> str:
    from backend.app.report.negation import without_negated

    rest = without_negated(text)
    for name, pattern in B5.items():
        if re.search(pattern, rest, re.I) and fam in ("other", "lesion", "lung lesion", "dilated", "enlarged", "fluid", "bulla", "emphysema", name):
            return name
    return fam


def check(ids: list[str], fam: str, organs: list[str], size, text_of: dict) -> dict | None:
    """The code checks: real ids, not only normal sentences, a size that is written, organs that the sentences name."""
    ids = [i for i in ids if i in text_of]
    if not ids or all(is_normal(text_of[i]) for i in ids):
        return None
    text = " ".join(text_of[i] for i in ids)
    if size is not None and not any(abs(size - s) <= 0.5 for s in sizes_mm(text)):
        size = None
    named = set(organs_in(text)) | {k for k in organs if any(re.search(w, text, re.I) for w in STEMS.get(k, ()))}
    lungs = set(LUNGS)
    fam = b5_family(fam, text)
    if fam in OWN_WORDS and not re.search(OWN_WORDS[fam], text, re.I):  # "cholecystitis" is no cyst, "Bladder diverticulum" no cyst
        fam = next((n for n, w in KEYWORDS.items() if n in FAMILIES and n not in ("lesion", "lung lesion") and re.search(w, text, re.I)
                    and (n not in OWN_WORDS or re.search(OWN_WORDS[n], text, re.I))), "other")
    chest = CHEST_WORDS.search(text)
    if fam == "fluid" and re.search(r"pericard", text, re.I) and not re.search(r"pleura", text, re.I):
        fam, organs = "heart fluid", ["heart"]
    elif fam == "fluid" and not chest:
        organs = []  # fluid "around the liver and spleen" is free fluid in the belly: no organ outline
    elif fam in ("pneumothorax", "fluid") and (named & lungs or chest):
        sides = _side_set(text)
        organs = [k for k in LUNGS if not sides or k.endswith(tuple(sides))]  # pleural fluid: the whole side, as the app shows it
    elif fam == "pleura":
        sides = _side_set(text)
        organs = [k for k in LUNGS if not sides or k.endswith(tuple(sides))]
    elif set(organs) & lungs and not chest and named - lungs:
        organs = [k for k in named if k not in lungs]  # "right lobe of the liver" is the liver
    elif set(organs) & lungs:
        lobes = set(lung_lobes(text)) if re.search(r"lung|lobe|pulmon", text, re.I) else set(organs) & lungs
        organs = [k for k in LUNGS if k in lobes] + [k for k in organs if k not in lungs and k in named]
    else:
        kept = [k for k in organs if k in named]
        organs = kept or ([] if not named else [k for k in named if k not in lungs] if fam not in ("lymph nodes",) else [])
    if fam in ("lymph nodes", "free air"):
        organs = []
    if fam == "aneurysm":
        organs = [k for k in organs if k in VESSELS] or [k for k in named if k in VESSELS]
    if fam == "fracture":
        organs = bones_in(text)  # numbered ribs and vertebrae, bones by name
    return {"ids": ids, "family": fam, "organs": organs, "size_mm": size}


# ------------------------------------------------------------------ in the app

MAX_TOKENS = 1500  # 900 cut off some answers with repeated items; exact repeats are removed by parse()
TIMEOUT_S = 240
GROUP = {"cyst": "cyst", "lesion": "lesion", "lung lesion": "lesion", "stone": "stone", "gallstone": "stone",
         "fluid": "fluid", "heart fluid": "fluid", "bulla": "air", "emphysema": "air", "atelectasis": "atelectasis",
         "lung opacity": "lung change", "fibrosis": "lung change", "airways": "airways", "pleura": "pleura",
         "calcification": "calcification", "thickened wall": "organ change", "enlarged": "organ change", "dilated": "organ change",
         "position": "organ change", "diverticulum": "organ change", "other": "organ change", "lymph nodes": "lymph nodes",
         "pneumothorax": "air outside", "free air": "air outside", "aneurysm": "organ change", "fracture": "fracture"}
# finding -> what the viewer does: a VoxTell spot ("focal", with its short prompt) or the organ outline ("organ")
SPOT_PROMPT = {"cyst": "{organ} cyst", "lesion": "{organ} lesion", "lung lesion": "lung nodule", "stone": "kidney stone",
               "gallstone": "gallbladder stone", "bulla": "pulmonary bulla", "atelectasis": "atelectasis", "fluid": "pleural effusion",
               "heart fluid": "pericardial effusion", "diverticulum": "bladder diverticulum"}
TEXT_ONLY = {"lymph nodes", "free air"}


def impression_lines(impression: dict | None) -> list[dict]:
    """I1, I2, ... in the same order as finding_plan.impression_only and the chat."""
    lines = [ln for lns in (impression or {}).values() for ln in lns]
    return [{"id": f"I{n}", "section": "impression", "text": ln} for n, ln in enumerate(lines, 1)]


def checked_items(answer: list[dict], text_of: dict) -> list[dict]:
    out = []
    for it in answer or []:
        fam = it.get("finding") if it.get("finding") in FAMILIES else "other"
        places = it.get("places") or []
        places = [places] if isinstance(places, str) else places
        organs = list(dict.fromkeys(k for p in places for k in place_keys(str(p))))
        size = it.get("size_mm") if isinstance(it.get("size_mm"), (int, float)) else None
        ids = [i for i in it.get("ids") or [] if isinstance(i, str)]
        item = check(ids, fam, organs, size, text_of)
        if item:
            out.append(item)
    return out


def _words(item: dict, text_of: dict) -> str:
    """The report's words for this finding (VoxTell reads them): the findings sentence, cut to the part about this organ
    when the sentence names several findings. The impression line only if no findings sentence is cited."""
    own = [text_of[i] for i in item["ids"] if not i.startswith("I")] or [text_of[i] for i in item["ids"]]
    parts = []
    for sent in own:
        clauses = [c.strip() for c in re.split(r";|,\s*(?:and|with|while|but)\b|\.\s", sent) if c.strip()]
        fit = [c for c in clauses if set(organs_in(c)) & set(item["organs"])]
        parts.append(fit[0] if len(fit) == 1 and len(clauses) > 1 else sent)
    return " / ".join(dict.fromkeys(parts))


def _spot(fam: str, organs: list[str]) -> tuple[str, str, str | None]:
    lungs = bool(organs) and all(k in LUNGS for k in organs)
    if fam == "cyst" and lungs:  # a cyst in the lung is filled with air: a bulla
        fam = "bulla"
    if fam == "lesion" and lungs:
        fam = "lung lesion"
    elif fam == "lung lesion" and not lungs:
        fam = "lesion"
    if fam == "stone" and organs == ["gallbladder"]:
        fam = "gallstone"
    if not organs or fam in TEXT_ONLY or fam == "stone" and not set(organs) <= {"kidney_right", "kidney_left"}:
        return fam, "text", None
    if fam in SPOT_PROMPT and not (fam == "fluid" and not lungs) and not (fam == "diverticulum" and "urinary_bladder" not in organs):
        word = "bone" if organs[0].startswith(BONE_KEYS) else re.sub(r"_(left|right)$", "", organs[0]).replace("_", " ")
        return fam, "focal", SPOT_PROMPT[fam].format(organ=word)
    return fam, "organ", None


def to_plan(answer: list[dict], sentences: list[dict], impression: dict | None, rules_plan: list[dict]) -> list[dict]:
    """MedGemma's checked items in the plan form of finding_plan.plan_findings. The word rules add calcifications and
    B5 findings the model left out (it can miss calcifications of the aorta and liver)."""
    text_of = {s["id"]: s["text"] for s in sentences + impression_lines(impression)}
    plan: list[dict] = []
    for it in checked_items(answer, text_of):
        name, kind, prompt = _spot(it["family"], it["organs"])
        organs = it["organs"] if kind != "text" else []
        only_imp = lambda ids: all(i.startswith("I") for i in ids)
        # one finding told twice: same organs, or the impression line about a finding of the findings section
        same = next((p for p in plan if GROUP.get(p["name"]) == GROUP.get(name) and p["kind"] == kind and (kind != "text" or p["name"] == name)
                     and (set(p["organs"]) == set(organs) or kind != "text" and set(organs) & set(p["organs"])
                          and (only_imp(it["ids"]) or only_imp(p["ids"]) or GROUP.get(name) == "fluid"))), None)  # one effusion per side
        if same:  # the findings sentence and the impression line about one finding
            if only_imp(same["ids"]) and not only_imp(it["ids"]):
                same["organs"] = organs  # the findings sentence is more exact about the place than the impression line
            elif not only_imp(it["ids"]):
                same["organs"] = list(dict.fromkeys(same["organs"] + organs))
            else:  # the impression line adds only places its findings sentence names, too ("both kidneys", largest in the left)
                said = set(organs_in(" ".join(text_of[i] for i in same["ids"] if not i.startswith("I"))))
                same["organs"] = list(dict.fromkeys(same["organs"] + [k for k in organs if k in said]))
            same["ids"] = sorted(set(same["ids"]) | set(it["ids"]), key=lambda i: (i.startswith("I"), i[0], int(re.sub(r"\D", "", i) or 0)))
            same["size_mm"] = same["size_mm"] or it["size_mm"]
            same["text"] = _words(same, text_of)
            continue
        item = {"kind": kind, "name": name, "organs": organs, "prompt": prompt, "size_mm": it["size_mm"], "ids": it["ids"], "source": "medgemma"}
        item["text"] = _words(item, text_of)
        plan.append(item)
    for p in plan:  # the rules read sizes like "6.4cm x 6.8cm" and lobes per part of a sentence: use them where they agree
        r = next((r for r in rules_plan if r["kind"] == p["kind"] == "focal" and GROUP.get(r["name"]) == GROUP.get(p["name"])
                  and set(r["ids"]) & {i for i in p["ids"] if not i.startswith("I")} and set(r["organs"]) & set(p["organs"])), None)
        if r:
            p["text"] = r["text"]  # the part of the sentence the rules matched: VoxTell finds more with it
            if r["size_mm"] and not p["size_mm"]:
                p["size_mm"] = r["size_mm"]
            if set(r["organs"]) < set(p["organs"]) and set(r["organs"]) <= set(LUNGS):
                p["organs"] = r["organs"]
    for r in rules_plan:  # calcifications and B5 findings the model did not list
        if r["kind"] == "focal":  # the model cited only the impression line: VoxTell reads the findings sentence the rules found
            p = next((p for p in plan if p["name"] == r["name"] and set(p["organs"]) & set(r["organs"]) and all(i.startswith("I") for i in p["ids"])), None)
            if p:
                p.update(ids=sorted(set(p["ids"]) | set(r["ids"]), key=lambda i: (i.startswith("I"), i)), text=r["text"],
                         size_mm=p["size_mm"] or r["size_mm"])
        if r["name"] not in ("calcification", *B5):
            continue
        same = [p for p in plan if p["name"] == r["name"] and (set(p["organs"]) & set(r["organs"]) or not p["organs"] or not r["organs"])]
        if not same:
            plan.append({**r, "source": "rules"})
        elif r["organs"] and not same[0]["organs"]:  # the model named it, the rules found the place
            same[0].update(kind=r["kind"], organs=r["organs"], prompt=r["prompt"])
    return plan


def load_answer(sdir: Path) -> dict | None:
    """The saved answer of this session, if it is usable: same prompt, readable JSON."""
    f = Path(sdir) / "report_findings_llm.json"
    try:
        got = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    return got if got.get("prompt") == PROMPT_HASH and isinstance(got.get("items"), list) and got["items"] else None


def run_child(sdir: Path) -> dict:
    """MedGemma in its own process: its memory is free again when VoxTell starts. Returns the stats; raises on failure."""
    import subprocess

    root = Path(__file__).resolve().parents[3]
    try:
        proc = subprocess.run([sys.executable, "-m", "backend.app.report.llm_findings", str(sdir)], cwd=root,
                              capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"MedGemma took longer than {TIMEOUT_S} s") from None
    if proc.returncode != 0:
        raise RuntimeError(f"MedGemma failed (exit {proc.returncode}): {proc.stderr.strip().splitlines()[-1][:300] if proc.stderr.strip() else ''}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main(sdir: Path) -> None:
    import resource

    from backend.app.llm.engine import get_engine

    sentences = json.loads((sdir / "report_sentences.json").read_text())
    imp_file = sdir / "report_impression.json"
    impression = json.loads(imp_file.read_text()) if imp_file.exists() else {}
    t0 = time.perf_counter()
    engine = get_engine()
    load_s = time.perf_counter() - t0
    text, stats = engine.generate(prompt(sentences + impression_lines(impression)), max_tokens=MAX_TOKENS, prefill="[\n")
    items = parse(text)
    out = {"prompt": PROMPT_HASH, "items": items, "raw": text, "seconds": round(time.perf_counter() - t0, 2), "load_s": round(load_s, 2),
           "generate_s": stats["latency_s"], "tokens": stats["generation_tokens"], "mlx_peak_gb": stats["mlx_peak_gb"],
           "network_calls": stats["network_calls"]}
    (sdir / "report_findings_llm.json").write_text(json.dumps(out, indent=1))
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak = rss / 1e9 if sys.platform == "darwin" else rss / 1e6
    print(json.dumps({k: out[k] for k in ("seconds", "load_s", "generate_s", "tokens", "mlx_peak_gb", "network_calls")}
                     | {"peak_rss_gb": round(peak, 2), "items": None if items is None else len(items)}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
