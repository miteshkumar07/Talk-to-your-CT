"""Score the methods against the reference answers (data/processed/fx/gold.json). No model is loaded.

    PYTHONPATH=. python -m eval.fx_score            # all methods with cached answers
"""
from __future__ import annotations

import json
import sys
from collections import Counter

from eval.fx_common import FX, GROUP, reports
from eval.fx_methods import PROMPT_HASH, medgemma, raw_rules, rules

MIRROR = lambda k: k.replace("right", "§").replace("left", "right").replace("§", "left")


def slots(gold: list[dict]) -> dict[str, set[str]]:
    """organ -> accepted groups (several reference items in one organ give several slots)."""
    out: list[tuple[str, frozenset]] = []
    for g in gold:
        groups = frozenset(GROUP[f] for f in [g["family"], *g["alt"]])
        out += [(o, groups) for o in g["organs"]]
    return list(dict.fromkeys(out))


def score(pred_items: list[dict], gold: list[dict], with_finding: set[str]) -> Counter:
    c = Counter()
    want = slots(gold)
    pred = {}
    for it in pred_items:
        for o in it["organs"]:
            pred.setdefault((o, GROUP.get(it["family"], "organ change")), it)
    hit_slots = {s for s in want if any(o == s[0] and g in s[1] for o, g in pred)}
    c["gold"] += len(want)
    c["found"] += len(hit_slots)
    c["pred"] += len(pred)
    for (o, g), it in pred.items():
        if any(o == s[0] and g in s[1] for s in want):
            c["right"] += 1
            sz = [x["size_mm"] for x in gold if o in x["organs"] and g in {GROUP[f] for f in [x["family"], *x["alt"]]} and x["size_mm"]]
            if it["size_mm"] is not None:
                c["sizes"] += 1
                c["size_wrong"] += not any(abs(it["size_mm"] - s) <= 1 for s in sz)
        elif any(MIRROR(o) == s[0] and g in s[1] for s in want) and MIRROR(o) != o:
            c["wrong_side"] += 1
        elif it["ids"] and not set(it["ids"]) & with_finding:
            c["from_empty_sentence"] += 1  # normal, negated or made up
    return c


def main(which: str = "test") -> None:
    gold = json.loads((FX / "gold.json").read_text()) if which == "test" else None
    reps = reports(which)
    methods = {"rules": {sid: rules(r) for sid, r in reps.items()}}
    secs: dict[str, list[float]] = {}
    peaks: dict[str, float] = {}
    for mode in ("whole", "sections", "groups"):
        f = FX / f"raw_{which}_{mode}_{PROMPT_HASH}.jsonl"
        if not f.exists():
            continue
        recs = {r["sid"]: r for r in map(json.loads, f.read_text().splitlines())}
        for checked in (False, True):
            name = f"medgemma {mode}" + (" + checks" if checked else "")
            methods[name] = {sid: medgemma(recs[sid], checked, reps[sid]) for sid in recs}
            secs[name] = [recs[s]["seconds"] for s in recs]
            peaks[name] = max(c["stats"]["mlx_peak_gb"] for r in recs.values() for c in r["calls"])
            methods[name]["_failed"] = sum(c["items"] is None for r in recs.values() for c in r["calls"])
        if mode == "whole":  # what the app does: MedGemma's list after the code checks, in plan form; the rules add calcifications
            from backend.app.report.llm_findings import to_plan
            methods["app now (changed after seeing the test set)"] = {sid: [{"ids": p["ids"], "family": p["name"], "organs": p["organs"], "size_mm": p["size_mm"]}
                                                     for p in to_plan(sum((c["items"] or [] for c in recs[sid]["calls"]), []), reps[sid]["sentences"],
                                                                      {"impression": [x["text"] for x in reps[sid]["impression"]]}, raw_rules(reps[sid]))]
                                               for sid in recs}
            secs["app now (changed after seeing the test set)"] = secs["medgemma whole + checks"]
    if gold is None:
        json.dump(methods, open(FX / f"pred_{which}.json", "w"), indent=1)
        print("saved", list(methods))
        return
    rows = []
    for name, preds in methods.items():
        failed = preds.pop("_failed", 0)
        sids = [s for s in preds if s in gold]
        c = Counter()
        for sid in sids:
            with_finding = {i for g in gold[sid] for i in g["ids"]}
            c += score(preds[sid], gold[sid], with_finding)
        rec, prec = c["found"] / max(c["gold"], 1), c["right"] / max(c["pred"], 1)
        f1 = 2 * rec * prec / max(rec + prec, 1e-9)
        s = secs.get(name, [0])
        rows.append((name, len(sids), f1, rec, prec, c["from_empty_sentence"], c["wrong_side"], f"{c['size_wrong']}/{c['sizes']}", failed, sum(s) / len(s), peaks.get(name, 0)))
    print(f"{'method':32s} {'n':>3s} {'F1':>5s} {'recall':>6s} {'prec':>5s} {'empty':>5s} {'side':>4s} {'size bad':>8s} {'fail':>4s} {'s/rep':>5s} {'GB':>4s}")
    for r in rows:
        print(f"{r[0]:32s} {r[1]:3d} {r[2]:5.2f} {r[3]:6.2f} {r[4]:5.2f} {r[5]:5d} {r[6]:4d} {r[7]:>8s} {r[8]:4d} {r[9]:5.1f} {r[10]:4.1f}")
    json.dump({"prompt": PROMPT_HASH, "rows": rows}, open(FX / "score.json", "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:])
