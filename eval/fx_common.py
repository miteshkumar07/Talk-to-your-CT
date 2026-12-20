"""Finding extraction comparison: shared parts. Reports, sentence ids, scoring pairs.

The 40 test and 15 tuning reports are in data/processed/fx/split.json (seed 20261220; reports already read in this project excluded).
"""
from __future__ import annotations

import json
from pathlib import Path

from backend.app.report.sentences import split_report_sentences

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "data" / "processed" / "fx"
AMOS = ROOT / "data" / "raw" / "AMOS-MM" / "report_generation_train_val.json"

# family -> group used for scoring; text-only families have no organ and are counted apart
from backend.app.report.llm_findings import GROUP  # noqa: E402  (one list for the app and the comparison)
FAMILIES = list(GROUP)


def reports(which: str) -> dict[str, dict]:
    """{id: {"sentences": [...findings sentences with ids...], "impression": [{"id": "I1", "text": ...}], "sections": {...}}}"""
    ids = json.loads((FX / "split.json").read_text())[which]
    data = json.loads(AMOS.read_text())
    out = {}
    for e in data["training"] + data["validation"]:
        sid = Path(e["image"]).name.replace(".nii.gz", "")
        if sid not in ids:
            continue
        r = e["labels"]["report"]
        f = {k: str(v).strip() for k, v in r["findings"].items() if str(v or "").strip()}
        sents = split_report_sentences("\n\n".join(f"{k.upper()}:\n{v}" for k, v in f.items()))
        imp = r.get("impression") or {}
        lines = [x for v in (imp.values() if isinstance(imp, dict) else [imp]) for x in (v if isinstance(v, list) else [v]) if str(x).strip()]
        out[sid] = {"sentences": sents, "impression": [{"id": f"I{i}", "section": "impression", "text": str(t).strip()} for i, t in enumerate(lines, 1)], "sections": f}
    return {k: out[k] for k in ids}


def pairs(items: list[dict]) -> set[tuple[str, str]]:
    """(organ key, group) for every item with organs: the unit of scoring, so merging or splitting items does not matter."""
    return {(o, GROUP.get(it["family"], "organ change")) for it in items for o in it.get("organs") or []}
