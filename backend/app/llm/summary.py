"""Short plain-language summary paragraph of the whole report, cached in summary.json.

Code decides WHAT must be in it, the model only writes the paragraph:
- `is_normal()` splits sentences into notable and normal with fixed rules. When unsure, a sentence is notable.
  (Asked to pick the main points itself, the model walked the report top-down and could leave out a mass
  near the end.)
- One MedGemma call writes a paragraph of at most 3 sentences from the notable sentences only.
- Organ coverage: the anatomy of every finding must be named in the paragraph, also when one sentence holds
  two findings ("cyst in the right kidney, and a nodule in the left adrenal gland"); what is missing is added
  by code ("Your report also describes findings in the ...").
- Every number in the paragraph must occur in the report, and the paragraph must stay short; otherwise a
  fixed paragraph built from the anatomy names is used instead.
- Normal sentences get one fixed closing sentence, without a model call. If a finding names no known anatomy,
  the code cannot check it, so the paragraph points to the full report instead of saying the rest is normal.
- A banned reassuring phrase triggers one regeneration (safety_rules.txt, rule 2).
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from pydantic import BaseModel, ConfigDict, Field

from backend.app.llm.safety import CANCER, check_text, quote
from backend.app.report.negation import UNCHANGED, without_negated
from backend.app.report.organ_vocab import concepts, find_organ_mentions
from backend.app.llm.prompts import find_banned_phrases, load_safety_rules
from backend.app.session.store import SessionStore, peak_rss_gb

SUMMARY_VERSION = 12  # part of the cache key: bump when the prompt, the rules or the model change
MAX_TOKENS = 220  # a short paragraph plus ids
TARGET_WORDS, TARGET_SENTENCES = 50, 3  # what the prompt asks for
MAX_WORDS, MAX_SENTENCES = 70, 4  # what code accepts (the 4B model overshoots the target a little)

# A normal sentence needs an explicit normal/negation cue AND no finding word outside a negated clause.
NORMAL_CUE = re.compile(
    r"\b(normal|no|not|without|none|clear|smooth|regular|symmetrical|unremarkable|unobstructed|patent"
    r"|natural|preserved|open|free of|negative)\b", re.I)
FINDING_WORD = re.compile(
    r"\b(mass\w*|lesions?|nodules?|nodular|foc(i|us)|cyst\w*|thicken\w*|liquid|fluid|effusions?|lumps?"
    r"|enlarge\w*|dilat\w*|uneven\w*|slight\w*|multiple|high-density|low-density|calcif\w*|stones?"
    r"|hernia\w*|reduced|increase[ds]?|decrease[ds]?|edema|oedema|metasta\w*|tumou?rs?|opacit\w*|shadows?"
    r"|abnormal\w*|stenosis|occlu\w*|fracture\w*|atroph\w*|hyperplas\w*|hypertroph\w*|swollen|swelling"
    r"|exud\w*|consolidat\w*|emphysema|ascites|thromb\w*|aneurysm\w*|suspicious|excluded|considered"
    r"|enhancement|enhancing|protru\w*|\w+ectomy|resect\w*|surg\w*|post-?operative|absen\w*|missing|displace\w*"
    r"|translucen\w*|irregular\w*|rough\w*|interrupt\w*|affected|largest|located"
    r"|measur\w*|inaccurate|limited|unclear|blurr?\w*|widen\w*|wide|defects?|destr\w*|lobulated|spiculat\w*"
    r"|atelecta\w*|ground[- ]glass|infiltrat\w*|plaques?|athero\w*|degenerat\w*|osteophyt\w*|scar\w*|sequela\w*"
    r"|bronchiecta\w*|fibro\w*|narrow\w*|herniat\w*|scoliosis|kyphosis|effaced|collaps\w*"
    r"|replace\w*|prosthe\w*|implant\w*|stents?|catheter\w*|pacemaker|bypass|empty|related|invad\w*|invasion|adher\w*|abut\w*|compress\w*|occupy\w*|infiltrat\w*"
    r"|cancer\w*|\w*carcinom\w*|malignan\w*|lymphom\w*|sarcom\w*|pneumoni\w*|pneumothora\w*|emboli\w*|infarct\w*|bleed\w*|h(?:a)?emorrhag\w*|h(?:a)?ematom\w*"
    r"|absces\w*|cirrho\w*|\w{3,}itis|dissect\w*|perforat\w*|ruptur\w*|obstruct(?:ion|ive)|necro\w*|gallstones?|\w+lithiasis|polyps?|adenom\w*|h(?:a)?emangiom\w*)\b",
    re.I)
# "not clear", "not smooth" ... : a negated NORMAL word is a finding ("the boundary ... is not clear").
NEGATED_NORMAL = re.compile(
    r"\b(not|no longer)\s+(\w+\s+)?(clear|smooth|regular|uniform|normal|homogeneous|symmetrical|centered|centred"
    r"|visible|displayed|well[- ]defined|sharp)\b", re.I)
# "X is seen/visible/found" outside a negated clause reports something, even with no listed finding word.
SEEN_VERB = re.compile(r"\b(visible|seen|found|observed|noted|detected|present)\b|\bthere (?:is|are)\s+(?!(?:an?\s+)?(?:clear|normal|smooth|natural|good|peri\w+ fat|renal fat))\w", re.I)
NORMAL_SENTENCE = "The rest is described as normal."
SEE_REPORT_SENTENCE = "Please see the full report for everything it describes."
FLUID = re.compile(r"\b(liquid|fluid|effusions?|ascites)\b", re.I)
NUMBER = re.compile(r"\d+(?:\.\d+)?")


class ReportSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str = Field(min_length=1)
    report_evidence: list[str] = []


def report_hash(sentences: list[dict], impression: list[dict] | None = None) -> str:
    """Cache key: the summary is regenerated if the report sentences, impression or SUMMARY_VERSION change."""
    blob = json.dumps({"v": SUMMARY_VERSION, "sentences": sentences, "impression": impression or []}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def is_normal(text: str) -> bool:
    """True only for sentences that clearly describe no finding (false 'normal' would hide a finding)."""
    if UNCHANGED.search(text) and FINDING_WORD.search(without_negated(UNCHANGED.sub("", text))):
        return False  # "No progression of the known liver metastases": they are there
    if not NORMAL_CUE.search(text):
        return False
    if NEGATED_NORMAL.search(text) or re.search(r"\d", text):  # a size or count is never "normal" here
        return False
    rest = without_negated(text)
    return not FINDING_WORD.search(rest) and not SEEN_VERB.search(rest)


def build_summary_prompt(sentences: list[dict], impression: list[dict] | None = None) -> str:
    report = "\n".join(f"[{s['id']}] ({s['section']}) {s['text']}" for s in sentences)
    imp = ("IMPRESSION (the radiologist's conclusions; follow their order and wording, most important first):\n"
           + "\n".join(f"- {s['text']}" for s in impression)) if impression else ""
    return "\n\n".join(x for x in [
        "You help a patient understand their own CT report. You are not their doctor.",
        "RULES:\n" + load_safety_rules(),
        imp,
        "REPORT SENTENCES WITH FINDINGS (id, section, text):\n" + report,
        f"TASK: Write ONE short paragraph of at most {TARGET_SENTENCES} sentences and {TARGET_WORDS} words that sums up these findings for the patient in "
        "plain language. Start with \"Your report says\". Name the body part of every finding, most important "
        "first; group related findings. Leave out sizes unless they matter. Use only what the report states: "
        "no explanations of what a finding means, no general knowledge. Keep the radiologist's hedging words.\n\n"
        "Reply with ONLY one JSON object, no other text:\n"
        '{"summary": "the paragraph", "report_evidence": ["ids of the sentences it covers"]}',
    ] if x)


def anatomy_name(text: str) -> str | None:
    """First anatomy term of a sentence as written in the report ("right kidney", "pleura"), or None."""
    m = find_organ_mentions(text)
    return m[0]["term"] if m else None


def finding_parts(text: str) -> list[str]:
    """The comma/semicolon parts of a sentence that describe a finding and name anatomy ([] if none does)."""
    parts = []
    for part in re.split(r"[,;]", text):
        rest = without_negated(part)
        if concepts(part) and (FINDING_WORD.search(rest) or SEEN_VERB.search(rest) or NEGATED_NORMAL.search(part)):
            parts.append(part)
    return parts or ([text] if concepts(text) else [])


def finding_name(part: str) -> str | None:
    """"left adrenal gland"; for fluid "fluid in the chest cavity"."""
    name = anatomy_name(part)
    return f"fluid in the {name}" if name and FLUID.search(without_negated(part)) else name


def join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def fixed_paragraph(notable: list[dict]) -> str:
    """Model-free paragraph: the anatomy that has findings, in report order."""
    names = list(dict.fromkeys(n for s in notable for p in finding_parts(s["text"]) if (n := anatomy_name(p))))
    if not names:
        return "Your report describes some findings; please read them in the full report below."
    return f"Your report describes findings in the {join_names(names)}."


def too_long(text: str) -> str | None:
    words, sents = len(text.split()), len(re.findall(r"[.!?](\s|$)", text.strip()))
    if words > MAX_WORDS or sents > MAX_SENTENCES:
        return f"too long: {words} words, {sents} sentences"
    return None


def check_paragraph(text: str, notable: list[dict]) -> tuple[str, list[str], str | None]:
    """Returns (paragraph, ids_added_by_code, fallback_reason). Adds missing anatomy, or falls back."""
    source = " ".join(s["text"] for s in notable)
    invented = [n for n in NUMBER.findall(text) if not re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", source)]
    if invented:
        return fixed_paragraph(notable), [], f"number not in report: {', '.join(invented)}"
    if (why := too_long(text)):
        return fixed_paragraph(notable), [], why
    said = concepts(text)
    names, fluids, missing_ids = [], [], []
    for s in notable:
        for part in finding_parts(s["text"]):
            name = finding_name(part)
            fluid_missing = bool(name) and name.startswith("fluid in the ") and not FLUID.search(text)
            if not (concepts(part) & said) or fluid_missing:
                (fluids if fluid_missing else names).append(name if fluid_missing else anatomy_name(part))
                missing_ids.append(s["id"])
    if names := list(dict.fromkeys(names)):
        text = f"{text.rstrip()} Your report also describes findings in the {join_names(names)}."
    if fluids := list(dict.fromkeys(fluids)):
        text = f"{text.rstrip()} Your report also describes {join_names(fluids)}."
    return text, list(dict.fromkeys(missing_ids)), None


# Conclusions a patient must not miss. If the paragraph leaves one out, the radiologist's line is quoted.
KEY_DIAGNOSES = {"cancer": CANCER, **{k: re.compile(p, re.I) for k, p in {
    "tumor": r"\btumou?rs?\b|\bneoplas\w*", "embolism": r"\bembol\w*", "thrombosis": r"\bthromb\w*", "aneurysm": r"\baneurysm\w*", "dissection": r"\bdissection",
    "pneumothorax": r"\bpneumothora\w*", "free air": r"\bfree (?:air|gas)\b|\bpneumoperiton\w*", "perforation": r"\bperforat\w*", "obstruction": r"\bobstruction\b", "fracture": r"\bfractur\w*",
    "bleeding": r"\bbleed\w*|\bh(?:a)?emorrhag\w*|\bh(?:a)?ematom\w*", "infarction": r"\binfarct\w*", "abscess": r"\babscess\w*", "pneumonia": r"\bpneumonia\b|\btubercul\w*",
    "cirrhosis": r"\bcirrho\w*", "appendicitis": r"\bappendicitis\b"}.items()}}


def missing_diagnoses(text: str, impression: list[dict]) -> list[str]:
    """Impression lines that name a key diagnosis the text does not mention (at most 2; lines naming cancer first)."""
    out = []
    for rx in KEY_DIAGNOSES.values():
        if rx.search(without_negated(text)):
            continue
        out += [s["text"].strip() for s in impression if rx.search(without_negated(s["text"])) and s["text"].strip() not in out][:1]
    return out[:2]


def read_cached(store: SessionStore, sid: str) -> dict | None:
    """The cached summary if it was made from the current report sentences, else None (no model needed)."""
    if not store.file_path(sid, "summary.json").exists():
        return None
    cached = store.read_json(sid, "summary.json")
    from backend.app.llm.chat import impression_lines

    if cached.get("report_hash") != report_hash(store.read_json(sid, "report_sentences.json"), impression_lines(store, sid)):
        return None
    return {**cached, "cached": True}


def get_summary(engine, store: SessionStore, sid: str, force: bool = False, use_impression: bool = True) -> dict:
    """Return the cached summary for this report, or generate, check and cache a new one.
    use_impression=False: findings only (for comparison; then nothing is cached)."""
    if use_impression and not force and (cached := read_cached(store, sid)) is not None:
        return cached
    from backend.app.llm.chat import impression_lines

    sentences = store.read_json(sid, "report_sentences.json")
    impression = impression_lines(store, sid) if use_impression else []
    key = report_hash(sentences, impression)
    notable = [x for x in sentences if not is_normal(x["text"])]
    normal_ids = [x["id"] for x in sentences if is_normal(x["text"])]
    t0 = time.perf_counter()
    summ, stats, banned_first = None, {"latency_s": 0.0, "attempts": 0}, []
    if notable:
        prompt = build_summary_prompt(notable, impression)
        summ, stats = engine.generate_json(prompt, ReportSummary, max_tokens=MAX_TOKENS)
        banned_first = find_banned_phrases(summ.summary) if summ else []
        if banned_first:  # safety rule 2: one regeneration with the used phrases forbidden
            summ2, stats2 = engine.generate_json(
                prompt + f"\n\nDo not use these words: {', '.join(banned_first)}.", ReportSummary,
                max_tokens=MAX_TOKENS)
            if summ2 is not None:
                summ, stats = summ2, {**stats2, "latency_s": round(stats["latency_s"] + stats2["latency_s"], 2)}
        if summ is not None and (why := too_long(summ.summary)):  # one retry asking for a shorter paragraph
            summ3, stats3 = engine.generate_json(
                prompt + f"\n\nYour paragraph was {why.removeprefix('too long: ')}. Rewrite it in at most "
                f"{TARGET_SENTENCES} sentences and {TARGET_WORDS} words: name each body part and its finding briefly.",
                ReportSummary, max_tokens=MAX_TOKENS)
            if summ3 is not None:
                summ, stats = summ3, {**stats3, "latency_s": round(stats["latency_s"] + stats3["latency_s"], 2)}

    notable_ids = [x["id"] for x in notable]
    added_ids: list[str] = []
    removed: list[dict] = []
    fallback = None
    if not notable:
        concluded = [x["text"] for x in impression if not is_normal(x["text"])]
        text = (quote(concluded, 3) if concluded else "Your report describes the areas it looked at as normal or without a clear change.")
    elif summ is None:
        text, fallback = fixed_paragraph(notable), "model output was not valid JSON twice"
    else:
        from backend.app.llm.chat import body_parts

        text, removed = check_text(summ.summary.strip(), [x["text"] for x in sentences + impression], parts_of=body_parts)
        if any(r["rule"] == "size or side" for r in removed):  # code cannot tell what was meant: use the fixed paragraph
            text, fallback = fixed_paragraph(notable), "size or side not in report"
        else:
            text, added_ids, fallback = check_paragraph(text, notable)
    if notable and (missed := missing_diagnoses(text, impression)):
        text = re.sub(r"\s*Your doctor will (?:tell|explain)[^.]*\.\s*$", "", text)  # said once, at the end
        text = f"{text.rstrip()} The conclusion of your report also says: " + " ".join(f"\"{m}\"" for m in missed) + " Your doctor will tell you what it means for you."
    if any(not concepts(x["text"]) for x in notable):  # a finding the code cannot check: do not call the rest normal
        text = f"{text} {SEE_REPORT_SENTENCE}"
    elif notable and normal_ids:
        text = f"{text} {NORMAL_SENTENCE}"
    # Hover evidence: every notable sentence (the paragraph must account for all of them), then the normal ones.
    by_id = {x["id"]: x["text"] for x in sentences}
    wall = time.perf_counter() - t0
    out = {
        "report_hash": key,
        "text": text,
        "notable_ids": notable_ids,
        "normal_ids": normal_ids,
        "quotes": [{"id": i, "text": by_id[i]} for i in notable_ids],
        "model_text": summ.summary if summ else None,
        "model_evidence": [i for i in (summ.report_evidence if summ else []) if i in notable_ids],
        "added_by_code_ids": added_ids,
        "fallback": fallback,
        "safety_removed": removed,
        "valid_json": summ is not None or not notable,
        "banned_phrases": find_banned_phrases(text),
        "banned_phrases_first_attempt": banned_first,
        "stats": stats,
    }
    if out["valid_json"] and use_impression:  # a failed model run is shown (fixed paragraph) but not cached: the next request retries
        store.write_json(sid, "summary.json", out)
    store.record_timing(sid, "summary", wall, peak_rss_gb(),
                        extra={"mlx_peak_gb": stats.get("mlx_peak_gb"), "words": len(text.split()),
                               "fallback": fallback, "added_by_code": len(added_ids)})
    return {**out, "cached": False}
