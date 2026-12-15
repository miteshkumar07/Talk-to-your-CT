"""Turn report sentences into a viewing plan.

Every finding becomes one of:
  focal  -> a spot with a boundary (cyst, nodule, bulla, stone, pouch...): VoxTell marks it, shown bright inside a faint organ
  organ  -> a diffuse change (thickening, enlargement, emphysema, position...): highlight the organ mask only, no "lesion"
  text   -> no organ that can be marked (e.g. "calcific foci in the pelvis"): mentioned in text only
Normal and negated sentences get nothing. Used by the pipeline (stage "findings").

    PYTHONPATH=. python -m backend.app.report.finding_plan amos_0144
"""

from __future__ import annotations

import re
import sys

from backend.app.llm.summary import is_normal
from backend.app.report.measure import sizes_mm
from backend.app.report.negation import UNCHANGED, without_gone, without_negated
from backend.app.report.organ_vocab import find_organ_mentions

LUNGS = [f"lung_{l}_lobe_{s}" for s in ("right", "left") for l in ("upper", "middle", "lower") if (l, s) != ("middle", "left")]
KIDNEYS = ["kidney_right", "kidney_left"]

# (name, kind, pattern, short VoxTell prompt or None, where to look: "lungs" = lung lobes from the words, else organ keys)
RULES = [
    ("lymph nodes", "text", r"lymph nodes?", None, []),  # no lymph node mask: text only
    # important findings that are shown as text or as a whole organ
    ("pneumothorax", "organ", r"pneumothora\w*", None, "lungs"),  # the side of the chest; not marked by VoxTell
    ("free air", "text", r"free (?:air|gas)|pneumoperitone\w*", None, []),  # no mask for the space around the bowel
    ("aneurysm", "organ", r"aneurysm\w*", None, "vessels"),
    ("fracture", "organ", r"fractur\w*", None, "bones"),
    ("heart fluid", "focal", r"(effusions?|liquid|fluid)[^.]*pericard\w*|pericardial (effusion|fluid)", "pericardial effusion", ["heart"]),
    ("bulla", "focal", r"bulla\w*|lucid shadows?|cystic (lucen\w*|lucid)|(?:lung )?(?:texture|marking)s?[- ]free|(?:without|devoid of) (?:lung|pulmonary|vascular) (?:texture|marking)s?", "pulmonary bulla", "lungs"),
    ("diverticulum", "focal", r"diverticul\w*|pouch", "bladder diverticulum", ["urinary_bladder"]),  # only if the bladder is named
    ("diverticulum", "organ", r"diverticul\w*", None, None),  # in the bowel: highlight the organ
    ("gallstone", "focal", r"\b(?:gall ?)?stones?\b|chole(?:cysto)?lith\w*|\bcalcul\w*|high-density foc(i|us)", "gallbladder stone", ["gallbladder"]),  # needs GALL
    ("stone", "focal", r"\bstones?\b|nephrolith\w*|\bcalcul(?:us|i)\b|high-density foci[^.]*?(renal pelvis|calyc\w*)", "kidney stone", KIDNEYS),
    ("cyst", "focal", r"cysts?\b|cystic (low-density )?(lesions?|foci|focus)", "{organ} cyst", None),
    # collapsed lung: VoxTell marks it fairly well
    ("atelectasis", "focal", r"(?<!fibro)(?<!fibro-)atelecta\w*", "atelectasis", "lungs"),
    # haze without a clear edge: VoxTell marked far too much, so the lobe is highlighted. A named nodule or mass goes on to its own rule
    ("lung opacity", "organ", r"^(?!.*(?:nodul|\bmass\b|\bmasses|tumou?r|metasta)).*(?:ground[- ]?glass|infiltrat\w*|consolidat\w*|pneumoni\w*|tree[- ]in[- ]bud|crazy[- ]paving)",
     None, "lungs"),
    ("fibrosis", "organ", r"strip-like|streak\w*|fibro\w*|cord-like", None, "lungs"),  # scarring: highlight the lobes
    ("lung lesion", "focal", r"nodul\w*|nodules?|masses|mass\b|lumps?|lesions?|spots?|foc(i|us)|opacit\w*|shadows?", "lung nodule", "lungs"),
    ("calcification", "organ", r"calcif\w*|calcific", None, None),  # calcified foci in an organ: highlight the organ (review: prostate)
    ("lesion", "focal", r"nodul\w*|nodules?|masses|mass\b|lumps?|lesions?|tumou?rs?|foc(us|i)|shadows?", "{organ} lesion", None),
    ("fluid", "focal", r"effusions?|liquid|fluid", "pleural effusion", "lungs"),
    ("emphysema", "organ", r"emphysema|translucen\w*|diameter is widened", None, "lungs"),
    ("airways", "organ", r"bronch\w*", None, "lower lungs"),
    ("pleura", "organ", r"pleura\w*", None, "lungs"),
    ("thickened wall", "organ", r"thicken\w*", None, None),
    ("enlarged", "organ", r"enlarge\w*|hyperplas\w*|swollen", None, None),
    ("position", "organ", r"(lower|higher) in position|positioned|displace\w*", None, None),
    ("dilated", "organ", r"dilat\w*", None, None),
]
CHEST_ONLY = {"pneumothorax", "atelectasis", "lung opacity", "fibrosis", "bulla", "lung lesion", "fluid", "heart fluid", "emphysema", "airways", "pleura"}
SIDE_BY_SIDE = {"atelectasis", "lung opacity", "fluid"}
# "Except for the nodules described, there was no ...": points back to a finding that has its own sentence already.
POINTS_BACK = re.compile(r"\b(?:except(?: for)?|apart from|other than|aside from|besides)\s+(?:the|these|those|this)\b[^,;.]*\b(?:described|mentioned|noted|above|reported|defined)\b", re.I)
GALL = re.compile(r"gall ?bladder|gall ?stones?|cholelith|cholecysto?lith", re.I)
RENAL = re.compile(r"\bkidneys?\b|\brenal\b|\bcaly|\bcalic|nephrolith", re.I)
BLADDER = re.compile(r"(?<!gall)(?<!gall )\bbladder\b", re.I)
# "The findings are typical of viral pneumonia": a comment on what was described before, not one more finding
COMMENT = re.compile(r"\b(?:findings?|appearances?|features|picture|pattern|changes|aspects?|these|this)\b[^.;]{0,40}\b(?:is|are|was|were|may|might|could|can|suggest\w*|indicat\w*|favou?r\w*|represent\w*)\b"
                     r"|\b(?:typical|characteristic|suggestive|indicative) of\b|\b(?:compatible|consistent|in keeping) with\b|\bin favou?r of\b|\bdifferential diagnos\w+|\bfollow-?up\b|\bcorrelat\w+\b", re.I)
# "in both lungs, the largest in the left lower lobe": says where the biggest one is, not where all are
BIGGEST = re.compile(r"[,(]?\s*\b(?:with\s+)?(?:the\s+)?(?:largest|biggest|larger|bigger|most\s+(?:prominent|marked|severe|evident|pronounced|extensive|obvious)|more\s+(?:prominent|marked|severe|evident|pronounced|extensive|obvious)"
                     r"|predominantly|prominently|especially|particularly|mainly|mostly)\b[^,;.]*", re.I)
WHERE_WORDS = re.compile(r"lung|lobe|right|left|both|bilateral|apex|apices", re.I)


ABBREVIATIONS = [(r"\bRUL\b", "right upper lobe"), (r"\bRML\b", "right middle lobe"), (r"\bRLL\b", "right lower lobe"), (r"\bLUL\b", "left upper lobe"),
                 (r"\bLLL\b", "left lower lobe"), (r"\bGGOs?\b|\bGGNs?\b", "ground-glass opacity")]
LEVEL = {"upper": r"upper|apical|ap(?:ex|ices)", "middle": r"middle", "lower": r"lower|low(?=\s+lobe)|\w*basal|bas(?:es|is|e)(?=\b)"}
_LV = "(?:" + "|".join(LEVEL.values()) + ")"
_SD = r"(?:right|left|both|bilateral|each)"
_AND = r"\s*(?:,\s*(?:and\s+)?|and\s+|/|&)\s*(?:the\s+)?"
# "the upper and lower lobes of the right lung": the side stands after the lobe
LEVEL_OF_SIDE = re.compile(rf"\b({_LV}(?:{_AND}{_LV})*)(?:\s+(?:lung\s+)?(?:lobes?|zones?|fields?|segments?|parts?|portions?|regions?))?\s+(?:of|in|on)\s+(?:the\s+)?({_SD}(?:{_AND}{_SD})*)\b", re.I)
PLACE_TOKEN = re.compile(rf"\b(?:(?P<level>{_LV})|(?P<side>{_SD}))\b", re.I)


def expand(text: str) -> str:
    """RUL -> right upper lobe, GGO -> ground-glass opacity."""
    for short, long in ABBREVIATIONS:
        text = re.sub(short, long, text)
    return text


def _levels(text: str) -> set[str]:
    return {lv for lv, w in LEVEL.items() if re.search(rf"\b(?:{w})\b", text, re.I)}


def _side_set(text: str) -> set[str]:
    return {"right", "left"} if re.search(r"\bboth\b|bilateral|\beach\b", text, re.I) else {s for s in ("right", "left") if re.search(rf"\b{s}\b", text, re.I)}


def lung_lobes(text: str) -> list[str]:
    """Lobes named in the text; sides and levels are read as pairs ("left upper and right lower lobe" = two lobes). All lobes if none."""
    wide = BIGGEST.sub(" ", expand(text))
    t = (wide if re.search(r"lung|lobe", wide, re.I) else expand(text)).lower()
    if "lingul" in t:  # the lingula is part of the LEFT upper lobe, also when the sentence goes on to other lobes
        rest = re.sub(r"lingul\w*(?:\s+(?:segments?|lobe))?(?:\s+of\s+(?:the\s+)?left\s+(?:upper\s+lobe|lung(?:\s+upper\s+lobe)?))?|left\s+lung(?=\s+lingul)", " ", t)
        more = lung_lobes(rest) if re.search(r"\b(?:upper|middle|lower)\b|basal\b|right\s+lung", rest) else []
        return [k for k in LUNGS if k in more or k == "lung_upper_lobe_left"]
    if re.search(r"\b(?:upper|middle|lower|low)\s+(?:lung\s+)?lobes?\b", t):  # "posterobasal segment of the left lower lobe": only a detail of that lobe
        t = re.sub(r"\b\w*basal\b|\bapical\b|\b(?:at|to|in|of)\s+the\s+(?:bas(?:e|is|es)|apex)\b(?=\s+of\b)|\b(?:bas(?:e|is|es)|apex)\s+(?=of\b)", " ", t)
        part = r"(?:(?:antero|postero|apico|latero|medio|infero|supero)?(?:anterior|posterior|lateral|medial|superior|inferior)|apico\w+)"
        t = re.sub(rf"\b{part}(?:\s*(?:and|,|-|/)\s*{part})*\s+(?:sub)?segments?\b", " ", t)
    t = re.sub(r"\b(?:extending|extends?|reaching|up|down)\s+to\s+the\s+\w+", " ", t)
    pairs: set[tuple[str, str]] = set()

    def add(sides: set[str], levels: set[str]) -> None:
        pairs.update((s, lv) for s in sides or ({"right"} if levels == {"middle"} else {"right", "left"}) for lv in levels or LEVEL)

    for m in LEVEL_OF_SIDE.finditer(t):
        add(_side_set(m[2]), _levels(m[1]))
    rest = LEVEL_OF_SIDE.sub(" ; ", t)
    sides: set[str] = set()
    used = True  # the sides read so far already have their lobes
    whole = False  # "the left lung" without a lobe, not "fluid in the left chest cavity"
    for m in PLACE_TOKEN.finditer(rest):
        if m["side"]:
            if used:
                sides, used = set(), False
            sides |= _side_set(m[0])
            whole = bool(re.match(r"\s+(?:lungs?|and\s+(?:right|left)\s+lungs?)\b", rest[m.end():]))
        else:
            if sides or not pairs:
                add(sides, _levels(m[0]))
            used = True
    if sides and not used and (whole or not pairs):
        add(sides, set())
    if not pairs:
        return list(LUNGS)
    return [k for k in LUNGS if any(k == f"lung_{lv}_lobe_{s}" for s, lv in pairs)]


# two findings, not two words for one: "cysts and a stone", "a cyst in the liver and a stone" (not "nodular high-density focus")
JOINED = re.compile(r"(?:,|\band\b)\s*(?:a|an|multiple|several|some|small|few|scattered|\d+)\b|\b(?:in|on|of|at|seen|is|are|was|were|observed|visible|noted)\b[^,]*(?:,|\band\b)", re.I)
VESSELS = ["aorta", "iliac_artery_left", "iliac_artery_right", "inferior_vena_cava", "superior_vena_cava", "portal_vein_and_splenic_vein"]
RIB = re.compile(r"\b(right|left)\s+(?:side\s+)?(\d{1,2})(?:st|nd|rd|th)?\s*(?:(?:and|to|-|–)\s*(\d{1,2})(?:st|nd|rd|th)?\s+)?ribs?\b"
                 r"|\b(\d{1,2})(?:st|nd|rd|th)\s+ribs?\s+(?:on\s+the\s+)?(right|left)\b", re.I)
SPINE = re.compile(r"\b([CTL])(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th)\s+(cervical|thoracic|lumbar)\s+vertebra", re.I)


def bones_in(text: str) -> list[str]:
    """Ribs and vertebrae with their number ("left 6th rib", "L1", "7th thoracic vertebra"); the sacrum and hips by name."""
    out = []
    for m in RIB.finditer(text):
        side, a, b = (m[1], int(m[2]), int(m[3] or m[2])) if m[1] else (m[5], int(m[4]), int(m[4]))
        out += [f"rib_{side.lower()}_{n}" for n in range(a, min(b, 12) + 1)]
    for m in SPINE.finditer(text):
        part, n = (m[1].upper(), m[2]) if m[1] else ({"cervical": "C", "thoracic": "T", "lumbar": "L"}[m[4].lower()], m[3])
        out.append(f"vertebrae_{part}{int(n)}")
    # bones by name; "the ribs" or "the lumbar vertebrae" (many bones, none named) are not enough
    out += [k for k in organs_in(text) if k.startswith(("sternum", "sacrum", "hip_", "femur_", "clavicula_", "scapula_", "humerus_"))]
    return list(dict.fromkeys(out))


def organs_in(text: str) -> list[str]:
    # "renal" is no word of the vocabulary (chat and summary show its words); "right renal cyst" is in the right kidney
    text = re.sub(r"\brenal\b(?!\s+(?:arter|vein|vessel|fascia|capsule))", "kidney", text, flags=re.I)
    return list(dict.fromkeys(k for m in find_organ_mentions(text) for k in (m["organ_keys"] or [])))


def kidneys_of(clause: str, sentence: str, at: int) -> list[str]:
    """The kidney(s) a stone is in: the side named nearest after it, else before it, else in the sentence; both if no side is named."""
    after, before = clause[at:], clause[:at]
    m = re.search(rf"\b{_SD}\b", after, re.I) or next(reversed(list(re.finditer(rf"\b{_SD}\b", before, re.I))), None)
    sides = _side_set(m[0]) if m else _side_set(sentence)
    return [k for k in KIDNEYS if not sides or k.endswith(tuple(sides))]


def plan_findings(sentences: list[dict]) -> list[dict]:
    """One dict per finding: kind, name, organs, prompt, size_mm, sentence ids, text. Same finding in one organ is merged."""
    items: list[dict] = []
    for s in sentences:
        s = {**s, "text": UNCHANGED.sub("", expand(s["text"]))}
        if is_normal(s["text"]):
            continue
        chest = s["section"] == "chest"
        clauses = re.split(r";|,\s*(?:and|with|while)\b(?!\s+(?:in |of )?(?:the |both )*(?:left |right )?(?:upper|middle|lower)\b(?:\s+(?:and\s+)?(?:upper|middle|lower))*\s+lobes?\s*(?:[.;,]|$))|\.\s", s["text"])
        last_focal = last_item = None
        for clause in clauses:
            rest = without_negated(without_gone(POINTS_BACK.sub(" ", clause)))
            size = sizes_mm(clause)
            hits, spans = [], []
            for name, kind, pattern, prompt, where in RULES:
                if (name in CHEST_ONLY) != chest and name in CHEST_ONLY:
                    continue
                # in the chest, a spot in a named non-lung organ (esophagus, heart) is an organ lesion, not a lung one
                # ("lobe" alone is not enough: "the diaphragmatic dome of the right LIVER lobe" is in the liver)
                named = organs_in(clause)
                other = (chest and not re.search(r"lung|pulmon|pleura", clause, re.I)
                         and any(not k.startswith("lung") for k in named) and not any(k.startswith("lung") for k in named))
                if name == "lung lesion" and (not chest or other) or name == "lesion" and chest and not other:
                    continue
                if name == "gallstone" and not GALL.search(s["text"]) or name == "diverticulum" and kind == "focal" and not BLADDER.search(s["text"]):
                    continue
                m = re.search(pattern, rest, re.I)
                if m:
                    # "pleural effusion and atelectasis": lung findings that stand side by side in one part all count;
                    # "cysts and a stone in the left kidney": other findings too, if their words do not overlap
                    apart = name not in {h[0] for h in hits} and all(m.end() <= a and JOINED.search(rest[m.end():a]) or m.start() >= b and JOINED.search(rest[b:m.start()]) for a, b in spans)
                    if not hits or hits[0][0] in SIDE_BY_SIDE and name in SIDE_BY_SIDE or apart and kind == "focal" and all(h[1] == "focal" for h in hits):
                        hits.append((name, kind, prompt, where))
                        spans.append((m.start(), m.end()))
            if not hits and last_item and s["section"] == "chest" and re.search(r"\blobes?\b", clause) and not re.search(r"\b(?:is|are|was|were|no|not|seen|observed|clear|normal)\b", clause, re.I):
                last_item["organs"] = [k for k in LUNGS if k in last_item["organs"] or k in lung_lobes(clause)]  # "..., and in both lower lobes"
                continue
            if not hits:
                if size and last_focal is not None and not last_focal["size_mm"]:  # "the largest one measuring 25mm x 26mm"
                    last_focal["size_mm"] = max(size)
                continue
            starts = sorted(a for a, _ in spans)
            for (name, kind, prompt, where), (at, _) in zip(hits, spans):
                # several findings in one part: each takes the organs named between its words and the next finding's words
                piece = clause[at:next((b for b in starts if b > at), len(clause))] if len(hits) > 1 and name not in SIDE_BY_SIDE else clause
                # a follow-up sentence ("The mass is unevenly enhanced") names no place: it belongs to the last same finding
                # a place without a mask ("an ovarian cyst") is a place, too
                nowhere = not organs_in(s["text"]) and not find_organ_mentions(s["text"])
                placeless = not WHERE_WORDS.search(s["text"]) if where == "lungs" else (name == "stone" or where is None) and nowhere and not RENAL.search(s["text"])
                earlier = next((i for i in reversed(items) if i["name"] == name and i["kind"] != "text"), None)
                if placeless and earlier and kind == "focal":
                    earlier["ids"] = list(dict.fromkeys(earlier["ids"] + [s["id"]]))
                    if size and not earlier["size_mm"]:
                        earlier["size_mm"] = max(size)
                    continue
                if placeless and name == "lung opacity" and COMMENT.search(s["text"]):  # a comment lights up nothing new
                    earlier = earlier or next((i for i in reversed(items) if i["name"] in CHEST_ONLY and i["kind"] != "text"), None)
                    if earlier:
                        earlier["ids"] = list(dict.fromkeys(earlier["ids"] + [s["id"]]))
                        continue
                    kind = "text"
                if kind == "text":
                    organs = []
                elif name == "stone":
                    hit = re.search(r"stones?|calcul|lithiasis|high-density", clause, re.I)
                    organs = kidneys_of(clause, s["text"], hit.start() if hit else 0) if RENAL.search(s["text"]) else []  # ureter, bladder, bile duct: no mask
                elif where == "vessels":
                    organs = [k for k in organs_in(piece) or organs_in(clause) if k in VESSELS]
                elif where == "bones":
                    organs = bones_in(clause) or bones_in(s["text"])
                elif name in ("fluid", "pneumothorax"):  # it spreads: the whole side, not one lobe
                    sides = _side_set(clause) or _side_set(s["text"])
                    organs = [k for k in LUNGS if not sides or k.endswith(tuple(sides))]
                elif where == "lungs":
                    organs = (lung_lobes(piece) if piece is not clause and re.search(r"lobe|lung", piece, re.I) else []) \
                        or lung_lobes(clause if re.search(r"lobe|lung", clause, re.I) else s["text"])
                elif where == "lower lungs":
                    organs = lung_lobes("both lower lungs")
                elif where:
                    organs = list(where)
                else:
                    organs = organs_in(piece) or organs_in(clause) or ([] if find_organ_mentions(clause) and kind == "focal" else organs_in(s["text"]))
                    if not organs and re.search(r"\b(segment ?[1-8]|S[1-8])\b", s["text"]):
                        organs = ["liver"]  # liver segments 1-8 (Couinaud): "a focus is observed in segment 8"
                    if set(organs) == set(KIDNEYS) and len(_side_set(clause)) == 1:  # "the renal pelvis on the right side"
                        organs = [k for k in KIDNEYS if k.endswith(tuple(_side_set(clause)))]
                    if name == "position" and set(organs) & set(KIDNEYS):
                        organs = KIDNEYS  # both kidneys side by side show the difference
                if not organs:
                    items.append({"kind": "text", "name": name, "organs": [], "prompt": None, "size_mm": None, "ids": [s["id"]], "text": clause.strip()})
                    continue
                if prompt and "{organ}" in prompt:
                    organ_word = "bone" if organs[0].startswith(("vertebrae", "hip", "sacrum", "rib", "femur")) else re.sub(r"_(left|right)$", "", organs[0]).replace("_", " ")
                    prompt = prompt.format(organ=organ_word)
                same = next((i for i in items if i["kind"] == kind and (i["prompt"] == prompt and set(i["organs"]) == set(organs) if kind == "focal" else (i["name"] == name or s["id"] in i["ids"]) and set(i["organs"]) == set(organs))), None)
                if not same and name == "fluid":  # "effusion on both sides. ... The effusion on the right is new.": one effusion
                    same = next((i for i in items if i["name"] == name and set(i["organs"]) & set(organs)), None)
                if same:  # merge, e.g. "diameter widened" + "translucency increased" -> one lung highlight
                    same["ids"] = list(dict.fromkeys(same["ids"] + [s["id"]]))
                    same["organs"] = list(dict.fromkeys(same["organs"] + organs))
                    same["text"] += " / " + clause.strip()
                    if size and not same["size_mm"]:
                        same["size_mm"] = max(size)
                    item = same
                else:
                    item = {"kind": kind, "name": name, "organs": organs, "prompt": prompt, "size_mm": max(size) if size else None,
                            "ids": [s["id"]], "text": clause.strip()}
                    items.append(item)
                last_item = item if item["name"] in CHEST_ONLY and set(item["organs"]) <= set(LUNGS) else None
                last_focal = item if kind == "focal" else last_focal
    return items


def impression_only(impression: dict[str, list[str]] | None, plan: list[dict]) -> list[dict]:
    """Spots that only the impression names ("2 mm nodule, unchanged"), ids I1, I2... Lines with a question mark are guesses."""
    from backend.app.report.sentences import region_of

    lines = [(sec, ln) for sec, lns in (impression or {}).items() for ln in lns]
    more: list[dict] = []
    for n, (sec, line) in enumerate(lines, 1):
        section = sec if sec in ("chest", "abdomen", "pelvis") else region_of(line) or "general"
        for it in [] if "?" in line else plan_findings([{"id": f"I{n}", "section": section, "text": line}]):
            here, named = set(it["organs"]), organs_in(line)
            if it["kind"] != "focal" or not here or named and not here & set(named) and not line_names_lung(line, here):
                continue  # "bladder stone" must not become a kidney stone
            broad = {"lesion", "lung lesion"}  # "right renal cyst" = the "low-density lesion in the right kidney" of the findings
            if not any(set(o["organs"]) & here and (o["name"] == it["name"] or {o["name"], it["name"]} & broad) for o in plan + more if o["kind"] == "focal"):
                more.append(it)
    return more


def line_names_lung(line: str, organs: set[str]) -> bool:
    return any(k.startswith("lung") for k in organs) and bool(WHERE_WORDS.search(line))


# ---- Impression (the doctor's conclusions) on top, findings for place and size ----
FAMILY = {"liver": r"liver|hepat", "kidney": r"kidney|renal|nephr", "gallbladder": r"gall ?bladder|cholecyst|gall ?stone|cholelith",
          "prostate": r"prostat", "urinary_bladder": r"bladder|vesic", "lung": r"lung|pulmon|bronch|emphysema|bulla|tubercul|pleur|pneumoni|atelecta",
          "adrenal": r"adrenal", "colon": r"colon|rect|sigmoid", "spleen": r"splen|spleen", "pancreas": r"pancrea",
          "heart": r"heart|cardi|pericard", "portal_vein": r"portal vein|portal branch|vena cava", "esophagus": r"esophag|oesophag", "stomach": r"stomach|gastr", "bone": r"bone|vertebr|spine|pelv"}
KEYWORDS = {"atelectasis": r"atelecta|collaps", "lung opacity": r"ground[- ]?glass|infiltrat|consolidat|pneumoni|infect|tree[- ]in[- ]bud|inflam", "cyst": r"cyst", "bulla": r"bulla", "emphysema": r"emphysema", "airways": r"bronch", "pleura": r"pleur",
            "lung lesion": r"lesion|nodul|tubercul|mass|tumou?r|metasta|cancer", "stone": r"stone|calcul|lithiasis|high-density foci", "gallstone": r"stone|calcul|lithiasis", "fibrosis": r"fibro|streak|strip",
            "diverticulum": r"diverticul", "thickened wall": r"thick|itis\b|inflamm", "enlarged": r"enlarg|hyperplas|megaly",
            "calcification": r"calcif", "position": r"position|ectop|ptosis", "fluid": r"effusion|fluid|liquid",
            "heart fluid": r"pericard", "lesion": r"lesion|nodul|mass|tumou?r|metasta|cancer|focus|foci|absces|cyst|polyp", "dilated": r"dilat|ectasi|hydroneph",
            "pneumothorax": r"pneumothora", "free air": r"free (?:air|gas)|pneumoperitone", "aneurysm": r"aneurysm", "fracture": r"fractur"}


def family(organ_key: str) -> str:
    if organ_key.startswith("lung"):
        return "lung"
    if organ_key.startswith(("vertebrae", "hip", "sacrum", "rib", "femur")):
        return "bone"
    if organ_key.startswith(("portal_vein", "inferior_vena_cava")):
        return "portal_vein"
    return re.sub(r"_(left|right)$", "", organ_key).replace("adrenal_gland", "adrenal").replace("kidney_cyst", "kidney")


def link_impression(impression: dict[str, list[str]] | None, plan: list[dict]) -> list[dict]:
    """Finding cards: one per impression line (primary, the report's order), linked to the plan items that show it.
    Plan items no impression line links are added after them as secondary cards (findings only)."""
    cards, used = [], set()
    for section, lines in (impression or {}).items():
        for line in lines:
            fams = {f for f, p in FAMILY.items() if re.search(p, line, re.I)}
            linked = [i for i, it in enumerate(plan) if it["kind"] != "text"
                      and re.search(KEYWORDS.get(it["name"], r"$^"), line, re.I)
                      and (not fams or {family(k) for k in it["organs"]} & fams)]
            cards.append({"title": line.strip(), "section": section, "primary": True, "items": linked})
            used.update(linked)
    for i, it in enumerate(plan):
        if i not in used and it["kind"] != "text":
            cards.append({"title": it["text"].split(" / ")[0], "section": "", "primary": False, "items": [i]})
    return cards


def asked_findings(question: str, evidence: list[str], impression_ids: list[str], findings: dict | None,
                   organ_keys: list[str]) -> list[int] | None:
    """Which plan items the viewer may show for this question: the finding kinds the question names, else the items
    behind the cited sentences (C7, or I2 = the second impression line). [] = none of them is in the plan, so only the
    organ is shown, never another finding. None = a question about the organ in general: every mark in it."""
    items = (findings or {}).get("items", [])
    here = [i for i, it in enumerate(items) if set(it.get("organs") or []) & set(organ_keys)]
    named = {n for n, p in KEYWORDS.items() if re.search(p, question, re.I)}
    if named - {"lesion", "lung lesion"} and not re.search(r"lesion|nodul|mass\b|tumou?r|metasta|cancer|spots?\b", question, re.I):
        named -= {"lesion", "lung lesion"}  # "cyst" also matches the broad "lesion" words
    if named:
        return [i for i in here if items[i]["name"] in named]
    if not evidence:
        return None
    cards = [c for c in (findings or {}).get("cards", []) if c["primary"]]  # one per impression line, same order as I1, I2...
    linked = {i for n, iid in enumerate(impression_ids) if iid in evidence and n < len(cards) for i in cards[n]["items"]}
    return [i for i in here if i in linked or set(items[i]["ids"]) & set(evidence)]


if __name__ == "__main__":
    import json
    from pathlib import Path

    from backend.app.report.sentences import split_report_sentences

    data = json.loads(Path("data/raw/AMOS-MM/report_generation_train_val.json").read_text())
    for pid in sys.argv[1:] or ["amos_0144"]:
        e = next(e for e in data["training"] + data["validation"] if Path(e["image"]).name == f"{pid}.nii.gz")
        f = e["labels"]["report"]["findings"]
        sents = split_report_sentences("\n".join(f"{k.capitalize()}: {v}" for k, v in f.items() if v))
        print("#####", pid)
        for it in plan_findings(sents):
            print(f"{it['kind']:5s} {it['name']:14s} {','.join(it['ids']):8s} prompt={it['prompt']!s:22s} size={it['size_mm']} organs={it['organs']}\n      {it['text'][:120]}")
