"""Every value a document states from the matter's papers, checked by code on the page it cites.

A kind whose document is made of the court's own values (a pleadings chart: each pleading, its filed date, who
filed it against whom; a response to an Order to Show Cause: the case number, the hearing's date, time and
department, each deadline the order sets) has its drafter list, in result.json, every such value beside the
document: ``"values": [{"value": ..., "file": <a file of matter/>, "page": <n>, "quote": <the words as printed
on that page>}]``. Code holds the draft (``value_not_on_page``) unless:

1. each quote is printed on its cited page of its cited file, whitespace and case aside, on the text code read
   itself (the Doorway's ``file_text``, pages at form feeds; the one quote check, records_contract.order
   ``on_page``), and each value is in its own quote (a date in any spelling the quote prints it);

and holds it (``date_not_cited``) when the document's words show a date, outside the yellow the drafter leaves
for a person to supply, that is neither a cited value nor in the request: a date copied from an example, or
read from nowhere, is never filed. Both are code's own findings: the drafter gets one revision with the
finding's words, and a draft that still fails is held for a person, nothing filed (documents/job.py).

A page with no usable text layer (a scanned court paper) is read as the seat's page store already holds it:
the jobs runner's stored transcription of those exact bytes, cleaned as the drafting lane cleans it, served by
the same ``file_text`` (workrunner_adapters/doc_pages.py ``transcribed``); nothing is paid or transcribed for
this check. A scanned page the store holds nothing for stays blank, so a value cited to it is held: never
taken on the drafter's word.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

from records_contract.order import on_page

from packs.law_ca import wordxml
from packs.law_ca.chronology import values
from packs.law_ca.documents import briefs, job

NOT_ON_PAGE = "value_not_on_page"
DATE_NOT_CITED = "date_not_cited"
CODES = (NOT_ON_PAGE, DATE_NOT_CITED)

#: What a kind that is checked here tells its drafter (its plugin.py's ``needs`` ends with it).
LIST_VALUES = (
    'In result.json give each document "values": every name, date, number and title it states from the '
    'matter\'s papers, each {"value": "<as the document states it>", "file": "<the file of matter/ it is printed '
    'in, as named there>", "page": <the page number>, "quote": "<the words exactly as printed on that page, the '
    'value among them>"}. Code finds each quote on its page; a value it cannot find, or a date the document shows '
    "that no value supports, keeps the document from being filed. Highlight in yellow whatever the file does not "
    "show for a person to supply, the date it is signed included."
)
NOT_ON_PAGE_SAY = (
    "{count} of the values listed in result.json for this document could not be found as quoted on the page "
    "cited (such as {first}). For every value the document states from the matter's papers, give the file of "
    "matter/ it is printed in, the page number, and the words exactly as printed on that page; the value must be "
    "in those words."
)
NO_VALUES_SAY = (
    'result.json lists no "values" for this document. List every value it states from the matter\'s papers, '
    "each with its file, page and the words as printed there."
)
DATE_SAY = (
    "The document shows {count} date(s) no listed value supports (such as {first}). Take every date from the "
    "matter's papers and list it with its page, or highlight it in yellow for the attorney to supply."
)

Read = Callable[[dict[str, Any]], bytes]


def _flat(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def holds(value: str, quote: str) -> bool:
    """Whether a value is in its own quote: the same words, or for a date the same day however it is spelled."""
    dates = values.dates_in(value)
    if dates and dates <= values.dates_in(quote):
        return True
    return bool(_flat(value)) and _flat(value) in _flat(quote)


def shown_text(data: bytes) -> str:
    """A Word file's words as the reader sees them, one line per paragraph, leaving out every run highlighted
    for a person to supply; "" for a file code cannot read."""
    try:
        xml = wordxml.read_xml(data)
    except wordxml.WordError:
        return ""
    lines = []
    for p in wordxml.spans(xml, "w:p"):
        runs = wordxml.spans(xml, "w:r", p.start, p.end)
        lines.append(
            "".join(wordxml.runs_text(xml[r.start : r.end]) for r in runs if "<w:highlight" not in xml[r.start : r.end])
        )
    return "\n".join(lines)


class Pages:
    """Each cited matter file's pages, read once through the Doorway's ``file_text``; None when it cannot be."""

    def __init__(self, read: Callable[[str, dict[str, Any]], Any], matter: str) -> None:
        self.read, self.matter = read, matter
        self.cache: dict[str, list[str] | None] = {}

    def of(self, file: str) -> list[str] | None:
        if file not in self.cache:
            try:
                found = self.read("file_text", {"matter": self.matter, "file": file})
                text = str(found["text"]) if "text" in found else Path(str(found["path"])).read_text(encoding="utf-8")
                self.cache[file] = text.split("\f")
            except Exception:  # noqa: BLE001 - a file the matter lacks or code cannot read: nothing on it is confirmed
                self.cache[file] = None
        return self.cache[file]


def _confirmed(entry: Any, pages: Pages) -> str | None:
    """The value when its quote is on its cited page and the value is in its quote, else None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("value"), str) or not isinstance(entry.get("file"), str):
        return None
    quote = entry.get("quote")
    if not on_page(pages.of(entry["file"]), entry.get("page"), quote) or not holds(entry["value"], str(quote)):
        return None
    return entry["value"]


def _finding(file: str, code: str, say: str) -> dict[str, Any]:
    return {"file": file, "request": None, "code": code, "rule": None, "say": say}


def _one(
    listed: dict[str, Any], made: dict[str, Any] | None, pages: Pages, ask: str, read: Read
) -> list[dict[str, Any]]:
    """Code's findings on one listed document."""
    raw = listed.get("values")
    entries = raw if isinstance(raw, list) else []
    out: list[dict[str, Any]] = []
    if not entries:
        out.append(_finding(listed["file"], NOT_ON_PAGE, NO_VALUES_SAY))
    kept = [_confirmed(e, pages) for e in entries]
    bad = [e for e, v in zip(entries, kept, strict=True) if v is None]
    if bad:
        first = str(bad[0].get("value") if isinstance(bad[0], dict) else bad[0])[:60]
        out.append(_finding(listed["file"], NOT_ON_PAGE, NOT_ON_PAGE_SAY.format(count=len(bad), first=first)))
    if made is None:
        return out
    supported = values.dates_in(ask)
    for v in kept:
        supported |= values.dates_in(v) if v is not None else set()
    loose = sorted(values.dates_in(shown_text(read(made))) - supported)
    if loose:
        out.append(_finding(listed["file"], DATE_NOT_CITED, DATE_SAY.format(count=len(loose), first=loose[0])))
    return out


def findings(
    ctx: Any, listed: list[dict[str, Any]], documents: list[dict[str, Any]], read: Read
) -> list[dict[str, Any]]:
    """Code's findings on every Word file a draft lists (``documents/job.py`` ``Spec.page_check``)."""
    given = ctx.inputs()
    pages = Pages(ctx.read, str(given["matter"]))
    made = {str(d["name"]): d for d in documents}
    ask = str(given.get("ask") or "")
    return [
        f
        for d in listed
        if str(d["file"]).lower().endswith(".docx")
        for f in _one(d, made.get(str(d["file"])), pages, ask, read)
    ]


def spec(kind: briefs.Kind) -> job.Spec:
    """The general job of ``kind`` (job.general) with every value it states checked here, and held on it."""
    return dataclasses.replace(job.general(kind), page_check=findings, code_codes=CODES, hold_codes=CODES)
