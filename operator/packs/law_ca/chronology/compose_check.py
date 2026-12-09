"""What code proves of the chronology an agent composed in the firm's short form, before it is filed. $0.

The agent writes the whole document from the firm's base and examples (compose.py); code verifies it, from the
Word file's own ``word/document.xml``, and refuses anything it cannot vouch for:

1. THE FORM: the short form's every section, in the base's order, its tables of the right shapes, a portrait
   page (``short_form.problems``).
2. THE TIMELINE: the table under "Treatment Timeline" whose header is the form's columns holds exactly code's
   rows, cell for cell, in code's order (an update: every row the delivered chronology had, unchanged and in its
   order, with code's new rows placed as ``update._placed`` places them). Not one word changed.
3. THE EXHIBIT LIST: the exhibit numbers it names are exactly the exhibits code cut (an update: the delivered
   list's, then the new ones), and each one's file is named.
4. EVERY OTHER SECTION: every date and number it states is one the job's own rows, entries, records list,
   client or base state (the page check's reading of values; a date written "March 4, 2025" is read as
   3/4/2025). Anything else is refused: a value code cannot trace is never filed.
5. NO PLACEHOLDER: no template filler the base's tables carried, and no "TBD", "[insert ...]", "{{" or the like.

What code cannot prove: a sentence of the other sections that states no date or number ("no prior neck
complaints") is checked only for placeholders, never for truth.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.chronology import short_form, table, update
from packs.law_ca.chronology.pagecheck.reading import key_pool, number_keys

TIMELINE, EXHIBITS = "Treatment Timeline", "Exhibit List"
_PLACEHOLDER = re.compile(
    r"(?i)\b(tbd|todo|tk|xxx+|lorem ipsum|placeholder)\b|\[(?:insert|add|enter|client|date|name)[^\]]*\]|\{\{|\}\}|<<|>>"
)
_EXHIBIT = re.compile(r"(?i)\bexhibit\s+(\d+)\b")


@dataclass
class Expected:
    """What code knows the composed chronology must hold."""

    columns: list[str]
    rows: list[list[str]]
    exhibits: list[tuple[int, str]]
    pool: set[str]
    filler: set[str] = field(default_factory=set)
    #: An update: the delivered chronology's timeline rows (with their dates) and its exhibit list's numbers.
    old_rows: list[tuple[list[str], str | None]] | None = None
    new_dated: list[tuple[list[str], str]] = field(default_factory=list)


def _norm(cells: list[str]) -> list[str]:
    return [" ".join(c.split()) for c in cells]


def values_of(text: str) -> set[str]:
    """Every date and number ``text`` states, as the page check reads values ("March 4, 2025" as 3/4/2025)."""
    return set(number_keys(text))


def pool_of(texts: list[str]) -> set[str]:
    """Every value the job's own texts state, each spelling once."""
    out: set[str] = set()
    for t in texts:
        out |= key_pool(t)
    return out


def sections(xml: str) -> dict[str, list[tuple[str, Any]]]:
    """Each short-form section's blocks (its paragraphs' text and its tables' cells), heading to next heading."""
    headings = {short_form._key(h): h for h, _ in short_form.SECTIONS}
    out: dict[str, list[tuple[str, Any]]] = {"": []}
    at = ""
    for kind, value in _blocks_with_cells(xml):
        name = headings.get(short_form._key(str(value))) if kind == "p" else None
        if name is not None:
            at = name
            out.setdefault(at, [])
            continue
        out.setdefault(at, []).append((kind, value))
    return out


def _blocks_with_cells(xml: str) -> list[tuple[str, Any]]:
    """The body's top-level paragraphs (text) and tables (their rows of cells), in order."""
    tables = table.spans(xml, "w:tbl")
    inside = [(t.start, t.end) for t in tables]
    out: list[tuple[int, str, Any]] = []
    for p in table.spans(xml, "w:p"):
        if not any(a <= p.start < b for a, b in inside):
            out.append((p.start, "p", table.text_of(xml[p.start : p.end]).strip()))
    for t in tables:
        rows = [table.cells_of(xml[r.start : r.end]) for r in table.spans(xml, "w:tr", t.start + 1, t.end)]
        out.append((t.start, "tbl", rows))
    return [(k, v) for _, k, v in sorted(out, key=lambda x: x[0])]


def _text(blocks: list[tuple[str, Any]]) -> str:
    parts: list[str] = []
    for kind, value in blocks:
        if kind == "p":
            parts.append(str(value))
        else:
            parts += [c for row in value for c in row]
    return "\n".join(parts)


def _timeline(blocks: list[tuple[str, Any]], exp: Expected) -> list[str]:
    want = _norm(exp.columns)
    found = [rows for kind, rows in blocks if kind == "tbl" and rows and _norm(rows[0]) == want]
    if len(found) != 1:
        return [f'"{TIMELINE}" holds {len(found)} tables with the chronology\'s header, not one']
    got = [_norm(r) for r in found[0][1:]]
    if exp.old_rows is not None:
        placed = update._placed([(tuple(_norm(c)), d) for c, d in exp.old_rows],
                                [(tuple(_norm(c)), d) for c, d in exp.new_dated])  # fmt: skip
        expected = [list(x) for x, _ in placed]
    else:
        expected = [_norm(r) for r in exp.rows]
    if got == expected:
        return []
    if len(got) != len(expected):
        return [f'"{TIMELINE}" holds {len(got)} rows; code wrote {len(expected)}']
    n = next(i for i, (a, b) in enumerate(zip(got, expected, strict=True)) if a != b)
    return [f'"{TIMELINE}" row {n + 1} differs from code\'s row (a cell was changed or rows were moved)']


def _exhibit_list(blocks: list[tuple[str, Any]], exp: Expected) -> list[str]:
    text = _text(blocks)
    numbers = Counter(int(n) for n in _EXHIBIT.findall(text))
    named, want = set(numbers), {n for n, _ in exp.exhibits}
    parts = Counter(n for n, _ in exp.exhibits)  # an exhibit cut in parts is listed once per part
    twice = sorted(n for n in named & want if numbers[n] > parts[n])
    out = [f'"{EXHIBITS}" names an exhibit number twice: {twice}'] if twice else []
    if named != want:
        out.append(f'"{EXHIBITS}" names exhibits {sorted(named)}; code cut {sorted(want)}')
    folded = " ".join(text.lower().split())
    out += [f'"{EXHIBITS}" does not name {stem}' for _, stem in exp.exhibits if stem.lower() not in folded]
    return out


def _other(name: str, blocks: list[tuple[str, Any]], exp: Expected) -> list[str]:
    stray = sorted(v for v in values_of(_text(blocks)) if v not in exp.pool)
    return [f'"{name or "the title"}" states {", ".join(stray[:6])}, which no row, entry or record of the job states'] if stray else []  # fmt: skip


def _placeholders(blocks: list[tuple[str, Any]], exp: Expected, name: str) -> list[str]:
    text = _text(blocks)
    found = [m.group(0) for m in _PLACEHOLDER.finditer(text)]
    cells = {" ".join(c.split()) for kind, rows in blocks if kind == "tbl" for row in rows[1:] for c in row}
    found += sorted(c for c in cells & exp.filler if c)
    return [f'"{name or "the title"}" still holds placeholder text: {", ".join(found[:4])}'] if found else []


def problems(docx: bytes, exp: Expected) -> list[str]:
    """Everything that keeps the composed chronology from being filed; [] when code vouches for all of it."""
    found = short_form.problems(docx)
    if found:
        return found
    parts = sections(table.read_xml(docx))
    out: list[str] = []
    for name, blocks in parts.items():
        if name == TIMELINE:
            out += _timeline(blocks, exp)
        elif name == EXHIBITS:
            out += _exhibit_list(blocks, exp) + _placeholders(blocks, exp, name)
        else:
            out += _other(name, blocks, exp) + _placeholders(blocks, exp, name)
    return out


_LISTED = re.compile(r"(?im)^.*?\bexhibit\s+(\d+)\s*[-:–]\s*(.+?)\s*$")


def listed_exhibits(doc: bytes) -> list[tuple[int, str]]:
    """A chronology's exhibit list, each line's number and the file it names; [] when it has none or cannot
    be read."""
    try:
        blocks = sections(table.read_xml(doc)).get(EXHIBITS) or []
    except Exception:  # noqa: BLE001 - an unreadable document lists nothing here; compose refuses it on its own
        return []
    return [(int(m[1]), m[2].strip()) for m in _LISTED.finditer(_text(blocks))]


def filler_of(base: bytes) -> set[str]:
    """The template cells the base's tables carry under their headers: text a finished document never keeps."""
    try:
        xml = table.read_xml(base)
    except Exception:  # noqa: BLE001 - a base that cannot be read was refused at the library step
        return set()
    return {" ".join(c.split()) for kind, rows in _blocks_with_cells(xml) if kind == "tbl"
            for row in rows[1:] for c in row if c.strip()}  # fmt: skip


def as_expected(raw: dict[str, Any]) -> Expected:
    """``Expected`` from the JSON the compose step saves (so a repair and a resume check the same thing)."""
    old = raw.get("old_rows")
    return Expected(
        columns=list(raw["columns"]),
        rows=[list(r) for r in raw["rows"]],
        exhibits=[(int(n), str(s)) for n, s in raw["exhibits"]],
        pool=set(raw["pool"]),
        filler=set(raw.get("filler") or []),
        old_rows=[(list(c), d) for c, d in old] if old is not None else None,
        new_dated=[(list(c), str(d)) for c, d in raw.get("new_dated") or []],
    )


__all__ = ["EXHIBITS", "TIMELINE", "Expected", "as_expected", "filler_of", "listed_exhibits", "pool_of", "problems", "sections",
           "values_of"]  # fmt: skip
