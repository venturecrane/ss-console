"""One client's pages cut into visits: the call the chronology kind makes. $0, no model.

``visits(pages, labels, born)`` takes:

* ``pages``: every page of the client's records to cut, as ``{"file": str, "page": int, "text": str}``
  (``text`` the page's text layer; a page without one is given its image read's text, or "").
  Grouped by file in the order first seen, each file's pages in page order. Pages left out (a
  co-client's, by ``whose``) are simply not given.
* ``labels``: the reader's answer per page, ``{"file#page": row}`` (``pages.key``), each row as
  ``labels`` describes it (dates with their roles, the facility, whether a document starts there, a
  stay). Code accepts what keys a page (``labels.page_label``); a page with no row is cut by its own
  heading lines and page title alone.
* ``born``: the client's date of birth (ISO, or any spelling ``values`` reads), or None. A date of birth
  never keys a page.
* ``canon``: the firm's facility names, an object with ``brand(line)`` and ``__call__(name)``, or
  ``aliases`` as {canonical facility: [spellings]} (``canon.AliasCanon``). Neither: a facility is the
  letterhead line as printed.
* ``classes``: the firm's non-record page classes, ``[{"name": str, "patterns": [regex]}]``.
* ``off``: switch names to turn off (``switches``).

It returns the visits in date order, then the runs of undated care pages no visit took, each a ``Visit``
with ``date`` None. A ``Visit`` is its id, date, facility (as the records name it, "" for none) and
facility key, and the line ranges it covers: ``spans`` to read (its kept prints, and the lines a repeat
print adds), ``set_aside`` (repeat prints its spans already hold). A span is one file's page and a range
of line indexes in that page's ``text.splitlines()``. A page that carries two visits is in both, each with
its own lines. ``cut_records`` also gives the pages no visit holds and why (billing, non-record, undated).

A cut that would leave a line in no place or two raises ``cut.PartitionError``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from packs.law_ca.chronology import pages as P, values
from packs.law_ca.chronology.cut import cut as C, labels as L, packets as PK, signals as S, switches as SW
from packs.law_ca.chronology.cut.canon import AliasCanon
from packs.law_ca.chronology.pagecheck import words as PW
from packs.law_ca.chronology.cut.sections import Page, Section
from packs.law_ca.chronology.facts.packet import Packet


@dataclass(frozen=True)
class Span:
    """Lines ``first`` up to ``last`` (exclusive) of one page's ``text.splitlines()``."""

    file: str
    page: int
    first: int
    last: int


@dataclass(frozen=True)
class Part:
    """One kept print of a visit (a section): its file, pages, kind and words, and the lines it covers."""

    file: str
    pages: tuple[int, ...]
    #: How the cut opened it: "own", "study", "session", "discharge" (a heading line), "page" (the
    #: reader's date), "continued", "residual" or "copy" (a page carried in, ``carry``), "undated".
    kind: str
    text: str
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class Visit:
    vid: str
    date: str | None
    facility: str
    key: str
    spans: tuple[Span, ...]
    set_aside: tuple[Span, ...] = ()
    #: Its kept prints in file and line order (an undated run: the run itself, kind "undated").
    kept: tuple[Part, ...] = ()
    #: The lines repeat prints add (addenda), each a part of the print that carries them.
    added: tuple[Part, ...] = ()
    #: The visit's pages as the fact readers read them: one packet, or its parts in order (``packets``).
    packets: tuple[Packet, ...] = ()
    #: The visit's word ceiling: its kept pages and their kinds (``pagecheck.words.ceiling``, the firm's levers
    #: at the old route's defaults).
    words: int = 0

    @property
    def pages(self) -> tuple[tuple[str, int], ...]:
        """(file, page) of every page its spans read, in order."""
        return tuple(dict.fromkeys((s.file, s.page) for s in self.spans))

    @property
    def cited(self) -> tuple[tuple[str, int], ...]:
        """(file, page) of every page a citation of this visit may name: the pages it reads and the pages of
        its set-aside repeat prints, in order."""
        return tuple(dict.fromkeys((s.file, s.page) for s in (*self.spans, *self.set_aside)))


@dataclass(frozen=True)
class Records:
    visits: list[Visit]
    #: (file, page) -> why no visit holds it whole: "billing", "nonrecord" or "undated".
    residual: dict[tuple[str, int], str]
    #: (file, page) -> the text of that page's lines no visit holds, for every page with such lines.
    residual_text: dict[tuple[str, int], str] = field(default_factory=dict)
    #: (file, page) of a residual page set aside as a copy of an earlier residual page (``window_copies``) -> the
    #: (file, page) of the page that covers it: the copy's lines are in no visit and no residual, so whoever
    #: accounts for every page reads the copy where its cover is.
    copies: dict[tuple[str, int], tuple[str, int]] = field(default_factory=dict)

    def printing(self, date: str) -> list[tuple[str, int]]:
        """(file, page) of every page whose lines no visit holds print `date` (ISO), in file and page order."""
        return [at for at, text in self.residual_text.items() if date in values.dates_in(text)]


def _spans(lines: Iterable[tuple[str, int, int]]) -> tuple[Span, ...]:
    """Consecutive line indexes of one page, as spans, in file and line order."""
    out: list[Span] = []
    for file, page, i in sorted(set(lines), key=lambda x: (x[0], x[1], x[2])):
        last = out[-1] if out else None
        if last is not None and (last.file, last.page, last.last) == (file, page, i):
            out[-1] = Span(file, page, last.first, i + 1)
        else:
            out.append(Span(file, page, i, i + 1))
    return tuple(out)


def _addrs(sections: Iterable[Section]) -> set[tuple[str, int, int]]:
    return {(s.name, p, i) for s in sections for p, i, _ in s.lines}


def _part(sec: Section, order: dict[str, int]) -> Part:
    return Part(sec.name, sec.pages, sec.kind, sec.text, _ordered(_addrs([sec]), order))


def _visit(v: C.Visit, order: dict[str, int]) -> Visit:
    read = _addrs(v.prints.kept) | _addrs(a.section for a in v.prints.addenda)
    aside = _addrs(a.section for a in v.prints.set_aside) - read
    kept = tuple(_part(s, order) for s in v.prints.kept)
    added = tuple(_part(a.section, order) for a in v.prints.addenda)
    key = S.facility_key(v.facility)
    spans, aside_spans = _ordered(read, order), _ordered(aside, order)
    words = PW.ceiling(len({(s.file_id, p) for s in v.prints.kept for p in s.pages}), {s.kind for s in v.prints.kept})
    packets = tuple(PK.visit_packets(v, words))
    return Visit(v.vid, v.date, v.facility, key, spans, aside_spans, kept, added, packets, words)


def _ordered(addrs: set[tuple[str, int, int]], order: dict[str, int]) -> tuple[Span, ...]:
    spans = _spans(addrs)
    return tuple(sorted(spans, key=lambda s: (order[s.file], s.page, s.first)))


def _undated(sec: Section, n: int, order: dict[str, int]) -> Visit:
    fac = sec.facility or ""
    spans, vid = _ordered(_addrs([sec]), order), f"u{n:03d}"
    words = PW.ceiling(len(sec.pages), {sec.kind})
    packet = (PK.undated_packet(vid, sec, words),)
    return Visit(vid, None, fac, S.facility_key(fac), spans, kept=(_part(sec, order),), packets=packet, words=words)


def _files(pages: Iterable[Mapping[str, Any]]) -> list[tuple[dict[str, Any], list[Page]]]:
    by: dict[str, list[Page]] = {}
    for pg in pages:
        by.setdefault(str(pg["file"]), []).append(Page(int(pg["page"]), str(pg.get("text") or "")))
    return [({"id": f, "name": f}, sorted(ps, key=lambda p: p.number)) for f, ps in by.items()]


def _labeller(rows: Mapping[str, Mapping[str, Any]], born: str | None) -> Any:
    dob = L.iso(born)

    def labels(f: dict[str, Any], record: list[Page], canon: Any = None) -> dict[int, L.Label]:
        found = ((pg, rows.get(P.key(f["name"], pg.number))) for pg in record)
        return {
            pg.number: L.page_label(dict(row), pg.text, dob, canon) for pg, row in found if isinstance(row, Mapping)
        }

    return labels


def cut_records(
    pages: Iterable[Mapping[str, Any]],
    labels: Mapping[str, Mapping[str, Any]],
    born: str | None,
    *,
    canon: Any = None,
    aliases: dict[str, list[str]] | None = None,
    classes: Any = (),
    off: Iterable[str] = (),
) -> Records:
    """The pages cut into visits and the residual (the module)."""
    files = _files(pages)
    order = {f["name"]: k for k, (f, _) in enumerate(files)}
    firm = canon if canon is not None else (AliasCanon(aliases) if aliases else None)
    sw = SW.ALL_ON.off(off)
    c = C.cut(files, canon=firm, classes=classes, labels=_labeller(labels, born), switches=sw)
    found = [_visit(v, order) for v in c.visits.values()]
    undated = [u for fc in c.files for u in fc.undated]
    found += [_undated(u, n, order) for n, u in enumerate(undated, 1)]
    residual = {(fc.name, p): why for fc in c.files for p, why in sorted(fc.residual_pages.items())}
    text: dict[tuple[str, int], list[str]] = {}
    for fc in c.files:
        for p, _, t in sorted(fc.residual, key=lambda ln: (ln[0], ln[1])):
            text.setdefault((fc.name, p), []).append(t)
    copies = {(fc.name, pg): (ra.cover_file, ra.cover_page) for fc in c.files for ra in fc.aside
              for pg in dict.fromkeys(q for q, _, _ in ra.section.lines)}  # fmt: skip
    return Records(found, residual, {at: "\n".join(lines) for at, lines in text.items()}, copies)


def visits(
    pages: Iterable[Mapping[str, Any]], labels: Mapping[str, Mapping[str, Any]], born: str | None, **firm: Any
) -> list[Visit]:
    """The client's visits, then its undated runs (the module's inputs and output)."""
    return cut_records(pages, labels, born, **firm).visits


__all__ = ["Part", "Records", "Span", "Visit", "cut_records", "visits"]
