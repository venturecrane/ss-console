"""Whether a drafted Word file has the firm's structure: its sections in the firm's order and its tables built
the firm's way, measured against the firm's own form and finished examples.

WHY (2026-12-21). format_named.py measures look only and reads no words (a format_measure Line has no text), so a
draft that had the firm's form in hand and added a section of its own, or built a list table on the wrong thing
(three rows keyed by a letter where the firm's example lists twenty-odd rows keyed by a name), was filed. This
reads the words of headings, and of tables' header rows and first columns, and nothing else.

Nothing here knows a kind of document, a heading or a firm. What is held comes only from the references (the base
and the examples): a heading every reference carries is fixed, and words of it that vary between them (a party's
name in the middle, a tail) are held to nothing; one that varies wholly is never held; a heading that carries a
date is one paper's own and never held; numbers are one "#" however written. The order every reference shares is
held; a table every reference has under a fixed heading is held to the header words and the shapes that every
reference with rows shares. With one reference nothing is proven, so every difference is soft. Headings inside
text boxes, shapes and headers or footers are not read (Word keeps them outside the body). A header of two rows is
read as its first row. The standard library only, as format_measure.py.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from packs.law_ca.documents import format_measure as fm
from packs.law_ca.documents import structure_tables as tb
from packs.law_ca.documents.format_named import HEADING_WORDS
from packs.law_ca.documents.format_named import _heading as _heading_line
from packs.law_ca.documents.structure_tables import TableRule, TableShape, dated, key, plain, table_shape

_W = fm.fc.W
CODES = ("section_added", "section_missing", "section_reordered", "section_renamed", "table_missing",
         "table_added", "table_columns_differ", "table_rows_keyed_differently", "unreadable")  # fmt: skip
#: The longest run of headings that repeats as a block (a question, then its response, then a note).
BLOCK = 4
#: The most words a heading may differ by in its middle (a party's name) or add at its end and stay the same one.
MIDDLE, TAIL = 4, 2
#: The most characters of a heading quoted in a sentence.
QUOTE = 60
SAY = 160

_ROMAN = re.compile(r"m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})")
_LEAD = re.compile(r"\(?([a-z]|[ivxlcdm]{1,7}|\d+(?:\.\d+)*\.?)[.):]\s*(?=\S)")
_TRAIL = " .:;,-"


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
class Fixed:
    """A heading every reference carries: its name (the first reference's), and, where the references word it
    differently, the words they share at its start and its end (the rest varies)."""

    name: str
    said: str
    start: tuple[str, ...] = ()
    end: tuple[str, ...] = ()
    varies: bool = False
    beside_variable: bool = False  # a reference has a heading of its own just before or after it


@dataclass(frozen=True)
class Rule:
    references: int
    fixed: tuple[str, ...]  # in the first reference's order
    said: tuple[tuple[str, str], ...]  # each fixed name and its words as the library types them
    before: frozenset[tuple[str, str]]  # (a, b): every reference puts a before b
    closed: bool
    tables: tuple[TableRule, ...]
    patterns: tuple[Fixed, ...] = ()
    counts: tuple[tuple[str, int], ...] = ()  # each section whose references all have the same number of tables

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
    detail: str = ""  # what tells two differences of one code and place apart: a revision's key carries it

    @property
    def key(self) -> tuple[str, str, int | None, str]:
        return (self.code, self.section, self.table, self.detail)


# -- headings -----------------------------------------------------------------------------------------------------


def heading_name(text: str) -> str:
    """A heading's words as compared: plain, its leading numbering ("I.", "1.", "A)", "(b)") and trailing
    punctuation gone, every number (digits, a number word, an ordinal) one "#"."""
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
    """A Word file's headings and the tables under each. A line that carries a date is one paper's own, never a
    heading. Raises Unreadable."""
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
        if any(c.isalpha() for c in name) and not dated(text) and _is_heading(file.lines(el), text):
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


# -- one heading in other words -----------------------------------------------------------------------------------


def _ends(a: Sequence[str], b: Sequence[str]) -> tuple[int, int]:
    """How many words ``a`` and ``b`` share at their start, and then at their end."""
    p = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    room = min(len(a), len(b)) - p
    s = next((i for i in range(room) if a[-1 - i] != b[-1 - i]), room)
    return p, s


def alike(a: str, b: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """The words two wordings of one heading share at the start and the end, where they differ only in their middle
    (a party's name) or by a short tail; None when they are other headings. Their first word must be the same."""
    ta, tb_ = a.split(), b.split()
    p, s = _ends(ta, tb_)
    if p < 1 or ta == tb_:
        return None
    mid = max(len(ta), len(tb_)) - p - s
    if s == 0 and min(len(ta), len(tb_)) == p:  # one is the other with a tail
        return (tuple(ta[:p]), ()) if mid <= TAIL else None
    return (tuple(ta[:p]), tuple(ta[len(ta) - s :])) if p + s >= 2 and mid <= MIDDLE else None


def fits(name: str, f: Fixed) -> bool:
    """Whether a heading named ``name`` is the fixed heading ``f``: its words, its words with a short tail, or,
    where the references word it differently, its shared start and end around a short middle."""
    if name == f.name:
        return True
    t = name.split()
    if alike(name, f.name) is not None and alike(name, f.name) == (tuple(f.name.split()), ()):
        return True  # the fixed heading with a short tail
    if not f.varies or len(t) < len(f.start) + len(f.end):
        return False
    middle = len(t) - len(f.start) - len(f.end)
    return tuple(t[: len(f.start)]) == f.start and tuple(t[len(t) - len(f.end) :]) == f.end and middle <= MIDDLE


def canonical(secs: Sequence[Section], patterns: Sequence[Fixed]) -> tuple[Section, ...]:
    """``secs`` with each heading that is a fixed heading in other words named as the fixed heading."""
    out = []
    for s in secs:
        h = s.heading
        f = next((f for f in patterns if h is not None and f.name == h.name), None)
        f = f or next((f for f in patterns if h is not None and fits(h.name, f)), None)
        out.append(Section(Heading(f.name, h.said, h.paragraph, h.repeating), s.tables) if h and f else s)
    return tuple(out)


# -- the rule -----------------------------------------------------------------------------------------------------


def _first(seq: Sequence[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for n, name in enumerate(seq):
        out.setdefault(name, n)
    return out


def _patterns(seqs: list[list[str]], said: dict[str, str]) -> list[Fixed]:
    """Each heading of the first reference that every other reference carries, in its words or in other words of
    the same heading (alike); a heading with no counterpart in one of them is not fixed."""
    out = []
    for name in _first(seqs[0]):
        start, end, varies = tuple(name.split()), (), False
        for seq in seqs[1:]:
            if name in seq:
                continue
            got = [w for x in seq if x not in seqs[0] and (w := alike(name, x)) is not None]
            if len(got) != 1:
                break
            start, end, varies = _shorter(start, got[0][0]), _shorter_end(end, got[0][1], varies), True
        else:
            out.append(Fixed(name, said[name], start, end if varies else (), varies))
    return out


def _shorter(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[str, ...]:
    return a[: _ends(a, b)[0]]


def _shorter_end(a: tuple[str, ...], b: tuple[str, ...], seen: bool) -> tuple[str, ...]:
    if not seen:
        return b
    s = _ends(tuple(reversed(a)), tuple(reversed(b)))[0]
    return a[len(a) - s :] if s else ()


def _beside(seqs: list[list[str]], fixed: set[str]) -> set[str]:
    """The fixed headings that some reference has a heading of its own just before or after."""
    out: set[str] = set()
    for seq in seqs:
        for i, name in enumerate(seq):
            if name not in fixed:
                out |= {x for x in (seq[i - 1] if i else None, seq[i + 1] if i + 1 < len(seq) else None) if x}
    return out & fixed


def _table_rules(shaped: list[tuple[Section, ...]], fixed: tuple[str, ...]) -> tuple[tuple[TableRule, ...], tuple]:
    out: list[TableRule] = []
    counts: list[tuple[str, int]] = []
    for name in ("", *fixed):
        under = [next(s.tables for s in secs if s.name == name) for secs in shaped]
        if len({len(t) for t in under}) == 1:
            counts.append((name, len(under[0])))
        out += [tb.table_rule(name, k, [t[k] for t in under]) for k in range(min(len(t) for t in under))]
    return tuple(out), tuple(counts)


def rule(base: bytes | None, examples: Sequence[bytes]) -> Rule:
    """What the references (the base, then the examples) all share. An unreadable reference is not counted."""
    outs: list[Outline] = []
    for data in ([base] if base is not None else []) + list(examples):
        try:
            outs.append(outline(data))
        except Unreadable:
            continue
    if not outs:
        return Rule(0, (), (), frozenset(), False, ())
    names = [{h.name for h in o.raw if isinstance(h, Heading)} for o in outs]
    shaped = []
    for i, o in enumerate(outs):
        others = frozenset().union(*(n for j, n in enumerate(names) if j != i))
        shaped.append(sections(o.raw, others))
    said = {s.name: s.heading.said for s in reversed(shaped[0]) if s.heading}
    pats = _patterns([[s.name for s in secs if s.heading] for secs in shaped], said)
    shaped = [canonical(secs, pats) for secs in shaped]
    seqs = [[s.name for s in secs if s.heading] for secs in shaped]
    fixed = tuple(f.name for f in pats)
    beside = _beside(seqs, set(fixed))
    pats = [Fixed(f.name, f.said, f.start, f.end, f.varies, f.name in beside) for f in pats]
    places = [_first(s) for s in seqs]
    before = frozenset((a, b) for a in fixed for b in fixed if a != b and all(p[a] < p[b] for p in places))
    closed = len(seqs) >= 2 and all(s == seqs[0] for s in seqs)
    tables, counts = _table_rules(shaped, fixed)
    return Rule(len(outs), fixed, tuple((f.name, f.said) for f in pats), before, closed, tables, tuple(pats), counts)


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
    """A missing fixed heading whose slot holds exactly one unknown heading, where no reference has a heading of its
    own beside it (there the unknown one may be the draft's own, and the fixed one is simply missing)."""
    own = {f.name for f in r.patterns if f.beside_variable}
    missing = [n for n in r.fixed if n not in place and n not in own]
    out: dict[str, Heading] = {}
    for (prev, nxt), idxs in _slots(heads, set(r.fixed)).items():
        fits_ = [
            m for m in missing if (prev is None or (prev, m) in r.before) and (nxt is None or (m, nxt) in r.before)
        ]
        if len(idxs) == 1 and len(fits_) == 1 and fits_[0] not in out:
            out[fits_[0]] = heads[idxs[0]]
    return out


def _section_differences(d: _Draft, r: Rule) -> list[Difference]:
    out: list[Difference] = []
    for name in r.fixed:
        words = _q(r.words(name))
        if name in d.renamed:
            h = d.renamed[name]
            say = f"Paragraph {h.paragraph}'s heading stands where the library's {words} goes; use the library's words."
            out.append(Difference("section_renamed", name, None, _fit(say), h.paragraph, r.soft, h.name))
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
            out.append(Difference("section_reordered", name, None, _fit(say), h.paragraph, r.soft, early))
    used = {h.paragraph for h in d.renamed.values()}
    for h in d.heads if r.closed else ():
        if h.name not in r.fixed and h.paragraph not in used:
            say = f"Paragraph {h.paragraph} adds the heading {_q(h.said)}; every library paper has the same headings."
            out.append(Difference("section_added", h.name, None, _fit(say), h.paragraph, r.soft))
    return out


def _by_section(secs: tuple[Section, ...], d: _Draft) -> dict[str, Section]:
    by_name: dict[str, Section] = {}
    for s in secs:
        by_name.setdefault(s.name, s)
    for name, h in d.renamed.items():
        by_name[name] = next(s for s in secs if s.heading is not None and s.heading.paragraph == h.paragraph)
    return by_name


def _where(section: str, r: Rule) -> str:
    return "the opening" if not section else _q(r.words(section), 50)


def _table_differences(secs: tuple[Section, ...], d: _Draft, r: Rule) -> list[Difference]:
    out: list[Difference] = []
    counts = dict(r.counts)
    for name, sec in _by_section(secs, d).items():
        rules = [t for t in r.tables if t.section == name]
        if name not in counts and not rules:
            continue
        pairs = tb.paired(rules, sec.tables)
        for t in rules:
            if t.ordinal not in pairs:
                at = sec.heading.paragraph if sec.heading else 0
                say = f"The library has table {t.ordinal + 1} under {_where(name, r)}; it is missing here."
                out.append(Difference("table_missing", name, t.ordinal, _fit(say), at, r.soft))
                continue
            mine = sec.tables[pairs[t.ordinal]]
            off = tb.compared(t, mine)
            if off is not None:
                say = f"Table {t.ordinal + 1} under {_where(name, r)} (after paragraph {mine.paragraph}) {off.say}"
                out.append(
                    Difference(off.code, name, t.ordinal, _fit(say), mine.paragraph, r.soft or off.soft, off.detail)
                )
        if name in counts and len(sec.tables) > counts[name]:
            for j in sorted(set(range(len(sec.tables))) - set(pairs.values())):
                mine = sec.tables[j]
                say = (f"A table after paragraph {mine.paragraph} under {_where(name, r)} is one the library's papers "
                       f"do not have there.")  # fmt: skip
                detail = f"{mine.columns}:{'|'.join(mine.top)}"
                out.append(Difference("table_added", name, j, _fit(say), mine.paragraph, True, detail))
    return out


def _found(o: Outline, r: Rule) -> list[Difference]:
    secs = canonical(sections(o.raw, frozenset(r.fixed)), r.patterns)
    heads = [s.heading for s in secs if s.heading]
    place = _first([h.name for h in heads])
    d = _Draft(heads, place, _renamed(heads, place, r))
    return _section_differences(d, r) + _table_differences(secs, d, r)


def differences(draft: bytes, rule: Rule, live: bytes | None = None) -> list[Difference]:
    """How ``draft`` departs from ``rule``. ``live``: the delivered paper a revision revises; a difference it already
    has (the same code, place and detail) is not returned again, and a new one of the same code and place is."""
    try:
        found = _found(outline(draft), rule)
    except Unreadable:
        say = "The draft could not be read as a Word document, or it has no words."
        return [Difference("unreadable", "", None, say, 0, True)]
    if live is None:
        return found
    try:
        old = Counter(x.key for x in _found(outline(live), rule))
    except Unreadable:
        old = Counter()
    out = []
    for x in found:
        if old[x.key]:
            old[x.key] -= 1
        else:
            out.append(x)
    return out


def held_share(o: Outline, r: Rule) -> float:
    """The share of the rule's fixed headings the outline carries, in their words or other words of them."""
    if not r.fixed:
        return 1.0
    heads = {s.name for s in canonical(sections(o.raw, frozenset(r.fixed)), r.patterns) if s.heading}
    return len(heads & set(r.fixed)) / len(r.fixed)


__all__ = ["CODES", "Difference", "Fixed", "Heading", "Outline", "Rule", "Section", "TableRule", "Unreadable",
           "alike", "canonical", "differences", "fits", "heading_name", "held_share", "outline", "rule",
           "sections"]  # fmt: skip
