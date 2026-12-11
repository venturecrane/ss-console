"""`render`: the chronology .docx in the exemplar's layout. $0. Layout only:
every character of content comes from the assembled markdown.

The review note (Records Reviewed and Limitations) renders AT THE FRONT of
the client document, where the reader starts; the markdown keeps it at the
end because every stage before this one relies on that position. The
exhibit slice stops at that section, because prose after the exhibit table
once vanished from every delivered document (only pipe lines were kept).
The Prior Medical History block and the scope note are the body's preamble
and render before the entry table; markdown emphasis on their labels is
rendered as bold runs, not printed as asterisks. Timeline images render next
to the output document, never in a shared directory (one client's calendar
once rendered inside another's chronology).

A visit-first chronology (``medchron/visits/layout``) renders two tables
under the Medical Summary: the treatment entries, then, headed "Other
Medical History" with its note, the history entries. Its "Other Pages in the
Records" list renders after the Exhibit List, one row per listed run. The
timeline and its gap bars read the treatment entries only.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Callable

from ..medchron import docx_style as S, timeline
from ..medchron.update.repeats import ADDITIONAL
from ..medchron.visits import layout as LY
from .base import StageRun
from .group import Canon
from ..text_rules import DATE_HEAD, ENTRY_START as ENTRY_SPLIT

LIMITS = "## Records Reviewed and Limitations"


def emit_markdown_para(doc: Any, text: str) -> Any:
    p = doc.add_paragraph()
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text, flags=re.S)):
        if part:
            p.add_run(part).bold = bool(i % 2)
    return p


def write_cell(cell: Any, blocks: list[tuple[str, bool, bool]], font: str, size: int = 10) -> None:
    from docx.shared import Inches, Pt

    cell.text = ""
    first = cell.paragraphs[0]
    for i, (text, bold, bullet) in enumerate(blocks):
        p = first if i == 0 else cell.add_paragraph()
        if bullet:
            p.style = "List Bullet"
            p.paragraph_format.left_indent = Inches(0.22)
            p.paragraph_format.space_after = Pt(4)
        else:
            p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        if text:
            r = p.add_run(text)
            r.bold, r.font.size, r.font.name, r.font.color.rgb = bool(bold), Pt(size), font, S.BLACK


def summary_table(
    doc: Any, rows: list[str], widths: list[float], font: str, header_fill: str = "f1f1f1", bold_first_col: bool = True
) -> None:
    from docx.enum.table import WD_TABLE_ALIGNMENT

    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    cells = [r for r in cells if not all(re.fullmatch(r"-{2,}:?|:-{1,}:?", c or "---") for c in r)]
    if not cells:
        return
    ncols = max(len(r) for r in cells)
    t = doc.add_table(rows=len(cells), cols=ncols)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    S.fixed_layout(t)
    for i, row in enumerate(cells):
        S.no_split(t.rows[i])
        for j in range(ncols):
            c = t.cell(i, j)
            txt = row[j] if j < len(row) else ""
            if i > 0 and txt.startswith("(") and txt.endswith(")"):
                txt = txt[1:-1]
            write_cell(c, [(txt, i == 0 or (bold_first_col and j == 0), False)], font)
            S.borders(c, color="000000", sz=8)
            S.vcenter(c)
            S.cell_margins(c)
            if i == 0:
                S.shade(c, header_fill)
    S.set_widths(t, widths)
    doc.add_paragraph("")


def parse_entries(block: str) -> list[dict[str, Any]]:
    out = []
    for chunk in ENTRY_SPLIT.split(block):
        chunk = chunk.strip()
        m = DATE_HEAD.match(chunk)
        if not m:
            continue
        mm, dd, yy = m.groups()
        try:
            date(int(yy), int(mm), int(dd))
        except ValueError:
            continue
        lines = chunk.splitlines()
        out.append(
            {
                "date": lines[0].strip(),
                "provider": lines[1].split("|")[0].strip() if len(lines) > 1 else "",
                "body": lines[2:],
            }
        )
    return out


def body_table(doc: Any, entries: list[dict[str, Any]], headings: set[str], font: str) -> None:
    from docx.enum.table import WD_TABLE_ALIGNMENT

    if not entries:
        return
    t = doc.add_table(rows=len(entries), cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    S.fixed_layout(t)
    for i, e in enumerate(entries):
        left, right = t.cell(i, 0), t.cell(i, 1)
        write_cell(left, [(e["date"], True, False), (e["provider"], True, False)], font)
        S.shade(left, "f1f1f1")
        blocks: list[tuple[str, bool, bool]] = []
        prev_blank = True
        for ln in e["body"]:
            s = ln.strip()
            if not s:
                if not prev_blank:
                    blocks.append(("", False, False))
                    prev_blank = True
                continue
            is_head = s in headings
            blocks.append((s, is_head, not is_head))
            prev_blank = False
        while blocks and blocks[-1][0] == "":
            blocks.pop()
        write_cell(right, blocks or [("", False, False)], font)
        for c in (left, right):
            S.borders(c, color="424242", sz=4)
            S.vcenter(c)
            S.cell_margins(c)
        S.allow_split(t.rows[i])
    S.set_widths(t, [1.38, 5.09])


def gap_bar(doc: Any, a: date, b: date, days: int, font: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(10)
    r = p.add_run(f"Treatment Gap  {a.strftime('%b %-d, %Y')} - {b.strftime('%b %-d, %Y')}  ({days} days)")
    r.bold, r.font.size, r.font.name, r.font.color.rgb = True, Pt(9), font, S.BLACK
    bdr = OxmlElement("w:pBdr")
    for edge in ("top", "bottom"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "4")
        e.set(qn("w:color"), "9a9a9a")
        bdr.append(e)
    p._p.get_or_add_pPr().append(bdr)


def section(text: str, name: str, upto: str) -> str:
    return text.split(f"## {name}\n", 1)[1].split(f"## {upto}", 1)[0]


def _front(doc: Any, limits_block: str, log: Callable[[str], None]) -> int | None:
    """The review note at the front; None when it emitted nothing from a
    non-empty block (the renderer refuses rather than drop the section)."""
    if not limits_block.strip():
        return 0
    doc.add_paragraph("Records Reviewed and Limitations", style="Heading 1")
    emitted = 0
    for raw_line in limits_block.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("* "):
            emit_markdown_para(doc, line[2:].strip()).style = doc.styles["List Bullet"]
        else:
            emit_markdown_para(doc, line)
        emitted += 1
    if not emitted:
        log("build_doc emitted a limitations section and the renderer produced no paragraphs from it")
        return None
    doc.add_paragraph("")
    return emitted


def _preamble(doc: Any, body: str) -> None:
    preamble = ENTRY_SPLIT.split(body)[0].strip()
    if not preamble:
        return
    for para in [p.strip() for p in preamble.split("\n\n") if p.strip()]:
        first = para.splitlines()[0].strip()
        if first and len(first) < 60 and not first.endswith("."):
            doc.add_paragraph(first, style="Heading 2")
            rest = "\n".join(para.splitlines()[1:]).strip()
            if rest:
                emit_markdown_para(doc, rest)
        else:
            emit_markdown_para(doc, para)
    doc.add_paragraph("")


def _history(doc: Any, entries: list[dict[str, Any]], headings: set[str], font: str) -> None:
    """The second table under the Medical Summary: its heading, its note, its entries."""
    if not entries:
        return
    doc.add_paragraph("")
    doc.add_paragraph(LY.HEADING, style="Heading 2")
    emit_markdown_para(doc, LY.NOTE)
    body_table(doc, entries, headings, font)


def _timeline(doc: Any, visuals: dict[str, Any], imgdir: Any, font: str) -> None:
    from docx.shared import Inches

    if not visuals["lane_order"]:
        return
    doc.add_picture(str(imgdir / "timeline.png"), width=Inches(S.CONTENT_W))
    for y in visuals["years"]:
        doc.add_picture(str(imgdir / f"cal-{y}.png"), width=Inches(S.CONTENT_W))
        for a, b, n in visuals["gaps"]:
            if a.year == y:
                gap_bar(doc, a, b, n, font)
    doc.add_picture(str(imgdir / "legend.png"), width=Inches(S.CONTENT_W))


def render_text(text: str, dst: Path, *, cfg: Any, incident_date: str, log: Callable[[str], None]) -> int:
    """The chronology markdown `text` rendered to `dst`. The update renders
    through here too (its base proof and its updated document), so the seat
    has one renderer and the proof measures the one the firm received."""
    from docx import Document

    out_dir = dst.parent
    font = str(cfg.get("format", "font") or "Calibri")
    headings = {str(h) for h in (cfg.get("format", "subsections") or [])} | {"Discharge / Discontinuation in Care"}
    headings.add(ADDITIONAL)  # an update's "Additional findings" row (``update/repeats.py``)
    title = text.splitlines()[0].strip()
    prov_rows = [
        ln
        for ln in section(text, "Treatment Timeline", "Diagnostic Highlights").splitlines()
        if ln.strip().startswith("|")
    ]
    icd_rows = [
        ln
        for ln in section(text, "Diagnostic Highlights", "Medical Chronology").splitlines()
        if ln.strip().startswith("|")
    ]
    body, hist_body = LY.split_body(section(text, "Medical Chronology", "Exhibit List"))
    ex_block = text.split("## Exhibit List", 1)[1].split(LIMITS, 1)[0]
    ex_rows = [ln for ln in ex_block.splitlines() if ln.strip().startswith("|")]
    limits_block = text.split(LIMITS, 1)[1] if LIMITS in text else ""
    incident = date(*(int(x) for x in incident_date.split("-")))
    imgdir = out_dir / "img"
    visuals = timeline.render(
        LY.treatment_only(text),
        imgdir,
        incident,
        int(cfg.get("chronology", "treatment_gap_days", 45)),
        Canon(cfg),
        {h.lower() for h in headings},
    )

    doc = Document()
    S.build_styles(doc, font)
    S.page_number_footer(doc, font)
    doc.add_paragraph(title, style="Title")
    limits_emitted = _front(doc, limits_block, log)
    if limits_emitted is None:
        return 1
    doc.add_paragraph("1.  Treatment Timeline", style="Heading 1")
    _timeline(doc, visuals, imgdir, font)
    doc.add_paragraph("2.  Past Treatment History", style="Heading 1")
    summary_table(doc, prov_rows, [2.54, 1.74, 1.10, 1.12], font)
    doc.add_paragraph("3.  Diagnostic Highlights", style="Heading 1")
    summary_table(doc, icd_rows, [0.81, 3.43, 1.12, 1.12], font)
    doc.add_paragraph("4.  Medical Summary", style="Heading 1")
    _preamble(doc, body)
    entries = parse_entries(body)
    body_table(doc, entries, headings, font)
    history = parse_entries(hist_body)
    _history(doc, history, headings, font)
    doc.add_paragraph("")
    doc.add_paragraph("5.  Exhibit List", style="Heading 1")
    summary_table(doc, ex_rows, [1.25, 5.25], font, header_fill="f3f6fe", bold_first_col=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc.save(str(dst))
    log(
        f"wrote {dst.name}: {len(entries)} entries{f' and {len(history)} under {LY.HEADING}' if history else ''}, {max(len(prov_rows) - 1, 0)} providers, {max(len(icd_rows) - 1, 0)} ICD rows, "
        f"{max(len(ex_rows) - 1, 0)} exhibits, {len(visuals['years'])} calendar year(s), {len(visuals['gaps'])} gap bar(s), "
        f"{limits_emitted} limitations line(s)"
    )
    return 0


def chronology_name(sr: StageRun) -> str:
    stamp = sr.date_stamp or date.today().strftime("%m-%d-%y")
    name = str(sr.cfg.get("delivery", "chronology_name_template") or "{CLIENT} - Medical Chronology {MM-DD-YY}.docx")
    return name.replace("{CLIENT}", sr.unit.client_name).replace("{MM-DD-YY}", stamp)


#: ``dag.py``'s rows for a redo's two stops ("failed"/"held" are ``dag.FAILED``/``dag.HELD``).
REDO_EXITS = {
    2: (
        "failed",
        "render_unmeasured: render: the redo's new document pages could not be measured; nothing was filed",
    ),
    3: (
        "held",
        "redo_no_collapse: render: the redo's record does not show each visit written once (no visits.json "
        "from visit_cut, no visit cut, a visit packet held, or the new document runs over "
        "85% of the delivered pages), so the redo's "
        "reply could not be true; nothing was filed",
    ),
    4: (
        "held",
        "redo_refused:not_newest: render: the firm has had a newer chronology on this matter than the one "
        "redone, or that could not be read; nothing was filed",
    ),
}


def run(sr: StageRun) -> int:
    rd = sr.slug_dir / "runs" / sr.unit.unit
    out_dir = sr.slug_dir / "out" / sr.unit.unit
    text = (rd / "final-chronology.md").read_text(encoding="utf-8")
    dst = out_dir / chronology_name(sr)
    code = render_text(text, dst, cfg=sr.cfg, incident_date=sr.job.incident_date, log=sr.log)
    if code or not getattr(sr.job, "redo_of", None):
        return code
    # A redo's reply states the new document's pages (``medchron/redo.py``),
    # measured here on the rendered pages, before anything is filed.
    from ..medchron import redo

    stale = redo.newer(sr.job)
    if stale is not None:
        sr.log(f"redo: not filed: {stale}")
        return redo.NOT_NEWEST_EXIT
    held = redo.not_once(rd)
    if held is not None:
        sr.log(f"redo: not filed: {held}; the reply would claim a form it cannot show")
        return redo.NO_COLLAPSE_EXIT
    try:
        after = redo.record(rd, dst, firm_form=sr.cfg.admin_pages)
    except redo.Unmeasured as exc:
        sr.log(f"redo: the new document's pages could not be measured ({exc})")
        return redo.UNMEASURED_EXIT
    sr.log(f"redo: the new document runs {after} pages")
    held = redo.too_long(getattr(sr.job, "redo_pages_before", None), after)
    if held is not None:
        sr.log(f"redo: not filed: {held}")
        return redo.NO_COLLAPSE_EXIT
    return 0
