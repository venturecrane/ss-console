"""The table rows the facts checker reads (facts_question.py): each table row of a filed Word file as ONE statement,
its cells under their column headings (verify_tables ``rows``), in place of the cell paragraphs one by one, so a
value in a cell is judged with its row's label and its column's heading, and is placed on the pages the lead's
claims and bills cite for it exactly as a body sentence is (verify_statements ``place``).

A row's statement is part ``table <t> row <r>`` (the table and row numbered from 1 in the body, the heading row 1),
its paragraph the row's first body paragraph, so a finding, its ``say`` and its line of facts-check.txt name the
table and row. A row is read only when one of its paragraphs is read (changed from the base, not the firm's own
text). No name, heading or kind of table is typed in.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from workrunner_adapters import result_sweep as rs
from workrunner_adapters import verify_statements as vs
from workrunner_adapters import verify_tables


def rows_of(name: str, data: bytes, paras: Sequence[rs.Paragraph], firm: set[str]
            ) -> tuple[dict[int, vs.Statement], set[int]]:  # fmt: skip
    """(each read row's statement by its first read paragraph's number, every body paragraph number in a table)."""
    read = {p.n for p in paras if p.part == "body" and vs.flat(p.text) and vs.flat(p.text) not in firm}
    at: dict[int, vs.Statement] = {}
    inside: set[int] = set()
    for row in verify_tables.rows(data):
        inside |= set(row.paragraphs)
        mine = [n for n in row.paragraphs if n in read]
        text = " ".join(rs._AUTHORITY.sub(" ", row.text).split())
        if mine and not row.heading and re.search(r"[A-Za-z]{2}", text):
            part = f"table {row.table} row {row.row}"
            at[mine[0]] = vs.Statement(name, part, mine[0], 1, text, "", vs.valued(text))
    return at, inside


def statements(name: str, data: bytes, paras: Sequence[rs.Paragraph], firm_texts: Sequence[str],
               labels: dict[tuple[str, int], tuple[str, str]]) -> list[vs.Statement]:  # fmt: skip
    """The file's statements in order: a body sentence as verify_statements gives it, a table row as one."""
    firm = {f for t in firm_texts for line in str(t or "").splitlines() if (f := vs.flat(line))}
    at, inside = rows_of(name, data, paras, firm)
    out: list[vs.Statement] = []
    for p in paras:
        if p.part == "body" and p.n in inside:
            out += [at[p.n]] if p.n in at else []
            continue
        out += vs.statements([(name, p)], firm_texts, labels)
    return out


def count(units: Sequence[Any]) -> int:
    """How many table rows the units read (the dry run's ``table_rows``)."""
    return len({(u.context["file"], st.part) for u in units for st in u.context.get("lines", [])
                if st.part.startswith("table ")})  # fmt: skip


__all__ = ["count", "rows_of", "statements"]
