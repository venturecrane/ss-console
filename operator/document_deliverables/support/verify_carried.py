"""Every dollar amount a filed document states has a named source (for the independent read, result_verify.py).

THE CAUSE THIS CLOSES (2026-12-21, measured on the saved request): a letter's table stated amounts that no bill,
claim or sum of the lead's carried. Nothing required a source for them (the page somewhere printed the number, so
"an amount no source gives" passed), and the readers were shown each on the page of an unrelated claim that shared
a name. A paid amount called billed reached the filing unread.

THE RULE. Each dollar amount in a statement must be carried by what the lead declared: a passed bill's amount, an
amount in a passed claim's text, a sum that passed (result.json ``sums``), what the letter's own amount rule already
admits from the bills (one file's charges added up, every charge added up), or it must be one the document may take
from somewhere other than a record page (verify_found ``elsewhere``: the request and its thread, the base, the firm's
examples, the matter's typed fields, a sum of cited amounts; and the live file a revision changes, which states its
own). An amount none of them carries is the finding ``amount_has_no_source``: the lead names the page that prints it,
declares how it was worked out, or takes it out. Once carried, the statement is read on that page for its amount
(verify_statements ``cited``), which is where a figure given another role is refused. A claim's QUOTE carries nothing:
a quoted bill line prints the payment beside the charge, which is the cause above.

WHAT COUNTS AS A DOLLAR AMOUNT: one written with its $ or in words, and a bare figure with cents that is all a table
cell holds. A measurement or a rate in a sentence ("2.50 cm") is no amount, and a figure a scale word multiplies
("$1.2 million", "$5k") is left unread: it is not the number its digits spell.

A medical chronology is not held to this (its kind of work, or a file the chronology bar matched): it restates charges
and doses row by row from the record, and is measured against its own bar (result_bar) by sample. No name, value,
heading or matter is typed in.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from records_contract import money
from document_deliverables.support import result_sweep as rs
from document_deliverables.support.result_sums import PAID, SUMS, file_sums

CODE = "amount_has_no_source"
SAY = (
    "A dollar amount in this paragraph has no source of yours: no bill, claim or sum carries it. Name the page that "
    "prints it (a charge in `bills`; any other amount in `claims`, its TEXT holding the amount as the document "
    "writes it, a quote alone does not count), declare it in `sums` if it is worked out from bills, or take it out. "
    "A charge, one bill file's charges added up, all the bills added up and a quoted amount pass on their own; any "
    "other worked total or balance goes in `sums`. A figure the law fixes that no case document prints is a claim "
    "with the official government page's url and quote."
)
#: The kind of work whose documents are measured by their own bar instead.
CHRONOLOGY_WORK_KIND = "medchron"
#: An amount with its $, whole as written: never one cut short of its digits, nor one a scale word multiplies.
_MARKED = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d\d)?(?![\d.,]*\d)(?!\s?(?:k|m|mm|b|bn|thousand|million|billion)\b)", re.IGNORECASE
)
_BARE = re.compile(r"\(?\$?\s?[\d,]+\.\d\d\)?")


def _money(value: Any) -> set[int]:
    text = str(value if value is not None else "")
    return rs.cents(text if "$" in text else "$" + text) if text.strip() else set()


def dollars(text: str) -> set[int]:
    """The dollar amounts a statement states, in cents (module doc: what counts)."""
    out = {c for m in _MARKED.finditer(text) for c in rs.cents(m.group(0))}
    out |= {c for m in money._IN_WORDS.finditer(text) if (c := money._in_words(m.group(1))) is not None}
    cell = text.rsplit(": ", 1)[-1].strip()
    return out | (_money(cell.strip("()")) if _BARE.fullmatch(cell) else set())


def carried(good: dict[str, list[Any]], result: dict[str, Any], elsewhere: Iterable[int]) -> set[int]:
    """Every amount the lead declared a source for, in cents, and those that need no page."""
    out = set(elsewhere) | {c for c in good.get(SUMS, []) if isinstance(c, int)}
    bills = [b for b in good.get("bills", []) if isinstance(b, dict)]
    for c in [c for c in good.get("claims", []) if isinstance(c, dict)]:
        out |= rs.cents(str(c.get("text") or ""))
    for b in bills:
        out |= _money(b.get("amount"))
    charged = [b for b in bills if not any(b is p for p in good.get(PAID, []))]  # a payment taken off is no charge
    each = [min(c) for b in charged if (c := _money(b.get("amount")))]
    out |= file_sums([b for b in charged if "file" in b and _money(b.get("amount"))]) | ({sum(each)} if each else set())
    sums = result.get("sums")
    for s in sums if isinstance(sums, list) else []:  # read only once every sum passed (result_verify runs last)
        out |= _money(s.get("amount")) if isinstance(s, dict) else set()
    return out


def findings(statements: Iterable[Any], have: set[int], work_kind: str, own: dict[str, set[int]] | None = None,
             exempt: Iterable[str] = ()) -> list[dict[str, Any]]:  # fmt: skip
    """One finding per paragraph that states an amount nothing carries; none for a chronology (``lane``, or a file
    named in ``exempt``). ``own``: per file, the amounts the live file it revises already states."""
    out: list[dict[str, Any]] = []
    skip = set(exempt)
    for st in () if work_kind == CHRONOLOGY_WORK_KIND else statements:
        if st.file not in skip and dollars(st.text) - have - (own or {}).get(st.file, set()):
            found = {"code": CODE, "file": st.file, "part": st.part, "paragraph": st.paragraph, "say": SAY}
            out += [] if found in out else [found]
    return out


NAMED_ONLY = "fact_cited_by_name_only"
NAMED_SAY = (
    "This paragraph states a fact of the record (a date, a number, a code or an amount), and the only claims of "
    "yours that cover it name a person or a provider and state no fact. Add a claim whose TEXT states that fact as "
    "the document writes it, on the page that prints it, or take the fact out."
)


def named_only(statements: Iterable[Any], claims: list[Any], work_kind: str, exempt: Iterable[str] = (),
               free: frozenset[tuple[str, str]] = frozenset(), own: dict[str, frozenset[tuple[str, str]]] | None = None,
               near: Any = None) -> list[dict[str, Any]]:  # fmt: skip
    """One finding per paragraph that states a fact of the record which only a name-only claim covers
    (verify_statements ``named_only``); none for a chronology. A fact that is no record page's to print is not held:
    ``free`` (what the request, base, typed fields and examples print, and every amount :func:`carried` gives),
    ``own`` (per file, what the live file a revision changes prints), ``near`` (a date near the day of writing).
    THE CAUSE (2026-12-21, counted): 48 statements of one letter were shown to the readers on the page of a claim
    that named a provider and stated nothing, 5 answer-key wrong facts among them; on two delivered documents counted
    beside it, none."""
    from document_deliverables.support import verify_statements as vs

    out: list[dict[str, Any]] = []
    skip = set(exempt)
    for st in () if work_kind == CHRONOLOGY_WORK_KIND else statements:
        if st.file in skip:
            continue
        facts = {k for k in vs.keys(st.text) if k[0] in vs.FACT_KINDS} - free - (own or {}).get(st.file, frozenset())
        facts = {k for k in facts if not (k[0] == "d" and near is not None and near(k[1]))}
        if facts and vs.named_only(st, claims):
            found = {"code": NAMED_ONLY, "file": st.file, "part": st.part, "paragraph": st.paragraph, "say": NAMED_SAY}
            out += [] if found in out else [found]
    return out


__all__ = ["CODE", "NAMED_ONLY", "carried", "dollars", "findings", "named_only"]
