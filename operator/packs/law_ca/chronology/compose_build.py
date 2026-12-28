"""Code builds the short-form chronology's Word file itself; the composer's words go only where code has none. $0.

WHY (Captain, 2026-12-11: cut the cost of the chronology). Until then one agent run typed the whole document,
every Medical Summary row included, and code then overwrote and checked each row it had already computed; an
update had the run retype the whole delivered chronology to insert a few visits. The rows were never the run's
to write. Now code writes, from its own values, into the firm's base (or, on an update, into the delivered
chronology as it stands):

* the Medical Summary: one row per visit, its left cell code's date and provider, its right cell each paragraph
  under its heading as a bold label and the visit's marks last; on an update every delivered row is carried
  over byte for byte and each new row goes after the last row dated on or before it (``update._placed``);
* the Treatment Timeline: code's gap lines, each set as the base sets its own gap line (else ``GAP_XML``);
* the Past Treatment History and the Exhibit List: code's rows under each table's header (an update keeps the
  delivered Exhibit List rows and adds the new exhibits after them).

The composer (compose_narrative.py) writes only the parts code cannot: the title, the Records Reviewed and
Limitations lines, and the Diagnostic Highlights rows (or its note when the records state no ICD code). Each
goes into its section in the shape of the paragraph or row already there. A part the job did not ask for is
not touched, so on an update the title and an unchanged Diagnostic Highlights stay byte for byte as delivered.

Every row code writes is a copy of a row of the same table (``table.make_row``), every line a copy of a
paragraph of the same section, so the firm's fonts, borders and numbering are its own. ``compose_check`` then
holds the whole document to code's values exactly as before.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from typing import Any

from packs.law_ca.chronology import compose_check as CC, short_form, table
from records_contract.wordxml import Span, first, spans, text_of

#: A gap line as the short form sets it when the base has none of its own (``compose_check.GAP_STYLE``):
#: centered, bold 9 pt, space before and after, a thin rule above and below.
_RULE = '<w:{0} w:val="single" w:sz="4" w:space="1" w:color="auto"/>'
GAP_XML = (
    f"<w:p><w:pPr><w:pBdr>{_RULE.format('top')}{_RULE.format('bottom')}</w:pBdr>"
    '<w:spacing w:before="120" w:after="120"/><w:jc w:val="center"/></w:pPr>'
    '<w:r><w:rPr><w:b/><w:sz w:val="18"/></w:rPr><w:t xml:space="preserve"></w:t></w:r></w:p>'
)
_SECT = re.compile(r"<w:sectPr\b.*?</w:sectPr>|<w:sectPr\b[^>]*/>", re.S)
#: Where a bold mark goes in a run's properties: after its style and fonts, as Word orders them.
_RPR_HEAD = re.compile(r"<w:rPr>(?:<w:rStyle\b[^>]*/>)?(?:<w:rFonts\b[^>]*/>)?")


class BuildError(ValueError):
    """The document has no place code can write a section into (a table missing, a row it cannot copy)."""


@dataclass
class Plan:
    """What the composer was asked to write, and so what code puts in from its answer.

    ``diagnostic``: "rows" (the base table's rows replaced), "replace" (an update: the delivered table's rows
    replaced and its note after the table removed), "append" (rows added after the delivered ones), "note" (a
    note line added after the base's table), or "" (the section left as it stands).
    """

    update: bool
    title: bool
    records: bool
    diagnostic: str
    codes: list[str] = field(default_factory=list)

    def keys(self) -> list[str]:
        """The keys of narrative.json the composer writes."""
        diag = {"note": ["diagnostic_note"], "": []}.get(self.diagnostic, ["diagnostic"])
        return [*(["title"] if self.title else []), *(["records"] if self.records else []), *diag]


def _body(xml: str) -> tuple[int, int]:
    at = xml.find("<w:body")
    if at < 0:
        raise BuildError("the document has no body")
    return xml.index(">", at) + 1, xml.rindex("</w:body>")


def _top_paragraphs(xml: str, start: int = 0, end: int | None = None) -> list[Span]:
    """The paragraphs between ``start`` and ``end`` outside any table."""
    inside = [(t.start, t.end) for t in spans(xml, "w:tbl", start, end)]
    return [p for p in spans(xml, "w:p", start, end) if not any(a <= p.start < b for a, b in inside)]


def regions(xml: str) -> dict[str, Span]:
    """Each section's content, heading to next heading ("" is what comes before the first heading)."""
    start, end = _body(xml)
    names = {short_form._key(h): h for h, _ in short_form.SECTIONS}
    heads: list[tuple[str, Span]] = []
    for p in _top_paragraphs(xml, start, end):
        name = names.get(short_form._key(text_of(xml[p.start : p.end]).strip()))
        if name is not None and name not in {n for n, _ in heads}:
            heads.append((name, p))
    missing = [h for h, _ in short_form.SECTIONS if h not in {n for n, _ in heads}]
    if missing:
        raise BuildError(f'the document has no "{missing[0]}" heading')
    out = {"": Span(start, heads[0][1].start)}
    for i, (name, p) in enumerate(heads):
        out[name] = Span(p.end, heads[i + 1][1].start if i + 1 < len(heads) else end)
    return out


def _run(rpr: str, text: str) -> str:
    return f'<w:r>{rpr}<w:t xml:space="preserve">{escape(text, quote=False)}</w:t></w:r>' if text else ""


def _bold(rpr: str) -> str:
    if re.search(r"<w:b(?:\s[^>]*)?/>", rpr):
        return rpr
    if not rpr:
        return "<w:rPr><w:b/></w:rPr>"
    m = _RPR_HEAD.match(rpr)
    return rpr[: m.end()] + "<w:b/>" + rpr[m.end() :] if m else rpr


def para_like(template: str, text: str) -> str:
    """A paragraph set as ``template`` (its paragraph and first run's properties, no section break) saying ``text``."""
    ppr = _SECT.sub("", first(template, "w:pPr")) if template else ""
    rpr = first(first(template, "w:r"), "w:rPr") if template else ""
    return f"<w:p>{ppr}{_run(rpr, text)}</w:p>"


Make = Callable[[int, str, list[str]], str]


def _as_before(i: int, line: str, templates: list[str]) -> str:
    """Line ``i`` set as the section's own line ``i`` was (its last for any further line)."""
    return para_like(templates[min(i, len(templates) - 1)] if templates else "", line)


def with_lines(region: str, lines: list[str], make: Make = _as_before, after_table: bool = False) -> str:
    """The region with its lines of text (after its table, when ``after_table``) replaced by ``lines``; its tables,
    empty paragraphs and any section break stay where they are."""
    tables = spans(region, "w:tbl")
    paras = [p for p in _top_paragraphs(region) if text_of(region[p.start : p.end]).strip()
             and "<w:sectPr" not in region[p.start : p.end]]  # fmt: skip
    if after_table:
        if len(tables) != 1:
            raise BuildError("the section is not one table")
        paras = [p for p in paras if p.start >= tables[0].end]
    templates = [region[p.start : p.end] for p in paras]
    at = paras[0].start if paras else (tables[0].end if after_table else 0)
    out = region
    for p in reversed(paras):
        out = out[: p.start] + out[p.end :]
    return out[:at] + "".join(make(i, line, templates) for i, line in enumerate(lines)) + out[at:]


def _rows_of(region: str) -> tuple[list[Span], Span]:
    tables = spans(region, "w:tbl")
    if len(tables) != 1:
        raise BuildError("the section is not one table")
    t = tables[0]
    return spans(region, "w:tr", t.start + 1, t.end), t


def with_rows(region: str, rows: list[list[str]], *, keep_all: bool = False) -> str:
    """The region's one table with code's ``rows`` under its header row: in place of the rows there, or after
    them (``keep_all``, each kept byte for byte). A new row is shaped as the last kept row, else the first row
    under the header (the base's own), else the header."""
    trs, _t = _rows_of(region)
    if not trs:
        raise BuildError("the section's table has no row")
    data = trs[1:]
    kept = data if keep_all else []
    shape = kept[-1] if kept else (data[0] if data else trs[0])
    try:
        made = [table.make_row(region[shape.start : shape.end], [str(c) for c in r]) for r in rows]
    except table.TableError as exc:
        raise BuildError(str(exc)) from exc
    old = "".join(region[r.start : r.end] for r in kept)
    return region[: trs[0].end] + old + "".join(made) + region[trs[-1].end :]


def _labelled(cell: str, paragraphs: list[Any], marks: str) -> str:
    """A copy of a Medical Summary right cell holding each paragraph under its heading as a bold label, then marks."""
    para = first(cell, "w:p")
    ppr, rpr = first(para, "w:pPr"), first(first(para, "w:r"), "w:rPr")
    body = [f"<w:p>{ppr}{_run(_bold(rpr), f'{h}: ') if h else ''}{_run(rpr, str(t))}</w:p>" for h, t in paragraphs]
    body += [f"<w:p>{ppr}{_run(rpr, marks)}</w:p>"] if marks else []
    return cell[: cell.index(">") + 1] + first(cell, "w:tcPr") + "".join(body or [f"<w:p>{ppr}</w:p>"]) + "</w:tc>"


def visit_row(shape: str, v: dict[str, Any]) -> str:
    """A Medical Summary row shaped as ``shape`` holding code's visit: date and provider; paragraphs and marks."""
    tcs = spans(shape, "w:tc")
    if len(tcs) != 2:
        raise BuildError("the Medical Summary's row to copy is not two cells")
    left = table.cell_with(shape[tcs[0].start : tcs[0].end], "\n".join(CC.left_lines(v["left"])))
    right = _labelled(shape[tcs[1].start : tcs[1].end], v["paragraphs"], " ".join(str(v.get("marks") or "").split()))
    return shape[: tcs[0].start] + left + shape[tcs[0].end : tcs[1].start] + right + shape[tcs[1].end :]


def with_visits(region: str, exp: CC.Expected) -> str:
    """The Medical Summary: code's visits in code's order; on an update every delivered row kept byte for byte, in
    its place, the new ones placed by date (``compose_check._order``, the order the check holds it to)."""
    trs, _t = _rows_of(region)
    if not trs:
        raise BuildError("the Medical Summary's table has no row")
    old = [region[r.start : r.end] for r in trs] if exp.old_rows is not None else []
    if exp.old_rows is not None and len(old) != len(exp.old_rows):
        raise BuildError("the delivered Medical Summary's rows are not the rows read from it")
    shape = old[-1] if old else region[trs[0].start : trs[0].end]
    order = CC._order(exp)
    rows = [old[i] if kind == "old" else visit_row(shape, exp.visits[i]) for kind, i in order]
    return region[: trs[0].start] + "".join(rows) + region[trs[-1].end :]


def gap_template(base_xml: str) -> str:
    """The base's own gap line, the paragraph every gap line is set as; ``GAP_XML`` when it has none."""
    for p in _top_paragraphs(base_xml):
        if text_of(base_xml[p.start : p.end]).strip().startswith(CC._GAP_LINE):
            return base_xml[p.start : p.end]
    return GAP_XML


def _after_table(region: str, line: str) -> str:
    """The region with ``line`` added as a paragraph right after its one table, nothing else moved."""
    _trs, t = _rows_of(region)
    return region[: t.end] + para_like("", line) + region[t.end :]


def _diagnostic(plan: Plan, said: dict[str, Any]) -> Callable[[str], str] | None:
    if plan.diagnostic == "rows":  # a new chronology: the base's own rows replaced, its own lines kept
        return lambda r: with_rows(r, said["diagnostic"])
    if plan.diagnostic == "replace":  # an update whose delivered list had no code: its note goes with the filler
        return lambda r: with_lines(with_rows(r, said["diagnostic"]), [], after_table=True)
    if plan.diagnostic == "append":
        return lambda r: with_rows(r, said["diagnostic"], keep_all=True)
    if plan.diagnostic == "note":
        return lambda r: _after_table(r, said["diagnostic_note"])
    return None


def build(doc: bytes, base_xml: str, exp: CC.Expected, said: dict[str, Any], plan: Plan, kept_exhibits: int) -> bytes:
    """``doc`` (the base, or the delivered chronology) with code's sections written by code and the composer's
    parts (``said``, narrative.json as checked) where the plan put them. ``kept_exhibits``: on an update, the
    exhibits the delivered list already holds (code's rows after them are added). BuildError when a section
    has no place to write into."""
    xml = table.read_xml(doc)
    gap = gap_template(base_xml)
    edits: dict[str, Callable[[str], str]] = {
        CC.TIMELINE: lambda r: with_lines(r, exp.gaps, lambda _i, line, _t: para_like(gap, line)),
        CC.HISTORY: lambda r: with_rows(r, exp.history),
        CC.SUMMARY: lambda r: with_visits(r, exp),
        CC.EXHIBITS: lambda r: with_rows(r, exp.exhibit_rows[kept_exhibits:], keep_all=plan.update),
    }
    if plan.title:
        edits[""] = lambda r: with_lines(r, said["title"])
    if plan.records:
        edits[CC.RECORDS] = lambda r: with_lines(r, said["records"])
    if (diag := _diagnostic(plan, said)) is not None:
        edits[CC.DIAGNOSTIC] = diag
    out = xml
    for name, span in sorted(regions(xml).items(), key=lambda kv: kv[1].start, reverse=True):
        if name in edits:
            out = out[: span.start] + edits[name](out[span.start : span.end]) + out[span.end :]
    return table.with_xml(doc, out)


def header_of(xml: str, section: str) -> list[str]:
    """The header row of a section's one table, cell by cell ([] when it has no table)."""
    span = regions(xml)[section]
    try:
        trs, _t = _rows_of(xml[span.start : span.end])
    except BuildError:
        return []
    return (
        [" ".join(c.split()) for c in table.cells_of(xml[span.start : span.end][trs[0].start : trs[0].end])]
        if trs
        else []
    )


def lines_of(xml: str, section: str) -> list[str]:
    """A section's lines of text outside its tables, as the document has them."""
    span = regions(xml)[section]
    region = xml[span.start : span.end]
    return [t for p in _top_paragraphs(region) if (t := " ".join(text_of(region[p.start : p.end]).split()))]


__all__ = ["GAP_XML", "BuildError", "Plan", "build", "gap_template", "header_of", "lines_of", "para_like", "regions",
           "visit_row", "with_lines", "with_rows", "with_visits"]  # fmt: skip
