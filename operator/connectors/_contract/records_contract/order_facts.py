"""What the request planner's checks stand on: party names, the facts code read itself, and the caption.

Split out of records_contract/order.py (2026-12-13, PR #4611; order.py was past the 500-line ceiling). order.py
imports and re-exports every public name here, so callers keep ``order.same``, ``order.Facts`` and the rest.

* names: ``same`` (one party in two spellings), ``only`` (the one party a name picks, or none), ``spellings``;
* quotes: ``on_page`` (printed on its page, whitespace and case aside), ``on_page_of`` (a cite, allowed to run
  across one page break: records_contract.order_rules ``spans``), ``quoted`` (in the firm's words);
* the caption read: ``case_of`` and ``kind_of``, checked and never a failure.

Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from records_contract import order_rules, set_names

#: The optional caption read (records_contract.order's module doc): each field's value with its quote.
CASE_FIELDS = ("county", "case_number", "plaintiff_first", "case_class")
#: The kinds of case a court form's boxes differ by (the library ledger's court_form ``case_class``).
CASE_CLASSES = ("motor_vehicle", "other")
#: The kinds of party a defendant may be read as (the ledger's ``answering_kind``).
KINDS = ("person", "company")

# -- names ------------------------------------------------------------------------------------------------

#: Words that never tell two names apart ("Inc", "the", a comma's order).
_FILLER = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())


def name_words(name: str) -> frozenset[str]:
    """A name's distinctive words, lower case, filler ("Inc", "the") aside."""
    return frozenset(w for w in re.findall(r"[a-z0-9]+", str(name).lower()) if w not in _FILLER)


def same(a: str, b: str) -> bool:
    """One party in two spellings: every distinctive word of one is in the other ("DOE, JANE" and "Jane
    Doe"; a surname alone as a record names its person)."""
    x, y = name_words(a), name_words(b)
    return bool(x and y) and (x <= y or y <= x)


def flat(text: str) -> str:
    """Words as every quote check compares them (records_contract.set_names ``norm``)."""
    return set_names.norm(text)


def only(name: Any, parties: list[str] | tuple[str, ...]) -> str | None:
    """The one planned party a written or declared name picks, or None when it picks none or more than one.
    Every distinctive word of one spelling is in the other (``same``); where two parties both fit, the one
    whose words are exactly the name's settles it ("John Smith" of JOHN SMITH and JOHN SMITH TRUCKING), and a
    name two parties share with nothing to tell them apart ("Smith") picks none: the firm is asked, never
    guessed."""
    if not isinstance(name, str) or not name_words(name):
        return None
    fits = [p for p in parties if same(name, p)]
    if len(fits) == 1:
        return fits[0]
    exact = [p for p in fits if name_words(p) == name_words(name)]
    return exact[0] if len(exact) == 1 else None


def spellings(name: str) -> list[str]:
    """A name as printed, and a "SURNAME, GIVEN" name given name first."""
    parts = [p.strip() for p in str(name).split(",")]
    return [name, f"{parts[1]} {parts[0]}"] if len(parts) == 2 and all(parts) else [name]


def named(name: str, quote: str) -> bool:
    """A name (in any of its ``spellings``) is inside a quote."""
    return any(flat(s) in flat(quote) for s in spellings(name))


# -- the facts code read itself ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """What code holds to check an answer against: the request's text, each opened file's pages (its text
    as code read it, split at form feeds) and sha256, the matter's other-side and client records, the set
    types the kind makes, the cap on lines, the roles a planned party may carry (the kind's closed list;
    none declared, no role passes), the opened files that are saved emails (an email shows a dismissal signed,
    never one filed), and the names code itself saw printed after "Defendant" in the complaint (each must be
    placed by the read: packs/law_ca/work_order/papers.py ``seen``)."""

    request: str
    pages: dict[str, list[str]]
    sha256: dict[str, str]
    record: tuple[str, ...]
    clients: tuple[str, ...]
    set_types: tuple[str, ...]
    max_lines: int
    roles: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()
    seen: tuple[str, ...] = ()


def on_page(pages: list[str] | None, page: Any, quote: Any) -> bool:
    """Whether ``quote`` is printed (whitespace and case aside) on page ``page`` (from 1) of a file whose text
    code read itself, ``pages`` split at form feeds. The one quote check: the work order's, and the law pack's
    cited values (packs/law_ca/documents/cited.py)."""
    if pages is None or type(page) is not int or not 1 <= page <= len(pages) or not isinstance(quote, str):
        return False
    return bool(flat(quote)) and flat(quote) in flat(pages[page - 1])


def on_page_of(facts: Facts, cite: Any) -> bool:
    """A read's cite ``{"file_id", "page", "quote"}`` against the files code read: on its page, or running from
    it across one page break (a caption cut at the foot of page 1: records_contract.order_rules ``spans``)."""
    return order_rules.cite_spans(facts.pages, cite)


def quoted(quote: Any, words: str) -> bool:
    """Whether a planner's quote is in the firm's words, compared after ``set_names.norm`` (line breaks, curly
    quotes and dashes, spacing and case aside)."""
    return isinstance(quote, str) and bool(flat(quote)) and flat(quote) in flat(words)


def cite(x: dict[str, Any], facts: Facts) -> dict[str, Any]:
    """A checked cite as the order keeps it, with its file's sha256."""
    return {k: x[k] for k in ("file_id", "page", "quote")} | {"sha256": facts.sha256[str(x["file_id"])]}


# -- the caption read ----------------------------------------------------------------------------------------


def _holds(x: Any, facts: Facts) -> bool:
    """A value read with its quote: its quote on its cited page, and the value inside that quote."""
    if not isinstance(x, dict) or not isinstance(x.get("value"), str) or not flat(x["value"]):
        return False
    return on_page_of(facts, x) and flat(x["value"]) in flat(str(x.get("quote")))


def kind_of(d: dict[str, Any], facts: Facts) -> str | None:
    """A defendant's kind (``KINDS``) when the read gave one whose quote is on its page; None otherwise."""
    k = d.get("kind")
    if not isinstance(k, dict) or k.get("value") not in KINDS or not on_page_of(facts, k):
        return None
    return str(k["value"])


def case_of(raw: Any, facts: Facts) -> dict[str, Any]:
    """The caption read, each field ``{"value", "verified"}`` with its source when verified. A field the read did
    not give is left out; the kind of case is kept only from its list. Never a failure."""
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for field in CASE_FIELDS:
        x = raw.get(field)
        if not isinstance(x, dict) or not isinstance(x.get("value"), str):
            continue
        value = " ".join(x["value"].split())
        if field == "case_class":
            ok = value in CASE_CLASSES and on_page_of(facts, x)
        else:
            ok = _holds(x, facts)
        out[field] = {"value": value, "verified": ok, **(cite(x, facts) if ok else {})}
    return out


__all__ = [
    "CASE_CLASSES",
    "CASE_FIELDS",
    "KINDS",
    "Facts",
    "case_of",
    "cite",
    "flat",
    "kind_of",
    "name_words",
    "named",
    "on_page",
    "on_page_of",
    "only",
    "quoted",
    "same",
    "spellings",
]
