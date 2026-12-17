"""What code checks in a demand before it is filed: findings it verifies itself, each holding the letter.

Each is sent back to the drafter once with a plain "say" (the shared document job's one revision on code's
own findings, documents/job.py); what that revision still holds keeps the demand from being filed, and the
job stops on the finding's own code (each declared in the kind's kind.toml):

- ``token_not_placed``: a field's token the drafter never wrote, so code could not write the field.
- ``token_left``: a token still in the visible text after code wrote the fields (one cut across runs).
- ``amount_not_admitted``: a dollar amount in the letter that is none of the bills two reads agreed on, their
  total, the amount demanded, or an amount a document the wall kept states; an amount the reads disagreed on
  is never allowed, wherever else it appears.
- ``total_not_codes``: the letter does not state code's total of the admitted bills.
- ``walled_text``: a run of :data:`RUN_WORDS` words from a document behind the privilege wall that no document
  the wall kept also has (the old lane's drafting gate, jobs/demand/gate.py, on held-out text: a document's
  name in it is not content and is taken out first).
- ``system_word_in_paper``: Word markup, a placeholder, a reference file's tag or this system's own word as
  the letter's text.
- ``deliverable_missing``: a deliverable the request asked for is not among the documents under the name
  code gave it.
- ``gap_contradicts_bills``: the gap audit says a provider has no records while the letter's bills table
  carries a bill of it.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.demand import bills, fill, gap
from packs.law_ca.documents import propounded

TOKEN_NOT_PLACED = "token_not_placed"
TOKEN_LEFT = "token_left"
AMOUNT_NOT_ADMITTED = "amount_not_admitted"
TOTAL_NOT_CODES = "total_not_codes"
WALLED_TEXT = "walled_text"
SYSTEM_WORD = "system_word_in_paper"
DELIVERABLE_MISSING = "deliverable_missing"
GAP_CONTRADICTS_BILLS = "gap_contradicts_bills"
HOLD = (
    TOKEN_NOT_PLACED, TOKEN_LEFT, AMOUNT_NOT_ADMITTED, TOTAL_NOT_CODES, WALLED_TEXT, SYSTEM_WORD,
    DELIVERABLE_MISSING, GAP_CONTRADICTS_BILLS,
)  # fmt: skip
#: The words of a run from a walled document that may not reach the letter (gate.py's leakage gate).
RUN_WORDS = 8
_WORD = re.compile(r"[a-z0-9']+")
_MONEY = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?")
_STEM = re.compile(r"\.(pdf|docx?|msg|txt|eml|jpe?g|png|tiff?)$", re.I)
#: A reference file's tag, and this system's own words for its inputs, which the firm never uses.
_SYSTEM = re.compile(
    r"PROTO:|\b(?:the|this|its) (?:record )?digest\b|\bpreflight\b|\b(?:bills|result|layout|check|matter)\.json\b"
    r"|\bwork runner\b|\binputs folder\b|\bout folder\b",
    re.I,
)


def _finding(file: str | None, code: str, say: str) -> dict[str, Any]:
    return {"file": file, "request": None, "code": code, "rule": None, "say": say}


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _runs(words: list[str]) -> set[tuple[str, ...]]:
    return {tuple(words[i : i + RUN_WORDS]) for i in range(len(words) - RUN_WORDS + 1)}


def strip_names(text: str, names: list[str]) -> str:
    """A held-out email's text minus every document NAME in the file before the leakage check reads it: names
    are not content (the rule of jobs/demand/gate.py ``strip_names``, a forward's prefixes dropped)."""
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


def token_findings(file: str, report: dict[str, Any], text: str) -> list[dict[str, Any]]:
    """A token the drafter never wrote, and a token still in the letter after code wrote the fields."""
    out = []
    if report.get("missing"):
        say = (
            f"The letter does not write {', '.join(report['missing'])} where that field goes. Write each "
            "token exactly as given wherever the letter names that field; never write the value yourself."
        )
        out.append(_finding(file, TOKEN_NOT_PLACED, say))
    left = fill.left(text)
    if left:
        say = f"{', '.join(left)} must be typed as one piece of text, in one run, so code can write the field."
        out.append(_finding(file, TOKEN_LEFT, say))
    return out


def system_findings(file: str, paragraphs: list[str]) -> list[dict[str, Any]]:
    """A placeholder, a reference file's tag or this system's own word as the letter's text."""
    for p in paragraphs:
        found = propounded.PLACEHOLDER_WORDS.search(p) or _SYSTEM.search(p)
        if found:
            say = f"The letter has {found.group(0)!r} as text. Write the firm's own words, or the token for a field."
            return [_finding(file, SYSTEM_WORD, say)]
    return []


def deliverable_findings(made: set[str], wanted: list[str]) -> list[dict[str, Any]]:
    """Each asked deliverable not among the documents under the name code gave it."""
    return [
        _finding(None, DELIVERABLE_MISSING, f'Write the document as "{name}", the name given; no other name.')
        for name in wanted
        if name not in made
    ]


def gap_findings(gap_rows: list[dict[str, Any]], charges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The gap audit's not-found line for a provider the bills table carries a bill of."""
    wrong = gap.contradicts(gap_rows, charges)
    if not wrong:
        return []
    return [_finding(None, GAP_CONTRADICTS_BILLS, f"The gap audit lists {', '.join(wrong)} as having no records.")]
