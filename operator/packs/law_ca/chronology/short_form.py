"""Whether the firm's chronology base is in the short form, read from the base's own structure by code. $0.

THE SHORT FORM (Captain, 2026-12-08; docs/runbooks/operator/chronology-short-form.md) is the layout of the
chronologies delivered in early December 2026: a portrait page; a title; "Records Reviewed and Limitations";
"Treatment Timeline"; a "Past Treatment History" table; a "Diagnostic Highlights" table; a two-column
"Medical Summary"; an "Exhibit List". Every chronology the kind makes takes its layout from the firm's base,
so a base in another form (on 2026-12-08 a firm's library held a landscape four-column narrative table)
would make every chronology in the wrong form.

THE CHECK (``problems``), from ``word/document.xml`` alone, no model: the page is not landscape; every section
heading above is a paragraph of the body, in that order; the heading of each table section is followed, past
any empty paragraph, by a table, and the "Medical Summary" table has two columns. The library step runs it
on the firm's base before anything is read: no base passes, the job stops at help ``base_not_short_form``,
naming what each base lacks. The first base that passes (``choose_base``) is the one the chronology is built on.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from packs.law_ca.chronology import table

#: The short form's sections, in order: (heading, the columns of the table under it, or 0 for any table, or
#: None when the section need not be a table).
SECTIONS: tuple[tuple[str, int | None], ...] = (
    ("Records Reviewed and Limitations", None),
    ("Treatment Timeline", None),
    ("Past Treatment History", 0),
    ("Diagnostic Highlights", 0),
    ("Medical Summary", 2),
    ("Exhibit List", None),
)
#: The help stop a base in another form goes to (kind.toml [stops]).
STOP = "base_not_short_form"
_PGSZ = re.compile(r"<w:pgSz\b[^>]*>")
_ATTR = re.compile(r'w:(w|h|orient)="([^"]*)"')


def _key(text: str) -> str:
    """A heading as compared: case, marks and spacing folded, and a leading section number ("1. ") taken off."""
    return re.sub(r"^\d+\s+", "", " ".join(re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()))


def _landscape(xml: str) -> bool:
    """Whether the body's page is landscape: an ``orient`` of landscape, or a page wider than it is tall."""
    for tag in _PGSZ.findall(xml):
        got = dict(_ATTR.findall(tag))
        if got.get("orient") == "landscape":
            return True
        if got.get("w", "").isdigit() and got.get("h", "").isdigit() and int(got["w"]) > int(got["h"]):
            return True
    return False


def blocks(xml: str) -> list[tuple[str, object]]:
    """The body's top-level blocks in order: ("p", its text) or ("tbl", its column count)."""
    tables = table.spans(xml, "w:tbl")
    inside = [(t.start, t.end) for t in tables]
    out: list[tuple[int, str, object]] = []
    for p in table.spans(xml, "w:p"):
        if not any(a <= p.start < b for a, b in inside):
            out.append((p.start, "p", table.text_of(xml[p.start : p.end]).strip()))
    for t in tables:
        rows = table.spans(xml, "w:tr", t.start + 1, t.end)
        width = max((len(table.cells_of(xml[r.start : r.end])) for r in rows), default=0)
        out.append((t.start, "tbl", width))
    return [(kind, value) for _, kind, value in sorted(out, key=lambda x: x[0])]


def problems(docx: bytes) -> list[str]:
    """What keeps the Word file from being a short-form base; [] when it is one."""
    try:
        xml = table.read_xml(docx)
    except (table.TableError, zipfile.BadZipFile, OSError, ValueError, KeyError) as exc:
        return [f"it cannot be read as a Word file ({type(exc).__name__})"]
    found: list[str] = []
    if _landscape(xml):
        found.append("its page is landscape, not portrait")
    body = blocks(xml)
    at = 0
    for heading, columns in SECTIONS:
        where = next((i for i in range(at, len(body)) if body[i][0] == "p" and _key(str(body[i][1])) == _key(heading)), None)  # fmt: skip
        if where is None:
            found.append(f'it has no "{heading}" heading after the sections before it')
            continue
        at = where + 1
        if columns is None:
            continue
        nxt = next((b for b in body[at:] if not (b[0] == "p" and not b[1])), None)
        if nxt is None or nxt[0] != "tbl":
            found.append(f'"{heading}" is not followed by a table')
        elif columns and nxt[1] != columns:
            found.append(f'"{heading}" is a table of {nxt[1]} columns, not {columns}')
    return found


def choose_base(folder: Path) -> tuple[Path | None, str]:
    """The firm's base a chronology is built on: the first Word file of the base folder (by name) that is in the
    short form, and ''; or None and what each Word file lacks. The one choice of base: the library step records
    the chosen file's name and the compose step builds on that file alone, so a folder holding an older base
    in another form beside a short-form one never passes the check on one file and builds on the other."""
    bases = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []
    if not bases:
        return None, "the firm's base folder holds no Word file"
    said = []
    for path in bases:
        found = problems(path.read_bytes())
        if not found:
            return path, ""
        said.append(f"{path.name}: " + "; ".join(found))
    return None, " | ".join(said)[:900]


def check_base(folder: Path) -> str:
    """'' when a Word file in the firm's base folder is in the short form; else what each one lacks."""
    return choose_base(folder)[1]


__all__ = ["SECTIONS", "STOP", "blocks", "check_base", "choose_base", "problems"]
