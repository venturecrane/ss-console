"""What code checks in a demand before it is filed: findings it verifies itself, each holding the letter.

Used by the check before a hand-finished demand is filed (document_deliverables/support/result_check.py):

- ``amount_not_admitted``: a dollar amount in the letter that is none of the bills two reads agreed on, their
  total, the amount demanded, or an amount a document the wall kept states; an amount the reads disagreed on
  is never allowed, wherever else it appears.
- ``total_not_codes``: the letter does not state code's total of the admitted bills.
- ``walled_text``: a run of :data:`RUN_WORDS` words from a document behind the privilege wall that no document
  the wall kept also has (the old lane's drafting gate, tasks/demand/gate.py, on held-out text: a document's
  name in it is not content and is taken out first).
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.demand import bills

AMOUNT_NOT_ADMITTED = "amount_not_admitted"
TOTAL_NOT_CODES = "total_not_codes"
WALLED_TEXT = "walled_text"
#: The words of a run from a walled document that may not reach the letter (gate.py's leakage gate).
RUN_WORDS = 8
_WORD = re.compile(r"[a-z0-9']+")
_MONEY = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?")
_STEM = re.compile(r"\.(pdf|docx?|msg|txt|eml|jpe?g|png|tiff?)$", re.I)


def _finding(file: str | None, code: str, say: str) -> dict[str, Any]:
    return {"file": file, "request": None, "code": code, "rule": None, "say": say}


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _runs(words: list[str]) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + RUN_WORDS]) for i in range(len(words) - RUN_WORDS + 1)}


def strip_names(text: str, names: list[str]) -> str:
    """A held-out email's text minus every document NAME in the file before the leakage check reads it: names
    are not content (the rule of tasks/demand/gate.py ``strip_names``, a forward's prefixes dropped)."""
    for name in sorted({_STEM.sub("", n) for n in names if n}, key=len, reverse=True):
        toks = re.findall(r"[A-Za-z0-9]+", name)
        while toks and toks[0].lower() in ("fw", "fwd", "re"):
            toks = toks[1:]
        if len(toks) >= 4:
            text = re.sub(r"\b" + r"\W+".join(map(re.escape, toks)) + r"\b", " ", text, flags=re.I)
    return text


def walled_findings(
    file: str, letter: str, walled: list[str], kept: list[str], names: list[str]
) -> list[dict[str, Any]]:
    """One finding when a run of the letter's words comes from a walled document and from no kept one."""
    mine = _runs(_words(letter))
    hits = set().union(*(mine & _runs(_words(strip_names(w, names))) for w in walled)) if walled else set()
    if hits:
        hits -= set().union(*(_runs(_words(k)) for k in kept)) if kept else set()
    if not hits:
        return []
    shown = " ".join(sorted(hits)[0])
    say = (
        f'The letter has words from a document behind the privilege wall ("{shown}"). Write only from the '
        "documents you were given, in your own words."
    )
    return [_finding(file, WALLED_TEXT, say)]


def amounts(text: str) -> set[int]:
    """Every dollar amount a text states, in cents."""
    return {int(m.group(1).replace(",", "")) * 100 + int(m.group(2) or 0) for m in _MONEY.finditer(text)}


def amount_findings(file: str, letter: str, charges: list[dict[str, Any]], figure: str, kept: list[str],
                    sums: set[int] | frozenset[int] = frozenset()) -> list[dict[str, Any]]:  # fmt: skip
    """The letter's amounts held to code's: admitted bills, their total, the demand, the kept documents' own, and
    ``sums``, the caller's own sums of admitted bills that share one source (a disputed amount stays refused)."""
    codes = {int(r["amount"]) for r in bills.admitted(charges)} | {bills.total(charges)} | amounts(figure)
    allowed = (set().union(*(amounts(k) for k in kept)) if kept else set()) | set(sums)
    # A disputed amount never comes from the file; code's own amounts (admitted, total, the demand) always stand.
    allowed = (allowed - bills.disputed_amounts(charges)) | codes
    stray = sorted(amounts(letter) - allowed)
    out = []
    if stray:
        shown = ", ".join(bills.money(c) for c in stray[:5])
        say = (
            f"The letter states {shown}, which is not an amount the bills table, its total or the file gives. "
            "Take every amount from the bills table you were given or from the document that states it."
        )
        out.append(_finding(file, AMOUNT_NOT_ADMITTED, say))
    if bills.admitted(charges) and bills.money(bills.total(charges)) not in letter:
        say = f"The letter does not state the bills' total as the table gives it: {bills.money(bills.total(charges))}."
        out.append(_finding(file, TOTAL_NOT_CODES, say))
    return out
