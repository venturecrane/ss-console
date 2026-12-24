"""The tables of a Word file and the amounts in them."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterator, Sequence
from io import BytesIO
from typing import NamedTuple

from records_contract import safe_xml

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_AMOUNT = re.compile(r"(?<![\w.,])(?P<off>[-(\u2212]?)\s?\$\s?(?P<n>\d[\d,]*(?:\.\d{2})?)(?![\d.]*\d)"
                     r"|(?<![\w.,$])(?P<bareoff>[-(\u2212]?)(?P<bare>\d[\d,]*\.\d{2})(?![\w.,]*\d)")  # fmt: skip

Table = list[list[str]]  # its rows, each the words of its cells


def amounts(text: str) -> list[int]:
    """Every amount of money in the words, in cents: one with a dollar sign, or with cents. In brackets or after a
    minus, less than nothing."""
    out = []
    for m in _AMOUNT.finditer(text):
        said, off = (m["n"], m["off"]) if m["n"] else (m["bare"], m["bareoff"])
        whole, _, part = said.replace(",", "").partition(".")
        out.append((-1 if off else 1) * (int(whole) * 100 + int(part or 0)))
    return out


def cents(said: str) -> int | None:
    """The one amount this says, its dollar sign or not."""
    found = amounts(said if "$" in said else f"${said.strip()}")
    return found[0] if len(found) == 1 else None


def money(n: int) -> str:
    return f"{'-' if n < 0 else ''}${abs(n) // 100:,}.{abs(n) % 100:02d}"


def _under(el: safe_xml.Element, tag: str) -> Iterator[safe_xml.Element]:
    """The nearest elements of this tag, never one inside another table."""
    for child in el:
        if child.tag == f"{_W}{tag}":
            yield child
        elif child.tag != f"{_W}tbl":
            yield from _under(child, tag)


def _words(el: safe_xml.Element) -> str:
    if el.tag == f"{_W}t":
        return el.text or ""
    if el.tag in (f"{_W}del", f"{_W}tbl"):
        return ""
    return "".join(_words(c) for c in el) + (" " if el.tag in (f"{_W}p", f"{_W}tab", f"{_W}br") else "")


def tables(data: bytes) -> list[Table]:
    """Every table of the body, a table inside another counted after it. The file is one that was read already."""
    with zipfile.ZipFile(BytesIO(data)) as z:
        root = safe_xml.parse(z.read("word/document.xml"))
    return [
        [[_words(c).strip() for c in _under(r, "tc")] for r in _under(t, "tr")]
        for t in root.iter()
        if t.tag == f"{_W}tbl"
    ]


class WrongTotal(NamedTuple):
    place: str
    said: str
    worked: int


def _column(rows: Sequence[Sequence[str]], from_right: int) -> list[int | None]:
    """The amount in each row's cell this far from the right edge: cells merged before it do not move it."""
    out: list[int | None] = []
    for r in rows:
        found = amounts(r[-from_right]) if len(r) >= from_right else []
        out.append(found[0] if len(found) == 1 else None)
    return out


def _fits(said: int, above: Sequence[int]) -> bool:
    """The figures above, or the last of them, added up; or the first less what follows it."""
    ends = [sum(above[i:]) for i in range(len(above) - 1)]
    return said in ends or said == above[0] - sum(above[1:])


def _stands_as_total(rows: Sequence[Sequence[str]]) -> bool:
    """Its last row says less than every row of figures above it: cells merged or left empty before the amount."""

    def filled(r: Sequence[str]) -> int:
        return sum(bool(c) for c in r)

    figures = [r for r in rows[:-1] if any(amounts(c) for c in r)]
    return len(figures) >= 2 and all(filled(rows[-1]) < filled(r) for r in figures)


def wrong_totals(found: Sequence[Table], known: set[int | None]) -> Iterator[WrongTotal]:
    """``known``: the amounts of sums that hold, worked out from bills listed elsewhere."""
    for n, rows in enumerate(found, 1):
        if len(rows) < 3 or not _stands_as_total(rows):
            continue
        for at in range(1, len(rows[-1]) + 1):
            column = _column(rows, at)
            above = [c for c in column[:-1] if c is not None]
            said = column[-1]
            if said is None or len(above) < 2 or said in known or _fits(said, above):
                continue
            yield WrongTotal(f"table {n} row {len(rows)}", rows[-1][-at], sum(above))


__all__ = ["Table", "WrongTotal", "amounts", "cents", "money", "tables", "wrong_totals"]
