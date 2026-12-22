"""What kind of question is this, and what does "it" mean? Decided by rules before MedGemma is asked.

MedGemma answers from the report. Without this step it also answered "what do lungs do?" with the patient's findings, and
"do I have it?" was taken to be about the organ open in the viewer instead of the thing just asked about.
"""

from __future__ import annotations

import difflib
import re

from backend.app.report.glossary import find_terms, in_report
from backend.app.report.organ_vocab import find_organ_mentions

# Asks for a meaning or a job: "what is a cyst", "what does X mean", "what do lungs do", "explain X", "in general".
ASKS_MEANING = re.compile(
    r"\bwh?at(?:'?s| (?:is|are|does|do|did))\b|\bmean(?:s|ing)?\b|\bdefin\w+|\bexplain\b|\bin general\b|\bgenerally\b"
    r"|\bfunctions?\b|\bpurpose\b|\btell me about\b|\bwhat (?:kind|sort) of\b", re.I)
# Clearly general: not about this patient, even for a term without a glossary entry.
GENERAL = re.compile(
    r"\bin general\b|\bgenerally( speaking)?\b|\bwh?at(?:'?s| is| are) an?\b|\bwh?at does an?\b|\bwhat do (?:we|you|people|doctors|they) mean\b"
    r"|\bwh?at (?:does|do|is|are) (?!my\b|the\b|this\b|that\b|it\b)[\w\s-]{2,40}? (?:do|mean|for)\b|\bdefin(?:e|ition)\b|\bmeaning of\b"
    r"|\b(?:do|does|can) (?:people|ppl|someone|you|one|anyone|patients)\b.{0,20}\b(?:get|have|develop|catch)\b|\b(?:people|ppl) (?:usually|normally|often|get|have)\b", re.I)
OF_AN_ORGAN = re.compile(r"\bdo(?:es)?\b|\bfunctions?\b|\bpurpose\b|\bjob\b|\brole\b|\bfor\b|\bin general\b|\bgenerally\b|\bwh?at(?:'?s| is| are)\b|\bmean", re.I)
ABOUT_ME = re.compile(r"\b(my|mine|me|i|i'm|i've|report|scan|doctor wrote|it says)\b|\bthe (?:bit|part|line|sentence) about\b", re.I)
# "... and do I have it?", "is it in my report?": answered from the report sentences that name the term.
PRESENCE = re.compile(
    r"\b(?:do|did|have) i (?:have|got|get)\b|\bhave i got\b|\bi have\b|\b(?:my|the) (?:report|scan)\b|\bmentioned\b", re.I)
# Words that may surround a term in a plain meaning question. Anything else ("how big", "dangerous") goes to MedGemma.
FILLER = set("""what whats wat wats s is are was do does did a an the we you people doctors they mean means meaning meant by of in to for and or
    so ok okay but just please can could would tell me explain define definition term word words phrase called about it its this that
    actually really exactly function functions purpose job role work works body human our even
    i am im asking ask want know understand simple simply plain easy normal language terms english way general generally speaking
    actually really exactly function functions purpose job role work works body human our have has had got get my mine report scan ct
    mentioned mention mentions say says said anything something there if also any hi hello hey thanks thank kind sort give know not sure
    dont don t lay layman laymans patient""".split())
# Words that point back. "is there ...", "this report", "that my liver ..." do not.
NOT_POINTING = re.compile(r"\b(?:is|are|was|were) there\b|\bthere(?:'s| is| are| was| were)\b|\b(?:this|that) (?:report|scan|ct|app|image|picture)\b", re.I)
POINTING = re.compile(r"\b(?:it|its|it's|this|that|these|those|here|there|they|them|one)\b", re.I)
CONTINUES = re.compile(r"^\W*(?:and|but|ok(?:ay)? (?:but|and|so)|so)\b|\bhow (?:big|large|small|bad|many (?:of|are))\b|^\W*why\b", re.I)
# Judgement words are no topic of their own in "is it cancer?".
JUDGEMENT = {"cancer", "malignant", "malignancy", "benign", "tumor", "tumour", "carcinoma", "metastasis"}

THANKS = re.compile(r"\b(?:thanks?|thank (?:you|u)|thx|thankyou|cheers|appreciate)\b", re.I)
BYE = re.compile(r"\b(?:bye|goodbye|good ?night|see (?:you|ya)|take care)\b", re.I)
FEELING = re.compile(
    r"\bi(?:'m| am| feel|m)\b[^.?!]{0,25}\b(?:scared|afraid|worried|anxious|nervous|sad|upset|relieved|happy|glad|overwhelmed|stressed|confused|lost)\b"
    r"|\b(?:a lot|too much|hard) to (?:take in|digest|process)\b|\bfeeling (?:a (?:bit|little) |so |very |really )?(?:sick|scared|worried|anxious|nervous|sad|upset|overwhelmed|lost|down)\b", re.I)
# "are", "do", "can" ask something only at the start of a clause: "thanks, is it bad" but not "thanks, you are a star".
ASKS = re.compile(
    r"\?|\b(?:what|whats|wat|wats|why|how|where|which|show|tell|explain)\b"
    r"|(?:^|[,.;:!]|\b(?:and|but|so|ok|okay|thanks|you|please|then|also)\b)\s*(?:am|is|are|does|do|did|can|could|should|will|would|when|who)\s+(?:i|it|my|the|this|that|these|there|you|we|they)\b", re.I)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def only_filler(text: str) -> bool:
    """True if nothing is left but filler, also with a typo in a long word ("langiuage")."""
    return all(w in FILLER or len(w) > 6 and difflib.get_close_matches(w, FILLER, 1, 0.8) for w in words(text))


def closing_kind(question: str) -> str | None:
    """"thanks" | "bye" | "feeling" for a remark that asks nothing ("ok thanks you saved my life"); None otherwise."""
    if ASKS.search(question) or find_organ_mentions(question) or find_terms(question) or len(words(question)) > 25:
        return None
    for kind, rx in (("feeling", FEELING), ("bye", BYE), ("thanks", THANKS)):
        if rx.search(question):
            return kind
    return None


def topics(question: str) -> tuple[list[dict], list[dict]]:
    """(glossary terms, organ mentions) the question names itself."""
    terms = find_terms(question)
    if POINTING.search(NOT_POINTING.sub(" ", question)):
        terms = [t for t in terms if t["key"].lower() not in JUDGEMENT]
    return terms, find_organ_mentions(question)


def names_topic(question: str) -> bool:
    terms, organs = topics(question)
    return bool(terms or organs)


def follows_up(question: str) -> bool:
    """True if the question needs the one before it ("do I have it?", "and how big?", "in general, what does it mean?")."""
    q = NOT_POINTING.sub(" ", question)
    return not names_topic(question) and bool(POINTING.search(q) or CONTINUES.search(q))


def meaning_question(question: str, subject: str | None) -> dict | None:
    """A question about what a term means or what an organ does, or None.
    terms: glossary entries to explain (from the earlier question `subject` if this one only says "it").
    fixed: the question is nothing more than that, so the checked text is the answer. presence: also asks "do I have it?"."""
    if not ASKS_MEANING.search(question):
        # "and do I have one?" right after "what is a hemangioma?"
        if subject and follows_up(question) and PRESENCE.search(question) and set(words(question)) <= FILLER | {"one", "them", "those", "these"}:
            earlier = meaning_question(subject, None)
            if earlier and earlier["fixed"] and all(t["kind"] == "finding" for t in earlier["terms"]):
                return {"terms": earlier["terms"], "fixed": True, "presence": True, "define": False}
        return None
    own = find_terms(question)
    terms = own or (find_terms(subject) if subject and follows_up(question) else [])
    rest = question
    for t in own:
        rest = t["rx"].sub(" ", rest)
    for m in reversed(find_organ_mentions(rest)):
        rest = rest[: m["start"]] + " " + rest[m["end"]:]
    plain = only_filler(rest)
    general = bool(GENERAL.search(question))
    presence = bool(PRESENCE.search(question)) and not re.search(r"\bin general\b", question, re.I)
    if any(t["kind"] == "organ" for t in terms) and (ABOUT_ME.search(question) and not general or not OF_AN_ORGAN.search(question)):
        plain = False  # "what does my report say about my liver?" is about the report; only "what does a liver do?" is not
    if terms and plain and len(terms) <= 2:
        # "what is the cyst in my liver?" asks about a finding in a place, not only about a word
        place = any(t["kind"] == "organ" for t in own) and any(t["kind"] == "finding" for t in own) or any(
            not any(t["span"][0] <= o["start"] < t["span"][1] for t in own) for o in find_organ_mentions(question))
        if not place and (general or presence or not re.search(r"\bmy\b", question, re.I)):
            return {"terms": terms, "fixed": True, "presence": presence}
    if general and not ABOUT_ME.search(re.sub(r"\b(?:tell|give|explain(?: to)?) me\b|\bi(?:'m| am)? (?:ask\w*|want|mean)\b", " ", question, flags=re.I)):
        return {"terms": terms, "fixed": False, "presence": False}
    return None


def meaning_reply(terms: list[dict], sentences: list[dict], define: bool = True) -> tuple[str, list[str]]:
    """The checked definition, then what the report says about the term in its own words. Returns (answer, sentence ids)."""
    parts, ids = [t["text"] for t in terms] if define else [], []
    for t in terms:
        if t["kind"] == "organ":
            continue
        seen, ruled_out = in_report(t, sentences)
        quote = (seen or ruled_out)[:2]
        ids += [s["id"] for s in quote]
        if quote:
            parts.append(" ".join(["Your report says:", *(f"\"{s['text'].strip()}\"" for s in quote)]))
        else:
            parts.append(f"I could not find \"{t['key']}\" in your report.")
    if ids:
        parts.append("Your doctor will tell you what it means for you.")
    return " ".join(parts), list(dict.fromkeys(ids))


# "Say that again, simpler": needs the last answer, not a new look at the whole report.
REPHRASE = re.compile(
    r"\b(?:simpl\w*|easier|plain(?:er)?)\b.{0,20}\b(?:words?|language|terms|english|way)\b|\b(?:simpler|rephrase|reword)\b|\bsay (?:it|that) again\b|\bmore (?:simply|plainly|easily)\b"
    r"|\b(?:do not|don'?t|did not|didn'?t|can'?t) (?:understand|get (?:it|that|this))\b|\btoo (?:complicated|difficult|medical)\b", re.I)


def wants_rephrase(question: str) -> bool:
    return bool(REPHRASE.search(question)) and not names_topic(question)


def is_junk(question: str) -> bool:
    """One stray word, such as a cut-off transcript ("ate]."), that names nothing and asks nothing."""
    return len(words(question)) <= 1 and not names_topic(question) and not ASKS.search(question.replace("?", ""))


# Questions the app must not or cannot answer from the report. They get a direct reply first; MedGemma used to pass over them
# and list findings instead ("will I need dialysis?").
ADVICE = re.compile(
    r"\bshould i\b|\b(?:do|will|would|might) i (?:need|have to)\b|\bwhat (?:can|should|must|do) i do\b|\b(?:can|may) i (?:still )?(?:eat|drink|take|exercise|work|travel|fly|drive|smoke)\b"
    r"|\b(?:treat(?:ed|ment)?|cure[sd]?|antibiotics?|medicines?|medication|tablets?|pills?|chemo\w*|radiotherapy|operat(?:ion|ed)|surgery)\b.*\?"
    r"|\b(?:taken|take) (?:it|them|this|that) out\b|\b(?:how|can) (?:do|can|to|it|this|that) .{0,20}\b(?:go away|get better|treated|cured|removed)\b", re.I)
# "should I be worried?", "what should I ask my doctor?", "does it say I had surgery?" are no questions about treatment.
NOT_ADVICE = re.compile(
    r"\b(?:should i|do i (?:need|have) to|will i have to) (?:be |feel |get )?(?:\w+ )?(?:worr\w+|concerned|scared|afraid|anxious|panic\w*|know|ask|tell)\b"
    r"|\b(?:say|says|mention|mentions|written) (?:that )?(?:i|about)\b|\bi (?:had|have had)\b|\b(?:from|after|since) (?:my|the|an|that) (?:operation|surgery|treatment)\b", re.I)
ASKS_CAUSE = re.compile(r"\bwhat(?:'s| is| has| have)? ?(?:caused|causing|causes|brought)\b|\bwhat (?:is|was) the (?:cause|reason)\b|\bwhere (?:does|did) (?:it|this|that|they) come from\b|\bhow did i get\b|\bwhy do i have\b|\bbecause of (?:something|what) i\b"
    r"|\bwhy\b(?!.{0,40}\b(?:should|need|important|matter|worry|worried)\b)|\bhow come\b|\breasons? (?:for|why|behind)\b"
    r"|\bwhat (?:could|can|might|would|may) (?:cause|be causing|have caused|lead to)\b|\bwhat (?:leads|led) to\b", re.I)


# A message with more than one question ("what is X, and why could it be there?"): each part must be answered.
PART_START = r"(?:why|wh?at(?:'?s)?|how(?:'?s)?|where(?:'?s)?|when|which|who(?:'?s)?|am|is|are|was|were|can|could|does|do|did|should|will|would|has|have)"
PART_SPLIT = re.compile(r"\?+\s*|[,;]\s*(?:and\s+|but\s+|also\s+)?(?=" + PART_START + r"\b)|\s+(?:and|also|but)\s+(?=" + PART_START + r"\b)", re.I)


def question_parts(question: str) -> list[str]:
    """"What is meant by fluid in the chest, why could it be there?" -> the two questions. One question -> []."""
    parts = [p.strip(" ,.;") for p in PART_SPLIT.split(question) if p and len(p.split()) >= 3]
    is_q = lambda p: bool(re.match(r"(?:(?:and|but|so|ok|okay|also)\s+)*" + PART_START + r"\b", p, re.I))
    # "it also says hydronephrosis? what is that, is it both sides": the first part is a premise, no question
    first = parts[:1] if parts and (is_q(parts[0]) or len(parts) == 2) else []
    parts = first + [p for p in parts[1:] if is_q(p)]  # "..., be honest with me" is no question
    return parts if len(parts) > 1 else []
ADVICE_REPLY = "I can't tell you whether you need any treatment or what to do next; that is for your doctor to decide with you."
CAUSE_REPLY = "Your report does not say what caused this."


ASKS_START = re.compile(r"^\W*(?:do|does|did|will|would|should|can|could|am|is|are|have|has|need)\b", re.I)
# "am i going to die from this?": fear about the outcome, answered honestly by code (no prognosis, safety rule 3)
ASKS_OUTCOME = re.compile(r"\b(?:am i|are we|will i|could i|might i) (?:going to )?die\b|\bdying\b|\b(?:is|are) (?:it|this|that|they) (?:fatal|terminal|deadly)\b"
                          r"|\bhow long .{0,20}\blive\b|\blife expectancy\b|\bwhat (?:is going to|will) happen to me\b", re.I)
OUTCOME_REPLY = "Your report does not say what will happen, and I can't tell you that; your doctor is the right person to talk to about what these findings mean for you."


# Words for many kinds of finding: the report may describe them in other words, so "not mentioned" could be false.
BROAD_FINDINGS = {"lesion", "mass", "nodule", "tumor", "effusion", "pleural effusion", "ascites"}
SAYS_NOT_THERE = re.compile(r"\b(?:does not|doesn't|did not|didn't) (?:mention|say|describe|name)\b|\bno mention\b|\bnot mentioned\b|\bcould not find\b", re.I)


def not_named_reply(question: str, lines: list[dict], answer: str) -> str | None:
    """"does it say if kidney stones are causing that": the report never names kidney stones -> say so first, by code.
    "By name": the report may still describe the same thing in other words."""
    if SAYS_NOT_THERE.search(answer):
        return None
    mine = " ".join(p for p in re.split(r"(?<=[.!?])\s+", answer) if not re.match(r"\W*in general\b", p, re.I))
    for t in find_terms(question):
        if t["kind"] == "finding" and t["key"] not in BROAD_FINDINGS and in_report(t, lines) == ([], []) and not t["rx"].search(mine):
            return f"Your report does not mention {question[t['span'][0]:t['span'][1]].lower()} by name."
    return None


def direct_reply(question: str, report_text: str) -> str | None:
    """The first sentence for a question about treatment or causes; what the report says follows after it."""
    if "?" not in question and ASKS_START.search(question):  # spoken questions have no "?"
        question += "?"
    out = []
    if ASKS_OUTCOME.search(question):
        out.append(("I'm sorry this is so frightening. " if FEELING.search(question) else "") + OUTCOME_REPLY)
    if ASKS_CAUSE.search(question) and not REPORT_CAUSE.search(report_text):
        out.append(CAUSE_REPLY)
    if ADVICE.search(NOT_ADVICE.sub(" ", question)) and not re.search(r"\bdoes (?:my|the) report\b", question, re.I) and not (
            NOT_ADVICE.search(question) and not re.search(r"\b(?:should|will|would|do|might|can|may) i\b", NOT_ADVICE.sub(" ", question), re.I)):
        out.append(ADVICE_REPLY)
    return " ".join(out) or None


def without_asides(question: str, answer: str) -> tuple[str, list[str]]:
    """Drops "The report also notes an air cyst ..." when the question is about another kind of finding."""
    asked = {t["key"] for t in find_terms(question) if t["kind"] == "finding"}
    if not asked:
        return answer, []
    parts = re.split(r"(?<=[.!?])\s+", answer.strip())
    aside = re.compile(r"^(?:the (?:report|radiologist) also|there (?:is|are) also|additionally|also)\b", re.I)
    bad = [p for n, p in enumerate(parts) if n and aside.search(p)
           and (kinds := {t["key"] for t in find_terms(p) if t["kind"] in ("finding", "scan_word")}) and not kinds & asked]  # also "the renal pelvis is dilated"
    return " ".join(p for p in parts if p not in bad), bad


REPORT_CAUSE = re.compile(r"\b(?:due to|caused by|because of|secondary to|as a result of|resulting from)\b", re.I)
# A guessed cause: "these findings may be related to previous surgery". "Findings related to the lungs" is not one.
CAUSE = re.compile(
    r"\b(?:(?:may|might|could) (?:also )?(?:be|have been) (?:related|due|linked|secondary) to|(?:is|are|was|were|likely|possibly|probably) (?:due to|caused by|because of|a result of)"
    r"|(?:may|might|could) (?:result|come) from)\b", re.I)
BECAUSE = re.compile(r"^(?:this|that|it|which) (?:is|was|may be|might be|could be|happens) (?:likely |probably |often )?because\b", re.I)
CAUSE_TAIL = re.compile(r"[,;]?\s*(?:(?:which|that|and|they|it|this|these)\s+)*" + CAUSE.pattern + r"[^.!?]*", re.I)


def without_guessed_causes(answer: str, report_text: str) -> tuple[str, list[str]]:
    """Removes causes the report does not give. A sentence that also names a finding keeps that part. General statements
    ("In general ...") and negated ones stay. Returns (answer, what was removed)."""
    if CAUSE.search(report_text) or REPORT_CAUSE.search(report_text):
        return answer, []
    known = {w for w in words(report_text) if len(w) > 5} - {"findings", "finding", "changes", "lesion", "lesions"}
    out, removed = [], []
    for part in re.split(r"(?<=[.!?])\s+", answer.strip()):
        if BECAUSE.search(part) and out:  # "This is because the gallbladder is not always visible ...": an invented explanation
            removed.append(part)
            continue
        m = CAUSE.search(part)
        if not m or known & set(words(part[m.end():])) or re.search(r"\bin general\b|\bnot\b|n't\b", part, re.I):
            out.append(part)
            continue
        kept = CAUSE_TAIL.sub("", part, count=1).strip()
        if find_terms(part) or find_organ_mentions(part):
            if len(words(kept)) < 5 or not re.search(r"\b(?:is|are|was|were|has|have|says?|shows?|mentions?|notes?|found|seen)\b", kept):
                out.append(part)  # cutting would lose the finding
                continue
            out.append(kept if kept[-1] in ".!?" else kept + ".")
        removed.append(part)
    return (" ".join(out), removed) if out else (answer, [])


# "a pseudotumor, not a tumor": reassurance the radiologist did not write.
NOT_CANCER = r"not (?:a |an |any )?(?:real |true |actual )?(?:tumou?rs?|cancer(?:ous)?|malignan\w+|metasta\w+)\b"
REASSURES = re.compile(r"\b(?:is|are|was|were|it's|that's) (?:likely |probably )?" + NOT_CANCER + r"|,? (?:and|but|so)? ?" + NOT_CANCER + r"(?=\s*[.!?]|$)", re.I)
# "The report does not mention the gallbladder, but it does note that the gallbladder ...": contradicts itself.
MENTIONS_AFTER_ALL = re.compile(r"\b(?:the|your) report does not mention [^.,;]*, but (?:it )?(?:does |also )*(?:notes?|says?|states?|mentions?) that\b", re.I)


def without_false_reassurance(answer: str, report_text: str) -> tuple[str, list[str]]:
    """Cuts "(is) not a tumor" unless the report itself says so. Returns (answer, what was removed)."""
    if re.search(NOT_CANCER, report_text, re.I):
        return answer, []
    out, removed = [], []
    for part in re.split(r"(?<=[.!?])\s+", answer.strip()):
        m = REASSURES.search(part)
        if not m or re.search(r"\bin general\b|\b(?:whether|if)\b", part, re.I):
            out.append(part)
            continue
        removed.append(part)
        if m.group(0).lstrip().startswith((",", "not")) and len(words(part[: m.start()])) > 4:
            out.append(part[: m.start()].rstrip(" ,") + ".")
    return (" ".join(out), removed) if out else (answer, [])


def without_contradiction(answer: str) -> str:
    return MENTIONS_AFTER_ALL.sub("Your report says that", answer)


WHERE_IS = re.compile(r"\bwhere(?:'?s| is| are| exactly is)\b|\bwhich part of (?:me|my body|the body)\b", re.I)


def place_reply(question: str) -> str | None:
    """"it says lymph nodes in the retroperitoneum. where is that": the checked text of the place named."""
    if not WHERE_IS.search(question):
        return None
    return next((t["text"] for t in find_terms(question) if t["kind"] == "anatomy"), None)


MAX_CITED = 8


def without_runaway_citations(about: str, evidence: list[str], by_id: dict[str, dict]) -> list[str]:
    """MedGemma sometimes cites half the report ("whats a thrombus and where is mine": 22 sentences). Then only sentences that
    name the finding asked about count, or else the organ; none if the report has neither. An open question keeps its list."""
    if len(evidence) <= MAX_CITED:
        return evidence
    terms, organs = topics(about)
    findings = [t for t in terms if t["kind"] == "finding"]
    if findings:
        return [i for i, s in by_id.items() if any(t["rx"].search(s["text"]) for t in findings)][:MAX_CITED]
    if organs:
        keys = {k for o in organs for k in o["organ_keys"] or []}
        return [i for i in evidence if keys & {k for o in find_organ_mentions(by_id[i]["text"]) for k in o["organ_keys"] or []}][:MAX_CITED]
    return evidence
