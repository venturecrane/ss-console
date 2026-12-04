"""Making a firm's Response to OSC library file from its own filed response
(kind 3, design 2026-12-03): its styles base plus its FRAME, the firm's own
title, hearing lines, opening and closing with every case fact taken out. Pure:
bytes in, bytes out. No model call.

A filed response reads: the caption with the title ("PLAINTIFF'S RESPONSE TO
ORDER TO SHOW CAUSE RE: ...") and the hearing lines beside it (Date, Time,
Dept.), the firm's opening ("Plaintiff hereby responds to the Court's Order to
Show Cause set for hearing on ... in Department ..., as follows:"), the
attorney's points, then the Dated line and the signature block. The job prints
the firm's title, hearing lines, opening and closing, with the court's values
in their marked places and the attorney's points between (``drafting/osc.py``).

WHAT IS KEPT. The front runs from the first body paragraph after the caption
to the paragraph before the first numbered point; with no numbered point, to
the first paragraph that says "as follows" or "hereby responds" (``front`` sets
a count instead). The closing runs from the Dated line to the proof of service,
led by the firm's own closing prose (its TAIL, "Plaintiff asks that the OSC be
discharged."): with numbered points, the paragraphs after the last numbered
one; with plain points, none unless ``tail`` sets a count. The firm's points in
the source paper are its case and are never kept. A pleading's slash filler
("///" at a page's foot) is page furniture, never a paragraph of the frame.

THE MARKS (``frame_make.osc_marks``): the hearing date, its time and its
department, the CMC date, what the OSC is about, the parties
(``[[v.plaintiff]]``, ``[[v.defendant]]``), the signer and the Dated line's date.
A paragraph that still holds a possible case fact is dropped alone and counted,
as for a discovery frame (``frame_make._judge``).

THE FORMAT beside ``firm_frame``'s: ``[[osc.title]]`` leads the title,
``[[osc.hearing.<n>]]`` each hearing line; ``[[frame.set_type.osc_response]]``
says the file is this kind's frame.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from ..drafting import firm_frame as F
from . import frame_facts as K, frame_lines as L, frame_make as M
from .make import Unusable
from .styles_make import make_styles

KIND = "osc_response"
TITLE = re.compile(r"(?i)\bRESPONSES?\b.{0,40}?\b(?:ORDER\s+TO\s+SHOW\s+CAUSE|OSC)\b")
#: Where the title ends and a hearing line begins, inside a caption cell.
_HEARING_LINE = re.compile(r"(?i)\b(date|time|dep(?:artmen)?t\.?|judge|place|location|room)\s*:")
_HEARING_LABEL = {
    "date": "osc_hearing_date",
    "time": "osc_hearing_time",
    "dept": "department",
    "department": "department",
}
_POINT = re.compile(r"^\s*\(?\d{1,2}[.)]\s")
#: A pleading's slash filler ("///", "/ / /") at a page's foot: never frame text.
_FILLER = re.compile(r"^[/\s]+$")
_INTRO_END = re.compile(r"(?i)\bas\s+follows\b|\bhereby\s+(?:responds?|submits?|files?)\b")
TITLE_LEAD, HEARING_LEAD = "[[osc.title]]", "[[osc.hearing.{n}]]"
POINTS_NUMBERED, POINTS_PLAIN = "[[osc.points.numbered]]", "[[osc.points.plain]]"


@dataclass(frozen=True)
class OscFacts(M.Facts):
    """``Facts`` with the court's values marked first (``frame_make.osc_marks``)."""

    def blank(self, text: str, closing: bool) -> str:
        return super().blank(M.osc_marks(text), closing)


def _title_at(lines: list[str]) -> int:
    for i, line in enumerate(lines[:80]):
        if TITLE.search(line):
            return i
    raise Unusable("no_osc_title")


def _cell_of_title(line: str) -> str:
    cells = [c for c in line.split(" | ") if TITLE.search(c)]
    return cells[0] if cells else line


def title_and_hearing(line: str) -> tuple[str, list[tuple[str, str]]]:
    """(the title's words, the hearing lines as (label as printed, value key))."""
    cell = _cell_of_title(line)
    start = TITLE.search(cell)
    head = cell[: start.start()] if start else ""
    after_case = re.search(r"(?i)^.*\bcase\s+no\.?\s*:?\s*\S+\s*", head)
    skip = after_case.end() if after_case else 0
    lead = re.search(r"(?:\b[\w'’.]+\s+){0,6}$", head[skip:])
    rest = cell[skip + (lead.start() if lead else len(head) - skip) :]
    cut = _HEARING_LINE.search(rest)
    title = M._fold(rest[: cut.start()] if cut else rest)
    hearing: list[tuple[str, str]] = []
    for m in _HEARING_LINE.finditer(rest):
        word = m.group(1).lower().rstrip(".")
        key = _HEARING_LABEL.get("dept" if word.startswith("dep") else word)
        # The first line per value only: a later "Trial Date:" or "Filed Date:"
        # in the same cell is another date, never the hearing's.
        if key and key not in {k for _, k in hearing}:
            hearing.append((M._fold(m.group(0)), key))
    return title, hearing


#: The words an OSC response's own sentences carry in capitals beside the
#: discovery vocabulary (``frame_facts.VOCAB``): never a party, a place or a date.
OSC_VOCAB = frozenset(
    """order show cause osc re response responds respond court court's hearing department dept case management
    conference cmc discharge discharged dismissal dismiss failure file filed proof service sanctions sanction
    status trial judgment default entry appear appearance counsel record honorable judge time date place
    california superior county""".split()
)


def _parties(lines: list[str]) -> list[tuple[str, str]]:
    """Each captioned plaintiff's and defendant's name and its short forms as
    its marked place; a short form both sides share marks neither (it is not
    the one party's name)."""
    found = K.caption_parties([c for line in lines for c in line.split(" | ")])
    by_role = {role: {v for n in found.get(role, []) for v in K.variants(n)} for role in ("plaintiff", "defendant")}
    shared = by_role["plaintiff"] & by_role["defendant"]
    pairs = [(v, f"[[v.{role}]]") for role, vs in by_role.items() for v in vs if v not in shared]
    return sorted(pairs, key=lambda kv: len(kv[0]), reverse=True)


def osc_facts(lines: list[str], identity: list[str], blocks: Iterable[Iterable[str]]) -> OscFacts:
    allowed = frozenset(w.lower() for p in identity for w in K.WORD.findall(p)) | OSC_VOCAB
    pairs = [(t, m) for t, m in _parties(lines) if t not in allowed]
    pats = [K.spaced(p) for p in sorted(identity, key=len, reverse=True) if p.strip()]
    return OscFacts({}, pairs, M._signers([list(b) for b in blocks]), allowed, pats, "")


def _front_end(body: list[str], start: int, stop: int, count: int | None) -> int:
    if count is not None:
        return min(start + count, stop)
    for i in range(start, stop):
        if _POINT.match(body[i]):
            return i
    for i in range(start, stop):
        if _INTRO_END.search(body[i]):
            return i + 1
    raise Unusable("no_osc_opening", "no numbered point and no 'as follows' paragraph")


def _tail_start(lines: list[str], f1: int, closing: int, tail: int | None) -> int:
    """Where the firm's closing prose starts, before the Dated line: ``tail``
    paragraphs back from it, else after the last numbered point, else nowhere."""
    prose = [i for i in range(f1, closing) if lines[i].strip() and not _FILLER.match(lines[i])]
    if tail is not None:
        return prose[-tail] if 0 < tail <= len(prose) else closing
    numbered = [i for i in prose if _POINT.match(lines[i])]
    return next((i for i in prose if i > numbered[-1]), closing) if numbered else closing


def regions(lines: list[str], front: int | None = None) -> tuple[int, tuple[int, int], tuple[int, int]]:
    """(the title's line, the front's span, the closing's span) of the source."""
    at = _title_at(lines)
    start = at + 1
    while start < len(lines) and (not lines[start].strip() or _HEARING_LINE.match(lines[start].strip())):
        start += 1
    service = next((i for i in range(start, len(lines)) if F.SERVICE.match(lines[i].strip())), len(lines))
    closing = next((i for i in range(start, service) if F.CLOSING_START.match(lines[i].strip())), service)
    return at, (start, _front_end(lines, start, closing, front)), (closing, service)


def _without_times(kept: list[tuple[str, bool]], counts: dict[str, int], region: str) -> list[tuple[str, bool]]:
    """A kept paragraph still printing a clock time that is not the hearing's
    marked place is a case fact too (``case_fact`` reads no times)."""
    out = []
    for text, head in kept:
        if text != M.HOLE and M._TIME_AT.search(F.VALUE.sub(" ", text)):
            counts[f"{region}_drop_time"] = counts.get(f"{region}_drop_time", 0) + 1
            counts[f"{region}_refused"] = counts.get(f"{region}_refused", 0) + 1
            continue
        out.append((text, head))
    return out


def blank_osc(
    lines: list[str],
    identity: list[str],
    blocks: Iterable[Iterable[str]],
    front: int | None = None,
    tail: int | None = None,
) -> tuple[str, list[tuple[str, str]], dict[str, list[tuple[str, bool]]], dict[str, int]]:
    """(the title marked, the hearing lines, each region's paragraphs, counts)."""
    blocks = [list(b) for b in blocks]
    at, (f0, f1), (c0, c1) = regions(lines, front)
    t0 = _tail_start(lines, f1, c0, tail)
    facts = osc_facts(lines[: at + 1], identity, blocks)
    title, hearing = title_and_hearing(lines[at])
    title = facts.blank(title, False)
    if not TITLE.search(title) or K.case_fact(title, facts.allowed, facts.identity):
        raise Unusable("osc_title_case_fact")
    counts: dict[str, int] = {}
    out: dict[str, list[tuple[str, bool]]] = {}
    signed = L.signer_lines(L.closing_lines(lines[c0:c1]), facts.identity_only)
    signed, firm = L.firm_attorneys(signed, facts.identity_only)

    def prose(span: list[str]) -> list[str]:
        texts = [M._fold(t.replace("\t", " ")) for t in span]
        return [t for t in texts if t and not _FILLER.match(t)]

    parts = (("front", F.FRONT, prose(lines[f0:f1]), False), ("tail", F.CLOSING, prose(lines[t0:c0]), False))
    for name, region, part, closing in (*parts, ("closing", F.CLOSING, signed, True)):
        kept, why = M._judge(facts, part, closing, frozenset(firm) if closing else frozenset())
        counts[f"{name}_refused"] = sum(why.values())
        counts.update({f"{name}_drop_{k}": v for k, v in why.items()})
        kept = [(t, h) for t, h in _without_times(kept, counts, name) if t != M.HOLE]
        counts[f"{name}_paragraphs"] = len(kept) + counts[f"{name}_refused"]
        out[region] = out.get(region, []) + kept
    counts["points_numbered"] = int(f1 < len(lines) and bool(_POINT.match(lines[f1])))
    return title, hearing, out, counts


def osc_paragraphs(
    title: str, hearing: list[tuple[str, str]], blocks: dict[str, list[tuple[str, bool]]], numbered: bool = True
) -> list[str]:
    """The frame's body paragraphs; ``numbered``: the firm numbers its points
    ("1. ...") in the source paper, so the job numbers his."""
    out = [TITLE_LEAD + c for c in M._chunks(title)]
    out += [HEARING_LEAD.format(n=n) + f"{label} [[v.{key}]]" for n, (label, key) in enumerate(hearing, 1)]
    out.append(POINTS_NUMBERED if numbered else POINTS_PLAIN)
    return out + M.frame_paragraphs(blocks, KIND)


def make_osc_frame(
    blob: bytes,
    identity: list[str],
    blocks: Iterable[Iterable[str]] = (),
    front: int | None = None,
    tail: int | None = None,
) -> M.FrameMade:
    """The Response to OSC library file made from the firm's filed response
    ``blob``. Raises ``Unusable`` with a code."""
    title, hearing, regions_, counts = blank_osc(M._body_lines(blob), identity, blocks, front, tail)
    source, counts["footer_titles"] = M.retitled_footers(blob)
    styles = make_styles(KIND, source, identity)
    paragraphs = osc_paragraphs(title, hearing, regions_, bool(counts["points_numbered"]))
    fixed = list(dict.fromkeys([*styles.fixed_strings, *M.fixed_of(paragraphs)]))
    if len(fixed) > M.MAX_FIXED_STRINGS or any(len(s) > M.MAX_FIXED_CHARS for s in fixed):
        raise Unusable("frame_too_long", f"{len(fixed)} fixed strings")
    counts.update(
        {
            "fixed_strings": len(fixed),
            "hearing_lines": len(hearing),
            **{f"kept_{r}": len(regions_[r]) for r in regions_},
        }
    )
    return M.FrameMade(M._with_body(styles.data, paragraphs), tuple(fixed), KIND, counts)


__all__ = ["KIND", "TITLE", "OscFacts", "blank_osc", "make_osc_frame", "osc_paragraphs", "regions", "title_and_hearing"]
