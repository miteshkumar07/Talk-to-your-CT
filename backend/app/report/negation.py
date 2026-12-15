"""Remove what a report sentence says is NOT there, so only real findings are left. Shared by summary, chat and plan.

Two word orders, both common in real reports:
  negation first:  "No pleural effusion.", "without thickening"
  negation last:   "Pleural effusion was not detected."  (the finding stands BEFORE the negation)
When unsure the words stay: a false finding is better than a hidden one.

    PYTHONPATH=. python -m backend.app.report.negation "Pleural effusion was not detected."
"""

from __future__ import annotations

import re
import sys

SEEN = r"(?:detected|observed|seen|found|identified|present|noted|noticed|visuali[sz]ed|encountered|evident)"
# "no ..." up to the next comma, semicolon, period or "but/except"
NEGATED_CLAUSE = re.compile(r"\b(no|not|without|none|(?:clear|free) of|negative for)\b[^,;.]*?(?=,|;|\.|\bbut\b|\bexcept\b|$)", re.I)
# "No mass, nodule or infiltration was detected": one list, one negation. A new statement after the comma starts with
# an article, a number, "there" or a describing word ("No abnormality, small calcifications are seen"), and stops this.
NEW_STATEMENT = (r",\s*(?:and\b|(?:an?|the|there|this|these|multiple|several|some|few|many|small|tiny|large|mild|slight\w*|minimal|local\w*|patchy"
                 r"|focal|scattered|punctate|spot\w*|strip\w*|linear|round\w*|high|low|old|new|left|right|both|bilateral|\d+)\b)")
NO_LIST = re.compile(rf"\bno\b(?:(?!\b(?:is|are|was|were|has|have|but|except|while|however)\b|{NEW_STATEMENT})[^.;])*"
                     rf"\b(?:is|are|was|were)\s+(?:\w+ly\s+)?{SEEN}\b(?:(?!\bbut\b|\bexcept\b|\bwith\b)[^,;.])*", re.I)
# The same list without a verb: "No focal consolidation, effusion, or pneumothorax.", "The lungs are clear of ..."
BARE_LIST = re.compile(rf"\b(?:no|without|(?:clear|free) of|negative for)\b(?:(?!\b(?:is|are|was|were|has|have|but|except|while|however)\b|{NEW_STATEMENT})[^.;])*"
                       rf"\bor\b(?:(?!\b(?:is|are|was|were|has|have|but|except|while|however|with)\b|{NEW_STATEMENT})[^.;])*(?=[.;]|$)", re.I)
# "No effusion, pneumothorax, consolidation": short items, no verb, no place, no "or"
COMMA_LIST = re.compile(rf"\bno\s+(?:[\w-]+ ?){{1,4}}(?:(?!{NEW_STATEMENT}),\s*(?:(?!\b(?:in|at|on|of|with|is|are|was|were|has|have|but|except|seen|visible)\b)[\w-]+ ?){{1,3}})+(?=[.;]|$)", re.I)
# "No significant difference was detected in the small nodule ...": the nodule IS there, only unchanged.
UNCHANGED = re.compile(r"\bno (?:(?:significant|obvious|relevant|interval|notable) )*(?:differences?|changes?|progression|growth) (?:(?:was|were|is|are|has been|have been) )?"
                       r"(?:(?:detected|observed|seen|found|noted) )?(?:in|of|regarding) ", re.I)
# What was there and is gone: "the effusion has resolved", "the nodule is no longer seen". "Not / partly resolved" does not count.
GONE = re.compile(r"\b(?:(?:has|have|had)\s+(?:(?:now|since|completely|fully|almost completely)\s+)*(?:resolved|disappeared|vanished|cleared(?: up)?)"
                  r"|(?:is|are|was|were)\s+(?:(?:now|completely|fully)\s+)*(?:resolved|absent|no longer\s+(?:\w+ly\s+)?(?:seen|visible|present|detected|detectable|identified|observed|found)))\b", re.I)
FREE = re.compile(r"\bfree from\b[^,;.]*|\bneither\b[^;.]*?\bnor\b[^,;.]*", re.I)
# "cannot be excluded" is a doubt, not an absence
DOUBT = re.compile(r"\b(?:(?:can|could)\s?not\s+(?:be\s+)?|(?:is|are|was|were)\s+not\s+|not possible to\s+)(?:\w+ly\s+)?"
                   r"(?:excluded?|ruled?\s+out|distinguish(?:ed)?|differentiated?)\b", re.I)
NOT_SEEN = re.compile(rf"\b(?:is|are|was|were|has been|have been|could|can)\s+not\s+(?:be\s+)?(?:\w+ly\s+)?{SEEN}\b(?P<where>(?:(?!\b(?:but|except|and|while|with)\b)[^,;.])*)", re.I)
VERB = re.compile(r"\b(?:is|are|was|were|has|have|shows?|showed|revealed|demonstrates?)\b", re.I)
# "was not seen on the previous scan" = the finding is NEW
COMPARED = re.compile(r"\b(?:previous|prior|earlier|old|last|before|comparison)\b", re.I)
HEDGE = re.compile(r"\b(?:as far as|as much as)\s+(?:it\s+)?(?:can|could)\s+be\s+\w+[^:;,.]*[:;,]?", re.I)


def _statement_start(before: str) -> int:
    """Where the statement that ends in "... was not seen" begins: after the last . or ; or 'but', or after the
    separator that follows an earlier verb ("A nodule is seen on the right, | effusion was not detected")."""
    start = max([0] + [m.end() for m in re.finditer(r"[.;]\s|\b(?:but|while|whereas|however|although)\b", before)])
    verbs = [m.end() for m in VERB.finditer(before, start)]
    if not verbs:
        return start
    tail = before[verbs[-1]:]
    seps = list(re.finditer(r",\s*(?:and\s)?", tail)) or list(re.finditer(r"\band\b", tail))
    return verbs[-1] + seps[-1].end() if seps else len(before)


def without_gone(text: str) -> str:
    """The sentence without findings that are gone ("which has resolved" cuts the finding before it, too)."""
    if GONE.search(text):
        text = re.sub(r",\s*(?:which|that)\b[^,.;]*,(?=\s*(?:has|have|had|is|are|was|were)\b)", " ", text)  # "the effusion, which was seen before, has disappeared"
    while m := GONE.search(text):
        before = text[: m.start()]
        which = re.search(r",?\s*\b(?:which|that)\s*$", before)
        text = text[: _statement_start(before[: which.start()] if which else before)] + " " + text[m.end():]
    return FREE.sub(" ", text)


def without_negated(text: str) -> str:
    """The sentence without its negated parts."""
    text = DOUBT.sub(" excluded ", HEDGE.sub(" ; ", text))
    while True:
        m = next((m for m in NOT_SEEN.finditer(text) if not COMPARED.search(m["where"])), None)
        if m is None:
            break
        text = text[: _statement_start(text[: m.start()])] + " " + text[m.end():]
    if NOT_SEEN.search(text):  # only "not seen before" is left: it is a new finding, keep every word
        return NOT_SEEN.sub(" ", text)
    return NEGATED_CLAUSE.sub(" ", COMMA_LIST.sub(" ", BARE_LIST.sub(" ", NO_LIST.sub(" ", text))))


if __name__ == "__main__":
    print(repr(without_negated(" ".join(sys.argv[1:]) or "Pleural effusion was not detected.")))
