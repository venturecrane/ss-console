"""The chronology's table in a Word file, read and written by code with the standard library only.

The pack may not import python-docx, and code owns what the table says: every row's citation, its marks,
and on an update every row the firm already has. So the table is handled as the Word file's own text:
``word/document.xml`` is cut into tables, rows and cells by their tags, a row code writes is a copy of a
row the document already has (its properties and its first run's formatting kept, its words replaced),
and every other byte of the file stays as it was. A row the document already has is never rewritten: its
bytes are carried over whole, which is what lets update.py prove it unchanged.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass

DOCUMENT = "word/document.xml"
_T = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:t(?:\s[^>]*)?/>")


class TableError(ValueError):
    """The Word file has no table code can write into, or a row it cannot copy."""


@dataclass(frozen=True)
class Span:
    start: int
    end: int


def outside_unchanged(before: str, after: str, pairs: Sequence[tuple[Span, Span]]) -> bool:
    """Whether ``after`` is ``before`` with only the paired spans changed.

    ``pairs`` are (span in before, span in after), in document order and not overlapping. Every byte between
    consecutive spans, before the first and after the last, must be identical; what is inside them is the
    caller's to judge.
    """
    b = a = 0
    for was, now in pairs:
        if was.start < b or now.start < a or before[b : was.start] != after[a : now.start]:
            return False
        b, a = was.end, now.end
    return before[b:] == after[a:]


def _opens(xml: str, tag: str, at: int) -> bool:
    nxt = xml[at + len(tag) + 1 : at + len(tag) + 2]
    return nxt in (">", " ", "/", "\t", "\n", "\r")


def spans(xml: str, tag: str, start: int = 0, end: int | None = None) -> list[Span]:
    """The outermost ``<tag>`` elements between ``start`` and ``end``; nested ones stay inside their parent."""
    end = len(xml) if end is None else end
    out: list[Span] = []
    depth, here, open_at = 0, start, -1
    opener, closer = f"<{tag}", f"</{tag}>"
    while True:
        o = xml.find(opener, here, end)
        c = xml.find(closer, here, end)
        if o != -1 and (c == -1 or o < c) and not _opens(xml, tag, o):
            # Another tag that starts with this one's name (<w:pPr> or <w:proofErr> for <w:p>). Skipped only
            # when it comes before the next closer: skipping one that comes after it skipped the closer too,
            # and lost the element (the body's last paragraph before <w:pgMar>; a cell's paragraphs on each
            # side of a proofing mark, read as one line).
            here = o + len(opener)
            continue
        if c == -1 and o == -1:
            return out
        if o != -1 and (c == -1 or o < c):
            gt = xml.index(">", o)
            if xml[gt - 1] == "/":  # an empty element: a whole one at this depth
                if depth == 0:
                    out.append(Span(o, gt + 1))
                here = gt + 1
                continue
            if depth == 0:
                open_at = o
            depth += 1
            here = gt + 1
            continue
        depth -= 1
        here = c + len(closer)
        if depth == 0 and open_at != -1:
            out.append(Span(open_at, here))
            open_at = -1


def text_of(xml: str) -> str:
    """A cell's visible words: its paragraphs' text runs, one line per paragraph."""
    paragraphs = spans(xml, "w:p") or [Span(0, len(xml))]
    lines = ["".join(m.group(1) or "" for m in _T.finditer(xml[p.start : p.end])) for p in paragraphs]
    return html.unescape("\n".join(lines))


def cells_of(row_xml: str) -> list[str]:
    return [text_of(row_xml[c.start : c.end]) for c in spans(row_xml, "w:tc")]


@dataclass
class Table:
    """One table of the body: its rows as their own bytes, and where the chronology's header row is."""

    xml: str  # the whole document.xml
    span: Span
    rows: list[Span]
    header: int  # index of the header row in rows

    def row_xml(self, i: int) -> str:
        return self.xml[self.rows[i].start : self.rows[i].end]

    def data(self) -> list[str]:
        """The rows under the header, each as its own bytes."""
        return [self.row_xml(i) for i in range(self.header + 1, len(self.rows))]


def find(xml: str, columns: list[str]) -> Table:
    """The table whose header row reads ``columns`` cell for cell (spacing aside)."""
    want = [" ".join(c.split()) for c in columns]
    for t in spans(xml, "w:tbl"):
        rows = spans(xml, "w:tr", t.start + 1, t.end)
        for i, r in enumerate(rows):
            if [" ".join(c.split()) for c in cells_of(xml[r.start : r.end])] == want:
                return Table(xml, t, rows, i)
    raise TableError("no table in the document has the header row " + repr(want))


def _first(xml: str, tag: str) -> str:
    found = spans(xml, tag)
    return xml[found[0].start : found[0].end] if found else ""


def _cell(cell_xml: str, text: str) -> str:
    """A copy of a cell with ``text`` as its words: its properties, its first paragraph's and run's kept."""
    open_end = cell_xml.index(">") + 1
    tc_pr = _first(cell_xml, "w:tcPr")
    para = _first(cell_xml, "w:p")
    p_pr = _first(para, "w:pPr")
    r_pr = _first(_first(para, "w:r"), "w:rPr")
    body = []
    for line in text.split("\n") if text else [""]:
        run = f'<w:r>{r_pr}<w:t xml:space="preserve">{html.escape(line, quote=False)}</w:t></w:r>' if line else ""
        body.append(f"<w:p>{p_pr}{run}</w:p>")
    return cell_xml[:open_end] + tc_pr + "".join(body) + "</w:tc>"


def make_row(template: str, cells: list[str]) -> str:
    """A new row shaped as ``template`` (a row of the same table) holding ``cells``."""
    found = spans(template, "w:tc")
    if len(found) != len(cells):
        raise TableError(f"the row to copy has {len(found)} cells, the new row {len(cells)}")
    head = template[: found[0].start]
    tail = template[found[-1].end :]
    middle = "".join(_cell(template[c.start : c.end], text) for c, text in zip(found, cells, strict=True))
    return head + middle + tail


def replace_data(table: Table, rows: list[str]) -> str:
    """document.xml with the table's rows under its header replaced by ``rows`` (each a whole row)."""
    cut = table.rows[table.header].end
    end = table.rows[-1].end
    return table.xml[:cut] + "".join(rows) + table.xml[end:]


def read_xml(docx: bytes) -> str:
    try:
        return zipfile.ZipFile(io.BytesIO(docx)).read(DOCUMENT).decode("utf-8")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as exc:
        raise TableError(f"not a readable Word file: {exc}") from exc


def with_xml(docx: bytes, xml: str) -> bytes:
    """The Word file with its document.xml replaced; every other part copied as it was."""
    source = zipfile.ZipFile(io.BytesIO(docx))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            data = xml.encode("utf-8") if info.filename == DOCUMENT else source.read(info.filename)
            out.writestr(info, data)
    return buffer.getvalue()
