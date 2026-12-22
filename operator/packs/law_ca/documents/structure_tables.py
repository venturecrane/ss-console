"""A table's structure, read from its Word element, and how a draft's tables are held to the firm's: its first-row
words, the shape of each column, and the tables every reference shares under a heading.

Used by structure.py. Nothing here knows a kind of document, a heading or a firm: a header row is told by Word's
own repeat-header mark, by a first row wholly in bold, or by a first row of words over columns of dates, amounts
or numbers; a column's shape is the shape most of its body cells have. The standard library only, as
format_measure.py.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TypeVar

from packs.law_ca.documents import format_measure as fm

_W = fm.fc.W
Element = fm.Element
_T = TypeVar("_T")

DATE, MONEY, NUMBER, LABEL, WORDS, TEXT, EMPTY = "date", "money", "number", "label", "words", "text", "empty"
#: Every shape, most specific first: of two shapes as common in a column, the earlier one is the column's.
SHAPES = (DATE, MONEY, NUMBER, LABEL, WORDS, TEXT, EMPTY)
#: How each shape is said to a person.
SAID = {DATE: "a date", MONEY: "an amount", NUMBER: "a number", LABEL: "a single letter or a numbered mark",
        WORDS: "a few words such as a name", TEXT: "a sentence", EMPTY: "nothing"}  # fmt: skip
#: Two first-column shapes one paper may use for the same thing (a name may be one word of three letters): a
#: difference between them is soft, never held.
NEAR = frozenset({LABEL, WORDS})
#: The most words a cell of WORDS has; one with more is TEXT.
FEW_WORDS = 6

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})
#: The month names and their short forms: the one word list a date needs (a date is said in words).
MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
         r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")  # fmt: skip
_ONE_DATE = (rf"(?:\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[/.-]\d{{2,4}}"
             rf"|{MONTH}\.? \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}|\d{{1,2}} {MONTH}\.? \d{{4}}|{MONTH}\.? \d{{4}})")  # fmt: skip
#: A date, or a range of them whose end may be open ("3/1/2024 - present", "since 3/1/2024", "3/1/2024 -").
_DATE = re.compile(
    rf"(?:(?:since|from|after|before|on) )?{_ONE_DATE}(?:\s*(?:-|to|through|until)\s*(?:{_ONE_DATE}|[a-z]+)?)?"
)
#: A date anywhere in a line: what marks a heading as one paper's own (structure.py never holds one).
DATED = re.compile(rf"\b{_ONE_DATE}\b|\b{MONTH}\.? \d{{1,2}}\b")
_MONEY = re.compile(r"\(?-?\$\s?\d[\d,]*(?:\.\d{2})?\)?|\d{1,3}(?:,\d{3})+\.\d{2}|\d+\.\d{2}")
_NUMBER = re.compile(r"[#]?\d[\d,.]*%?")
#: Number words and ordinals, said as a digit is: "SET ONE" and "SET 2" are one heading. An unavoidable word list.
_NUMBER_WORDS = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen"
    r"|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|hundred|first|second|third|fourth|fifth|sixth|seventh"
    r"|eighth|ninth|tenth|eleventh|twelfth|\d+(?:st|nd|rd|th))\b"
)


def plain(text: str) -> str:
    """Text as compared: compatibility forms folded (a non-breaking space is a space), curly quotes and long dashes
    made plain, cased away, white space collapsed."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).casefold()
    return " ".join(text.split())


def key(text: str) -> str:
    """A cell or heading's words as a key: normalised, every number (digits, a number word, an ordinal) one "#"."""
    return re.sub(r"\d+", "#", _NUMBER_WORDS.sub("#", plain(text)))


def dated(text: str) -> bool:
    return bool(DATED.search(plain(text)))


def shape(text: str) -> str:
    """One cell's shape, from its words alone."""
    said = plain(text)
    if not said:
        return EMPTY
    if _DATE.fullmatch(said):
        return DATE
    if _MONEY.fullmatch(said):
        return MONEY
    if _NUMBER.fullmatch(said):
        return NUMBER
    words = said.split()
    if len(words) == 1 and (len(said) == 1 or any(c.isdigit() for c in said)):
        return LABEL
    return WORDS if len(words) <= FEW_WORDS else TEXT


def majority(shapes: Iterable[str]) -> str:
    """The shape most of a column's filled cells have, ties going to the more specific; EMPTY when none is filled."""
    counts = Counter(s for s in shapes if s != EMPTY)
    if not counts:
        return EMPTY
    top = max(counts.values())
    return next(s for s in SHAPES if counts.get(s) == top)


@dataclass(frozen=True)
class TableShape:
    """One table's structure. ``paragraph``: the number of the last paragraph outside tables before it (0: none)."""

    top: tuple[str, ...]  # the first row's cells, normalised, whether or not it is a header row
    headed: bool  # its first row was told a header row
    columns: int  # grid columns, a merged cell counted for each column it spans
    every: tuple[str, ...]  # each grid column's majority shape over every row
    rest: tuple[str, ...]  # the same over every row but the first
    keys: tuple[str, ...]  # the first column's filled body cells, as keys
    paragraph: int = 0

    @property
    def header(self) -> tuple[str, ...]:
        return self.top if self.headed else ()

    @property
    def shapes(self) -> tuple[str, ...]:
        return self.rest if self.headed else self.every

    @property
    def rows(self) -> int:
        return len(self.keys)

    @property
    def first(self) -> str:
        return self.shapes[0] if self.shapes else EMPTY

    def body(self, header: tuple[str, ...]) -> tuple[str, ...]:
        """Its columns' shapes read as under ``header``: the first row left out when it carries those words."""
        return self.rest if (header and self.top == header) or (not header and self.headed) else self.every


def _cells(row: Element) -> list[Element]:
    """A row's own cells, a content control's included."""
    return list(fm._live(row, f"{_W}tc", into=False))


def _span(tc: Element) -> int:
    el = tc.find(f"{_W}tcPr/{_W}gridSpan")
    value = el.get(f"{_W}val") if el is not None else None
    return int(value) if value and value.isdigit() and int(value) > 0 else 1


def _grid(row: Element, skip: set[int]) -> list[str]:
    """A row's cell texts, one per grid column (a merged cell's text in its first column, "" in the rest)."""
    out: list[str] = []
    for tc in _cells(row):
        out += [fm.shown(tc, skip).strip(), *[""] * (_span(tc) - 1)]
    return out


def _has_header(rows: list[Element], bold: list[str], skip: set[int]) -> bool:
    """Whether the first row is a header row: Word's repeat-header mark, every filled cell in bold, or words over
    at least one column whose body is dates, amounts or numbers."""
    if not rows:
        return False
    mark = rows[0].find(f"{_W}trPr/{_W}tblHeader")
    if mark is not None and fm.on(mark.get(f"{_W}val") or "1"):
        return True
    first = [plain(t) for t in _grid(rows[0], skip)]
    if not any(first):
        return False
    if bold and all(b == fm.ALL for b in bold):
        return True
    if len(rows) < 2 or any(shape(t) not in (WORDS, LABEL, EMPTY) for t in first):
        return False
    body = [_grid(r, skip) for r in rows[1:]]
    return any(majority(shape(r[n]) for r in body if n < len(r)) in (DATE, MONEY, NUMBER) for n in range(len(first)))


def _shapes(grids: list[list[str]], columns: int) -> tuple[str, ...]:
    return tuple(majority(shape(g[n]) if n < len(g) else EMPTY for g in grids) for n in range(columns))


def table_shape(tbl: Element, bold: list[str], skip: set[int], paragraph: int) -> TableShape:
    """A table's structure. ``bold``: each first-row cell's bold (format_measure's Cell.bold), [] when unknown."""
    rows = fm.table_rows(tbl)
    grids = [_grid(r, skip) for r in rows]
    columns = max((len(g) for g in grids), default=0)
    headed = _has_header(rows, bold, skip)
    top = tuple(plain(fm.shown(tc, skip)) for tc in _cells(rows[0])) if rows else ()
    body = grids[1:] if headed else grids
    keys = tuple(key(g[0]) for g in body if g and plain(g[0]))
    return TableShape(top, headed, columns, _shapes(grids, columns), _shapes(grids[1:], columns), keys, paragraph)


# -- held tables --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TableRule:
    section: str  # the fixed heading's name it sits under, "" for the opening
    ordinal: int  # 0 for the first table under that heading
    header: tuple[str, ...] | None  # () no header row in any reference; None: they disagree, not held
    columns: int | None
    shapes: tuple[str, ...] | None  # every column's shape, where every reference with rows agrees
    first: str | None  # the first column's shape, likewise
    voters: int = 0  # how many references had rows in it: with one, a shape it holds is soft


def _agreed(values: Iterable[_T]) -> _T | None:
    seen = set(values)
    return seen.pop() if len(seen) == 1 else None


def _header(ts: Sequence[TableShape]) -> tuple[str, ...] | None:
    """The header row every reference carries (in bold or not), () when none has one, None when they disagree."""
    told = [t.top for t in ts if t.headed]
    if not told:
        return ()
    want = Counter(told).most_common(1)[0][0]
    return want if all(t.top == want for t in ts) else None


def table_rule(section: str, ordinal: int, ts: Sequence[TableShape]) -> TableRule:
    """What every reference's table at this place shares. A reference whose table has no filled body (a blank form's
    header row) votes on the header and the columns and abstains on the shapes."""
    header = _header(ts)
    bodies = [b for b in (t.body(header or ()) for t in ts) if any(x != EMPTY for x in b)]
    firsts = [b[0] for b in bodies if b and b[0] != EMPTY]
    columns = _agreed(t.columns for t in ts)
    return TableRule(section, ordinal, header, columns, _agreed(bodies), _agreed(firsts), len(bodies))


def paired(rules: Sequence[TableRule], mine: Sequence[TableShape]) -> dict[int, int]:
    """Each held table's ordinal paired with one of the draft's tables under the same heading: by the header words
    first, then by the column count, then the rest by order; a draft table added among them shifts nothing."""
    out: dict[int, int] = {}
    used: set[int] = set()
    tests = (
        lambda r, t: bool(r.header) and t.top == r.header,
        lambda r, t: r.columns is not None and t.columns == r.columns,
    )
    for test in tests:
        for r in rules:
            if r.ordinal in out:
                continue
            j = next((j for j, t in enumerate(mine) if j not in used and test(r, t)), None)
            if j is not None:
                out[r.ordinal], used = j, used | {j}
    rest = [j for j in range(len(mine)) if j not in used]
    for r, j in zip([r for r in rules if r.ordinal not in out], rest, strict=False):
        out[r.ordinal] = j
    return out


@dataclass(frozen=True)
class Off:
    """One table's departure from its rule: the code, the sentence's ending, the detail a revision's key carries,
    and whether it is soft."""

    code: str
    say: str
    detail: str
    soft: bool = False


def compared(r: TableRule, mine: TableShape) -> Off | None:
    """How ``mine`` departs from ``r``, or None."""
    header = r.header or ()
    words_off = bool(header) and mine.top != header
    count_off = r.columns is not None and r.columns != mine.columns
    body = mine.body(header)
    shapes_off = (
        r.header == ()
        and r.voters >= 2
        and r.shapes is not None
        and any(x != EMPTY for x in body)
        and (body != r.shapes)
    )
    detail = f"{mine.columns}:{'|'.join(mine.top)}"
    if words_off or count_off or shapes_off:
        want = f": {_q(' | '.join(header), 70)}" if header else ""
        if words_off and not count_off:
            say = f"has the header {_q(' | '.join(mine.top), 50)}; the library's is {_q(' | '.join(header), 50)}."
        else:
            say = f"has {mine.columns} columns; the library's has {r.columns or 'other'}{want}."
        return Off("table_columns_differ", say, detail)
    got = body[0] if body else EMPTY
    if r.first not in (None, EMPTY) and got != EMPTY and got != r.first:
        say = f"lists its rows by {SAID[got]}; the library's lists them by {SAID[r.first or EMPTY]}."
        return Off("table_rows_keyed_differently", say, got, soft={got, r.first} <= NEAR or r.voters < 2)
    return None


def _q(text: str, room: int) -> str:
    return f'"{text}"' if len(text) <= room else f'"{text[: room - 3].rstrip()}..."'


__all__ = ["DATE", "EMPTY", "LABEL", "MONEY", "NEAR", "NUMBER", "SAID", "SHAPES", "TEXT", "WORDS", "Off",
           "TableRule", "TableShape", "compared", "dated", "key", "majority", "paired", "plain", "shape",
           "table_rule", "table_shape"]  # fmt: skip
