"""Finding extraction: the three methods compared. Rules = the app's code; MedGemma = one prompt; checks = code on MedGemma's answer.

    PYTHONPATH=. python -m eval.fx_methods tune whole      # run MedGemma, answers cached in data/processed/fx/raw_<set>_<mode>.jsonl
Modes: whole (one call), sections (chest, abdomen, pelvis, impression: one call each), groups (no headings, ~6 sentences per call).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time

from backend.app.report.finding_plan import impression_only, plan_findings
from backend.app.report.llm_findings import FAMILIES, PROMPT_HASH, parse, place_keys, prompt
from eval.fx_frozen import check  # the checks as measured; the app has changed ones
from eval.fx_common import FX, reports

def chunks(rep: dict, mode: str) -> list[list[dict]]:
    sents = rep["sentences"] + rep["impression"]
    if mode == "whole":
        return [sents]
    if mode == "sections":
        by: dict[str, list[dict]] = {}
        for s in sents:
            by.setdefault(s["id"][0], []).append(s)
        return list(by.values())
    # groups: as if the report had no headings: plain ids S1.., about 6 sentences per call
    plain = [{**s, "id": f"S{i}", "orig": s["id"]} for i, s in enumerate(sents, 1)]
    n = max(1, round(len(plain) / 6))
    size = -(-len(plain) // n)
    return [plain[i:i + size] for i in range(0, len(plain), size)]


def run(which: str, mode: str, ids: list[str] | None = None) -> None:
    from backend.app.llm.engine import get_engine

    out = FX / f"raw_{which}_{mode}_{PROMPT_HASH}.jsonl"
    done = {json.loads(l)["sid"] for l in out.read_text().splitlines()} if out.exists() else set()
    engine = get_engine()
    for sid, rep in reports(which).items():
        if sid in done or ids and sid not in ids:
            continue
        calls, t0 = [], time.perf_counter()
        for part in chunks(rep, mode):
            text, stats = engine.generate(prompt(part), max_tokens=900, prefill="[\n")
            items = parse(text)
            back = {s["id"]: s.get("orig", s["id"]) for s in part}
            for it in items or []:
                it["ids"] = [back.get(str(i), str(i)) for i in (it.get("ids") or [])]
            calls.append({"raw": text, "items": items, "stats": stats})
        rec = {"sid": sid, "mode": mode, "prompt": PROMPT_HASH, "seconds": round(time.perf_counter() - t0, 1), "calls": calls}
        with out.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        print(sid, rec["seconds"], "s", sum(len(c["items"] or []) for c in calls), "items", sum(c["items"] is None for c in calls), "failed", flush=True)


# ------------------------------------------------------------------ turning answers into items

def raw_rules(rep: dict) -> list[dict]:
    plan = plan_findings(rep["sentences"])
    return plan + impression_only({"impression": [s["text"] for s in rep["impression"]]}, plan)


def rules(rep: dict) -> list[dict]:
    plan = raw_rules(rep)
    return [{"ids": p["ids"], "family": p["name"], "organs": p["organs"], "size_mm": p["size_mm"]} for p in plan]


def medgemma(rec: dict, checked: bool, rep: dict) -> list[dict]:
    text_of = {s["id"]: s["text"] for s in rep["sentences"] + rep["impression"]}
    out = []
    for call in rec["calls"]:
        for it in call["items"] or []:
            fam = it.get("finding") if it.get("finding") in FAMILIES else "other"
            places = it.get("places") or []
            places = [places] if isinstance(places, str) else places
            organs = list(dict.fromkeys(k for p in places for k in place_keys(str(p))))
            size = it.get("size_mm") if isinstance(it.get("size_mm"), (int, float)) else None
            ids = [i for i in it.get("ids") or [] if isinstance(i, str)]
            if checked:
                item = check(ids, fam, organs, size, text_of)
                if item:
                    out.append(item)
            else:
                out.append({"ids": ids, "family": fam, "organs": organs, "size_mm": size})
    return out




if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], sys.argv[3:] or None)
