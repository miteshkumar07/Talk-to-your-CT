"""The code checks exactly as first measured, for the frozen rows of eval/fx_score.py.
The app's checks (backend/app/report/llm_findings.py) were changed later, partly after looking at the test reports."""
from __future__ import annotations

import re

from backend.app.llm.summary import is_normal
from backend.app.report.finding_plan import LUNGS, _side_set, lung_lobes, organs_in
from backend.app.report.measure import sizes_mm
from eval.fx_common import GROUP


def check(ids: list[str], fam: str, organs: list[str], size, text_of: dict) -> dict | None:
    """The code checks: real ids, not only normal sentences, a size that is written, organs that the sentences name."""
    ids = [i for i in ids if i in text_of]
    if not ids or all(is_normal(text_of[i]) for i in ids):
        return None
    text = " ".join(text_of[i] for i in ids)
    if size is not None and not any(abs(size - s) <= 0.5 for s in sizes_mm(text)):
        size = None
    named = set(organs_in(text))
    lungs = set(LUNGS)
    if GROUP.get(fam) in ("fluid",) and fam == "fluid" and (named & lungs or re.search(r"pleura|thorac|chest", text, re.I)):
        sides = _side_set(text)
        organs = [k for k in LUNGS if not sides or k.endswith(tuple(sides))]  # pleural fluid: the whole side, as the app shows it
    elif fam == "pleura":
        sides = _side_set(text)
        organs = [k for k in LUNGS if not sides or k.endswith(tuple(sides))]
    elif set(organs) & lungs:
        lobes = set(lung_lobes(text)) if re.search(r"lung|lobe|pulmon", text, re.I) else set(organs) & lungs
        organs = [k for k in LUNGS if k in lobes] + [k for k in organs if k not in lungs and k in named]
    else:
        kept = [k for k in organs if k in named]
        organs = kept or ([] if not named else [k for k in named if k not in lungs] if fam not in ("lymph nodes",) else [])
    if fam == "lymph nodes":
        organs = []
    return {"ids": ids, "family": fam, "organs": organs, "size_mm": size}

