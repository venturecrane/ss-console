"""Each difference between a drafted Word file's formatting and ONE finished example's, named so it can be fixed.

WHY (2026-12-16). A demand letter rehearsed on the workspace was right on substance and differed from its
attorney's own signed demand in 12 ways. The two checks (format_check.py, format_strict.py) answer only that
something differs, and the strict one also fires between two of the firm's own finals, so the agent that had to
fix it was told nothing it could act on. This says what differs: the page, the headers and footers, the body
text, the headings, the tables, and the opening and closing blocks, each by its place and its property.

It measures structure only (format_measure.py): no kind of document, section title or phrase is named here, and
no word of either document is in what it returns. It decides nothing: the caller passes the list on.

    python -m packs.law_ca.documents.format_named <draft.docx> <reference.docx>

prints one difference a line and their count.
"""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packs.law_ca.documents.format_measure import (
    ALL, BLANK, EMPHASIS, GAP_PT, LINE_PT, NONE, PART, SPACE, Cell, Line, Measure, Table, measure, usual,
)  # fmt: skip

#: Two lengths this close, in twentieths of a point, are the same (a hundredth of an inch and a half).
LENGTH = 20
INDENT = 360  # a quarter of an inch
HEADING_WORDS = 20
#: What pairing two groups of lines costs against leaving one of them out (``_pair``).
LEFT_OUT = 1.6
#: How a part of the example's that the draft lacks is said.
MISSING = " is missing here"
#: How far past the example's own share the share of a draft's paragraphs set unlike the usual one must be to be said;
#: and how many of their numbers are.
ODD, NUMBERS = 0.1, 3


def differences(draft: bytes, reference: bytes) -> list[str]:
    """Every named difference of ``draft`` from ``reference``, both Word files' bytes; [] when there is none, or
    when either cannot be read (``measure`` tells which)."""
    mine, theirs = measure(draft), measure(reference)
    return [] if mine is None or theirs is None else compared(mine, theirs)


def compared(mine: Measure, theirs: Measure, live: Measure | None = None) -> list[str]:
    """``live``: the version a new one is built on, whose own odd paragraphs (``_odd``) are not the new one's."""
    out = _page(mine, theirs)
    (head, body, tail), (their_head, their_body, their_tail) = _parts(mine.lines), _parts(theirs.lines)
    if body and their_body:
        out += _block("opening block", head, their_head)
        closing, stands = _closing(mine, theirs, (body, tail), (their_body, their_tail))
        # What follows the closing block, a verification page, has no counterpart in the example to be held to.
        before = body[: next((n for n, x in enumerate(body) if stands and x is stands[0]), None)]
        out += _body(before, their_body, _parts(live.lines)[1] if live is not None else [])
        out += _headings(body, their_body) + closing
    return out + _tables(mine.tables, theirs.tables)


def _is(where: str, mine: str, theirs: str) -> str:
    return f"{where}: {mine} here; {theirs} in the example"


def _inches(twentieths: float) -> str:
    return f"{twentieths / 1440:.2f}".rstrip("0").rstrip(".") + " inches"


def _font(value: str) -> str:
    return value or "Word's default font"


def _points(value: float) -> str:
    return f"{value:g} pt"


def _count(value: float) -> str:
    n = round(value * 2) / 2
    return "no space" if n == 0 else f"{n:g} blank line{'' if n == 1 else 's'}"


# -- the page ---------------------------------------------------------------------------------------------------


def _page(mine: Measure, theirs: Measure) -> list[str]:
    out = [_is(k, _inches(mine.page[k]), _inches(v)) for k, v in theirs.page.items()
           if k in mine.page and abs(mine.page[k] - v) > LENGTH]  # fmt: skip
    return out + [_is(k, mine.header.get(k, "nothing"), v) for k, v in theirs.header.items()
                  if mine.header.get(k, "nothing") != v]  # fmt: skip


# -- the parts of a document ------------------------------------------------------------------------------------


def _parts(lines: list[Line]) -> tuple[list[Line], list[Line], list[Line]]:
    """(the lines before the first paragraph of body text, through the last one, after it)."""
    at = [i for i, x in enumerate(lines) if x.body]
    return (lines[: at[0]], lines[at[0] : at[-1] + 1], lines[at[-1] + 1 :]) if at else ([], [], [])


@dataclass
class Gap:
    blanks: int = 0
    space: float = 0.0

    @property
    def lines(self) -> float:
        return self.blanks + self.space / LINE_PT

    @property
    def kind(self) -> str | None:
        return BLANK if self.blanks else SPACE if self.space >= GAP_PT else None


def _spaced(lines: list[Line]) -> list[tuple[Line, Gap]]:
    """Each line that says something, with the gap above it: the blank lines, and the space after the paragraph
    above and before this one."""
    out: list[tuple[Line, Gap]] = []
    blanks, after = 0, 0.0
    for x in lines:
        if not x.words:
            blanks, after = blanks + 1, max(after, x.before + x.after)
            continue
        out.append((x, Gap(blanks, after + x.before)))
        blanks, after = 0, x.after
    return out


# -- body text --------------------------------------------------------------------------------------------------


def _body(mine: list[Line], theirs: list[Line], live: list[Line]) -> list[str]:
    a, b = [x for x in mine if x.body], [x for x in theirs if x.body]
    says: list[tuple[str, Callable[[Line], Any], Callable[[Any], str]]] = [
        ("font", lambda x: x.font, _font),
        ("size", lambda x: x.size, _points),
        ("line spacing", lambda x: x.spacing, lambda v: f"{v:g}"),
        ("alignment", lambda x: x.align, str),
        ("first line indent", lambda x: round(x.first / INDENT) * INDENT, _inches),
        ("left indent", lambda x: round(x.indent / INDENT) * INDENT, _inches),
    ]
    out = []
    for name, value, said in says:
        was, want = usual([value(x) for x in a]), usual([value(x) for x in b])
        if was != want:
            out.append(_is(f"body text {name}", said(was), said(want)))
        elif name in ("font", "size", "alignment"):  # a quoted block's indents and spacing rightly differ
            out += _odd(f"body text {name}", a, [b, [x for x in live if x.body]], value, said)
    return out + _method("body text", _between(mine), _between(theirs))


def _odd(where: str, mine: list[Line], others: list[list[Line]], value: Callable[[Line], Any],
         said: Callable[[Any], str]) -> list[str]:  # fmt: skip
    """The paragraphs set another way than the example's usual one, when their share is clearly above its own.
    ``others``: the example, and the live version's."""
    want = usual([value(x) for x in others[0]])
    (odd, many), theirs, live = ((_set_apart(x, value, want), len({y.number for y in x})) for x in (mine, *others))
    share = max(len(o) / n if n else 0.0 for o, n in (theirs, live))
    if len(odd) < 2 or len(odd) / many - share <= ODD:
        return []
    ways = " or ".join(dict.fromkeys(said(v) for v in odd.values()))
    at, more = [str(n) for n in list(odd)[:NUMBERS]], len(odd) - NUMBERS
    numbers = f"{', '.join(at)} and {more} more" if more > 0 else " and ".join([", ".join(at[:-1]), at[-1]])
    own = f"{len(theirs[0])} of {theirs[1]} {'is' if len(theirs[0]) == 1 else 'are'} not"
    return [f"{where}: {len(odd)} of {many} paragraphs are {ways}; the example is {said(want)} ({own}). Paragraphs "
            f"{numbers}, counting every one outside tables, blank ones too"]  # fmt: skip


def _set_apart(lines: list[Line], value: Callable[[Line], Any], want: Any) -> dict[int, Any]:
    """Each paragraph of body text with a line not set as ``want``, by its number, and how it is set."""
    out: dict[int, Any] = {}
    for x in lines:
        if value(x) != want:
            out.setdefault(x.number, value(x))
    return out


def _between(lines: list[Line]) -> list[Gap]:
    """The gaps between two paragraphs of body text that stand next to each other."""
    spaced = _spaced(lines)
    return [gap for (above, _g), (x, gap) in zip(spaced, spaced[1:], strict=False) if above.body and x.body]


def _method(where: str, mine: list[Gap], theirs: list[Gap]) -> list[str]:
    """How a part is spaced: by blank lines or by paragraph spacing, else how much."""
    was, want = usual([g.kind for g in mine]), usual([g.kind for g in theirs])
    if was != want and mine and theirs:
        return [
            _is(f"{where} spacing", was or "nothing between its paragraphs", want or "nothing between its paragraphs")
        ]
    size = [usual([round(g.lines * 2) / 2 for g in gaps if g.kind == want]) for gaps in (mine, theirs)]
    if want and None not in size and size[0] != size[1]:
        return [_is(f"{where} spacing", _count(size[0]), _count(size[1]))]
    return []


# -- headings ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Look:
    emphasis: tuple[str, ...]
    align: str

    @classmethod
    def of(cls, x: Line) -> Look:
        return cls(tuple(x.emphasis.get(k, NONE) for k in EMPHASIS), x.align)

    def say(self) -> str:
        marks = [k if v == ALL else f"{k} in part" for k, v in zip(EMPHASIS, self.emphasis, strict=True) if v != NONE]
        return ", ".join([*(marks or ["plain"]), self.align])


def _heading(x: Line) -> bool:
    return 0 < x.words <= HEADING_WORDS and not x.table and (x.level or x.emphatic)


def _headings(mine: list[Line], theirs: list[Line]) -> list[str]:
    a, b = [p for p in _spaced(mine) if _heading(p[0])], [p for p in _spaced(theirs) if _heading(p[0])]
    if not b:
        return []
    if not a:
        return [_is("headings", "none", f"{len(b)}, {_looks([x for x, _g in b])}")]
    known = {Look.of(x) for x, _g in b}
    other = [x for x, _g in a if Look.of(x) not in known]
    out = [_is("headings", f"{len(other)} of {len(a)} {_looks(other)}", _looks([x for x, _g in b]))] if other else []
    for name, value, said in (("size", lambda x: x.size, _points), ("font", lambda x: x.font, _font)):
        was, want = usual([value(x) for x, _g in a]), usual([value(x) for x, _g in b])
        if was != want:
            out.append(_is(f"heading {name}", said(was), said(want)))
    for name, gaps in (("above", (_above(a), _above(b))), ("below", (_below(mine), _below(theirs)))):
        if None not in gaps and abs(gaps[0] - gaps[1]) >= 0.5:
            out.append(_is(f"space {name} a heading", _count(gaps[0]), _count(gaps[1])))
    return out


def _looks(lines: list[Line]) -> str:
    return " or ".join(dict.fromkeys(Look.of(x).say() for x in lines))


def _above(heads: list[tuple[Line, Gap]]) -> Any:
    return usual([round(g.lines * 2) / 2 for _x, g in heads])


def _below(lines: list[Line]) -> Any:
    spaced = _spaced(lines)
    return usual([round(g.lines * 2) / 2 for (x, _g), (y, g) in zip(spaced, spaced[1:], strict=False)
                  if _heading(x) and not _heading(y)])  # fmt: skip


# -- the opening and closing blocks -----------------------------------------------------------------------------


@dataclass
class Group:
    """Lines standing together, with no gap between them."""

    lines: list[Line] = field(default_factory=list)

    def mark(self, key: str) -> str:
        seen = {x.emphasis.get(key, NONE) for x in self.lines}
        return seen.pop() if len(seen) == 1 else PART

    @property
    def table(self) -> bool:
        return self.lines[0].table

    @property
    def align(self) -> str:
        return usual([x.align for x in self.lines])

    @property
    def indent(self) -> int:
        return usual([x.indent for x in self.lines])

    @property
    def shapes(self) -> set[str]:
        return {x.shape for x in self.lines if x.shape}

    def say(self) -> str:
        if self.table:
            return "a table"
        marks = [k if self.mark(k) == ALL else f"{k} in part" for k in EMPHASIS if self.mark(k) != NONE]
        many = "1 line" if len(self.lines) == 1 else f"{len(self.lines)} lines"
        return ", ".join([many, *sorted(self.shapes), *(marks or ["plain"]), self.align])


def _groups(lines: list[Line]) -> list[Group]:
    out: list[Group] = []
    for x, gap in _spaced(lines):
        if not out or gap.kind is not None or x.table or out[-1].table:
            out.append(Group())
        out[-1].lines.append(x)
    return out


def _cost(a: Group, b: Group) -> float:
    """How unlike two groups are: an emphasis, the alignment, one line against several, a line's shape."""
    if a.table != b.table:
        return 9.0
    cost = 0.5 * sum(a.mark(k) != b.mark(k) for k in EMPHASIS) + 0.5 * (a.align != b.align)
    cost += (len(a.lines) == 1) != (len(b.lines) == 1)
    cost += 0.4 * (any(x.digits for x in a.lines) != any(x.digits for x in b.lines))
    return cost + 2.0 * bool(a.shapes ^ b.shapes)


def _pair(a: list[Group], b: list[Group]) -> list[tuple[int | None, int | None]]:
    """The two blocks' groups paired in order, at the least cost; None where one has no counterpart."""
    best: dict[tuple[int, int], tuple[float, list[tuple[int | None, int | None]]]] = {(0, 0): (0.0, [])}
    for i in range(len(a) + 1):
        for j in range(len(b) + 1):
            ways = [best[i, j]] if (i, j) == (0, 0) else []
            if i and j:
                cost, path = best[i - 1, j - 1]
                ways.append((cost + _cost(a[i - 1], b[j - 1]), [*path, (i - 1, j - 1)]))
            if i:
                cost, path = best[i - 1, j]
                ways.append((cost + LEFT_OUT, [*path, (i - 1, None)]))
            if j:
                cost, path = best[i, j - 1]
                ways.append((cost + LEFT_OUT, [*path, (None, j - 1)]))
            best[i, j] = min(ways, key=lambda w: w[0])
    return best[len(a), len(b)][1]


def _block(where: str, mine: list[Line], theirs: list[Line]) -> list[str]:
    a, b = _groups(mine), _groups(theirs)
    if not b:
        return []
    out = _method(where, _inner(mine), _inner(theirs))
    for prop, value, said in (("size", lambda x: x.size, _points), ("font", lambda x: x.font, _font)):
        was = usual([value(x) for x in mine if x.words and not x.table])
        want = usual([value(x) for x in theirs if x.words and not x.table])
        if None not in (was, want) and was != want:
            out.append(_is(f"{where} {prop}", said(was), said(want)))
    shapes = {s for g in a for s in g.shapes}
    for i, j in _pair(a, b):
        if j is None:
            continue  # a group only the draft has is the request's, never the format's
        theirs_at = f"{where}, group {j + 1} of the example's {len(b)}"
        if i is None:
            out.append(f"{theirs_at} ({b[j].say()}){MISSING}")
            continue
        out += _group(f"{where}, group {i + 1} of {len(a)}", a[i], b[j])
        out += [f"{theirs_at} has a line that is {s}; none here" for s in sorted(b[j].shapes - shapes)]
    return out


def _closing(mine: Measure, theirs: Measure, rest: tuple[list[Line], list[Line]],
             their_rest: tuple[list[Line], list[Line]]) -> tuple[list[str], list[Line]]:  # fmt: skip
    """The example's closing block against the draft's, or against the same block where it stands earlier in the draft
    with something after it (a signature with a verification page behind it): all of its groups are there, its tables
    by their shape, and as often as the example has them, so that a table of figures both hold is not taken for it.
    ``rest``: the document from its first paragraph of body text, and what follows its last. (The differences; the
    block's lines where it stands earlier, [] where it is the last thing.)"""
    out = _block("closing block", rest[1], their_rest[1])
    if not out:
        return out, []
    (*earlier, _last), (*before, _end) = (_stretches(*x) for x in (rest, their_rest))
    want = _shapes(theirs, their_rest[1])

    def same(m: Measure, lines: list[Line]) -> tuple[list[str], list[Line]] | None:
        lines = _matched(lines, their_rest[1])
        found = _block("closing block", lines, their_rest[1])
        there = not any(MISSING in d for d in found) and not want - _shapes(m, lines)
        return (found, lines) if there else None

    held = [found for lines in earlier if (found := same(mine, lines)) is not None]
    if len(held) > sum(same(theirs, lines) is not None for lines in before):
        return min([(out, []), *held], key=lambda x: len(x[0]))
    return out, []


def _matched(lines: list[Line], theirs: list[Line]) -> list[Line]:
    """The lines from the first group that has a counterpart to the last: the title of the page behind a signature is
    no part of it, and its spacing is not the signature's."""
    groups = _groups(lines)
    held = [x for i, j in _pair(groups, _groups(theirs)) if i is not None and j is not None for x in groups[i].lines]
    if not held:
        return []
    first, last = (next(n for n, x in enumerate(lines) if x is end) for end in (held[0], held[-1]))
    return lines[first : last + 1]


def _stretches(body: list[Line], tail: list[Line]) -> list[list[Line]]:
    """What stands between one paragraph of body text and the next, and, last, after the last one."""
    out: list[list[Line]] = [[]]
    for x in body:
        if x.body:
            out.append([])
        else:
            out[-1].append(x)
    return [*(x for x in out if any(line.words for line in x)), tail]


def _shapes(m: Measure, lines: list[Line]) -> Counter[tuple[int, int, str, str]]:
    """The shapes of the tables among some of a document's lines: rows, columns, and which lines are drawn."""
    at = {id(x): t for x, t in zip((x for x in m.lines if x.table), m.tables, strict=True)}
    return Counter(
        (len(t.rows), t.columns, _ruled(t, "top", "bottom", "insideH"), _ruled(t, "left", "right", "insideV"))
        for t in (at[id(x)] for x in lines if x.table)
    )


def _inner(lines: list[Line]) -> list[Gap]:
    """The gaps that set a block's groups apart."""
    return [g for _x, g in _spaced(lines)[1:] if g.kind is not None]


def _group(where: str, mine: Group, theirs: Group) -> list[str]:
    if mine.table or theirs.table:
        return []
    said = {NONE: "on no line", PART: "in part", ALL: "throughout"}
    out = [_is(f"{where}, {k}", said[mine.mark(k)], said[theirs.mark(k)]) for k in EMPHASIS
           if mine.mark(k) != theirs.mark(k)]  # fmt: skip
    if mine.align != theirs.align:
        out.append(_is(f"{where}, alignment", mine.align, theirs.align))
    elif abs(mine.indent - theirs.indent) > INDENT:
        out.append(_is(f"{where}, indent", _inches(mine.indent), _inches(theirs.indent)))
    return out


# -- tables -----------------------------------------------------------------------------------------------------


def _tables(mine: list[Table], theirs: list[Table]) -> list[str]:
    if not theirs:
        return []
    out = []
    for n, table in enumerate(mine):
        same = [t for t in theirs if t.columns == table.columns]
        ref = theirs[n] if n < len(theirs) and theirs[n] in same else (same or [theirs[min(n, len(theirs) - 1)]])[0]
        out += _table(f"table {n + 1}", table, ref)
    return out


def _table(where: str, mine: Table, theirs: Table) -> list[str]:
    out = []
    if mine.columns != theirs.columns:
        out.append(_is(f"{where} columns", str(mine.columns), str(theirs.columns)))
    (head, rows), (their_head, their_rows) = _split(mine), _split(theirs)
    for part, a, b in (("header row", head, their_head), ("rows", rows, their_rows)):
        cells, want = [c for r in a for c in r if not c.empty], [c for r in b for c in r if not c.empty]
        if cells and want:
            out += _cells(f"{where} {part}", cells, want)
        out += _aligned(f"{where} {part}", a, b, mine.columns == theirs.columns)
    for way, sides in (("across", ("top", "bottom", "insideH")), ("down", ("left", "right", "insideV"))):
        was, want = _ruled(mine, *sides), _ruled(theirs, *sides)
        if was != want:
            out.append(_is(f"{where} lines {way}", was, want))
    return out


def _split(t: Table) -> tuple[list[list[Cell]], list[list[Cell]]]:
    return t.rows[:1], t.rows[1:]


def _cells(where: str, mine: list[Cell], theirs: list[Cell]) -> list[str]:
    out = []
    values: list[tuple[str, Callable[[Cell], Any], Callable[[Any], str]]] = [
        ("size", lambda c: c.size, _points),
        ("font", lambda c: c.font, _font),
        ("bold", lambda c: c.bold, str),
        ("shading", lambda c: c.fill, lambda v: v or "none"),
    ]
    for name, value, said in values:
        was, want = usual([value(c) for c in mine]), usual([value(c) for c in theirs])
        if was != want:
            out.append(_is(f"{where} {name}", said(was), said(want)))
    return out


def _aligned(where: str, mine: list[list[Cell]], theirs: list[list[Cell]], by_column: bool) -> list[str]:
    """Each column's alignment against the example's same column; with other columns, against any of its."""

    def column(rows: list[list[Cell]], n: int) -> str | None:
        return usual([r[n].align for r in rows if n < len(r) and not r[n].empty])

    width = max((len(r) for r in mine), default=0)
    theirs_all = {c.align for r in theirs for c in r if not c.empty}
    out = []
    for n in range(width):
        was, want = column(mine, n), column(theirs, n) if by_column else None
        if was is None or not theirs_all or (by_column and want is None):
            continue
        if was != want if by_column else was not in theirs_all:
            out.append(_is(f"{where}, column {n + 1} alignment", was, want or " or ".join(sorted(theirs_all))))
    return out


def _ruled(t: Table, start: str, end: str, inside: str) -> str:
    """Which of a table's lines one way are drawn: all, some or none. An edge between two cells is either's own line,
    else the table's."""
    down = start == "left"
    grid = [list(c) for c in zip(*t.rows, strict=False)] if down and t.rows else t.rows
    seen = []
    for c in range(max((len(r) for r in grid), default=0)):
        strip = [r[c] if c < len(r) else None for r in grid]
        for n in range(len(strip) + 1):
            above, below = strip[n - 1] if n else None, strip[n] if n < len(strip) else None
            own = [x.sides[s] for x, s in ((above, end), (below, start)) if x is not None and x.sides[s] is not None]
            whole = t.lines[start if n == 0 else end if n == len(strip) else inside]
            seen.append(any(own) if own else whole)
    return "none" if not any(seen) else "all" if all(seen) else "some"


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print("usage: python -m packs.law_ca.documents.format_named <draft.docx> <reference.docx>")
        return 2
    draft, reference = (Path(a).read_bytes() for a in args)
    for name, data in (("draft", draft), ("reference", reference)):
        if measure(data) is None:
            print(f"the {name} is no Word file code can read")
            return 2
    found = differences(draft, reference)
    for line in found:
        print(line)
    print(f"DIFFERENCES {len(found)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["compared", "differences"]
