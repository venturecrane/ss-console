"""Whether a drafted Word file has the firm's structure: its sections in the firm's order and its tables built
the firm's way, measured against the firm's own form and finished examples.

WHY (2026-12-21). format_named.py measures look only and reads no words (a format_measure Line has no text), so a
draft that had the firm's form in hand and added a section of its own, or built a list table on the wrong thing
(three rows keyed by a letter where the firm's example lists twenty-odd rows keyed by a name), was filed. This
reads the words of headings, and of tables' header rows and first columns, and nothing else.

Nothing here knows a kind of document, a heading or a firm. What is held comes only from the references (the base
and the examples): a heading every reference carries is fixed, one that varies is never held; the order every
reference shares is held; a table every reference has under a fixed heading is held to the header words and the
shape of its first column that every reference shares. With one reference nothing is proven, so every difference
is soft. Headings inside text boxes, shapes and headers or footers are not read (Word keeps them outside the body).
A header of two rows is read as its first row. The standard library only, as format_measure.py.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TypeVar

from packs.law_ca.documents import format_measure as fm
from packs.law_ca.documents.format_named import HEADING_WORDS
from packs.law_ca.documents.format_named import _heading as _heading_line
from packs.law_ca.documents.structure_tables import EMPTY, SAID, TableShape, key, plain, table_shape

_W = fm.fc.W
CODES = ("section_added", "section_missing", "section_reordered", "section_renamed", "table_missing",
         "table_columns_differ", "table_rows_keyed_differently", "unreadable")  # fmt: skip
#: The longest run of headings that repeats as a block (a question, then its response, then a note).
BLOCK = 4
#: The most characters of a heading quoted in a sentence.
QUOTE = 60
SAY = 160

_ROMAN = re.compile(r"m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})")
_LEAD = re.compile(r"\(?([a-z]|[ivxlcdm]{1,7}|\d+(?:\.\d+)*\.?)[.):]\s*(?=\S)")
_TRAIL = " .:;,-"
_T = TypeVar("_T")


class Unreadable(ValueError):
    """A file code cannot read as a Word document, or one with no words."""


@dataclass(frozen=True)
class Heading:
    name: str  # normalised: what is compared
    said: str  # as typed, white space collapsed: what is quoted
    paragraph: int
    repeating: bool = False


@dataclass(frozen=True)
class Section:
    heading: Heading | None  # None: the opening, before the first heading
    tables: tuple[TableShape, ...]

    @property
    def name(self) -> str:
        return self.heading.name if self.heading else ""


@dataclass(frozen=True)
class Outline:
    sections: tuple[Section, ...]  # the opening first, then one per heading, repeats collapsed
    raw: tuple[Heading | TableShape, ...]  # every heading and table in order, before any joining or collapsing

    @property
    def headings(self) -> tuple[Heading, ...]:
        return tuple(s.heading for s in self.sections if s.heading)


@dataclass(frozen=True)
class TableRule:
    section: str  # the fixed heading's name it sits under, "" for the opening
    ordinal: int  # 0 for the first table under that heading
    header: tuple[str, ...] | None  # None: the references disagree, so it is not held
    columns: int | None
    shapes: tuple[str, ...] | None
    first: str | None


@dataclass(frozen=True)
class Rule:
    references: int
    fixed: tuple[str, ...]  # in the first reference's order
    said: tuple[tuple[str, str], ...]  # each fixed name and its words as the library types them
    before: frozenset[tuple[str, str]]  # (a, b): every reference puts a before b
    closed: bool
    tables: tuple[TableRule, ...]

    @property
    def soft(self) -> bool:
        return self.references < 2

    def words(self, name: str) -> str:
        return next((s for n, s in self.said if n == name), name)


@dataclass(frozen=True)
class Difference:
    code: str
    section: str  # the library heading's name ("" for the opening); for section_added, the draft's
    table: int | None  # the table's ordinal under that heading, None for a section difference
    say: str
    paragraph: int  # the draft's paragraph it is at or before, 0 for none
    soft: bool

    @property
    def key(self) -> tuple[str, str, int | None]:
        return (self.code, self.section, self.table)


# -- headings -----------------------------------------------------------------------------------------------------


def heading_name(text: str) -> str:
    """A heading's words as compared: plain, its leading numbering ("I.", "1.", "A)", "(b)") and trailing
    punctuation gone, every run of digits one "#"."""
    said = plain(text)
    while (m := _LEAD.match(said)) and (not m.group(1).isalpha() or len(m.group(1)) == 1 or _roman(m.group(1))):
        said = said[m.end() :]
    return key(said.rstrip(_TRAIL)).rstrip(_TRAIL)


def _roman(token: str) -> bool:
    return bool(_ROMAN.fullmatch(token))


def _said(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _is_heading(lines: list[fm.Line], text: str) -> bool:
    words = [x for x in lines if x.words]
    return bool(words) and len(text.split()) <= HEADING_WORDS and all(_heading_line(x) for x in words)


def outline(data: bytes) -> Outline:
    """A Word file's headings and the tables under each. Raises Unreadable."""
    read = fm.opened(data)
    if read is None:
        raise Unreadable("not a Word file")
    file, body = fm._File(*read), read[1].find(f"{_W}body")
    skip = fm.unsure(body) if body is not None else set()
    raw: list[Heading | TableShape] = []
    number, worded = 0, False
    for el in fm.blocks(body) if body is not None else ():
        text = fm.shown(el, skip)
        worded = worded or bool(text.strip())
        if el.tag == f"{_W}tbl":
            measured = file.table(el)
            bold = [c.bold for c in measured.rows[0]] if measured.rows else []
            raw.append(table_shape(el, bold, skip, number))
            continue
        number += 1
        name = heading_name(text)
        if any(c.isalpha() for c in name) and _is_heading(file.lines(el), text):
            raw.append(Heading(name, _said(text), number))
    if not worded:
        raise Unreadable("no words")
    return Outline(sections(tuple(raw)), tuple(raw))


def _joined(raw: Sequence[Heading | TableShape], targets: frozenset[str]) -> list[Heading | TableShape]:
    """Two headings on consecutive paragraphs that are one target heading split across two lines, as one."""
    out: list[Heading | TableShape] = []
    for item in raw:
        last = out[-1] if out else None
        if isinstance(item, Heading) and isinstance(last, Heading) and item.paragraph == last.paragraph + 1:
            name = heading_name(f"{last.said} {item.said}")
            if name in targets and last.name not in targets and item.name not in targets:
                out[-1] = Heading(name, f"{last.said} {item.said}", last.paragraph)
                continue
        out.append(item)
    return out


def sections(raw: Sequence[Heading | TableShape], targets: frozenset[str] = frozenset()) -> tuple[Section, ...]:
    """The sections of ``raw``: split headings joined where the join is a target, and a run of headings repeated
    as a block (one heading, or up to BLOCK in turn) kept once, marked repeating, with its first tables."""
    built: list[tuple[Heading | None, list[TableShape]]] = [(None, [])]
    for item in _joined(raw, targets):
        if isinstance(item, Heading):
            built.append((item, []))
            _collapse(built)
        else:
            built[-1][1].append(item)
    _collapse(built)
    return tuple(Section(h, tuple(t)) for h, t in built)


def _collapse(built: list[tuple[Heading | None, list[TableShape]]]) -> None:
    """Drop the last block of headings while it repeats the block before it."""
    done = False
    while not done:
        done = True
        for k in range(1, BLOCK + 1):
            if len(built) < 2 * k + 1:
                break
            last, prior = built[-k:], built[-2 * k : -k]
            if [h.name if h else None for h, _t in last] == [h.name if h else None for h, _t in prior]:
                for n in range(k):
                    h, t = built[-2 * k + n]
                    built[-2 * k + n] = (Heading(h.name, h.said, h.paragraph, True) if h else None, t)
                del built[-k:]
                done = False
                break


# -- the rule -----------------------------------------------------------------------------------------------------


def _first(seq: Sequence[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for n, name in enumerate(seq):
        out.setdefault(name, n)
    return out


def _agreed(values: Iterable[_T]) -> _T | None:
    seen = set(values)
    return seen.pop() if len(seen) == 1 else None


def _table_rules(shaped: list[tuple[Section, ...]], fixed: tuple[str, ...]) -> tuple[TableRule, ...]:
    out: list[TableRule] = []
    for name in ("", *fixed):
        under = [next(s.tables for s in secs if s.name == name) for secs in shaped]
        for k in range(min((len(t) for t in under), default=0)):
            ts = [t[k] for t in under]
            header = _agreed(t.header for t in ts)
            columns = _agreed(t.columns for t in ts)
            shapes = _agreed(t.shapes for t in ts)
            first = _agreed(t.first for t in ts)
            out.append(TableRule(name, k, header, columns, shapes, first))
    return tuple(out)


def rule(base: bytes | None, examples: Sequence[bytes]) -> Rule:
    """What the references (the base, then the examples) all share. An unreadable reference is not counted."""
    outs: list[Outline] = []
    for data in ([base] if base is not None else []) + list(examples):
        try:
            outs.append(outline(data))
        except Unreadable:
            continue
    names = [{h.name for h in o.raw if isinstance(h, Heading)} for o in outs]
    shaped = []
    for i, o in enumerate(outs):
        others = frozenset().union(*(n for j, n in enumerate(names) if j != i))
        shaped.append(sections(o.raw, others))
    seqs = [tuple(s.name for s in secs if s.heading) for secs in shaped]
    common = set(seqs[0]).intersection(*seqs[1:]) if seqs else set()
    fixed = tuple(sorted(common, key=_first(seqs[0]).__getitem__)) if seqs else ()
    places = [_first(s) for s in seqs]
    before = frozenset((a, b) for a in fixed for b in fixed if a != b and all(p[a] < p[b] for p in places))
    said = tuple((n, next(s.heading.said for s in shaped[0] if s.heading and s.name == n)) for n in fixed)
    closed = len(seqs) >= 2 and all(s == seqs[0] for s in seqs)
    return Rule(len(outs), fixed, said, before, closed, _table_rules(shaped, fixed))


# -- the differences ----------------------------------------------------------------------------------------------


def _q(text: str, room: int = QUOTE) -> str:
    return f'"{text}"' if len(text) <= room else f'"{text[: room - 3].rstrip()}..."'


def _fit(say: str) -> str:
    return say if len(say) <= SAY else say[: SAY - 3].rstrip() + "..."


@dataclass
class _Draft:
    heads: list[Heading]
    place: dict[str, int]
    renamed: dict[str, Heading]


def _slots(heads: list[Heading], fixed: set[str]) -> dict[tuple[str | None, str | None], list[int]]:
    """Each unknown heading's index, grouped by the fixed headings present on either side of it."""
    out: dict[tuple[str | None, str | None], list[int]] = {}
    for i, h in enumerate(heads):
        if h.name in fixed:
            continue
        prev = next((x.name for x in reversed(heads[:i]) if x.name in fixed), None)
        nxt = next((x.name for x in heads[i + 1 :] if x.name in fixed), None)
        out.setdefault((prev, nxt), []).append(i)
    return out


def _renamed(heads: list[Heading], place: dict[str, int], r: Rule) -> dict[str, Heading]:
    missing = [n for n in r.fixed if n not in place]
    out: dict[str, Heading] = {}
    for (prev, nxt), idxs in _slots(heads, set(r.fixed)).items():
        fits = [m for m in missing if (prev is None or (prev, m) in r.before) and (nxt is None or (m, nxt) in r.before)]
        if len(idxs) == 1 and len(fits) == 1 and fits[0] not in out:
            out[fits[0]] = heads[idxs[0]]
    return out


def _section_differences(d: _Draft, r: Rule) -> list[Difference]:
    out: list[Difference] = []
    for name in r.fixed:
        words = _q(r.words(name))
        if name in d.renamed:
            h = d.renamed[name]
            say = f"Paragraph {h.paragraph}'s heading stands where the library's {words} goes; use the library's words."
            out.append(Difference("section_renamed", name, None, _fit(say), h.paragraph, r.soft))
        elif name not in d.place:
            after = [d.place[q] for (m, q) in r.before if m == name and q in d.place]
            at = d.heads[min(after)].paragraph if after else 0
            where = f" (it belongs before paragraph {at})" if at else ""
            say = f"The library's heading {words} is missing; every library paper has it{where}."
            out.append(Difference("section_missing", name, None, _fit(say), at, r.soft))
    for name in (n for n in r.fixed if n in d.place):
        early = next((a for a in r.fixed if (a, name) in r.before and d.place.get(a, -1) > d.place[name]), None)
        if early is not None:
            h = d.heads[d.place[name]]
            say = (f"{_q(r.words(name), 50)} (paragraph {h.paragraph}) comes before {_q(r.words(early), 50)} here; "
                   f"every library paper puts {_q(r.words(early), 50)} first.")  # fmt: skip
            out.append(Difference("section_reordered", name, None, _fit(say), h.paragraph, r.soft))
    used = {h.paragraph for h in d.renamed.values()}
    for h in d.heads if r.closed else ():
        if h.name not in r.fixed and h.paragraph not in used:
            say = f"Paragraph {h.paragraph} adds the heading {_q(h.said)}; every library paper has the same headings."
            out.append(Difference("section_added", h.name, None, _fit(say), h.paragraph, r.soft))
    return out


def _table_difference(tr: TableRule, mine: TableShape, r: Rule) -> Difference | None:
    where = "the opening" if not tr.section else _q(r.words(tr.section), 50)
    lead = f"Table {tr.ordinal + 1} under {where} (after paragraph {mine.paragraph})"
    header_off = tr.header and mine.header and tr.header != mine.header
    count_off = tr.columns is not None and tr.columns != mine.columns
    shapes_off = tr.header == () and not mine.header and tr.shapes is not None and tr.shapes != mine.shapes
    if header_off or count_off or shapes_off:
        want = f": {_q(' | '.join(tr.header), 70)}" if tr.header else ""
        say = f"{lead} has {mine.columns} columns; the library's has {tr.columns or 'other'}{want}."
        return Difference("table_columns_differ", tr.section, tr.ordinal, _fit(say), mine.paragraph, r.soft)
    if tr.first not in (None, EMPTY) and mine.first != tr.first:
        say = f"{lead} lists its rows by {SAID[mine.first]}; the library's lists them by {SAID[tr.first or EMPTY]}."
        return Difference("table_rows_keyed_differently", tr.section, tr.ordinal, _fit(say), mine.paragraph, r.soft)
    return None


def _table_differences(secs: tuple[Section, ...], d: _Draft, r: Rule) -> list[Difference]:
    by_name = {}
    for s in secs:
        by_name.setdefault(s.name, s)
    for name, h in d.renamed.items():
        by_name[name] = next(s for s in secs if s.heading is not None and s.heading.paragraph == h.paragraph)
    out: list[Difference] = []
    for tr in r.tables:
        sec = by_name.get(tr.section)
        if sec is None:
            continue  # its heading is missing, which is said once
        if tr.ordinal >= len(sec.tables):
            at = sec.heading.paragraph if sec.heading else 0
            where = "the opening" if not tr.section else f"the heading {_q(r.words(tr.section), 50)}"
            say = f"The library has table {tr.ordinal + 1} under {where}; it is missing here."
            out.append(Difference("table_missing", tr.section, tr.ordinal, _fit(say), at, r.soft))
        elif (found := _table_difference(tr, sec.tables[tr.ordinal], r)) is not None:
            out.append(found)
    return out


def _found(o: Outline, r: Rule) -> list[Difference]:
    secs = sections(o.raw, frozenset(r.fixed))
    heads = [s.heading for s in secs if s.heading]
    place = _first([h.name for h in heads])
    d = _Draft(heads, place, _renamed(heads, place, r))
    return _section_differences(d, r) + _table_differences(secs, d, r)


def differences(draft: bytes, rule: Rule, live: bytes | None = None) -> list[Difference]:
    """How ``draft`` departs from ``rule``. ``live``: the delivered paper a revision revises; a difference it already
    has is not returned again."""
    try:
        found = _found(outline(draft), rule)
    except Unreadable:
        say = "The draft could not be read as a Word document, or it has no words."
        return [Difference("unreadable", "", None, say, 0, True)]
    if live is None:
        return found
    try:
        old = {x.key for x in _found(outline(live), rule)}
    except Unreadable:
        old = set()
    return [x for x in found if x.key not in old]


__all__ = ["CODES", "Difference", "Heading", "Outline", "Rule", "Section", "TableRule", "Unreadable",
           "differences", "heading_name", "outline", "rule", "sections"]  # fmt: skip
