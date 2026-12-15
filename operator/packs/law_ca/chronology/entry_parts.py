"""A visit's entry as code holds it between steps: its date and facility, its headings and paragraphs, and each
paragraph's citations as (file, page) pairs. $0, no I/O.

WHY (2026-12-10). An entry travelled between the write, revise, check, measure and compose steps as its text
(``date``, ``<facility> | <first heading>``, then headings and paragraphs, each paragraph ending in ``(FILE: <name>,
p. N)``), and every step parsed that text back: the facility line split at its first "|", every citation found by
a pattern that a file name holding a bracket defeats ("(FILE: Report (1).pdf, p. 3)" was neither taken out of the
summary nor turned into its exhibit citation). Now the write step builds ``Parts`` from what code already holds
(the paragraphs, their headings, their rows' pages) and every later step reads and changes those. The text is
made from them (``render``), byte for byte the text the write step made before on ordinary data, and is kept
beside them (``entry_texts``) for whatever shows an entry.

A PARAGRAPH is its segments in order: words, and citations. A citation code wrote holds its pages and renders
as ``numbers.cite_text`` writes them; one read from a writer's own text (the prose writer's, the page check's)
keeps its words as written (``raw``) beside the pages code read from it.

READING A TEXT (``parse``). Only where a text is the input: an entry a job kept before this change, and the
prose writer's and the page check's answers. It maps onto closed lists, never onto a separator: a heading is a
block that is one of the firm's headings; the facility line is cut where what follows is one of them; a
citation is ``(FILE: <one of the visit's own file names>, p. ...)``, else what the old pattern reads.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Hashable, Iterable

from packs.law_ca.chronology.facts.numbers import CITES, cite_text, cites_of, expand

Key = tuple[Hashable, int]


@dataclass(frozen=True)
class Cite:
    """A citation: its pages, and its words when read from a writer's text (else code writes them)."""

    pages: tuple[Key, ...]
    raw: str | None = None

    def text(self) -> str:
        return self.raw if self.raw is not None else cite_text(set(self.pages))


Segment = str | Cite


@dataclass
class Para:
    segments: list[Segment]

    def text(self) -> str:
        """The paragraph as the entry prints it."""
        return "".join(s if isinstance(s, str) else s.text() for s in self.segments)

    def bare(self) -> str:
        """Its text with each citation as one space, as the readers that take citations out read it."""
        return "".join(s if isinstance(s, str) else " " for s in self.segments)

    def words(self) -> str:
        """Its words, every citation out, spacing evened."""
        return " ".join("".join(s for s in self.segments if isinstance(s, str)).split())

    def cites(self) -> list[Cite]:
        return [s for s in self.segments if isinstance(s, Cite)]

    def pages(self) -> set[Key]:
        return {k for c in self.cites() for k in c.pages}


@dataclass
class Section:
    heading: str
    paras: list[Para] = field(default_factory=list)
    #: The heading's block as a writer's text printed it (a later section's), when read from one.
    block: str | None = None


@dataclass
class Parts:
    date: str
    facility: str
    sections: list[Section] = field(default_factory=list)
    #: The date and facility lines as a writer's text printed them, when read from one.
    head: str | None = None

    def blocks(self) -> list[str]:
        if not self.sections:
            return []
        head = self.head if self.head is not None else f"{self.date}\n{self.facility} | {self.sections[0].heading}"
        out = [head]
        for i, sec in enumerate(self.sections):
            if i:
                out.append(sec.block if sec.block is not None else sec.heading)
            out += [p.text() for p in sec.paras]
        return out

    def paragraphs(self) -> list[tuple[str, Para]]:
        return [(s.heading, p) for s in self.sections for p in s.paras]


def render(parts: Parts) -> str:
    """The entry's text (``facts.write.entry``'s form): its blocks, each after a blank line."""
    return "\n\n".join(parts.blocks())


def code_para(text: str, pages: Iterable[Key]) -> Para:
    """A paragraph code cites: its words, then one citation per file in ``cite_text``'s order and form."""
    by: dict[Hashable, list[Key]] = {}
    for k in sorted(set(pages), key=lambda kp: (str(type(kp[0])), str(kp[0]), kp[1])):
        by.setdefault(k[0], []).append(k)
    segments: list[Segment] = [f"{text} "]
    for n, group in enumerate(by.values()):
        segments += ([" "] if n else []) + [Cite(tuple(group))]
    return Para(segments)


# ---- JSON ------------------------------------------------------------------------------------------------


def _seg_json(s: Segment) -> dict[str, Any]:
    if isinstance(s, str):
        return {"t": s}
    out: dict[str, Any] = {"c": [list(k) for k in s.pages]}
    return out | ({"raw": s.raw} if s.raw is not None else {})


def _seg_of(raw: dict[str, Any]) -> Segment:
    if "t" in raw:
        return str(raw["t"])
    return Cite(tuple((k[0], int(k[1])) for k in raw["c"]), raw.get("raw"))


def to_json(parts: Parts) -> dict[str, Any]:
    sections = [{"heading": s.heading, "paras": [[_seg_json(x) for x in p.segments] for p in s.paras]}
                | ({"block": s.block} if s.block is not None else {}) for s in parts.sections]  # fmt: skip
    out = {"date": parts.date, "facility": parts.facility, "sections": sections}
    return out | ({"head": parts.head} if parts.head is not None else {})


def from_json(raw: dict[str, Any]) -> Parts:
    sections = [Section(str(s["heading"]), [Para([_seg_of(x) for x in p]) for p in s["paras"]], s.get("block"))
                for s in raw["sections"]]  # fmt: skip
    return Parts(str(raw["date"]), str(raw["facility"]), sections, raw.get("head"))


# ---- reading a writer's text (the module's READING A TEXT) -------------------------------------------------


def _known_cite(text: str, at: int, names: list[str]) -> tuple[int, Cite] | None:
    """A ``(FILE: <name>, p. ...)`` citation of one of `names` starting at `at`: (its end, the citation)."""
    for name in names:
        m = re.compile(r"\(FILE:\s*" + re.escape(name) + r"((?:,\s*p\.\s*[0-9,\s\-]+)+)\)").match(text, at)
        if m:
            pages = {(name, p) for g in re.split(r",\s*p\.\s*", m.group(1)) for p in expand(g.strip(", p."))}
            return m.end(), Cite(tuple(sorted(pages, key=lambda k: k[1])), m.group(0))
    return None


def segments(text: str, names: Iterable[str] = ()) -> list[Segment]:
    """A writer's paragraph as words and citations (the module's READING A TEXT)."""
    known = sorted(set(names), key=len, reverse=True)
    out: list[Segment] = []
    at, start = 0, 0
    while (at := text.find("(", at)) >= 0:
        got = _known_cite(text, at, known) if text.startswith("(FILE:", at) else None
        if got is None and (m := CITES.match(text, at)):
            got = m.end(), Cite(tuple(sorted(cites_of(m.group(0)), key=lambda k: (str(k[0]), k[1]))), m.group(0))
        if got is None:
            at += 1
            continue
        out += [text[start:at]] if at > start else []
        out.append(got[1])
        at = start = got[0]
    return out + ([text[start:]] if start < len(text) else [])


def _facility(line2: str, hd: Any) -> tuple[str, str]:
    """(facility, first heading) of the facility line: cut at the first "|" after which one of the firm's
    headings stands, else at the first "|" (as the old reading)."""
    for m in re.finditer(r"\|", line2):
        if hd.canon_heading(line2[m.end() :]) is not None:
            return line2[: m.start()].strip(), line2[m.end() :].strip()
    facility, _, first = line2.partition("|")
    return facility.strip(), first.strip()


def parse(text: str, hd: Any, names: Iterable[str] = ()) -> Parts:
    """An entry's text as parts (READING A TEXT): its blocks, a block that is one line and one of the firm's
    headings opening a section; `names` the visit's own file names, for its citations."""
    if not text:
        return Parts("", "")
    blocks = text.split("\n\n")
    head = blocks[0].splitlines()
    date, line2 = (head[0] if head else ""), (head[1] if len(head) > 1 else "")
    facility, first = _facility(line2, hd)
    names = list(names)
    sections = [Section(first)]
    for block in blocks[1:]:
        if "\n" not in block.strip() and hd.canon_heading(block) is not None:
            sections.append(Section(block.strip(), [], block))
        else:
            sections[-1].paras.append(Para(segments(block, names)))
    return Parts(date, facility, sections, blocks[0])


# ---- a step's entries -------------------------------------------------------------------------------------


def names_of(visits: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Each visit's own file names (the pages a citation of it may name), for reading a writer's citations."""
    return {v["vid"]: sorted({str(f) for f, _ in v["cited"]}) for v in visits}


def of_result(result: dict[str, Any], hd: Any, names: dict[str, list[str]]) -> dict[str, Parts]:
    """Each entry of a step's result as parts: as the step kept them, or, for a job whose write step ran before
    2026-12-10 and kept only texts, read from its text (``parse``)."""
    held = result.get("entry_parts") or {}
    return {vid: from_json(held[vid]) if vid in held else parse(text, hd, names.get(vid, ()))
            for vid, text in result["entry_texts"].items()}  # fmt: skip


def as_json(parts: dict[str, Parts]) -> dict[str, dict[str, Any]]:
    return {vid: to_json(p) for vid, p in parts.items()}


def summary(parts: Parts) -> str:
    """An entry's summary cell: its first heading, its further headings and paragraphs; the date and facility
    lines and every citation out (the Source cell carries the pages)."""
    out: list[str] = []
    for i, sec in enumerate(parts.sections):
        out += [sec.heading] if not i or sec.block is None else [" ".join(sec.block.split())]
        out += [p.words() for p in sec.paras]
    return "\n".join(x for x in out if x)


__all__ = [
    "names_of",
    "of_result",
    "as_json",
    "summary",
    "Cite",
    "Para",
    "Parts",
    "Section",
    "code_para",
    "from_json",
    "parse",
    "render",
    "segments",
    "to_json",
]
