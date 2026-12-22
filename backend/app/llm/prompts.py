"""Answer prompt for MedGemma. The safety rules come word for word from safety_rules.txt."""

from __future__ import annotations

import re
from pathlib import Path

SAFETY_RULES = Path(__file__).with_name("safety_rules.txt")

# Rule 2 of safety_rules.txt, checked after generation.
BANNED_PHRASES = [
    "harmless", "nothing to worry about", "no need to worry", "don't worry", "do not worry",
    "almost always benign", "benign", "definitely", "certainly", "cancer-free", "not cancer",
    "nothing serious", "completely normal",
]


# Answer steps, each aimed at a common error:
# missed findings, off-topic organs, bladder/gallbladder mix-up, "size normal" when only the shape was,
# a false "the report does not mention", no number for "how many", guessed explanations.
HOW_TO_ANSWER = """\
1. Find EVERY sentence about the body part asked, in any section and in other words: "chest cavity" or "pleural" means around the lungs; the pelvis is part of the belly; ducts, vessels and lymph nodes next to an organ belong to it.
2. Say the abnormal findings first, with their sizes, then what is normal. Do not leave out a finding about the asked body part.
3. Talk only about the body part asked. Do not add other organs.
4. Read organ names exactly: the bladder is not the gallbladder, the adrenal gland is not the kidney.
5. Repeat only what a sentence says. If it says the shape is normal, do not add that the size is normal. Do not guess causes or explain why something looks the way it does.
6. A sentence saying something is normal or not enlarged IS a mention: report it. Say "The report does not mention ..." only when no sentence is about it.
7. If asked "how many", do not count: use the report's own words ("multiple", "a few", "two") and give every size the report gives."""

# Steps for the full-report mode used by the app (chat.CONTEXT_MODE = "full").
# HOW_TO_ANSWER is for the "match" mode (only matching sentences).
# The model sees the whole report, so it must first pick the right sentences and then stay on them.
FULL_REPORT_STEPS = """\
You get the WHOLE report. Most of it is about other body parts. Work in two steps.
Step 1, pick: find EVERY sentence about the body part asked, in any section and in other words: "chest cavity" or "pleural" means around the lungs; the pelvis is part of the belly; ducts, vessels and lymph nodes next to an organ belong to it. Read organ names exactly: the bladder is not the gallbladder, the adrenal gland is not the kidney. Put exactly these ids in "report_evidence".
Step 2, answer from those sentences only:
- Say the abnormal findings first, with their sizes, then what is normal. Leave nothing out.
- Do not mention any other organ or finding, even a serious one, unless the question asks for everything.
- Repeat only what a sentence says. If it says the shape is normal, do not add that the size is normal. Do not guess causes.
- If asked what a word means, explain the word first in one sentence that starts with "In general", then say what the report says about it.
- A sentence saying something is normal or not enlarged IS a mention: report it.
- If no sentence is about the body part, answer only: "I could not find anything about your <body part> in this report." and leave "report_evidence" empty.
- If asked "how many", do not count: use the report's own words ("multiple", "a few", "two") and give every size the report gives.
- If the question names no body part (for example "what is the most important thing?"), use the IMPRESSION first, if there is one."""


def load_safety_rules() -> str:
    rules = SAFETY_RULES.read_text(encoding="utf-8").strip()
    if not rules:
        raise RuntimeError(f"{SAFETY_RULES} is empty; refusing to build a prompt without rules")
    return rules


def find_banned_phrases(text: str) -> list[str]:
    low = text.lower()
    return [p for p in BANNED_PHRASES if re.search(rf"\b{re.escape(p)}\b", low)]


def build_answer_prompt(
    question: str,
    sentences: list[dict],
    allowed_organs: dict[str, str],
    viewer: list[str] | None = None,
    recent_turns: list[dict] | None = None,
    summary: str = "",
    impression: list[dict] | None = None,
    full_report: bool = False,
    definitions: list[str] | None = None,
    say_simpler: str | None = None,
    question_parts: list[str] | None = None,
    asks_cause: bool = False,
) -> str:
    """allowed_organs: organ_key -> display name (only organs present in this scan).
    impression: the radiologist's conclusions as [{id: I1.., text}] (None = findings only).
    viewer: one line per finding saying what the viewer shows (spot marked / organ only).
    full_report: the sentences are the whole report (experiment): use FULL_REPORT_STEPS instead of HOW_TO_ANSWER."""
    report = "\n".join(f"[{s['id']}] ({s['section']}) {s['text']}" for s in sentences)
    organs = "\n".join(f"- {k} ({v})" for k, v in allowed_organs.items()) or "- (none)"
    parts = [
        "You help a patient understand their own CT report. You are not their doctor.",
        "RULES:\n" + load_safety_rules(),
    ]
    if impression:
        parts.append("IMPRESSION (the radiologist's conclusions, in their order; id, text):\n"
                     + "\n".join(f"[{s['id']}] {s['text']}" for s in impression))
        parts.append("FINDINGS (details: place and size; id, section, text):\n" + report)
    else:
        parts.append("REPORT SENTENCES (id, section, text):\n" + report)
    if viewer:
        parts.append("VIEWER (what the patient sees in the scan):\n" + "\n".join(f"- {v}" for v in viewer))
    if definitions:
        parts.append("CHECKED DEFINITIONS (general knowledge, NOT from this report: never write \"your report says\" about them. If you explain one of these words, use this meaning and start with \"In general\"):\n"
                     + "\n".join(f"- {d}" for d in definitions))
    parts.append("ALLOWED ORGAN KEYS (organs segmented in this scan):\n" + organs)
    if summary:
        parts.append("CONVERSATION SUMMARY:\n" + summary)
    if recent_turns:
        # Questions only: with earlier answers in the prompt, the 4B model copied them into new answers.
        hist = "\n".join(f"- {t['question']}" for t in recent_turns)
        parts.append("EARLIER PATIENT QUESTIONS (context only):\n" + hist)
    if say_simpler:  # the only case where an earlier answer is in the prompt: the patient did not understand it
        parts.append("YOUR LAST ANSWER (the patient wants it in simpler words: say the same facts again with short everyday words, add nothing):\n" + say_simpler)
    parts.append("HOW TO ANSWER:\n" + (FULL_REPORT_STEPS if full_report else HOW_TO_ANSWER))
    extra = ""
    if question_parts:  # "what is X, and why could it be there?": the model answered only the first part
        extra += "\nThis message asks " + str(len(question_parts)) + " things. Answer each one, in this order:\n" + "\n".join(
            f"{i}. {p}" for i, p in enumerate(question_parts, 1)) + "\n"
    if asks_cause:  # the code already says that the report gives no cause; general background only
        extra += ("\nOne part asks why it is there or what causes it. Add one sentence that starts with \"In general,\" and names common "
                  "causes of this finding. Do not say which cause applies to this patient.\n")
    parts.append(
        f"NEW PATIENT QUESTION (answer this question only):\n{question}\n{extra}\n"
        "Reply with ONLY one JSON object, no other text, with exactly these keys:\n"
        '{"answer": "2-4 plain-language sentences: the direct answer first, then the details", '
        '"report_evidence": ["ids of the sentences that support the answer"], '
        '"organs": ["at most 3 allowed organ keys the question is about, or empty"], '
        '"general_knowledge_used": true or false, "needs_image": false, '
        '"uncertainty_note": null or "short note"}'
    )
    return "\n\n".join(parts)


def build_simpler_prompt(last_answer: str, definitions: list[str]) -> str:
    """"Can you say it in simpler words?": only the last answer and the plain meanings of its hard words, no report. With the whole
    report in the prompt the 4B model repeated its answer word for word; rewriting one text is an easier task."""
    parts = ["You rewrite an answer for a patient who did not understand it. You are not their doctor.",
             "RULES:\n- Say the same facts again in short everyday words, as if to a friend with no medical knowledge.\n"
             "- Replace every medical word with its plain meaning (use CHECKED DEFINITIONS when there is one).\n"
             "- Do not copy the sentences. Add no new findings, sizes or causes. Keep words like \"may\", \"possible\" or \"suspected\".\n"
             "- Keep every size exactly as written (\"6mm by 10mm\" stays \"6mm by 10mm\").\n"
             "- Keep where each fact comes from: what the answer says the report says still starts with \"Your report says\"; "
             "general meanings still start with \"In general\". Never turn a general meaning into \"Your report says\". 2 to 4 short sentences.\n"
             "- No treatment advice, no prognosis. Do not add reassuring words such as harmless, definitely or certainly; "
             "keep the report's own wording, also a word like \"benign\" when the report uses it."]
    if definitions:
        parts.append("CHECKED DEFINITIONS (general meanings):\n" + "\n".join(f"- {d}" for d in definitions))
    parts.append("ANSWER TO REWRITE:\n" + last_answer)
    parts.append('Reply with ONLY one JSON object, no other text:\n{"answer": "the rewritten answer", "report_evidence": [], "organs": [], '
                 '"general_knowledge_used": true or false, "needs_image": false, "uncertainty_note": null}')
    return "\n\n".join(parts)


def build_general_prompt(question: str, earlier: str | None, definitions: list[str]) -> str:
    """A general question ("what does a spleen do?"): no report in the prompt, so the answer cannot mix in this patient's findings."""
    parts = ["You explain medical words and how the body works to a patient, in plain language. You are not their doctor.",
             "RULES:\n- Start with \"In general\".\n- Answer in 1 to 3 short sentences.\n- Say nothing about this patient, their scan or their report.\n"
             "- No treatment or medication advice, no prognosis. Never say harmless, benign, definitely or certainly.\n"
             "- If you are not sure what the word means, say so and that the doctor can explain it."]
    if definitions:
        parts.append("CHECKED DEFINITIONS (use this meaning):\n" + "\n".join(f"- {d}" for d in definitions))
    if earlier:
        parts.append(f"EARLIER QUESTION (what \"it\" refers to):\n{earlier}")
    parts.append(f"QUESTION:\n{question}\n\nReply with ONLY one JSON object, no other text:\n"
                 '{"answer": "your answer", "report_evidence": [], "organs": [], "general_knowledge_used": true, '
                 '"needs_image": false, "uncertainty_note": null or "short note"}')
    return "\n\n".join(parts)
