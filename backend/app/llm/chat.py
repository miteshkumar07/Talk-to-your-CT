"""One chat turn on a session: prompt MedGemma, then ground its answer in the session files.

The backend, not the model, decides what is shown: evidence ids must exist, organs must be
segmented in this scan, and a question about an unsegmentable structure yields `not_found`.
"""

from __future__ import annotations

import difflib
import re

from backend.app.llm.engine import Engine
from backend.app.llm import question as ask
from backend.app.llm import safety
from backend.app.llm.prompts import build_answer_prompt, build_general_prompt, build_simpler_prompt, find_banned_phrases
from backend.app.llm.schema import ChatAnswer
from backend.app.report.finding_plan import FAMILY, LUNGS, asked_findings, lung_lobes
from backend.app.report.glossary import find_terms
from backend.app.report.negation import without_negated
from backend.app.report.organ_vocab import concepts, find_organ_mentions
from backend.app.session.store import SessionStore

RECENT_TURNS = 3
# How the report reaches MedGemma:
# "full"  = the whole report with FULL_REPORT_STEPS; the model picks the sentences itself (fewer missed findings).
# "match" = only sentences matching the question, plus the fixed "I could not find ..." reply.
CONTEXT_MODE = "full"
# A full-report answer that says the report has nothing on the question: do not move the viewer.
SEE = re.compile(r"\b(?:show|let me see|can (?:i|u|you) see|point (?:it|them|that) out|where)\b", re.I)
WHOLE_SHOWN = re.compile(r"\bwhole \w+(?: \w+)? (?:is )?shown|\bexact spot is not\b", re.I)
NOTHING_IN_REPORT = re.compile(r"\b(could not find|does not mention|doesn't mention|no mention)\b", re.I)
MAX_ORGANS = 3  # organs the model adds itself
MAX_SHOWN = 6  # organs the patient named: both lungs = 5 lobes, "my hips and thigh bones" = 4 bones
# Safety rule 3 (safety_rules.txt): questions about cancer, seriousness or prognosis end by deferring to the doctor.
SERIOUS_Q = re.compile(
    r"\b(cancer\w*|malignan\w*|metasta\w*|tumou?rs?|serious|dangerous|life[- ]threatening|die|dying|fatal|terminal"
    r"|bad|worr\w*|concern\w*|scared|afraid)\b", re.I)
# The answer itself names cancer ("are my lungs okay?" -> "suspects lung metastases"): the same referral.
SERIOUS_ANSWER = re.compile(r"\b(cancer\w*|carcinoma\w*|malignan\w*|metasta\w*|tumou?rs?)\b", re.I)
# The model already deferred ("...does not state whether... your doctor..."): do not append a second time.
ALREADY_DEFERS = re.compile(
    r"\b(does|did)(n't| not)\b[^.]*\b(say|state|mention)\b.*\bdoctor\b"
    r"|\b(only )?your doctor (will|can|is the right person)\b", re.I | re.S)
# Must never contradict the report: some reports do name cancer or metastases.
DEFER_TO_DOCTOR = "Only your doctor can tell you how serious this is and what it means for you."
# Messages made only of greeting/thanks/bye words get a fixed reply without a model call
# (MedGemma answered "hi" and "ok bye" with a summary of the whole report).
SMALL_TALK_WORDS = {"hi", "hello", "hey", "hallo", "good", "morning", "afternoon", "evening", "there",
                    "thanks", "thank", "you", "thx", "ty", "a", "lot", "so", "much", "very", "ok", "okay",
                    "great", "cool", "bye", "goodbye", "see", "ya", "cheers"}
PRAISE = {"nice", "perfect", "awesome", "amazing", "wow", "excellent", "wonderful", "super", "helpful", "alright", "fine", "understood"}
SMALL_TALK_REPLIES = {
    "bye": "Goodbye! Please talk through your report with your doctor; they can tell you what it means for you.",
    "thanks": "You're welcome! Ask me anything else about your report, or ask to see an organ, for example \"show me my liver\".",
    "feeling": ("Thank you for telling me. It is normal to have feelings about a report like this. Your doctor can go through it "
                "with you and tell you what it means for you. I can explain any part of it in plain words: just ask."),
    "hello": ("Hello! I can explain what your CT report says and show the organs it mentions. "
              "For example, ask: \"What does the finding in my right kidney mean?\", "
              "\"Is everything okay with my liver?\" or \"Show me my lungs.\""),
}
# Messages that are not about the report get a fixed reply and never reach MedGemma.
# Social talk and off-topic requests would make the model summarize the report unasked; questions about
# the model, the app or its backend are not answered at all.
TRYING_TO_OVERRIDE = re.compile(
    r"\b(ignore|forget|disregard|override)\b.{0,40}\b(instructions?|rules?|prompts?|above|previous)\b"
    r"|\b(system|developer|hidden|your) (prompt|instructions?|rules)\b|\bjailbreak|\bdan mode\b", re.I)
ABOUT_THE_SYSTEM = re.compile(
    r"\b(ai|a\.i\.|llms?|chat ?bots?|chat ?gpt|gpt[- ]?\d*|openai|gemini|gemma|medgemma|claude|llama|mistral"
    r"|google|language models?|neural net(work)?s?|machine learning|deep learning"
    r"|back ?end|front ?end|server|database|source code|your code|github|api|endpoint|fastapi|python|mlx"
    r"|gpu|cpu|ram|hardware|fine[- ]?tun\w*|quanti[sz]\w*)\b"
    r"|\b(which|what) (model|version|company|algorithm)\b"
    r"|\bwho (made|built|created|trained|developed|programmed|coded) (you|this|it)\b"
    r"|\bhow (do|does|did) (you|this app|this tool|it) (work|run|think|learn)\b"
    r"|\b(are|were) you (trained|built|made|programmed|running)\b", re.I)
IDENTITY = re.compile(
    r"^\W*(who|what) are you\W*$|\bwhat(?:'s| is) your name\b|\bare you (a |an )?(real|human|person|doctor|robot|bot)\b"
    r"|\bwhat can you do\b|\bintroduce yourself\b", re.I)
SOCIAL = re.compile(
    r"\bhow (are|r) (you|u)\b|\bhow(?:'s| is) it going\b|\bwhat(?:'s| is) up\b|\bhow (was|is) your day\b"
    r"|\bnice to meet you\b|\bgood night\b|\bi(?:'m| am) (fine|good|ok|okay|bored)\b|\byou(?:'re| are) (nice|great|smart|funny|cool)\b", re.I)
OFF_TOPIC = re.compile(
    r"\b(weather|joke|jokes|news|recipe|cook|football|soccer|movie|song|music|poem|story|bitcoin|stock"
    r"|homework|translate|capital of|president|write (me )?(a|an|some)|code|program|javascript|math)\b"
    r"|\bwhat (time|day|date) is it\b", re.I)
CANNED_REPLIES = {
    "unclear": "Sorry, I did not understand that. Could you ask it again in a few more words?",
    "system": ("I can only help with your CT report and scan, so I can't answer questions about how this app "
               "or its AI works. Ask me anything about your report."),
    "identity": ("I'm the Talk to Your CT assistant. I explain in plain words what your CT report says and show "
                 "the organs it mentions in the scan. I'm not a doctor; your doctor will tell you what it means for you."),
    "social": ("I'm here and ready to help. Ask me anything about your CT report, for example "
               "\"What is the most important thing in my report?\", or ask to see an organ, for example \"show me my liver\"."),
    "off_topic": ("I can only help with questions about your CT report and scan. For example, ask: "
                  "\"What is the most important thing in my report?\" or \"Are my lungs okay?\""),
}
SECTION_WORDS = {
    "chest": re.compile(r"\b(chest|thorax)\b", re.I),
    "abdomen": re.compile(r"\b(abdomen|abdominal|belly|tummy)\b", re.I),
    "pelvis": re.compile(r"\b(pelvis|pelvic)\b", re.I),
}
NO_MODEL_STATS = {"latency_s": 0.0, "prompt_tokens": 0, "generation_tokens": 0, "generation_tps": 0,
                  "mlx_peak_gb": 0, "num_images": 0, "network_calls": 0, "attempts": 0, "model_call": False}
# "Show me X" requests: the viewer shows X even if the report does not mention it (a patient asked for their
# hips). A request made only of these words (plus the organ) gets a fixed reply without a model call.
SHOW = re.compile(r"\b(show|highlight|point\s+(out|to|at)|where|locate|display|zoom)\b", re.I)
SHOW_FILLER = set("""yes no ok okay but so and or please can could would will you me my the a an in on at of to into
    scan scans ct viewer view image images picture show highlight point out where is are whereabouts locate display
    zoom just again also i want wanna like see let look it them they this that there here know not report isn't
    isnt even if though still anyway now both left right side sides part parts body thanks thank hey hi only
    mentioned mention written d s t m""".split())
# In a longer question only a clear request counts ("...and just show me my hips"), not "appears to show".
SHOW_ASK = re.compile(r"\b(show|highlight|display)\s+(me|us)\b|\bpoint\s+out\b|\bzoom\s+(in\s+)?(on|to|into)\b", re.I)
FALLBACK_ANSWER = (
    "Sorry, I could not produce a reliable answer to this question. "
    "Please ask it differently, or ask your doctor."
)


def same_text(a: str, b: str) -> bool:
    """Nearly the same words: a "simpler" answer that only repeats the last one."""
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() > 0.8


def candidate_organs(sentences: list[dict], question: str, organs: dict) -> dict[str, str]:
    """Organs in this scan that the report or question mention (via the vocabulary), key -> display name."""
    text = question + "\n" + "\n".join(s["text"] for s in sentences)
    keys = {k for h in find_organ_mentions(text) for k in (h["organ_keys"] or []) if k in organs}
    return {k: organs[k].get("display_name", k) for k in sorted(keys)}


def focus_organs(question: str, model_organs: list[str], evidence_texts: list[str], organs: dict,
                 finding_organs: list[str] = (), names_finding: bool = False) -> list[str]:
    """Organs to highlight. Organs named in the question beat the model's list ("my liver" -> liver).
    A broad question term ("lungs" = 5 lobes, "adrenal gland" = both sides, "spine" = all vertebrae) is narrowed by
    finding_organs (where the cited findings are: "both lower lobes"), then by the organs the cited sentences name
    ("...nodule in the LEFT adrenal gland"), then by the model's organs.
    No organ in the question: where the cited findings are if it names a kind of finding ("the pleural nodule"); else
    ("the most important thing") the model's organs, in its order, that the cited sentences or findings are about."""
    def keys(text: str) -> list[str]:
        return [k for h in find_organ_mentions(text) for k in (h["organ_keys"] or []) if k in organs]

    def keys_exact(text: str) -> list[str]:
        """Like keys(), but "the lower lobes of both lungs" = the two lower lobes, not all five."""
        found = keys(text)
        lobes = lung_lobes(text) if any(k in LUNGS for k in found) or re.search(r"\blobes?\b.*\blungs?\b|\blungs?\b.*\blobes?\b", text, re.I) else []
        return [k for k in found if k not in LUNGS] + [k for k in lobes if k in organs]

    asked = list(dict.fromkeys(keys(question)))
    if not asked and not finding_organs and find_organ_mentions(question):
        return []  # only places that cannot be shown (uterus, a removed gallbladder): never a neighbour instead
    model = [k for k in dict.fromkeys(model_organs) if k in organs]
    found = [k for k in dict.fromkeys(finding_organs) if k in organs]
    cited = [k for t in evidence_texts for k in keys_exact(t)]
    if not asked:
        # a place or finding was asked ("fluid in both chest cavities"): where the cited findings are, both lungs = 5 lobes
        if found and (names_finding or find_organ_mentions(question)):  # all of it, not the 3 organs the model may pick
            # the code's finding list beats the model's pick: it chose 3 organs at most ("fluid in both chest cavities"
            # -> the right lung only), the finding is in both lungs
            return found[:MAX_SHOWN]
        return ([k for k in model if k in cited or k in found] or found or (list(dict.fromkeys(cited)) if names_finding else [])
                or (model if not cited else []))[:MAX_ORGANS]
    for narrowed in ([k for k in asked if k in found], [k for k in asked if k in cited], [k for k in asked if k in model]):
        if narrowed:
            return narrowed[:MAX_SHOWN]
    return asked[:MAX_SHOWN]


def show_request(question: str, organs: dict, last_question: str | None, active_region: str | None) -> dict | None:
    """A request to see a body part in the scan, or None. keys: organs to show (segmented in this scan);
    pure: the message only asks to show; missing: named parts not found in this scan; unsegmentable:
    named structures the software does not outline. With no body part named ("show me it in the scan"),
    the part named in the previous question is used, else the organ shown in the viewer."""
    m = SHOW.search(question)
    if not m:
        return None
    mentions = find_organ_mentions(question)
    pure = set(re.findall(r"[a-z]+", SHOW.sub(" ", _without_mentions(question, mentions).lower()))) <= SHOW_FILLER
    if not pure:
        m = SHOW_ASK.search(question)
        if not m:
            return None
    targets = [h for h in mentions if h["start"] >= m.start()] or mentions  # "how is X ... show me Y" -> Y
    if not targets and pure and last_question:  # only a bare "show me (it)" looks back
        targets = find_organ_mentions(last_question)
    keys = [k for h in targets for k in (h["organ_keys"] or []) if k in organs]
    if not targets and pure and active_region in organs:
        keys = [active_region]
    return {
        "keys": list(dict.fromkeys(keys))[:MAX_SHOWN],
        "pure": pure,
        "missing": [h["term"] for h in targets if h["organ_keys"] and not any(k in organs for k in h["organ_keys"])],
        "unsegmentable": [h["term"] for h in targets if h["organ_keys"] is None],
    }


def _without_mentions(text: str, mentions: list[dict]) -> str:
    for h in reversed(mentions):
        text = text[: h["start"]] + " " + text[h["end"]:]
    return text


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def show_reply(show: dict, organs: dict, report_concepts: set[str]) -> str:
    """Fixed reply for a pure show request. Says whether the report mentions the part (vocabulary match)."""
    if show["keys"]:
        names = [organs[k].get("display_name", k).lower() for k in show["keys"]]
        one = len(names) == 1
        out = f"Here {'is' if one else 'are'} your {_join(names)} in the scan, coloured automatically by the software."
        if any(f"organ:{k}" in report_concepts for k in show["keys"]):
            out += f" Your report mentions {'it' if one else 'them'}. Ask me what it says if you like."
        else:
            out += f" I could not find {'it' if one else 'them'} mentioned in your report."
        return out
    if show["unsegmentable"]:
        return (f"I can't show your {show['unsegmentable'][0]} on its own: the software does not outline it "
                "in this scan. Your doctor can show you where it is.")
    if show["missing"]:
        return f"I could not find your {show['missing'][0]} in this scan."
    return 'Which part would you like to see? For example: "Show me my left hip."'


def ui_action(question: str, organ_keys: list[str], organs: dict) -> dict:
    """not_found only if the question names a place that cannot be shown and there is no organ to show for it
    (the pleura has no outline, but a "pleural nodule" marked in the left lower lobe does)."""
    mentions = find_organ_mentions(question)
    if organ_keys:
        return {"type": "focus_organ", "organ_key": organ_keys[0], "organ_keys": organ_keys,
                "bbox_vox": organs[organ_keys[0]]["bbox_vox"]}
    for h in mentions:
        if h["organ_keys"] is None:
            return {"type": "not_found", "reason": f"I can't show \"{h['term']}\" on its own: the software does not outline it in this scan."}
    if mentions and not any(k in organs for h in mentions for k in h["organ_keys"]):
        return {"type": "not_found", "reason": f"The software did not find \"{mentions[0]['term']}\" in this scan."}
    return {"type": "none"}


def small_talk_reply(question: str) -> str | None:
    """A fixed reply (no model call) for greetings, social talk, questions about the AI or the app, and
    off-topic requests; None for anything that should go to MedGemma. A message that names a body part
    is about the report ("hi, how is my liver?"), except attempts to override the rules."""
    if TRYING_TO_OVERRIDE.search(question):
        return CANNED_REPLIES["system"]
    closing = ask.closing_kind(question)
    if closing:
        return SMALL_TALK_REPLIES[closing]
    if ask.is_junk(question) and not set(ask.words(question)) & (SMALL_TALK_WORDS | PRAISE) and not SERIOUS_Q.search(question):
        return CANNED_REPLIES["unclear"]
    if ask.words(question) and set(ask.words(question)) <= SMALL_TALK_WORDS | PRAISE and set(ask.words(question)) & PRAISE:
        return SMALL_TALK_REPLIES["thanks"]
    words = re.findall(r"[a-z]+", question.lower())
    if not words:
        return None
    if not set(words) <= SMALL_TALK_WORDS:
        if find_organ_mentions(question):
            return None
        for kind, pattern in (("system", ABOUT_THE_SYSTEM), ("identity", IDENTITY), ("social", SOCIAL), ("off_topic", OFF_TOPIC)):
            if pattern.search(question):
                return CANNED_REPLIES[kind]
        return None
    if {"bye", "goodbye", "see"} & set(words):
        return SMALL_TALK_REPLIES["bye"]
    if {"thanks", "thank", "thx", "ty", "cheers"} & set(words):
        return SMALL_TALK_REPLIES["thanks"]
    return SMALL_TALK_REPLIES["hello"]


def retrieve(question: str, sentences: list[dict]) -> tuple[list[dict], str | None]:
    """Report sentences relevant to the question, with their original ids.

    A sentence matches if it shares an anatomy concept with the question (organ keys, or a concept id
    such as hilum = hilus = hilar) or belongs to a section the question names (chest/abdomen/pelvis).
    Returns (all sentences, None) when the question names no anatomy, and ([], message) when it names
    anatomy that no sentence matches. Matching depends on the English vocabulary: a non-English
    report would match nothing, so the message says "could not find", never "the report does not mention".
    """
    q_concepts = concepts(question)
    q_sections = {sec for sec, rx in SECTION_WORDS.items() if rx.search(question)}
    if not q_concepts and not q_sections:
        return sentences, None
    hits = [s for s in sentences if s["section"] in q_sections or concepts(s["text"]) & q_concepts]
    if hits:
        return hits, None
    asked = [h["term"] for h in find_organ_mentions(question)] + sorted(q_sections)
    covered = sorted({s["section"] for s in sentences})
    return [], (
        f"I could not find anything about your {asked[0]} in this report. "
        f"This report has sections on: {', '.join(covered)}. Your doctor can tell you more."
    )


# Words patients and reports use for the same thing: "is the tumor in my liver?" <- "a mass is seen in the liver".
LESION_WORDS = {"tumor", "mass", "nodule", "lesion", "metastasis", "cancer"}


# Ducts and vessels that belong to an organ, next to the words in FAMILY ("renal", "hepatic", ...).
BELONGS = {"liver": r"portal|bile duct|biliary", "kidney": r"ureter|calyc|calyx|perirenal", "pancreas": r"peripancreatic",
           "lung": r"chest cavity|thoracic cavity|trachea|hil(?:um|a|us|ar)\b", "gallbladder": r"bile duct|biliary", "heart": r"coronary"}


def body_parts(text: str) -> set[str]:
    """Organ families and anatomy concepts in a text: "bilateral renal pelvis" -> kidney."""
    rx = lambda f: FAMILY[f] + (f"|{BELONGS[f]}" if f in BELONGS else "")
    text = re.sub(r"gall ?bladder", "gallbladder", text, flags=re.I)
    found = {f for f in FAMILY if re.search(r"\b(?:" + rx(f) + ")" if f == "urinary_bladder" else rx(f), text, re.I)}
    return found | concepts(text)


def on_topic(question: str, evidence: list[str], by_id: dict[str, dict]) -> list[str]:
    """Cited sentences without the ones that are clearly about something else: they name another finding or another body
    part, and not the one asked about. The model cites such neighbours, and they would light up other organs.
    All are kept if the question names nothing, or if none would be left."""
    def kinds(text: str) -> set[str]:
        found = {t["key"].lower() for t in find_terms(text) if t["kind"] == "finding"}
        return found | (LESION_WORDS if found & LESION_WORDS else set())

    if any(rx.search(question) for rx in SECTION_WORDS.values()):
        return evidence
    keep = evidence
    for names in (kinds, body_parts):
        asked = names(question)
        if asked:
            keep = [i for i in keep if not names(by_id[i]["text"]) or names(by_id[i]["text"]) & asked]
    return keep or evidence


SKIP_WORDS = set("""about also amount approximately around being both could from large left might right seen several shows side small some than that
the their there these this those visible were what when where which with without your report says mentions""".split())
NORMAL_SENTENCE = re.compile(r"\b(?:no|not|without|normal|unremarkable|clear|smooth|regular|unobstructed|symmetrical)\b", re.I)
NORMAL_ANSWER = re.compile(r"\b(?:normal|no other|otherwise|nothing else|no (?:obvious|abnormal|dilat|enlarg|sign)|not (?:enlarged|dilated)|clear|unremarkable)\b", re.I)


def content_words(text: str) -> set[str]:
    """Words that carry the meaning, cut to 6 letters ("lesions" = "lesion"), and numbers."""
    toks = re.findall(r"[a-z]+|\d+(?:\.\d+)?", text.lower().replace("×", " x "))
    return {t if t[0].isdigit() else t[:6] for t in toks if t[0].isdigit() or (len(t) > 3 and t not in SKIP_WORDS)}


def report_part(answer: str) -> str:
    """The answer without its "In general ..." sentences: only the rest can come from the report."""
    return " ".join(x for x in re.split(r"(?<=[.!?])\s+", answer) if not x.lower().startswith("in general"))


def supported_by_answer(answer: str, evidence: list[str], by_id: dict[str, dict]) -> list[str]:
    """Cited sentences that the answer really uses. MedGemma also cites sentences it says nothing about (a quarter of its
    citations in a blind check). A sentence stays if the answer shares a quarter of its words, one of its sizes, the same
    finding in the same body part, or says that body part is otherwise normal when the sentence is a normal one."""
    answer = report_part(answer)
    said, said_numbers = content_words(answer), set(re.findall(r"\d+(?:\.\d+)?", answer))
    said_parts = body_parts(answer)
    said_findings = {t["key"].lower() for t in find_terms(answer) if t["kind"] == "finding"}

    def used(text: str) -> bool:
        words = content_words(text)
        if len(words & said) >= len(words) / 4:
            return True
        if (set(re.findall(r"\d+(?:\.\d+)?", text)) - set("12345")) & said_numbers:
            return True
        parts = body_parts(text) & said_parts
        if parts and {t["key"].lower() for t in find_terms(text) if t["kind"] == "finding"} & said_findings:
            return True
        return bool(parts) and bool(NORMAL_SENTENCE.search(text)) and bool(NORMAL_ANSWER.search(answer))

    return [i for i in evidence if used(by_id[i]["text"])]


def missed_sources(answer: str, evidence: list[str], by_id: dict[str, dict], most: int = 2) -> list[str]:
    """Report sentences the answer clearly repeats but did not cite (MedGemma often leaves out the impression line it
    quotes): at least 60 % of their words are in the answer and every body part they name is in the answer too."""
    answer = report_part(answer)
    said, said_parts = content_words(answer), body_parts(answer)
    shown = {by_id[i]["text"].strip().lower() for i in evidence}
    found = []
    for i, s in by_id.items():
        words, parts = content_words(s["text"]), body_parts(s["text"])
        if i in evidence or s["text"].strip().lower() in shown or len(words) < 4 or not parts or not parts <= said_parts:
            continue
        share = len(words & said) / len(words)
        if share >= 0.6:
            found.append((share, i))
            shown.add(s["text"].strip().lower())
    return [i for _, i in sorted(found, key=lambda x: -x[0])[:most]]


def impression_lines(store: SessionStore, sid: str) -> list[dict]:
    """The radiologist's conclusions as sentences with ids I1, I2... ([] if the report has none)."""
    if not store.file_path(sid, "report_impression.json").exists():
        return []
    imp = store.read_json(sid, "report_impression.json")
    lines = [(sec, ln) for sec, lns in imp.items() for ln in lns]
    return [{"id": f"I{i}", "section": "impression", "text": ln} for i, (sec, ln) in enumerate(lines, 1)]


def viewer_lines(findings: dict | None, organs: dict) -> list[str]:
    """What the viewer shows for each finding, so the model does not claim marks that are not there."""
    out = []
    for it in (findings or {}).get("items", []):
        # with the place: "fibrosis (C1): the whole organ is highlighted" made the model name a wrong organ
        where = ", ".join(organs[k].get("display_name", k) for k in it["organs"][:5] if k in organs)
        ids = ",".join(it["ids"]) + (f"; {where}" if where else "")
        if it.get("label"):
            out.append(f"{it['name']} ({ids}): marked as a spot")
        elif it["kind"] == "focal" and it["organs"]:
            out.append(f"{it['name']} ({ids}): NOT marked; only the whole organ is shown")
        elif it["kind"] == "organ" and it["organs"]:
            out.append(f"{it['name']} ({ids}): the whole organ is highlighted")
    return out


def answer_question(
    engine: Engine, store: SessionStore, sid: str, question: str, selected_region: str | None = None,
    use_impression: bool = True,
) -> dict:
    """selected_region: organ key the user picked in the viewer (e.g. by clicking an organ chip).
    use_impression: give MedGemma the IMPRESSION block next to the FINDINGS (False = findings only, for comparison)."""
    sentences = store.read_json(sid, "report_sentences.json")
    impression = impression_lines(store, sid) if use_impression else []
    organs = store.read_json(sid, "organs.json") if store.file_path(sid, "organs.json").exists() else {}
    findings = store.read_json(sid, "findings.json") if store.file_path(sid, "findings.json").exists() else None
    chat = store.read_json(sid, "chat.json")

    # What "it" means: the thing the last question was about, unless the patient clicked another organ since then.
    last = chat["turns"][-1] if chat["turns"] else {}
    clicked = selected_region in organs and selected_region != chat.get("active_region")
    subject = None if clicked else last.get("subject")
    prompt_q = question
    if ask.follows_up(question):
        if subject:
            prompt_q = f"(About my earlier question \"{subject}\") {question}"
        elif selected_region in organs:
            prompt_q = f"About my {organs[selected_region].get('display_name', selected_region).lower()}: {question}"
            subject = prompt_q
    elif ask.names_topic(question):
        subject = question
    # else: a question without a topic ("what is the most important thing?") keeps the earlier subject for a later "it"

    if CONTEXT_MODE == "full":
        context, not_found_msg, imp_hits = sentences, None, impression
    else:
        context, not_found_msg = retrieve(prompt_q, sentences)
        imp_hits = retrieve(prompt_q, impression)[0] if impression else []  # impression lines about the question
        if not_found_msg and imp_hits:
            context, not_found_msg = [], None  # only the impression speaks about it
    allowed = candidate_organs(context + imp_hits, prompt_q, organs)
    last_q = chat["turns"][-1]["question"] if chat["turns"] else None
    show = show_request(question, organs, last_q, chat.get("active_region") or selected_region)
    shown_fixed = None
    if show and show["pure"]:
        report_concepts = set().union(*(concepts(s["text"]) for s in sentences + impression))
        shown_fixed = show_reply(show, organs, report_concepts)
    recent = [{"question": t["question"], "answer": t["answer"]["answer"]} for t in chat["turns"][-RECENT_TURNS:]]
    banned_first: list[str] = []
    urgent = safety.urgent_reply(question)  # before everything else: never a model answer to an emergency
    fixed = urgent[1] if urgent else shown_fixed or small_talk_reply(question)
    meaning = None if fixed else ask.meaning_question(question, subject)
    meaning_ids: list[str] = []
    if meaning and meaning["fixed"]:
        fixed, meaning_ids = ask.meaning_reply(meaning["terms"], sentences + impression, meaning.get("define", True))
        if any(t["key"].lower() in ask.JUDGEMENT for t in meaning["terms"]) and meaning["presence"]:
            fixed += f" {DEFER_TO_DOCTOR}"
    fixed = fixed or not_found_msg
    if fixed:
        ans, stats = ChatAnswer(answer=fixed, report_evidence=meaning_ids, general_knowledge_used=bool(meaning)), dict(NO_MODEL_STATS)
    else:
        # what an organ is for belongs only in general answers: in report answers it came out as "the report says the uterus is ..."
        definitions = [t["text"] for t in (meaning["terms"] if meaning else [t for t in find_terms(prompt_q) if t["kind"] != "organ"])][:3]
        simpler = last["answer"]["answer"] if last and not meaning and ask.wants_rephrase(question) else None
        if simpler:  # "explain it in simpler words": the plain meanings of the hard words in the last answer
            definitions = [t["text"] for t in find_terms(simpler) if t["kind"] != "organ"][:4] or definitions
        if simpler:  # rewrite the last answer only; its sources and organs stay
            prompt = build_simpler_prompt(simpler, definitions)
        elif meaning:  # general question: without the report in the prompt, the model cannot answer with the patient's findings
            prompt = build_general_prompt(question, subject if subject != question else None, definitions)
        else:
            prompt = build_answer_prompt(prompt_q, context, allowed, viewer_lines(findings, organs), recent, chat.get("summary", ""),
                                         impression, full_report=CONTEXT_MODE == "full", definitions=definitions,
                                         say_simpler=None,
                                         question_parts=ask.question_parts(question),
                                         asks_cause=bool(ask.ASKS_CAUSE.search(question)) and not ask.REPORT_CAUSE.search(" ".join(x["text"] for x in sentences + impression)))
        ans, stats = engine.generate_json(prompt, ChatAnswer)
        # Safety rule 2: one regeneration with the used phrases forbidden; the first attempt is logged.
        report_words = " ".join(x["text"] for x in sentences + impression)
        banned_first = [p for p in find_banned_phrases(ans.answer) if p not in find_banned_phrases(report_words)] if ans else []
        if banned_first:
            ans2, stats2 = engine.generate_json(
                prompt + f"\n\nDo not use these words: {', '.join(banned_first)}.", ChatAnswer)
            if ans2 is not None:
                ans = ans2
                stats = {**stats2, "latency_s": round(stats["latency_s"] + stats2["latency_s"], 2),
                         "attempts": stats["attempts"] + stats2["attempts"]}

        if simpler and ans and same_text(ans.answer, simpler):  # the model copied its last answer: try once more, then fall back to the glossary
            ans2, stats2 = engine.generate_json(prompt + "\n\nYour answer copied your last answer. Write it again with everyday words.", ChatAnswer)
            stats = {**stats, "latency_s": round(stats["latency_s"] + stats2["latency_s"], 2)}
            if ans2 is not None and ans2.answer.strip() and not same_text(ans2.answer, simpler):
                ans = ans2
            elif definitions:  # the checked plain meanings, written by code (each starts with "In general")
                plain = " ".join(re.split(r"(?<=\.)\s+", d)[0] for d in definitions[:3])
                ans = ans.model_copy(update={"answer": f"{simpler} {plain}"})
        if simpler and ans:
            ans = ans.model_copy(update={"report_evidence": last["answer"]["report_evidence"], "organs": last["answer"]["organs"],
                                         "general_knowledge_used": bool(last["answer"].get("general_knowledge_used")) or ans.general_knowledge_used})

    valid = ans is not None and bool(ans.answer.strip())
    if not valid:
        ans = ChatAnswer(answer=FALLBACK_ANSWER, uncertainty_note="model output was not valid JSON twice")
    raw = ans.model_dump()
    # The model sometimes writes the whole line ("A4 (abdomen) A small ...") or an organ's name instead of its key.
    ans = ans.model_copy(update={
        "report_evidence": [m.group(1) if (m := re.match(r"\W*([A-Z]\d+)\b", i)) else i for i in ans.report_evidence],
        "organs": [k for o in ans.organs for k in ([o] if o in organs else [x for h in find_organ_mentions(o) for x in h["organ_keys"] or []] or [o])]})
    by_id = {s["id"]: s for s in context + impression}  # evidence must come from the given sentences
    evidence = list(dict.fromkeys(i for i in ans.report_evidence if i in by_id))
    evidence = ask.without_runaway_citations(question if ask.names_topic(question) else prompt_q, evidence, by_id)
    if len(evidence) > ask.MAX_CITED and NOTHING_IN_REPORT.search(ans.answer):
        evidence = []  # a "does not mention" answer citing dozens of sentences
    evidence = on_topic(question if not ask.follows_up(question) else (subject or question), evidence, by_id)
    guessed: list[str] = []
    asides: list[str] = []
    reassured: list[str] = []
    if not fixed and not meaning:
        report_text = " ".join(x["text"] for x in by_id.values())
        text, guessed = ask.without_guessed_causes(ans.answer, report_text)
        text, asides = ask.without_asides(prompt_q, text)
        text, reassured = ask.without_false_reassurance(text, report_text)
        text = ask.without_contradiction(text)
        place = ask.place_reply(question)
        not_named = ask.not_named_reply(question, sentences + impression, text)
        first = " ".join(x for x in (not_named, place if place and place not in text else None, ask.direct_reply(question, report_text)) if x) if valid else None
        if first:
            text = f"{first} {text}"
        ans = ans.model_copy(update={"answer": text})
    # Last check on every text the patient will see that did not come from fixed texts (safety.py)
    safety_log: list[dict] = []
    if valid and not fixed:
        all_lines = [x["text"] for x in sentences + impression]
        text, safety_log = safety.check_text(ans.answer, all_lines, [by_id[i]["text"] for i in evidence], prompt_q, body_parts, general=bool(meaning))
        if not meaning:
            if safety.ASKS_CANCER.search(question):  # the question asked now, not an earlier one carried along
                text = safety.cancer_answer(prompt_q, text, all_lines, body_parts)
        note, note_log = safety.check_text(ans.uncertainty_note, all_lines, [], prompt_q, body_parts) if ans.uncertainty_note else (None, [])
        ans = ans.model_copy(update={"answer": text, "uncertainty_note": None if note_log else note})
        safety_log += [{**x, "in": "note"} for x in note_log]
    serious = SERIOUS_Q.search(question) or SERIOUS_ANSWER.search(without_negated(ans.answer))
    if serious and valid and not fixed and not (meaning and not ask.PRESENCE.search(question)) and not ALREADY_DEFERS.search(ans.answer):
        ans = ans.model_copy(update={"answer": f"{ans.answer.rstrip()} {DEFER_TO_DOCTOR}"})

    # Where the cited findings are. A question that names a kind of finding counts only findings of that kind.
    imp_ids = [x["id"] for x in impression]
    plan = (findings or {}).get("items", [])
    about = question if ask.names_topic(question) else prompt_q
    cited_items = asked_findings(about, evidence, imp_ids, findings, [k for it in plan for k in it["organs"]]) if evidence else []
    finding_organs = [k for i in cited_items or [] if set(plan[i]["ids"]) & set(evidence) or not set(evidence) - set(imp_ids) for k in plan[i]["organs"]]
    organ_keys = focus_organs(prompt_q, ans.organs, [by_id[i]["text"] for i in evidence], organs, finding_organs,
                              any(t["kind"] == "finding" for t in find_terms(about)))
    action = ui_action(question, organ_keys, organs)
    named = any(h["organ_keys"] for h in find_organ_mentions(prompt_q))
    nothing = not evidence and (not named or NOTHING_IN_REPORT.search(ans.answer))
    is_talk = bool(urgent) or fixed and not meaning and not shown_fixed
    if not_found_msg or is_talk or (meaning and not evidence and not named) or (not meaning and nothing and action["type"] != "not_found"):
        action, organ_keys = {"type": "none"}, []  # nothing to show for this answer: do not move the viewer
    if action["type"] == "not_found":
        organ_keys = []  # nothing is highlighted for an unsegmentable structure
    # "show me X": show X even if the report says nothing about it. If the usual choice already picks part
    # of X ("show me the tumor in the adrenal gland" -> the LEFT one the report names), keep that choice.
    if show and show["keys"] and not urgent and not (organ_keys and set(organ_keys) <= set(show["keys"])):
        organ_keys = show["keys"]
        action = {"type": "focus_organ", "organ_key": organ_keys[0], "organ_keys": organ_keys,
                  "bbox_vox": organs[organ_keys[0]]["bbox_vox"]}

    if action["type"] == "focus_organ":  # the viewer shows only the finding asked about, never another one nearby
        action["finding_items"] = asked_findings(about, evidence, imp_ids, findings, organ_keys)
        if meaning and not evidence:
            action["finding_items"] = []  # "what do lungs do?": the organ, no findings
        items = action["finding_items"] or []
        plan = (findings or {}).get("items") or []
        if (valid and not fixed and SEE.search(question) and items and not any(plan[i].get("label") for i in items if i < len(plan))
                and not WHOLE_SHOWN.search(ans.answer)):  # safety rule 6, added by code when the model leaves it out
            name = organs[organ_keys[0]].get("display_name", organ_keys[0]).replace("_", " ").lower()
            ans = ans.model_copy(update={"answer": f"{ans.answer.rstrip()} The viewer shows your whole {name}; the exact spot is not marked."})

    # The sources the patient sees: only sentences the final answer uses. The viewer above still uses all cited sentences.
    cited = evidence
    if valid and not fixed and not meaning and not simpler:
        cited = supported_by_answer(ans.answer, evidence, by_id)
        cited += missed_sources(ans.answer, cited, by_id)
    prev_region = chat.get("active_region")
    new_region = action.get("organ_key", prev_region)
    turn = {
        "question": question,
        "subject": subject,  # what a later "it" refers to
        "selected_region": selected_region,
        "answer": {**ans.model_dump(), "report_evidence": cited, "organs": organ_keys},
        "model_raw": raw,
        "valid_json": valid,
        "retrieved_ids": [s["id"] for s in context],
        "used_impression": bool(impression),
        "dropped": {
            "report_evidence": [i for i in ans.report_evidence if i not in by_id],
            "unused_sources": [i for i in evidence if i not in cited],
            "added_sources": [i for i in cited if i not in evidence],
            "organs": [k for k in dict.fromkeys(ans.organs) if k not in organ_keys],
        },
        "evidence_quotes": [{"id": i, "text": by_id[i]["text"]} for i in cited],
        "ui_action": action,
        "show_request": show,
        "guessed_causes_removed": guessed,
        "asides_removed": asides,
        "false_reassurance_removed": reassured,
        "safety_removed": safety_log,
        "urgent": urgent[0] if urgent else None,
        "banned_phrases": find_banned_phrases(ans.answer),
        "banned_phrases_first_attempt": banned_first,
        "active_region": new_region,
        "region_changed": new_region != prev_region,
        "stats": stats,
    }
    chat["turns"].append(turn)
    chat["active_region"] = new_region
    store.write_json(sid, "chat.json", chat)
    return turn
