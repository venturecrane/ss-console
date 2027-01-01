"""What code proves of the chronology an agent composed in the firm's short form, before it is filed. $0.

The agent lays out the document from the firm's base and examples and writes its connecting prose (compose.py);
everything a section states is code's (``compose_content``), and code holds the Word file to it, read from its
own ``word/document.xml``:

1. THE FORM: the short form's sections in order (numbered headings read as their names), its tables' shapes, a
   portrait page (``short_form.problems``).
2. MEDICAL SUMMARY: one row per visit, code's visits in code's order (an update: every delivered row unchanged and
   in its order, the new ones placed by date). A row's left cell is code's date and provider; its right cell
   holds the visit's entry sentence for sentence, no word changed (a paragraph may open with its heading as a
   label), and every paragraph cites exhibit pages, each one code cut for that visit.
3. TREATMENT TIMELINE: exactly code's gap lines, each set as the base's own gap line is (else centered, bold
   9 pt, space before and after, a rule above and below).
4. PAST TREATMENT HISTORY: exactly code's rows. EXHIBIT LIST: exactly code's rows.
5. DIAGNOSTIC HIGHLIGHTS: every ICD code one the job's rows state, every date one the job states; when the job
   states no ICD code, no code and no date at all.
6. RECORDS REVIEWED AND LIMITATIONS: every number one of code's record counts. THE TITLE: every date and number
   one the job states.
7. NO PLACEHOLDER: no template filler the base's tables carried, and no "TBD", "[insert ...]", "{{" or the like.

What code cannot prove: the connecting prose a section adds that states no date, number or code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.chronology import measure_match as MM, short_form, table, update, values
from packs.law_ca.chronology.facts.numbers import EX_CITE, expand
from packs.law_ca.chronology.pagecheck.reading import key_pool, number_keys

TIMELINE, HISTORY, DIAGNOSTIC = "Treatment Timeline", "Past Treatment History", "Diagnostic Highlights"
SUMMARY, EXHIBITS, RECORDS = "Medical Summary", "Exhibit List", "Records Reviewed and Limitations"
_PLACEHOLDER = re.compile(
    r"(?i)\b(tbd|todo|tk|xxx+|lorem ipsum|placeholder)\b|\[(?:insert|add|enter|client|date|name)[^\]]*\]|\{\{|\}\}|<<|>>"
)
#: How a gap line is set when the base has none of its own: centered, bold 9 pt (sz is half-points), space
#: before and after it, a thin rule above and below.
GAP_STYLE: dict[str, Any] = {"jc": "center", "bold": True, "size": "18", "top": True, "bottom": True,
                             "before": True, "after": True}  # fmt: skip
_GAP_LINE = "Treatment Gap"
#: An ICD-10 code as a record prints it.
ICD = re.compile(r"\b[A-TV-Z]\d{2}(?:\.[0-9A-Z]{1,4})?\b")


@dataclass
class Expected:
    """What code requires of the composed chronology (``compose.expected``)."""

    visits: list[dict[str, Any]]
    gaps: list[str]
    history: list[list[str]]
    exhibit_rows: list[list[str]]
    record_pool: set[str]
    pool: set[str]
    icd: set[str] = field(default_factory=set)
    headings: tuple[str, ...] = ()
    filler: set[str] = field(default_factory=set)
    #: How a gap line is set: the base's own gap line's look (``gap_style_of``).
    gap_style: dict[str, Any] = field(default_factory=lambda: dict(GAP_STYLE))
    #: An update: the delivered Medical Summary's rows (cells) and their dates.
    old_rows: list[tuple[list[str], str | None]] | None = None


def values_of(text: str) -> set[str]:
    """Every date and number ``text`` states, as the page check reads values ("March 4, 2025" as 3/4/2025)."""
    return set(number_keys(text))


def pool_of(texts: list[str]) -> set[str]:
    """Every value the texts state, each spelling once."""
    out: set[str] = set()
    for t in texts:
        out |= key_pool(t)
    return out


def _top_paragraphs(xml: str) -> list[str]:
    """The body's paragraphs outside any table, each its own XML."""
    inside = [(t.start, t.end) for t in table.spans(xml, "w:tbl")]
    return [xml[p.start : p.end] for p in table.spans(xml, "w:p") if not any(a <= p.start < b for a, b in inside)]


def _look(p: str) -> dict[str, Any]:
    """How a paragraph is set: its style, alignment, bold, size, rules above and below, space before and after."""
    ppr = p[: p.find("</w:pPr>")] if "</w:pPr>" in p else ""
    border = re.search(r"<w:pBdr>.*?</w:pBdr>", ppr, re.S)
    spacing = re.search(r"<w:spacing\b[^>]*>", ppr)

    def attr(pattern: str, where: str) -> str:
        m = re.search(pattern, where)
        return m.group(1) if m else ""

    def space(side: str) -> bool:
        return bool(spacing and attr(rf'w:{side}="(\d+)"', spacing.group(0)) not in ("", "0"))

    return {
        "style": attr(r'<w:pStyle w:val="([^"]+)"', ppr), "jc": attr(r'<w:jc w:val="([^"]+)"', ppr),
        "bold": bool(re.search(r'<w:b(?: w:val="(?:1|true|on)")?\s*/>', p)), "size": attr(r'<w:sz w:val="(\d+)"', p),
        "top": bool(border and "<w:top " in border.group(0)), "bottom": bool(border and "<w:bottom " in border.group(0)),
        "before": space("before"), "after": space("after"),
    }  # fmt: skip


def gap_style_of(base_xml: str) -> dict[str, Any]:
    """How the firm's base sets a gap line, when it has one; else ``GAP_STYLE``."""
    for p in _top_paragraphs(base_xml):
        if table.text_of(p).strip().startswith(_GAP_LINE):
            return _look(p)
    return dict(GAP_STYLE)


def _gap_looks(xml: str, exp: Expected) -> list[str]:
    gaps = {" ".join(g.split()) for g in exp.gaps}
    out = []
    for p in _top_paragraphs(xml):
        text = " ".join(table.text_of(p).split())
        if text in gaps and any(_look(p).get(k) != v for k, v in exp.gap_style.items()):
            out.append(f'"{TIMELINE}" sets "{text}" otherwise than the base sets a gap line')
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


def sections(xml: str) -> dict[str, list[tuple[str, Any]]]:
    """Each short-form section's blocks, heading to next heading ("" for what comes before the first)."""
    names = {short_form._key(h): h for h, _ in short_form.SECTIONS}
    out: dict[str, list[tuple[str, Any]]] = {"": []}
    at = ""
    for kind, value in _blocks_with_cells(xml):
        name = names.get(short_form._key(str(value))) if kind == "p" else None
        if name is not None:
            at = name
            out.setdefault(at, [])
            continue
        out.setdefault(at, []).append((kind, value))
    return out


def _text(blocks: list[tuple[str, Any]]) -> str:
    parts: list[str] = []
    for kind, value in blocks:
        parts += [str(value)] if kind == "p" else [c for row in value for c in row]
    return "\n".join(parts)


def _lines(blocks: list[tuple[str, Any]]) -> list[str]:
    return [" ".join(str(v).split()) for k, v in blocks if k == "p" and str(v).strip()]


def _table(blocks: list[tuple[str, Any]], header: bool = True, raw: bool = False) -> list[list[str]] | None:
    """The section's one table's rows (under its header row when it has one), each cell's spacing folded unless
    ``raw`` (a cell's lines kept)."""
    found = [rows for kind, rows in blocks if kind == "tbl"]
    if len(found) != 1:
        return None
    rows = found[0][1 if header else 0 :]
    return [list(r) for r in rows] if raw else [[" ".join(c.split()) for c in r] for r in rows]


def _unlabelled(line: str, headings: tuple[str, ...]) -> str:
    """A right-cell paragraph with its heading label ("Findings:") taken off."""
    for h in headings:
        if line.lower().startswith(h.lower() + ":"):
            return line[len(h) + 1 :].strip()
    return line


def _cites_ok(line: str, allowed: set[tuple[int, int]]) -> bool:
    found = [(int(m[1]), p) for m in EX_CITE.finditer(line) for p in expand(m[2] or "")]
    return bool(found) and all(c in allowed for c in found)


def visit_problem(cells: list[str], v: dict[str, Any], headings: tuple[str, ...]) -> str:
    """'' when the row is the visit as code holds it; else what differs."""
    if len(cells) != 2:
        return "is not two cells"
    if [" ".join(x.split()) for x in cells[0].splitlines() if x.strip()] != left_lines(v["left"]):
        return "does not hold code's date and provider"
    lines = [_unlabelled(" ".join(x.split()), headings) for x in cells[1].splitlines() if x.strip()]
    marks = " ".join(str(v.get("marks") or "").split())
    if marks:
        if not lines or lines[-1] != marks:
            return "does not end with the marks code set on the visit"
        lines = lines[:-1]
    want = MM.sentences([p for _, p in v["paragraphs"]])
    if MM.sentences(lines) != want:
        return "does not hold the visit's entry word for word"
    allowed = {tuple(c) for c in v["exhibits"]}
    if not all(_cites_ok(line, allowed) for line in lines):  # type: ignore[arg-type]
        return "has a paragraph that cites no exhibit page, or one code did not cut for the visit"
    return ""


def _order(exp: Expected) -> list[tuple[str, int]]:
    """The Medical Summary's rows in order, each a delivered row (``old``) or code's visit (``new``)."""
    if exp.old_rows is not None:
        placed = update._placed([(("old", i), d) for i, (_, d) in enumerate(exp.old_rows)],
                                [(("new", j), v["date"] or "") for j, v in enumerate(exp.visits)])  # fmt: skip
        return [x for x, _ in placed]
    return [("new", j) for j in range(len(exp.visits))]


def left_lines(left: list[str]) -> list[str]:
    """Code's left cell as it reads back from a cell: each line's spacing collapsed, an empty line gone."""
    return [" ".join(x.split()) for part in left for x in str(part).splitlines() if x.strip()]


def with_code_rows(docx: bytes, exp: Expected) -> bytes:
    """The composed chronology with every visit row that does not hold code's visit rewritten from code's own
    values: its left cell code's date and provider, one per line; its right cell each paragraph under its heading
    and the visit's marks last.

    Every word of a visit row is code's, never the composer's to write: on one matter the composer left the provider
    line out of 66 of 245 rows, and a row it got wrong sent the whole chronology to a repair run that wrote no
    file. A row is rewritten only where its first line is code's date for the visit in that place, so no row is
    moved; a delivered row is never touched; a row that already holds code's visit keeps its own layout."""
    try:
        xml = table.read_xml(docx)
    except table.TableError:
        return docx
    order = _order(exp)
    for t in table.spans(xml, "w:tbl"):
        rows = table.spans(xml, "w:tr", t.start + 1, t.end)
        cells = [table.cells_of(xml[r.start : r.end]) for r in rows]
        if len(rows) != len(order) or any(len(c) != 2 for c in cells):
            continue
        out = xml
        for r, (kind, i), cs in reversed(list(zip(rows, order, cells, strict=True))):
            v = exp.visits[i] if kind == "new" else None
            lines = [" ".join(x.split()) for x in cs[0].splitlines() if x.strip()]
            if (
                v is None
                or not lines
                or not lines[0].startswith(v["left"][0])
                or not visit_problem(cs, v, exp.headings)
            ):
                continue
            right = [f"{h}: {t}" if h else t for h, t in v["paragraphs"]] + ([v["marks"]] if v.get("marks") else [])
            row = xml[r.start : r.end]
            tcs = table.spans(row, "w:tc")
            left_xml = table.cell_with(row[tcs[0].start : tcs[0].end], "\n".join(left_lines(v["left"])))
            right_xml = table.cell_with(row[tcs[1].start : tcs[1].end], "\n".join(right))
            row = row[: tcs[0].start] + left_xml + row[tcs[0].end : tcs[1].start] + right_xml + row[tcs[1].end :]
            out = out[: r.start] + row + out[r.end :]
        return table.with_xml(docx, out) if out != xml else docx
    return docx


def _summary(blocks: list[tuple[str, Any]], exp: Expected) -> list[str]:
    rows = _table(blocks, header=False, raw=True)
    if rows is None:
        return [f'"{SUMMARY}" is not one table']
    order = _order(exp)
    if len(rows) != len(order):
        return [f'"{SUMMARY}" holds {len(rows)} rows; code has {len(order)} visits']
    for n, (cells, (kind, i)) in enumerate(zip(rows, order, strict=True), start=1):
        if kind == "old":
            if [" ".join(c.split()) for c in cells] != [" ".join(c.split()) for c in exp.old_rows[i][0]]:  # type: ignore[index]
                return [f'"{SUMMARY}" row {n} is a delivered visit and was changed or moved']
        elif why := visit_problem(cells, exp.visits[i], exp.headings):
            return [f'"{SUMMARY}" row {n} {why}']
    return []


def _folded(rows: list[list[str]]) -> list[list[str]]:
    """Code's rows with each cell's spacing folded as ``_table`` folds the document's: a provider or a file name
    may hold a line separator, which a cell prints as a space."""
    return [[" ".join(str(c).split()) for c in r] for r in rows]


def _exact(name: str, got: Any, want: Any) -> list[str]:
    return [] if got == want else [f'"{name}" is not what code computed']


def _diagnostic(blocks: list[tuple[str, Any]], exp: Expected) -> list[str]:
    rows = _table(blocks) or []
    text = "\n".join(c for r in rows for c in r)
    codes, dated = set(ICD.findall(text)), values_of(ICD.sub(" ", text))  # a code's digits are not a value
    if not exp.icd and (codes or dated):
        return [f'"{DIAGNOSTIC}" states a code or date though the records state no ICD code']
    stray = sorted(c for c in codes if c not in exp.icd) + sorted(v for v in dated if v not in exp.pool)
    return [f'"{DIAGNOSTIC}" states {", ".join(stray[:6])}, which no row of the task states'] if stray else []


def _values(name: str, blocks: list[tuple[str, Any]], pool: set[str]) -> list[str]:
    stray = sorted(v for v in values_of(_text(blocks)) if v not in pool)
    return [f'"{name or "the title"}" states {", ".join(stray[:6])}, which code does not'] if stray else []


def _placeholders(name: str, blocks: list[tuple[str, Any]], exp: Expected) -> list[str]:
    found = [m.group(0) for m in _PLACEHOLDER.finditer(_text(blocks))]
    cells = {" ".join(c.split()) for kind, rows in blocks if kind == "tbl" for row in rows[1:] for c in row}
    found += sorted(c for c in cells & exp.filler if c)
    return [f'"{name or "the title"}" still holds placeholder text: {", ".join(found[:4])}'] if found else []


def problems(docx: bytes, exp: Expected) -> list[str]:
    """Everything that keeps the composed chronology from being filed; [] when code vouches for all of it."""
    found = short_form.problems(docx)
    if found:
        return found
    xml = table.read_xml(docx)
    parts = sections(xml)

    def get(n: str) -> list:
        return parts.get(n) or []

    out = _summary(get(SUMMARY), exp)
    out += _exact(TIMELINE, _lines(get(TIMELINE)), [" ".join(g.split()) for g in exp.gaps])  # spacing aside
    out += _gap_looks(xml, exp)
    out += _exact(HISTORY, _table(get(HISTORY)), _folded(exp.history))
    out += _exact(EXHIBITS, _table(get(EXHIBITS)), _folded(exp.exhibit_rows))
    out += _diagnostic(get(DIAGNOSTIC), exp)
    out += _values(RECORDS, get(RECORDS), exp.record_pool) + _values("", get(""), exp.pool)
    for name in ("", RECORDS, TIMELINE, HISTORY, EXHIBITS, *((DIAGNOSTIC,) if exp.icd else ())):
        out += _placeholders(name, get(name), exp)  # with no ICD code the base's table stands as the base has it
    return out


def summary_rows(doc: bytes) -> list[list[str]]:
    """A delivered chronology's Medical Summary rows (cells), [] when it has none or cannot be read."""
    try:
        return _table(sections(table.read_xml(doc)).get(SUMMARY) or [], header=False, raw=True) or []
    except Exception:  # noqa: BLE001 - an unreadable document has none here; compose refuses it on its own
        return []


def listed_exhibits(doc: bytes) -> list[tuple[int, str]]:
    """A chronology's Exhibit List rows, each number and its description; [] when none or unreadable."""
    try:
        rows = _table(sections(table.read_xml(doc)).get(EXHIBITS) or []) or []
    except Exception:  # noqa: BLE001 - a chronology that cannot be read lists no exhibits
        return []
    out = []
    for r in rows:
        m = re.search(r"\d+", r[0]) if r else None
        if m is not None:
            out.append((int(m[0]), r[1] if len(r) > 1 else ""))
    return out


def filler_of(base: bytes) -> set[str]:
    """The template cells the base's tables carry under their headers: text a finished document never keeps."""
    try:
        xml = table.read_xml(base)
    except Exception:  # noqa: BLE001 - a base that cannot be read was refused at the library step
        return set()
    return {" ".join(c.split()) for kind, rows in _blocks_with_cells(xml) if kind == "tbl"
            for row in rows[1:] for c in row if c.strip()}  # fmt: skip


def old_dated(rows: list[list[str]]) -> list[tuple[list[str], str | None]]:
    """Delivered Medical Summary rows with their dates (the left cell's first line)."""
    return [(r, values.date_of(r[0].splitlines()[0] if r and r[0] else "")) for r in rows]


__all__ = ["DIAGNOSTIC", "EXHIBITS", "HISTORY", "ICD", "RECORDS", "SUMMARY", "TIMELINE", "Expected", "filler_of",
           "listed_exhibits", "old_dated", "pool_of", "problems", "sections", "summary_rows", "values_of",
           "left_lines", "visit_problem", "with_code_rows"]  # fmt: skip
