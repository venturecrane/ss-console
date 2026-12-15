"""Writing the chronology's rows into a Word file: all of them into a new one, new ones into the firm's own.

A new chronology: the writer made the document on the firm's base with the table's header and at least one
row; code puts in the checked rows (every cell as checked, the Source cell its own), each shaped as that
first row, in date order.

An update: the rows go into the chronology as it stands on the matter when the job files, read then, so a
row the firm corrected or deleted by hand since the delivery stays corrected or deleted, and a document
changed while the job ran is inserted into as it is now, never overwritten. Each new row goes after the
last row dated on or before it. Code then proves every row the document had is still there, in order,
byte for byte, and nothing outside the table moved; any difference refuses the document (``Unchanged``).
"""

from __future__ import annotations

from typing import Any, TypeVar

from packs.law_ca.chronology import table, values


class Unchanged(ValueError):
    """An insertion that would change a row the firm already has: never filed."""


#: A timeline row, as whatever the caller holds it by.
R = TypeVar("R")


def _sorted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: (r["date"] is None, r["date"] or ""))  # an undated entry last


def render_new(docx: bytes, columns: list[str], rows: list[dict[str, Any]]) -> bytes:
    """The writer's document with its table's rows under the header replaced by the checked ``rows``."""
    xml = table.read_xml(docx)
    found = table.find(xml, columns)
    data = found.data()
    if not data:
        raise table.TableError("the chronology's table has no row under its header to shape new rows on")
    made = [table.make_row(data[0], r["cells"]) for r in _sorted(rows)]
    return table.with_xml(docx, table.replace_data(found, made))


def existing_rows(docx: bytes, columns: list[str]) -> list[list[str]]:
    """Every row under the chronology's header, cell by cell, as the document stands."""
    found = table.find(table.read_xml(docx), columns)
    return [table.cells_of(r) for r in found.data()]


def _placed(old: list[tuple[R, str | None]], new: list[tuple[R, str]]) -> list[tuple[R, bool]]:
    """The rows in their new order: each new row after the last row dated on or before it (a row is its
    bytes here, its cells in compose_check)."""
    items: list[tuple[R, str | None, bool]] = [(x, d, False) for x, d in old]
    for xml, when in sorted(new, key=lambda n: n[1]):
        at = 0
        for i, (_, d, _) in enumerate(items):
            if d is not None and d <= when:
                at = i + 1
        items.insert(at, (xml, when, True))
    return [(x, is_new) for x, _, is_new in items]


def insert(docx: bytes, columns: list[str], date_column: int, rows: list[dict[str, Any]]) -> bytes:
    """``rows`` inserted into the document as it stands now; every row it had proven unchanged."""
    xml = table.read_xml(docx)
    found = table.find(xml, columns)
    before = found.data()
    if not before:
        raise table.TableError("the chronology has no row to shape new rows on")
    template = before[-1]
    dated = [
        (r, values.date_of(table.cells_of(r)[date_column]) if date_column < len(columns) else None) for r in before
    ]
    made = [(table.make_row(template, r["cells"]), r["date"]) for r in rows]
    placed = _placed(dated, made)
    out = table.replace_data(found, [x for x, _ in placed])
    _prove(xml, found, out, columns, [x for x, is_new in placed if not is_new], before)
    return table.with_xml(docx, out)


def _prove(xml: str, found: table.Table, out: str, columns: list[str], kept: list[str], before: list[str]) -> None:
    """Every row the document had is in the new one, in order, byte for byte; nothing outside the table moved."""
    again = table.find(out, columns)
    if kept != before:
        raise Unchanged("a row the document had is missing or changed")
    rows = again.data()
    position = 0
    for row in rows:
        if position < len(before) and row == before[position]:
            position += 1
    if position != len(before):
        raise Unchanged("the rows the document had are not all there in order")
    # The document outside the rows under the header, in the old and the new, found again in the new: every
    # byte the same. Until 2026-12-07 this compared ``out`` with two slices of the very text ``out`` was built
    # from, a check that could never fail.
    was = table.Span(found.rows[found.header].end, found.rows[-1].end)
    now = table.Span(again.rows[again.header].end, again.rows[-1].end)
    if not table.outside_unchanged(xml, out, [(was, now)]):
        raise Unchanged("the document outside the chronology's new rows changed")
