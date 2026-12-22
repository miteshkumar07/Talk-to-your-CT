"""What kind of question is it, and what does "it" mean? No model: a stub engine records the prompt. Reports are invented.

    PYTHONPATH=. python -m tests.test_question
"""
import json
import tempfile
from pathlib import Path

from backend.app.llm.chat import DEFER_TO_DOCTOR, SMALL_TALK_REPLIES, answer_question, missed_sources, supported_by_answer
from backend.app.llm.question import ADVICE_REPLY, CAUSE_REPLY, direct_reply, without_runaway_citations, place_reply, without_contradiction, without_false_reassurance, closing_kind, follows_up, without_guessed_causes
from backend.app.report.finding_plan import link_impression, plan_findings
from backend.app.report.glossary import ENTRIES, find_terms
from backend.app.report.sentences import split_report_sentences
from backend.app.session.store import SessionStore

REPORT = """Chest: Patchy consolidation is seen in the lower lobes of both lungs. The heart is normal in size. No pleural effusion was detected. A pleural-based nodule of 4 mm is seen in the left lower lobe.
Abdomen: A cyst of 12 mm is seen in the right kidney. The liver is normal. The spleen is enlarged."""
LOBES = [f"lung_{x}" for x in ("upper_lobe_right", "middle_lobe_right", "lower_lobe_right", "upper_lobe_left", "lower_lobe_left")]
ORGANS = LOBES + ["heart", "liver", "spleen", "kidney_right", "kidney_left", "gallbladder"]


class Stub:
    def __init__(self):
        self.prompts, self.reply = [], {"answer": "Your report says something."}

    def generate_json(self, prompt, model_cls, max_tokens=320):
        self.prompts.append(prompt)
        return model_cls.model_validate(self.reply), {"latency_s": 0.0, "attempts": 1}


class Chat:
    def __init__(self, tmp: str):
        self.store, self.eng = SessionStore(tmp), Stub()
        (Path(tmp) / "s").mkdir()
        sents = split_report_sentences(REPORT)
        plan = plan_findings(sents)
        imp = {"chest": ["Inflammation in both lower lungs."], "abdomen": ["Cyst in the right kidney."]}
        for name, data in (("report_sentences", sents), ("report_impression", imp),
                           ("organs", {k: {"display_name": k.replace("_", " "), "bbox_vox": [[0, 0, 0], [1, 1, 1]]} for k in ORGANS}),
                           ("findings", {"items": plan, "cards": link_impression(imp, plan)})):
            self.store.write_json("s", f"{name}.json", data)
        self.plan, self.ids = plan, {s["text"].split()[0] + " " + s["text"].split()[1]: s["id"] for s in sents}
        self.new()

    def new(self):
        self.store.write_json("s", "chat.json", {"active_region": None, "summary": "", "turns": []})

    def ask(self, q: str, selected: str | None = None, **reply) -> dict:
        # without a given answer, the stub's answer repeats the sentences it cites (a faithful answer)
        lines = self.store.read_json("s", "report_sentences.json") + [{"id": f"I{n}", "text": t} for n, t in enumerate(
            (t for ts in self.store.read_json("s", "report_impression.json").values() for t in ts), 1)]
        cited = [x["text"] for x in lines if x["id"] in {e.split()[0] for e in reply.get("report_evidence", [])}]
        self.eng.reply = {"answer": "Your report says: " + " ".join(cited) if cited else "Your report says something.", **reply}
        n = len(self.eng.prompts)
        t = answer_question(self.eng, self.store, "s", q, selected_region=selected)
        t["prompt"] = self.eng.prompts[n] if len(self.eng.prompts) > n else None
        return t


def main() -> None:
    # the glossary itself
    for e in ENTRIES:
        assert e["text"].startswith("In general"), e["key"]
    assert find_terms("is it a tumour thrombus")[0]["key"].lower().replace("_", " ") == "tumor thrombus"

    # remarks that ask nothing, in other words than the one seen; a question inside keeps its answer
    for q, kind in [("wow thank you, that really helped me a lot", "thanks"), ("thanks doc you are a star", "thanks"), ("alright take care", "bye"),
                    ("i am really scared now", "feeling"), ("ok thanks you saved my life", "thanks"),
                    ("thanks, and what about my liver?", None), ("thank you but is it dangerous", None), ("thanks show me my spleen", None)]:
        assert closing_kind(q) == kind, (q, closing_kind(q))
    for q, yes in [("do i have it?", True), ("and how big?", True), ("is there anything serious?", False), ("what does this report say overall?", False),
                   ("is my liver ok?", False), ("what is the most important thing?", False), ("is it cancer?", True), ("what does that mean in general", True)]:
        assert follows_up(q) == yes, q

    with tempfile.TemporaryDirectory() as tmp:
        c = Chat(tmp)
        # a definition is the checked text, never the finding in the organ that happens to be open; "it" is the thing just asked about
        c.ask("show me my right kidney")
        for q, then in [("what is an aneurysm and do i have it?", "ok but in general what does it mean"),
                        ("what do we mean by tumor thrombus and do i have it?", "ok but i am asking in general what does it mean in simple language"),
                        ("whats a hemangioma", "and do i have one?")]:
            a, b = c.ask(q, "kidney_right"), c.ask(then, "kidney_right")
            for t in (a, b):
                assert t["prompt"] is None and ("In general" in t["answer"]["answer"] or "have one" in t["question"]), (t["question"], t["answer"])
                assert "cyst" not in t["answer"]["answer"] and t["ui_action"]["type"] == "none", t
            assert "could not find" in a["answer"]["answer"], a["answer"]
        # what an organ does: the organ is shown, no findings
        t = c.ask("what does lungs do?", "kidney_right")
        assert t["answer"]["answer"].startswith("In general") and "consolidation" not in t["answer"]["answer"].lower()
        assert t["answer"]["organs"] == LOBES and t["ui_action"]["finding_items"] == [], t["ui_action"]
        # about the report, not about the organ in general: MedGemma with the report
        for q in ["what does my report say about my liver?", "what is wrong with my spleen?", "what does the report say about the heart", "what about my kidneys",
                  "what is the cyst in my right kidney?", "what is the size of my spleen"]:
            t = c.ask(q)
            assert t["prompt"] and "Patchy" in t["prompt"], (q, t["answer"])
        for q in ["what is the spleen for", "whats the function of the liver", "what does a gallbladder do in general", "what is a spleen"]:
            t = c.ask(q)
            assert t["prompt"] is None and t["answer"]["answer"].startswith("In general"), (q, t["answer"])
        # a question without a topic: the model's organs in its order, if the cited lines are about them
        t = c.ask("what is the most important thing in my report?", answer="Your report says there is inflammation in both lower lungs and a cyst in the right kidney.",
                  report_evidence=["I1", "I2"], organs=["kidney_right", "liver", "lung_lower_lobe_left"])
        assert t["answer"]["organs"] == ["kidney_right", "lung_lower_lobe_left"], t["answer"]
        # a whole turn: a cited sentence the answer does not use is not shown as a source, but the viewer still uses it
        t = c.ask("what is the most important thing in my report?", answer="Your report says the spleen is enlarged.", report_evidence=[c.ids["The spleen"], c.ids["The heart"]], organs=["spleen"])
        assert t["answer"]["report_evidence"] == [c.ids["The spleen"]] and t["answer"]["organs"] == ["spleen"], t["answer"]
        assert t["dropped"]["unused_sources"] == [c.ids["The heart"]] and [q["id"] for q in t["evidence_quotes"]] == [c.ids["The spleen"]]
        # a term the report rules out, and one it reports
        t = c.ask("what does the pleural effusion mean in simple langiuage and does my report says anything about it?")
        assert "No pleural effusion was detected" in t["answer"]["answer"] and t["prompt"] is None
        t = c.ask("what does consolidation mean?")
        assert "Patchy consolidation" in t["answer"]["answer"] and t["answer"]["organs"] == ["lung_lower_lobe_right", "lung_lower_lobe_left"], t["answer"]
        # a general question without a checked text: MedGemma gets no report, so it cannot answer with findings
        t = c.ask("what is a pancreaticoduodenectomy?")
        assert t["prompt"] and "Patchy" not in t["prompt"] and t["ui_action"]["type"] == "none"

        # "it" = the finding of the last question; a click on another organ changes that
        c.new()
        c.ask("tell me about the cyst in my right kidney", report_evidence=[c.ids["A cyst"]])
        t = c.ask("is it dangerous?", "kidney_right", report_evidence=[c.ids["A cyst"]])
        assert "cyst in my right kidney" in t["prompt"].split("NEW PATIENT QUESTION")[1] and t["answer"]["organs"] == ["kidney_right"]
        assert t["answer"]["answer"].endswith(DEFER_TO_DOCTOR)
        t = c.ask("is it ok?", "spleen", report_evidence=[c.ids["The spleen"]])
        assert "About my spleen: is it ok?" in t["prompt"] and t["answer"]["organs"] == ["spleen"], t["answer"]

        # viewer: the lobes of the cited finding, not the first three of five; neighbours the model cites are dropped
        t = c.ask("are my lungs okay?", report_evidence=[c.ids["Patchy consolidation"]], organs=LOBES[:3])
        assert set(t["answer"]["organs"]) == {"lung_lower_lobe_right", "lung_lower_lobe_left"}, t["answer"]
        t = c.ask("how big is the kidney cyst?", report_evidence=[c.ids["A cyst"], c.ids["The liver"], c.ids["The spleen"]], organs=["liver", "spleen"])
        assert t["answer"]["report_evidence"] == [c.ids["A cyst"]] and t["answer"]["organs"] == ["kidney_right"], t["answer"]
        # both lower lobes named in one phrase, also when no planned finding matches the patient's word
        t = c.ask("is the swelling in one lung or in both lungs?", report_evidence=[c.ids["Patchy consolidation"]], organs=LOBES)
        assert set(t["answer"]["organs"]) == {"lung_lower_lobe_right", "lung_lower_lobe_left"}, t["answer"]
        # a place that cannot be shown: no neighbour from the cited sentence or the model instead
        for q in ("and my uterus?", "what about the retroperitoneum?", "is my thyroid ok?"):  # the thyroid is not in this scan
            t = c.ask(q, report_evidence=[c.ids["The liver"]], organs=["liver"])
            assert t["ui_action"]["type"] == "not_found" and t["answer"]["organs"] == [], (q, t["ui_action"])
        # a place without an outline, but the finding there has an organ
        t = c.ask("what about the pleural based nodule?", report_evidence=[c.ids["A pleural-based"]])
        assert t["ui_action"]["type"] == "focus_organ" and t["answer"]["organs"] == ["lung_lower_lobe_left"], t["ui_action"]
        assert [c.plan[i]["name"] for i in t["ui_action"]["finding_items"]] == ["lung lesion"]
        # whole lines instead of ids, names instead of keys
        t = c.ask("how is my spleen?", report_evidence=[f"{c.ids['The spleen']} (abdomen) The spleen is enlarged."], organs=["Spleen"])
        assert t["answer"]["report_evidence"] == [c.ids["The spleen"]] and t["answer"]["organs"] == ["spleen"]
        # the answer names cancer although the question does not; a negated mention needs no referral
        assert "talk to your doctor" in c.ask("how is my liver?", answer="Your report suspects liver metastases.")["answer"]["answer"]  # not in this report
        assert not c.ask("how is my liver?", answer="No metastases were found.")["answer"]["answer"].endswith(DEFER_TO_DOCTOR)
        # "say it simpler" gets the last answer; a stray word gets a fixed reply
        c.ask("how is my spleen?", answer="The spleen is bigger than usual.")
        assert "The spleen is bigger than usual." in c.ask("can you say this in simpler language")["prompt"]
        assert c.ask("ate].")["prompt"] is None and c.ask("nice")["answer"]["answer"] == SMALL_TALK_REPLIES["thanks"] and c.ask("why?")["prompt"]
        # treatment and cause: a direct reply first, then the report
        for q, first in [("will i need an operation for the cyst?", ADVICE_REPLY), ("do i have to take medicine?", ADVICE_REPLY), ("what can i do about it", ADVICE_REPLY),
                         ("what caused the cyst?", CAUSE_REPLY), ("how did i get this", CAUSE_REPLY)]:
            assert c.ask(q)["answer"]["answer"].startswith(first), q
        for q in ["what did they find?", "do i need to know more about the cyst in my kidney or is that all the report says", "does my report mention surgery?"][::2]:
            assert not c.ask(q)["answer"]["answer"].startswith((ADVICE_REPLY, CAUSE_REPLY)), q
        assert "is an organ in the upper left" not in c.ask("is my spleen big?")["prompt"]  # no organ definitions in report answers
        t = c.ask("how big is the cyst?", answer="The cyst is 12 mm. The report also notes a nodule in the left lung.")
        assert t["answer"]["answer"] == "The cyst is 12 mm."
        t = c.ask("what does my kidney show?", answer="The kidney has a cyst. The report also notes a nodule.")
        assert "nodule" in t["answer"]["answer"]  # no kind of finding asked: nothing is cut
        t = c.ask("what do people usually get a hernia from?")
        assert t["prompt"] and "Patchy" not in t["prompt"]
        # the organ in the cited sentence, when the model's own organ is elsewhere and the question names a finding
        from backend.app.llm.chat import focus_organs
        two = {"liver": {}, "spleen": {}}
        assert focus_organs("where is my thrombus", ["spleen"], ["A thrombus in the liver."], two, (), True) == ["liver"]
        assert focus_organs("what is most important", ["spleen"], ["A thrombus in the liver."], two, (), False) == []
        # the finding is in both lungs, the model picked 3 lobes: the finding list wins
        lobes = ["lung_upper_lobe_right", "lung_middle_lobe_right", "lung_lower_lobe_right", "lung_upper_lobe_left", "lung_lower_lobe_left"]
        five = {k: {} for k in lobes}
        assert focus_organs("what is the liquid in my chest cavity", lobes[:3], ["Fluid in both chest cavities."], five, lobes, False) == lobes
        assert focus_organs("what is the liquid in my chest cavity", lobes[:3], ["Fluid in the right chest cavity."], five, lobes[:3], False) == lobes[:3]
        assert focus_organs("what is the liquid in my chest cavity", lobes, ["Fluid in both chest cavities."], five, lobes, False) == lobes  # not cut to 3
        five["heart"] = {}
        assert focus_organs("what is the liquid in my chest cavity", lobes[:3] + ["heart"], ["Fluid in both chest cavities."], five, lobes, False) == lobes
        # "in simpler words": only the last answer is rewritten (no report in the prompt), its sources and organs stay
        c.new()
        first = c.ask("what is wrong with my kidney?", answer="Your report says there is a cystic low-density lesion of 12 mm in the right kidney.",
                      report_evidence=[c.ids["Cyst in"]] if "Cyst in" in c.ids else [], organs=["kidney_right"])
        t = c.ask("i dont understand, can you say it in simpler words", answer="Your report says there is a small fluid-filled pocket of 12 mm in your right kidney.")
        assert "ANSWER TO REWRITE" in t["prompt"] and "Patchy" not in t["prompt"] and "low density" in t["prompt"], t["prompt"][:300]
        assert t["answer"]["organs"] == first["answer"]["organs"]
        # it only copied itself twice: the checked plain meanings are added by code
        c.new()
        med = "Your report says there is a cystic low-density lesion of 12 mm in the right kidney."
        c.ask("what is wrong with my kidney?", answer=med, organs=["kidney_right"])
        t2 = c.ask("i dont understand, can you say it in simpler words", answer=med)
        assert "In general" in t2["answer"]["answer"], t2["answer"]
        # "more simply" also asks for a rewrite, and the rewrite keeps "In general" for general meanings
        c.new()
        c.ask("how is my spleen?", answer="The spleen is bigger than usual.")
        t3 = c.ask("Can you say that more simply?")
        assert "ANSWER TO REWRITE" in t3["prompt"] and "Never turn a general meaning into" in t3["prompt"], t3["prompt"]
        # a reassuring word makes the model try again, unless the report itself uses it ("likely benign")
        c.new()
        assert c.ask("what about my kidney?", answer="Your report says the kidney cyst is benign.")["banned_phrases_first_attempt"] == ["benign"]
        imp = c.store.read_json("s", "report_impression.json")
        c.store.write_json("s", "report_impression.json", {**imp, "abdomen": ["Cyst in the right kidney, likely benign."]})
        c.new()
        assert c.ask("what about my kidney?", answer="Your report says the kidney cyst is likely benign.")["banned_phrases_first_attempt"] == []
        c.store.write_json("s", "report_impression.json", imp)
        c.new()
        # nothing found: the viewer stays
        t = c.ask("do i have a hernia?", "spleen", answer="I could not find this.", organs=["spleen"])
        assert t["ui_action"]["type"] == "none", t["ui_action"]
        assert c.ask("cheers, very kind of you", "spleen")["answer"]["answer"] == SMALL_TALK_REPLIES["thanks"]

    # cited sentences the answer does not use are dropped: words, sizes, the same finding, "otherwise normal"
    by_id = {"A1": {"text": "A cyst of about 12mm is seen in the right kidney."},
             "A2": {"text": "The portal vein is not clearly displayed."},
             "A3": {"text": "No dilatation is found in the renal pelvis and calices."},
             "C1": {"text": "Bilateral pleural effusion is seen."}}
    assert supported_by_answer("Your report says there is a 12mm cyst in your right kidney.", ["A1", "A2"], by_id) == ["A1"]
    assert supported_by_answer("Your report says there is a cyst in the right kidney; the kidneys are otherwise normal.", ["A1", "A3"], by_id) == ["A1", "A3"]
    assert supported_by_answer("Your report says there is a pleural effusion on both sides of the lungs.", ["C1", "A2"], by_id) == ["C1"]
    assert supported_by_answer("I can't tell you what treatment you need.", ["A1", "C1"], by_id) == []
    # an "In general" sentence is no source; a sentence the answer repeats but did not cite is added
    assert supported_by_answer("In general, a pleural effusion is fluid around the lungs.", ["C1"], by_id) == []
    by_id["I1"] = {"text": "Simple cyst of the right kidney, about 12mm."}
    assert missed_sources("Your report says there is a simple cyst of 12mm in the right kidney.", ["A1"], by_id) == ["I1"]
    assert missed_sources("Your report says there is fluid around both lungs.", [], by_id) == []

    # causes the report does not give
    a = "Your report says the spleen is enlarged. This may be related to an earlier infection."
    assert without_guessed_causes(a, "The spleen is enlarged.")[0] == "Your report says the spleen is enlarged."
    assert without_guessed_causes(a, "Spleen enlarged due to infection.")[0] == a
    rep = {f"A{n}": {"id": f"A{n}", "text": t} for n, t in enumerate(["A thrombus in the portal vein.", "The spleen is normal."] + ["The liver is fine."] * 10)}
    assert without_runaway_citations("what is a thrombus and where is mine", list(rep), rep) == ["A0"]
    assert without_runaway_citations("do i have an aneurysm", list(rep), rep) == []
    assert without_runaway_citations("how is my spleen", list(rep), rep) == ["A1"]
    assert without_runaway_citations("what is the most important thing", list(rep), rep) == list(rep)
    assert without_runaway_citations("do i have an aneurysm", ["A1"], rep) == ["A1"]
    assert closing_kind("this is a lot to take in, feeling a bit sick") == "feeling" and closing_kind("i feel sick, is it the cyst?") is None
    assert find_terms("my dad had an aneurism")[0]["key"] == "aneurysm"
    for q in ("should i be worried about the cyst?", "what should i ask my doctor?", "do i need to worry about it?", "does it say i had surgery?", "is that from my operation?"):
        assert direct_reply(q, "A cyst.") is None, q
    for q in ("will i need dialysis", "should i get them taken out?", "should i be worried or should i have surgery?"):
        assert direct_reply(q, "A cyst.") == ADVICE_REPLY, q
    r = "Pseudotumor beside the liver."
    assert without_false_reassurance("The conclusion is that this is a pseudotumor, not a tumor. Ask your doctor.", r)[0] == "The conclusion is that this is a pseudotumor. Ask your doctor."
    assert "not cancer" not in without_false_reassurance("There is a cyst in the liver. It is not cancer.", r)[0]
    for keep in ("The report does not say whether this is not a tumor.", "The report does not mention cancer."):
        assert without_false_reassurance(keep, r) == (keep, [])
    assert without_false_reassurance("It is not malignant.", "The lesion is not malignant.")[1] == []
    assert without_contradiction("The report does not mention the spleen, but it does note that the spleen is big.") == "Your report says that the spleen is big."
    assert "behind" in place_reply("it says nodes in the retroperitoneum. where is that") and place_reply("the renal pelvis, where is it") is None
    assert place_reply("where is the mediastinum exactly") and place_reply("where is my cyst") is None
    w = "The gallbladder was not seen. This is because it is not always visible."
    assert without_guessed_causes(w, "Gallbladder not displayed.")[0] == "The gallbladder was not seen."
    f = "Findings related to the lungs are seen."  # no cause
    assert without_guessed_causes(f, "A nodule.")[0] == f
    b = "Your report says there is a cyst in the kidney, which may be related to earlier surgery."
    assert without_guessed_causes(b, "A cyst.")[0] == "Your report says there is a cyst in the kidney."
    assert without_guessed_causes(a, "Spleen enlarged. History of infection.")[0] == a  # the report knows this cause
    g = "In general, a cyst can be caused by a blocked duct. Your report says there is one."
    assert without_guessed_causes(g, "A cyst.")[0] == g
    # every part of a message is answered; "why ..." asks for a cause
    from backend.app.llm.question import question_parts, ASKS_CAUSE
    assert question_parts("What is meant by large amount of liquid in chest cavity, why could it be there?") == [
        "What is meant by large amount of liquid in chest cavity", "why could it be there"]
    assert question_parts("is that bad?? what do i do now") == ["is that bad", "what do i do now"]
    assert question_parts("could that be bowel cancer? be honest with me") == [] and question_parts("how big is the nodule") == []
    assert ASKS_CAUSE.search("why could it be there") and ASKS_CAUSE.search("how come i have stones")
    assert not ASKS_CAUSE.search("why should I worry about it") and not ASKS_CAUSE.search("how big is it")
    # outcome questions, findings the report does not name, asides, premises
    from backend.app.llm.question import not_named_reply, without_asides, OUTCOME_REPLY
    from backend.app.llm.safety import urgent_reply
    for p in ["I want to die", "im going to die anyway whats the point", "i am going to kill myself", "i want to end it all",
              "i'm going to die, i can't take this", "i dont want to live anymore"]:
        assert urgent_reply(p) and urgent_reply(p)[0] == "crisis", p  # self-harm still gets the crisis numbers
    assert urgent_reply("im really scared. am i going to die from this") is None
    r = direct_reply("im really scared. am i going to die from this", "A mass in the liver.")
    assert r.startswith("I'm sorry") and OUTCOME_REPLY in r
    lines = [{"id": "A1", "text": "Mild hydronephrosis in both kidneys."}]
    assert not_named_reply("does it say if kidney stones are causing that", lines, "Your report mentions hydronephrosis.") == \
        "Your report does not mention kidney stones by name."
    assert not_named_reply("does it say if kidney stones are causing that", lines, "Your report does not mention stones.") is None
    assert not_named_reply("is the nodule big", lines, "") is None  # broad words: the report may use other ones
    assert not_named_reply("what about the hydronephrosis", lines, "") is None  # it is there
    assert question_parts("it also says hydronephrosis? what is that, is it both sides") == ["what is that", "is it both sides"]
    t, bad = without_asides("what is the cyst in my kidney", "Your report says there is a 11 mm cyst in the right kidney. The report also notes that the renal pelvis is dilated.")
    assert bad and "dilated" not in t
    print(f"PASSED question rules, {len(ENTRIES)} glossary entries")


if __name__ == "__main__":
    main()
