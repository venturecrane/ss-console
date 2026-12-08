"""A visit's pages as the page check reads them, from the cut's visit. $0, no I/O.

The old route read them from the visit's packet files (``stages/visit_check.visit_pages``); here they come
from the cut (``cut.api.Visit``) and the page texts the cut was given:

* ``pages``: each page the visit reads, keyed (exhibit number, or the file name when it has none, page),
  holding the lines of that page the visit's spans cover, each ending in a newline, as a packet printed them.
* ``also``: every page a citation of the visit may name (``Visit.cited``: its read pages and the pages of its
  set-aside repeat prints).
* ``words``: the visit's ceiling (``words.ceiling``) from its read pages and its kept prints' kinds.
* ``near``: the pages no visit holds that print the visit's date (``Records.printing``), with their text: a
  citation of one counts as the visit's own.

An undated run (``Visit.date`` None) is checked as the old route checked a residual entry: ``cover=False``
in ``check.run_visit``, so there is no coverage and its ceiling counts the pages it cites.
"""

from __future__ import annotations

from typing import Any, Hashable, Mapping

from packs.law_ca.chronology.cut.api import Records, Visit
from packs.law_ca.chronology.pagecheck import words as W
from packs.law_ca.chronology.pagecheck.entry import VisitPages

Page = tuple[str, int]


def _key(file: str, page: int, exhibit: Mapping[str, int]) -> tuple[Hashable, int]:
    return (exhibit.get(file, file), page)


def visit_pages(
    v: Visit,
    text: Mapping[Page, str],
    exhibit: Mapping[str, int],
    records: Records | None = None,
    levers: Mapping[str, Any] | None = None,
) -> VisitPages:
    """The page check's view of visit `v`: `text` is each page's text as the cut was given it, `exhibit` each
    file's exhibit number (a file with none keeps its name), `records` the cut's records (for ``near``)."""
    out = VisitPages(v.vid, v.date or "", v.facility)
    for s in v.spans:
        lines = (text.get((s.file, s.page)) or "").splitlines()[s.first : s.last]
        k = _key(s.file, s.page, exhibit)
        out.pages[k] = out.pages.get(k, "") + "".join(f"{ln}\n" for ln in lines)
        out.names[k] = s.file
    out.also = {_key(f, p, exhibit) for f, p in v.cited}
    out.words = W.ceiling(len(v.pages), {p.kind for p in v.kept}, levers)
    if records is not None and v.date:
        for f, p in records.printing(v.date):
            out.near[_key(f, p, exhibit)] = records.residual_text.get((f, p)) or text.get((f, p)) or ""
    return out


__all__ = ["visit_pages"]
