"""Where a statement no claim covers is read (for the independent read, result_verify.py).

A wrong figure is most often one the writer cited no page for. Such a statement is read on EVERY page that prints
its figure, and refused only when both readers say every one of those pages gives the figure another role
(result_verify ``decide``). That conclusion holds only when the pages read include every page that could state it,
so each rule here leaves a statement UNREAD whenever that cannot be shown:

- the record must be whole (:func:`complete`): a prepared matter, no walled file, every page of every file saved
  with text. A page with no text, or a file nobody saved, may be the one that states it.
- a figure that may come from somewhere other than a page is not a figure to find (:func:`elsewhere`): one in the
  request, its thread, the base or the firm's examples, a sum of cited amounts, a date near the day of writing.
- a page is a candidate when it prints ANY of the statement's amounts, read loosely (:func:`prints_amount`: with or
  without the $, commas, cents, or a space inside), so the supporting page is among them however it writes the
  number; a statement with no amount is found by its dates the same way (:func:`prints_date`).
- more than :data:`FOUND_MAX` candidates is a figure too common to settle: unread.

No name, value, heading or kind of document is typed in.
"""

from __future__ import annotations

import datetime as dt
import functools
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs

#: A figure printed on more pages than this is too common to settle by reading them all: it is not read.
FOUND_MAX = 4
#: A date this near the day of writing may be the date written or a deadline, never a record's: not a date to find.
NEAR_DAYS = 120
_ABBR = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def complete(saved: Any, pages: dict[str, list[str]]) -> bool:
    """Whether every page of the matter is saved with text (module doc)."""
    prep = saved.prep
    if prep is None or not prep.files or not pages:
        return False
    for name, entry in prep.files.items():
        if entry.get("duplicate_of") in prep.files:
            continue  # a copy of a listed file: its pages are that file's, checked under its own name
        count = entry.get("pages")
        if entry.get("walled") or type(count) is not int or count < 1 or len(pages.get(name, [])) < count:
            return False
    copies = {n for n, e in prep.files.items() if e.get("duplicate_of") in prep.files}
    pages = {n: t for n, t in pages.items() if n not in copies}
    if any(name not in prep.files for name in pages):
        return False  # a file only the lead read: how many pages it has is not known, so neither is what it states
    return all(t.strip() for texts in pages.values() for t in texts)


def other_texts(home: Path, row: dict[str, Any], prep: Any) -> list[str]:
    """The texts a document may take a value from that are no record page: the request and its thread, the base,
    the matter's typed-in fields, the firm's examples."""
    from document_deliverables.support import result_format
    from document_deliverables.support.result_check import _texts

    texts = [*_texts(home / "inputs" / "request"), *_texts(home / "inputs" / "base")]
    record = getattr(prep, "folder", home / "prepared") / "record.json"  # the matter's typed-in fields
    texts += [record.read_text(encoding="utf-8", errors="replace")] if record.is_file() else []
    return texts + [rs.text_of(p.read_bytes()) for p in result_format.examples(home, row)]


def elsewhere(home: Path, row: dict[str, Any], good: dict[str, list[Any]], prep: Any
              ) -> tuple[set[int], set[str], dt.date | None]:  # fmt: skip
    """(amounts, dates, the firm's date today): what the sweep lets a document take from somewhere other than a
    record page. A statement's figure among them is not looked for on pages."""
    texts = other_texts(home, row, prep)
    cited = [
        c
        for x in [*good.get("claims", []), *good.get("bills", [])]
        if isinstance(x, dict)
        for c in rs.cents(str(x.get("text") or x.get("amount") or ""))
    ]
    cents = set().union(*(rs.cents(t) for t in texts)) | rs._sums(cited) - set(cited)
    return cents, set().union(*(rs.dates(t) for t in texts)), rs.firm_today(str(getattr(prep, "timezone", "") or ""))


@functools.lru_cache(maxsize=4096)
def _amount(cents: int) -> re.Pattern[str]:
    seen = {"0": "[0Oo]", "1": "[1lI]"}  # a scan's letter for a digit
    digits = r"[,\s]{0,2}".join(seen.get(d, d) for d in str(cents // 100))
    return re.compile(rf"(?<![\d.,]){digits}(?:[.\s]\s?[\dOo]{{2}})?(?![\d,]\d|\d)")


def prints_amount(page: str, cents: int) -> bool:
    """The page prints the amount: as the system's own reader reads it (in words too), or its whole dollars as a
    number of its own, however written. Never narrower than the reader that read the sentence."""
    return cents in rs.cents(page) or bool(_amount(cents).search(page))


@functools.lru_cache(maxsize=4096)
def _date(iso: str) -> re.Pattern[str]:
    y, m, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
    yy = rf"(?:{y}|{y % 100:02d})"
    forms = [
        rf"(?<!\d)0?{m}\s?[./-]\s?0?{d}\s?[./-]\s?{yy}(?!\d)",
        rf"(?<!\d){y}\s?[./-]?\s?{m:02d}\s?[./-]?\s?{d:02d}(?!\d)",
        rf"(?<!\d){m:02d}{d:02d}{yy}(?!\d)",
        rf"\b{_ABBR[m - 1]}[a-z]*\.?\s*0?{d}(?!\d)",
        rf"(?<!\d)0?{d}(?:st|nd|rd|th)?[\s-]*(?:day\s+)?(?:of\s+)?{_ABBR[m - 1]}",
    ]
    return re.compile("|".join(forms), re.I)


def prints_date(page: str, iso: str) -> bool:
    """The page prints the date: as the system's own reader reads it (a full date, or its month and day), or in any
    other common form, with or without its year. Never narrower than the reader that read the sentence."""
    if iso in rs.dates(page) or (int(iso[5:7]), int(iso[8:10])) in rs.month_days(page):
        return True
    return bool(_date(iso).search(page))


def found(statement: vs.Statement, pages: dict[str, list[str]], other: tuple[set[int], set[str], dt.date | None]
          ) -> tuple[list[vs.Place], frozenset[str]]:  # fmt: skip
    """(every page the statement is read on, the part it is read for), or nothing (module doc). The caller has
    shown the record :func:`complete`."""
    cents, dates, today = other
    amounts = rs.cents(statement.text) - cents
    if rs.cents(statement.text) and not amounts:
        return [], frozenset()

    def near(iso: str) -> bool:
        return today is None or abs((dt.date.fromisoformat(iso) - today).days) <= NEAR_DAYS

    days = set() if amounts else {d for d in rs.dates(statement.text) - dates if not near(d)}
    if not amounts and (not days or len(days) < len(rs.dates(statement.text))):
        return [], frozenset()  # a date of its own may be the one written: the sentence is not settled by pages
    hits = [
        vs.Place(src, n, "found")
        for src in sorted(pages)
        for n, t in enumerate(pages[src], 1)
        if any(prints_amount(t, c) for c in amounts) or any(prints_date(t, d) for d in days)
    ]
    part = frozenset({"amount"} if amounts else {"date"})
    return (hits, part) if 0 < len(hits) <= FOUND_MAX else ([], frozenset())


def all_found(places: Sequence[vs.Place]) -> bool:
    return bool(places) and all(p.how == "found" for p in places)


__all__ = ["FOUND_MAX", "all_found", "complete", "elsewhere", "found", "prints_amount", "prints_date"]
