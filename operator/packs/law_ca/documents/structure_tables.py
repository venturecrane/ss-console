"""A table's structure, read from its Word element: its header-row words, the shape of each column and its keys.

Used by structure.py. Nothing here knows a kind of document, a heading or a firm: a header row is told by Word's
own repeat-header mark, by a first row wholly in bold, or by a first row of words over columns of dates, amounts
or numbers; a column's shape is the shape most of its body cells have. The standard library only, as
format_measure.py.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from packs.law_ca.documents import format_measure as fm

_W = fm.fc.W
Element = fm.Element

DATE, MONEY, NUMBER, LABEL, WORDS, TEXT, EMPTY = "date", "money", "number", "label", "words", "text", "empty"
#: Every shape, most specific first: of two shapes as common in a column, the earlier one is the column's.
SHAPES = (DATE, MONEY, NUMBER, LABEL, WORDS, TEXT, EMPTY)
#: How each shape is said to a person.
SAID = {DATE: "a date", MONEY: "an amount", NUMBER: "a number", LABEL: "a short mark such as a letter",
        WORDS: "a few words such as a name", TEXT: "a sentence", EMPTY: "nothing"}  # fmt: skip
#: The most words a cell of WORDS has; one with more is TEXT.
FEW_WORDS = 6
#: The longest single token that is a LABEL when it carries no digit.
MARK_CHARS = 3

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})
_NUMERIC_DATE = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{1,2}-\d{1,2}")
_WORD_DATE = re.compile(r"[a-z]{3,9}\.? \d{1,2},? \d{4}|\d{1,2} [a-z]{3,9}\.? \d{4}")
_RANGE = re.compile(r"\s*(?:-|\bto\b|\bthrough\b)\s*")
_MONEY = re.compile(r"\(?-?\$\s?\d[\d,]*(?:\.\d{2})?\)?|\d{1,3}(?:,\d{3})+\.\d{2}|\d+\.\d{2}")
_NUMBER = re.compile(r"[#]?\d[\d,.]*%?")


def plain(text: str) -> str:
    """Text as compared: compatibility forms folded (a non-breaking space is a space), curly quotes and long dashes
    made plain, cased away, white space collapsed."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).casefold()
    return " ".join(text.split())


def shape(text: str) -> str:
    """One cell's shape, from its words alone."""
    said = plain(text)
    if not said:
        return EMPTY
    if all(_is_date(p) for p in _RANGE.split(said) if p) and _is_date(_RANGE.split(said)[0]):
        return DATE
    if _MONEY.fullmatch(said):
        return MONEY
    if _NUMBER.fullmatch(said):
        return NUMBER
    words = said.split()
    if len(words) == 1 and (len(said) <= MARK_CHARS or any(c.isdigit() for c in said)):
        return LABEL
    return WORDS if len(words) <= FEW_WORDS else TEXT


def _is_date(part: str) -> bool:
    return bool(_NUMERIC_DATE.fullmatch(part) or _WORD_DATE.fullmatch(part))


def majority(shapes: list[str]) -> str:
    """The shape most of a column's filled cells have, ties going to the more specific; EMPTY when none is filled."""
    counts = Counter(s for s in shapes if s != EMPTY)
    if not counts:
        return EMPTY
    top = max(counts.values())
    return next(s for s in SHAPES if counts.get(s) == top)


@dataclass(frozen=True)
class TableShape:
    """One table's structure. ``paragraph``: the number of the last paragraph outside tables before it (0: none)."""

    header: tuple[str, ...]  # the header row's cells, normalised; () when it has no header row
    columns: int  # grid columns, a merged cell counted for each column it spans
    shapes: tuple[str, ...]  # each grid column's majority shape over the body rows
    rows: int  # body rows
    keys: tuple[str, ...]  # the first column's filled body cells, normalised, digit runs as "#"
    paragraph: int = 0

    @property
    def first(self) -> str:
        return self.shapes[0] if self.shapes else EMPTY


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


def _has_header(tbl: Element, rows: list[Element], bold: list[str], skip: set[int]) -> bool:
    """Whether the first row is a header row: Word's repeat-header mark, every filled cell in bold, or words over
    at least one column whose body is dates, amounts or numbers."""
    if len(rows) < 2:
        return False
    if rows[0].find(f"{_W}trPr/{_W}tblHeader") is not None and fm.on(_mark(rows[0])):
        return True
    first = [plain(t) for t in _grid(rows[0], skip)]
    if not any(first):
        return False
    if bold and all(b == fm.ALL for b in bold):
        return True
    if any(shape(t) not in (WORDS, LABEL, EMPTY) for t in first):
        return False
    body = [_grid(r, skip) for r in rows[1:]]
    return any(majority([shape(r[n]) for r in body if n < len(r)]) in (DATE, MONEY, NUMBER) for n in range(len(first)))


def _mark(row: Element) -> str:
    el = row.find(f"{_W}trPr/{_W}tblHeader")
    return (el.get(f"{_W}val") or "1") if el is not None else "0"


def key(text: str) -> str:
    """A cell or heading's words as a key: normalised, every run of digits one "#"."""
    return re.sub(r"\d+", "#", plain(text))


def table_shape(tbl: Element, bold: list[str], skip: set[int], paragraph: int) -> TableShape:
    """A table's structure. ``bold``: each first-row cell's bold (format_measure's Cell.bold), [] when unknown."""
    rows = fm.table_rows(tbl)
    grids = [_grid(r, skip) for r in rows]
    columns = max((len(g) for g in grids), default=0)
    headed = _has_header(tbl, rows, bold, skip)
    header = tuple(plain(fm.shown(tc, skip)) for tc in _cells(rows[0])) if headed else ()
    body = grids[1:] if headed else grids
    shapes = tuple(majority([shape(g[n]) if n < len(g) else EMPTY for g in body]) for n in range(columns))
    keys = tuple(key(g[0]) for g in body if g and plain(g[0]))
    return TableShape(header, columns, shapes, len(body), keys, paragraph)


__all__ = ["DATE", "EMPTY", "LABEL", "MONEY", "NUMBER", "SAID", "SHAPES", "TEXT", "WORDS", "TableShape", "key",
           "majority", "plain", "shape", "table_shape"]  # fmt: skip
