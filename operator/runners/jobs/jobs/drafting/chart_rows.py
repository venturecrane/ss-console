"""The pleadings and parties chart's rows, laid by code from the ledger
(``pleadings/ledger.py``), and the one read-back of the rendered file.

Every cell is a ledger value or one of the closed words here; no sentence is a
model's. A value the ledger does not hold prints :data:`NOT_FOUND`, and the list
under the tables names each such value once (``Ledger.missing``).

The chart is laid in the firm's own chart file by the memo plan
(``memo_base.fill``): the front (a title, and the firm's notice and memo lines
when its file has places for them), then a heading and a table per part.
:func:`read_back` then opens the rendered file and compares it, cell for cell,
with the rows it was poured from.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

from .pleadings.check import DOE_AMENDMENT, Pleading
from .pleadings.ledger import Ledger, Party, us_date

CLS = "pleadings_chart"
TITLE = "Pleadings and Parties Chart"
NOT_FOUND = "Not found in the file"
#: The bold line under the title, only when the firm's chart file has a place for one.
NOTICE = "PRIVILEGED AND CONFIDENTIAL: ATTORNEY WORK PRODUCT"
PLEADINGS_HEAD = ("Pleading", "Filed", "Filed By", "Against", "Causes of Action")
PARTIES_HEAD = ("Party", "Role", "Counsel (Firm)", "Attorney")
HEADINGS = ("Pleadings", "Parties", NOT_FOUND)
_UNSAFE = re.compile(r"[*`{}]|_{2,}")


def _cell(value: str | None) -> str:
    """A ledger value as a table cell, or the closed words for a value not found."""
    if not value:
        return NOT_FOUND
    return " ".join(_UNSAFE.sub("", value.replace("|", "/")).split())


def _names(xs: list[str]) -> str | None:
    return "; ".join(xs) or None


def _pleading_row(p: Pleading) -> list[str]:
    if p.kind == DOE_AMENDMENT:
        against = p.doe[1] if p.doe else None
        causes = f"Names {p.doe[1]} as {p.doe[0]}" if p.doe else None
    else:
        against = _names(p.against)
        causes = "; ".join(p.causes) if p.causes else None
    return [_cell(p.title), _cell(us_date(p.filed)), _cell(_names(p.filed_by)), _cell(against), _cell(causes)]


def pleadings_table(ledger: Ledger) -> list[list[str]]:
    """The header, then a row per pleading in filed order."""
    return [list(PLEADINGS_HEAD), *(_pleading_row(p) for p in ledger.pleadings)]


def _party_row(r: Party) -> list[str]:
    name = f"{r.name} ({r.how})" if r.how else r.name
    return [_cell(name), r.role, _cell(r.firm), _cell(r.attorney)]


def parties_table(ledger: Ledger) -> list[list[str]]:
    """The header, then a row per party per role."""
    return [list(PARTIES_HEAD), *(_party_row(r) for r in ledger.parties)]


def not_found(ledger: Ledger) -> list[str]:
    """The list under the tables: each value not found, once."""
    return [_cell(x) for x in ledger.missing]


@dataclass(frozen=True)
class Tables:
    """What the chart prints, laid from the ledger once and kept for a resume."""

    pleadings: list[list[str]]
    parties: list[list[str]]
    missing: list[str]

    def to_json(self) -> dict[str, Any]:
        return {"pleadings": self.pleadings, "parties": self.parties, "missing": self.missing}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "Tables":
        return cls([list(r) for r in d["pleadings"]], [list(r) for r in d["parties"]], list(d["missing"]))


def tables(ledger: Ledger) -> Tables:
    return Tables(pleadings_table(ledger), parties_table(ledger), not_found(ledger))


@dataclass(frozen=True)
class Front:
    """What the firm's chart file has a place for above its first heading."""

    meta: tuple[str, ...] = ()
    notice: bool = False
    heading_level: int = 1


def front_of(slots: Any, matter_number: str, date: str) -> Front:
    """The front the firm's chart file takes, from its marked places: memo
    lines (the matter and the date, closed words) only where it has them."""
    levels = sorted(int(s[6:]) for s in slots if re.fullmatch(r"body\.h\d", s))
    meta = (f"Matter: {matter_number}", f"Date: {date}") if "front.meta" in slots else ()
    return Front(meta=meta, notice="front.notice" in slots, heading_level=levels[0] if levels else 1)


def _table(rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
    return out + ["| " + " | ".join(r) + " |" for r in rows[1:]]


def markdown(t: Tables, front: Front) -> str:
    """The chart as the memo plan reads a draft: front lines, then the parts."""
    lines = [f"**{TITLE}**", ""]
    if front.notice:
        lines += [f"**{NOTICE}**", ""]
    for m in front.meta:
        lines += [m, ""]
    h = "#" * front.heading_level
    lines += [f"{h} {HEADINGS[0]}", "", *_table(t.pleadings), ""]
    lines += [f"{h} {HEADINGS[1]}", "", *_table(t.parties), ""]
    if t.missing:
        lines += [f"{h} {HEADINGS[2]}", "", *(f"- {x}" for x in t.missing), ""]
    return "\n".join(lines)


def _text(cell: Any) -> str:
    return " ".join(" ".join(p.text for p in cell.paragraphs).split())


def read_back(blob: bytes, t: Tables) -> list[str]:
    """Why the rendered chart is not the ledger it was poured from, cell for
    cell; empty when every row and every cell is there, in order."""
    import docx

    doc = docx.Document(io.BytesIO(blob))
    want = [t.pleadings, t.parties]
    if len(doc.tables) != len(want):
        return [f"the file has {len(doc.tables)} tables, not {len(want)}"]
    out: list[str] = []
    for n, (table, rows) in enumerate(zip(doc.tables, want), 1):
        got = [[_text(c) for c in r.cells] for r in table.rows]
        if len(got) != len(rows):
            out.append(f"table {n}: {len(got)} rows, not {len(rows)}")
            continue
        for i, (g, w) in enumerate(zip(got, rows)):
            if g != w:
                out.append(f"table {n}, row {i + 1}: {g} is not {w}")
    paras = {" ".join(p.text.split()).lstrip("• ").strip() for p in doc.paragraphs}
    out += [f"not in the file's list: {x}" for x in t.missing if x not in paras]
    return out


__all__ = [
    "CLS",
    "HEADINGS",
    "NOTICE",
    "NOT_FOUND",
    "PARTIES_HEAD",
    "PLEADINGS_HEAD",
    "TITLE",
    "Front",
    "Tables",
    "front_of",
    "markdown",
    "not_found",
    "parties_table",
    "pleadings_table",
    "read_back",
    "tables",
]
