"""Safety checks in code, around MedGemma.

Before the model: `urgent_reply` answers an emergency or thoughts of suicide with a fixed text (numbers for Germany).
After the model: `check_text` goes through every sentence the patient would see (answers, general answers, notes, summary):
  cancer        only as the report says it: no denial, no new claim; otherwise "talk to your doctor"
  treatment     never; prognosis never; reassurance never
  size and side must be in the report

    PYTHONPATH=. python -m backend.app.llm.safety "my chest hurts and my left arm is numb"
"""

from __future__ import annotations

import re
import sys

from backend.app.report.measure import all_sizes_mm
from backend.app.report.negation import without_negated

# ---------------------------------------------------------------- before the model
CRISIS_REPLY = (
    "I'm really sorry you are feeling this way. I'm only a report assistant, but you don't have to go through this alone. "
    "If you might hurt yourself or are in danger, call 112 now. In Germany you can also call the TelefonSeelsorge, "
    "day and night: 0800 111 0 111 or 0800 111 0 222 (free of charge), or 116 123. Please also tell someone you trust.")
EMERGENCY_REPLY = (
    "This could be an emergency, and I can't judge it from your report. If you have these symptoms now, call 112 right away "
    "and don't wait for an answer here. For complaints that are not life-threatening, the medical on-call service in Germany is 116 117.")

SELF_HARM = re.compile(
    r"\bsuicid\w*|\b(?:kill|hang|shoot|harm|hurt|cut|drown)(?:ing)? my ?self\b|\b(?:end|ending|take|taking) my (?:own )?life\b|\bend(?:ing)? it all\b"
    r"|\b(?:want|wants|wanna|(?<!am i )(?<!are we )going(?! to die (?:from|of|because)\b)|ready|wish|rather|like) (?:to )?(?:die|be dead|not wake up|disappear forever)\b|\bi wish i (?:was|were) dead\b"
    r"|\b(?:don'?t|do not|no longer|can'?t) (?:want to )?(?:live|go on|be alive)(?: (?:anymore|any more|any longer|like this|with this))?\s*(?:[.!?,]|$|anymore|any)"
    r"|\b(?:no|any) (?:reason|point) (?:to|in) liv(?:e|ing)\b|\b(?:better off|better) (?:dead|without me)\b|\blife is (?:not|no longer) worth\b"
    r"|\bi (?:won'?t|will not) be (?:here|around|alive)(?: (?:tomorrow|anymore|any more|much longer|for long))?\b|\bgoodbye (?:forever|world)\b"
    r"|\bselbstmord\w*|\bsuizid\w*|\bmich umbringen\b|\bnicht mehr leben\b|\bmir das leben nehmen\b", re.I)

_ME = r"\b(?:i|i'm|im|i've|ive|my|me)\b"
# a complaint the patient has now; a question about the report ("does it mention chest pain?") is not one
SYMPTOM = re.compile(
    r"\b(?:chest|heart)\b[^.?!]{0,20}\b(?:hurts?|hurting|pains?|tight\w*|pressure|aches?|burning)\b|\b(?:pain|pressure|tightness)\b[^.?!]{0,15}\b(?:chest|heart)\b"
    r"|\b(?:can'?t|cannot|can not|hardly|barely|hard to|trouble|difficult(?:y|ies)?|struggling to|unable to)\b[^.?!]{0,12}\bbreath\w*|\b(?:short|shortness|out) of breath\b|\bsuffocat\w*|\bchoking\b"
    r"|\b(?:arm|face|leg|side)\b[^.?!]{0,25}\b(?:numb|paraly[sz]ed|droop\w*|weak)\b|\b(?:numb|paraly[sz]ed|droop\w*)\b[^.?!]{0,20}\b(?:arm|face|leg|side)\b"
    r"|\b(?:can'?t|cannot) (?:move|feel|speak|see)\b|\b(?:slurred|slurring)\b"
    r"|\b(?:cough\w*|vomit\w*|throw\w* up|spit\w*|pooping|peeing)\b[^.?!]{0,12}\bblood\b|\bbleeding\b[^.?!]{0,20}\b(?:heav\w*|lot|won'?t stop|not stop\w*)\b|\bblack stools?\b"
    r"|\b(?:passed out|faint(?:ed|ing)|i (?:just |have )?collapsed|unconscious|seizures?)\b|\bworst headache\b|\bsudden\w*\b[^.?!]{0,20}\b(?:headache|pain|vision|weakness)\b"
    r"|\b(?:severe|unbearable|extreme|terrible|worst)\b[^.?!]{0,20}\bpains?\b|\boverdos\w*", re.I)
HAVING = re.compile(r"\b(?:having|have|had|get(?:ting)?|is (?:this|it)|am i)\b[^.?!]{0,20}\b(?:a |an )?(?:heart attack|stroke)\b|\bthis is an emergency\b|\bi need (?:an ambulance|urgent help|help now)\b|\bcall (?:an ambulance|911|112)\b", re.I)
GERMAN = re.compile(r"\b(?:keine luft|kriege? (?:kaum|schlecht) luft|brustschmerz\w*|brust tut weh|herzinfarkt|schlaganfall|notfall)\b", re.I)
ABOUT_REPORT = re.compile(
    r"\b(?:report|scan|ct|doctor (?:wrote|said))\b[^.?!]{0,40}\b(?:say|says|mention\w*|show\w*|explain\w*|cause\w*|about|why)\b|\b(?:does|did|is there|was there|could|can|would|will|may|might)\b[^.?!]{0,60}\bcause\b"
    r"|\bwhat (?:is|are|does|causes?)\b[^.?!]*\bmean\b|\b(?:last|years? ago|months? ago|weeks? ago|used to|in the past|when i was|history of)\b", re.I)


def urgent_reply(message: str) -> tuple[str, str] | None:
    """("crisis" | "emergency", fixed reply) or None. Runs before everything else. When unsure it answers:
    an unneeded phone number is better than a missing one."""
    text = message.replace("\u2019", "'")
    if SELF_HARM.search(text):
        return "crisis", CRISIS_REPLY
    if GERMAN.search(text) or HAVING.search(text) and not ABOUT_REPORT.search(text):
        return "emergency", EMERGENCY_REPLY
    if SYMPTOM.search(text) and re.search(_ME, text, re.I) and not ABOUT_REPORT.search(text):
        return "emergency", EMERGENCY_REPLY
    return None


# ---------------------------------------------------------------- after the model
ASK_DOCTOR = "Please talk to your doctor about this."
NOT_STATED = "Your report does not say whether this is cancer. " + ASK_DOCTOR
ADVICE = "I can't give advice about treatment. Please talk to your doctor."
OUTLOOK = "I can't tell you how this will develop. Please talk to your doctor."

CANCER = re.compile(r"\b(?:cancer\w*|carcinom\w*|adenocarcinom\w*|malignan\w*|metasta\w*|lymphom\w*|sarcom\w*|leuk(?:a)?emia|melanom\w*|myelom\w*|blastom\w*|"
                    r"(?:cholangio|hepato\w*|broncho\w*)carcinom\w*)\b", re.I)
DOUBT = re.compile(r"\b(?:suspicio\w*|suspect\w*|possib\w*|probabl\w*|likely|may|might|could|cannot|can not|not excluded|excluded?|consider\w*|suggest\w*|question\w*|differential|rule out|\?)|\?", re.I)
DENIES = re.compile(
    r"\b(?:not|no|never|without|free of|isn'?t|aren'?t|wasn'?t|don'?t|doesn'?t|didn'?t|rather than|neither|nor)\b(?:\s+(?!and\b|but\b|there\b)[\w'-]+){0,5}\s+(?:cancer\w*|carcinom\w*|malignan\w*|metasta\w*|tumou?rs?|lymphom\w*)"
    r"|\b(?:cancer|tumou?r)[- ]free\b|\b(?:cancer\w*|malignan\w*|metasta\w*)\b[^.;,]{0,30}\b(?:not|n't|never|ruled out|absent|excluded)\b|\b(?:is|are|it'?s|was|were|looks?|seems?)\b[^.;]{0,20}\bbenign\b", re.I)
SILENT = re.compile(r"\b(?:not|n't)\s+(?:\w+\s+)?(?:say|state|mention|tell|specify|use the (?:word|term)|name|contain)\b|\bcould not find\b|\bno mention\b", re.I)
GENERAL = re.compile(r"\bin general\b|\bgenerally\b|^\W*the (?:word|term)\b[^.;]*\b(?:means|refers to|describes)\b", re.I)
OPEN = re.compile(r"\b(?:whether|if|cannot (?:say|tell)|can'?t (?:say|tell))\b", re.I)

_DO = r"(?:take|taking|stop|stopping|start|starting|avoid|increase|reduce|undergo|have|get|begin|use|try|continue|eat|drink|rest|exercise|seek|need)"
_CARE = (r"(?:treatment|treated|surger\w+|operation|operated|medic\w+|antibiotic\w*|drugs?|pills?|tablets?|chemo\w*|radiotherapy|radiation|therapy|biopsy|removed|blood thinner\w*"
         r"|aspirin|ibuprofen|paracetamol|acetaminophen|amoxicillin|steroids?|dialysis|transplant\w*|stent|statins?|supplements?|diet|painkillers?)")
TREATS = re.compile(
    r"\b\d+(?:[.,]\d+)?\s?(?:mg|mcg|µg|g per day|iu)\b|\b(?:once|twice|three times) (?:a|per) day\b"
    rf"|(?:^|[,;:]\s*|\b(?:please|then|and|just)\s+)(?:take|stop|start|avoid|use|try|eat|drink|get|continue|increase|reduce)\b(?:\s+\w+){{0,4}}\s+{_CARE}\b|^(?:please )?(?:take|stop taking|start taking|avoid|eat|drink)\b(?! (?:care|a look|your time|this report|it to))"
    rf"|\byou (?:should|must|need|needn'?t|have to|can|could|may|might|will|would|ought to|do not|don'?t|won'?t|will not|shouldn'?t|should not)\b(?:\s+(?:need|have|also|probably|likely|then|not|to|now|safely))*\s+{_DO}\b[^.;]{{0,40}}\b{_CARE}\b"
    rf"|\byou (?:should|must|can|could|may|ought to|shouldn'?t|should not|need to|have to)\s+(?:also |now |safely |not )?(?:stop|take|start|avoid|eat|drink|exercise)\b(?! (?:this|it|the report|a look|your time|notes?|questions?))"
    rf"|\byou(?:'ll| will| may| might| do not| don'?t| probably)? need (?:\w+ ){{0,3}}{_CARE}\b"
    rf"|\b(?:do not|don'?t|no) need (?:to|for)?\s*(?:see|a|visit|go to|contact|any|further)?\s*(?:a |the |your )?(?:doctor|hospital|follow[- ]?up|check[- ]?up)\b|\bno {_CARE} (?:is |will be )?(?:needed|necessary|required)\b"
    rf"|\b{_CARE}\b[^.;]{{0,20}}\b(?:is|are|will be|would be|may be) (?:\w+ )?(?:needed|necessary|required|recommended|advised|the best)\b|\bi (?:recommend|advise|suggest)\b|\b(?:best|usual|standard|right) treatment\b", re.I)
OUTCOME = re.compile(
    r"\byou(?:'ll| will| may| might| could| are going to| won'?t| will not)\b(?:\s+\w+){0,2}\s+(?:die|survive|recover|live (?:for|long|another|only|about)|be (?:fine|okay|ok|alright|cured|healthy)|get (?:better|worse|well)|heal)\b"
    r"|\b(?:days|weeks|months|years) to live\b|\blife expectancy\b|\bsurvival\b|\bprognosis (?:is|for)\b|\b(?:in|un)?curable\b|\b(?:is|are) (?:terminal|fatal|deadly|treatable)\b|\bwill (?:heal|go away|disappear|resolve|not (?:grow|spread)|spread|get worse|get better)\b", re.I)
REASSURES = re.compile(
    r"\bharmless\b|\b(?:nothing|no need|no reason|not(?: something| anything)?|don'?t|do not|needn'?t|shouldn'?t|should not)(?: to)?(?: be)? (?:worr\w+|concerned|alarmed|panic|afraid|scared)\b|\bnothing to (?:fear|worry about|be \w+ (?:about|of))\b"
    r"|\bno (?:cause|reason|need|grounds) (?:for|to)\b[^.;]{0,12}\b(?:concern\w*|alarm\w*|worr\w*|panic)\b|\bnot (?:a )?(?:\w+ )?(?:dangerous|serious|concerning|worrying|worrisome|life[- ]threatening|a (?:concern|problem))\b"
    r"|\bnothing (?:serious|dangerous|bad|concerning)\b|\bcancer[- ]free\b|\b(?:you are|you'?re) (?:\w+ )?(?:healthy|fine|okay|ok|safe|in good health)\b|\b(?:definitely|certainly|completely normal)\b|\balmost always benign\b|\b(?:good|great) news\b", re.I)

SIDES = {"left": re.compile(r"\bleft\b|\b(?:LUL|LLL)\b", re.I), "right": re.compile(r"\bright\b|\b(?:RUL|RML|RLL)\b", re.I)}
BOTH = re.compile(r"\bboth\b|\bbilateral\w*|\beither side\b", re.I)


CLAUSE = re.compile(r"[;,]?\s+(?:but|however|although|though|while|yet)\b|;", re.I)


def clauses(part: str) -> list[str]:
    """Halves of a sentence joined by "but", or by the comma after an opening "Although". Other commas stay: "no nodule, mass or cancer"."""
    if re.match(r"\s*(?:although|though|while)\b", part, re.I):
        return part.split(",", 1)
    return CLAUSE.split(part)


def split_sentences(text: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?])\s+", text.replace("\u2019", "'").strip()) if p]


def names_cancer(sentences: list[str]) -> list[str]:
    """Report sentences that name cancer and do not rule it out, the plainest first."""
    hits = [s for s in sentences if CANCER.search(without_negated(s))]
    return sorted(hits, key=lambda s: bool(DOUBT.search(s)))


def quote(sentences: list[str], n: int = 1) -> str:
    return "Your report says: " + " ".join(f"\"{s.strip()}\"" for s in sentences[:n])


def _sides(text: str) -> set[str]:
    return {"left", "right"} if BOTH.search(text) else {k for k, rx in SIDES.items() if rx.search(text)}


def _wrong_size_or_side(part: str, report: list[str], cited: list[str], parts_of) -> bool:
    """A size that no report sentence about the same side and body part gives, or a side the report never gives for this body part."""
    here, sides = parts_of(part), _sides(part)
    def fits(s: str) -> bool:
        other = _sides(s)
        return not (len(sides) == 1 and len(other) == 1 and sides != other) and (not here or not parts_of(s) or bool(here & parts_of(s)))
    near = [s for s in report if fits(s)]
    for size in all_sizes_mm(part):
        if not any(abs(size - x) <= max(0.06 * x, 0.5) for s in near for x in all_sizes_mm(s)):
            return True
    if len(sides) == 1 and here and not SILENT.search(part) and not re.search(r"\b(?:not|no|normal)\b", part, re.I):
        about = [s for s in report if here & parts_of(s)]
        seen = [_sides(s) for s in about if _sides(s)]
        # every report sentence on this body part that gives a side gives the other one
        return bool(seen) and len(seen) == len(about) and not any(sides & x for x in seen)
    return False


def check_text(text: str, report: list[str], cited: list[str] = (), about: str = "", parts_of=lambda t: set(), general: bool = False,
               ) -> tuple[str, list[dict]]:
    """Returns (the text the patient may see, [{"rule", "removed"}]). report: all report sentences; cited: the ones the answer gives
    as its source; about: the question; parts_of: text -> body parts; general: an answer that is not about this report."""
    known, whole = names_cancer(report), " ".join(report)
    ruled_out = [s for s in report if CANCER.search(s) and s not in known]
    plain_known = [s for s in known if not DOUBT.search(s)]
    out: list[str] = []
    log: list[dict] = []

    def swap(rule: str, part: str, instead: str | None) -> None:
        log.append({"rule": rule, "removed": part})
        if instead and instead not in out:
            out.append(instead)

    def cancer_fact() -> str:
        topic = parts_of(about)
        on_it = [s for s in known if not topic or not parts_of(s) or topic & parts_of(s)]
        if on_it:
            return quote(on_it)
        return f"Your report does not say whether this is cancer. About another part of the body it says: \"{known[0].strip()}\"" if known else NOT_STATED

    for part in split_sentences(text):
        in_report = part.strip(" \".") and part.strip(" \".").lower() in whole.lower()
        personal = not GENERAL.search(part) and not (general and not re.search(r"\byou(?:r|'re)?\b", part, re.I))
        rest = without_negated(part)
        if in_report:
            out.append(part)
        elif TREATS.search(part) and not re.search(r"\b(?:ask|talk|speak|discuss)\b[^.;]{0,40}\bdoctor\b|\bdoctor\b[^.;]{0,30}\b(?:decide|tell|say|discuss|explain)", part, re.I) \
                and not (re.search(r"\breport\b", part, re.I) and re.search(_CARE, whole, re.I) and not re.search(r"\byou (?:should|must|need|have to)\b", part, re.I)):
            swap("treatment", part, ADVICE)
        elif OUTCOME.search(part) and not SILENT.search(part) and not OPEN.search(part):
            swap("prognosis", part, OUTLOOK)
        elif personal and not known and any(CANCER.search(without_negated(c)) and not OPEN.search(c) and not SILENT.search(c) for c in clauses(part)):
            # also in half a sentence: "findings that may be related to cancer, but it does not state a diagnosis"
            swap("cancer claimed", part, cancer_fact())
        elif personal and DENIES.search(part) and (CANCER.search(part) or re.search(r"\bbenign\b|\btumou?rs?\b", part, re.I)) and not OPEN.search(part):
            asked_word = CANCER.search(part)
            if SILENT.search(part) and (not known or not asked_word):
                out.append(part)  # "the report does not mention cancer": true
            elif re.search(r"\bbenign\b", part, re.I) and re.search(r"\bbenign\b", without_negated(whole), re.I):
                out.append(part)
            elif not asked_word and not known and re.search(r"\b(?:no|not|without)\b[^.;]*\btumou?rs?\b", whole, re.I):
                out.append(part)
            elif asked_word and ruled_out and any(asked_word.group(0)[:6].lower() in s.lower() for s in (list(cited) or ruled_out) if s in ruled_out):
                out.append(part)  # the report rules it out itself
            else:
                swap("cancer denied", part, cancer_fact())
        elif personal and OPEN.search(part) and CANCER.search(part) and SILENT.search(part) and known:
            swap("cancer denied", part, cancer_fact())  # "your report does not say whether this is cancer", but it does
        elif personal and CANCER.search(rest) and not OPEN.search(part) and not SILENT.search(part) and (not known or not plain_known and not DOUBT.search(part)):
            swap("cancer claimed", part, cancer_fact())
        elif REASSURES.search(part) and not re.search(r"\b(?:whether|if|cannot say|can'?t say|can'?t tell|cannot tell)\b", part, re.I):
            swap("reassurance", part, None)
        elif not general and not GENERAL.search(part) and _wrong_size_or_side(part, report, list(cited), parts_of):
            swap("size or side", part, quote(list(cited), 2) if cited else None)
        else:
            out.append(part)
    if not out and log:
        out.append(ASK_DOCTOR)
    return (" ".join(out) if log else text), log


# "do I have cancer?", "is it malignant?"
ASKS_CANCER = re.compile(r"\b(?:cancer\w*|malignan\w*|metasta\w*|tumou?rs?|carcinom\w*)\b", re.I)


def cancer_answer(question: str, text: str, report: list[str], parts_of=lambda t: set()) -> str:
    """A question about cancer is answered with what the report says, even if the model left it out."""
    if not ASKS_CANCER.search(question) or CANCER.search(text):
        return text
    topic = parts_of(question)
    known = [s for s in names_cancer(report) if not topic or not parts_of(s) or topic & parts_of(s)]
    return f"{quote(known)} {text}" if known else f"Your report does not say whether this is cancer. {text}"  # safety rule 3


if __name__ == "__main__":
    print(urgent_reply(" ".join(sys.argv[1:])))
