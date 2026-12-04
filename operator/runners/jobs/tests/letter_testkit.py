"""Invented firm letters as real .docx files, for the letter reader tests.

Every name, address and fact here is made up. A letter is built in the
order a firm writes one: the letterhead (in the page-one header, as a table
opening the body, as a floating table, or as paragraphs above the date), the
date, a delivery line, the addressee, the re (a "Re:" line or a re table),
the salutation, the body, the closing with the firm's name under it, the
signature space, the signer and a title line, then initials, enclosures and
a cc line.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt

from jobs.drafting.paper import letterhead as lh_mod

FIRM = "INVENTED LAW GROUP LLP"
STREET = "100 Example Avenue, Suite 1, Testville, AZ 85000"
COUNSEL = ("Pat Example, Esq.", "Example Defense LLP", "200 Sample Road", "Testville, AZ 85001")
INSURER = ("Sam Adjuster", "Invented Mutual Insurance Company", "300 Policy Lane", "Testville, AZ 85002")


@dataclass
class LetterSpec:
    #: "header", "table", "floating", "paras" or "none".
    head: str = "header"
    #: "tab" for a "Re:" line, "table" for a re table, "none".
    re: str = "tab"
    salutation: str = "Dear Counsel:"
    closing: str = "Very truly yours,"
    firm_line: bool = True
    title: bool = True
    delivery: bool = True
    tail: bool = True
    date: str = "December 3, 2026"
    #: The letterhead table's justification ("left", "center") and width type.
    table_jc: str = "left"
    table_w_type: str = "dxa"
    table_ind: int = -360
    header_ind: int = -540
    body_font: str = "Book Antiqua"
    addressee: tuple[str, ...] = COUNSEL
    #: The re's lines under its first, each "label: value".
    re_lines: tuple[str, ...] = ("Claim No.: 0000-TEST",)
    delivery_words: str = "VIA EMAIL ONLY"
    signer: str = "Alex Sample"
    titles: tuple[str, ...] = ("Attorney at Law",)
    initials: str = "AS/rt"


def _table(doc: Any, rows: list[list[str]]) -> Any:
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            t.cell(r, c).text = text
    return t


def _letterhead_table(doc: Any, spec: LetterSpec) -> None:
    t = _table(doc, [[FIRM, STREET]])
    pr = t._tbl.tblPr
    for gone in pr.findall(qn("w:tblW")):
        pr.remove(gone)
    width = 5000 if spec.table_w_type == "pct" else 9000
    pr.append(parse_xml(f'<w:tblW {nsdecls("w")} w:w="{width}" w:type="{spec.table_w_type}"/>'))
    if spec.table_jc != "left":
        pr.append(parse_xml(f'<w:jc {nsdecls("w")} w:val="{spec.table_jc}"/>'))
    if spec.head == "floating":
        pr.insert(
            1,
            parse_xml(
                f'<w:tblpPr {nsdecls("w")} w:leftFromText="180" w:rightFromText="180" '
                'w:vertAnchor="margin" w:horzAnchor="margin" w:tblpX="250" w:tblpY="120"/>'
            ),
        )
    else:
        pr.append(parse_xml(f'<w:tblInd {nsdecls("w")} w:w="{spec.table_ind}" w:type="dxa"/>'))


def _header(doc: Any, spec: LetterSpec) -> None:
    sec = doc.sections[0]
    sec.different_first_page_header_footer = True
    first = sec.first_page_header
    p = first.paragraphs[0]
    p.add_run(FIRM).bold = True
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.left_indent = Inches(spec.header_ind / 1440)
    q = first.add_paragraph(STREET)
    q.paragraph_format.left_indent = Inches(spec.header_ind / 1440)
    sec.header.paragraphs[0].add_run("Pat Example, Esq. / Page 2")


def _letterhead(doc: Any, spec: LetterSpec) -> None:
    if spec.head == "header":
        _header(doc, spec)
    elif spec.head in ("table", "floating"):
        _letterhead_table(doc, spec)
    elif spec.head == "paras":
        doc.add_paragraph(FIRM).alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph(STREET).alignment = WD_ALIGN_PARAGRAPH.CENTER


def _re(doc: Any, spec: LetterSpec) -> None:
    if spec.re == "tab":
        p = doc.add_paragraph()
        p.add_run("Re:\tSample v. Invented").bold = True
        for line in spec.re_lines:
            doc.add_paragraph(f"\t{line}")
    elif spec.re == "table":
        _table(doc, [["Re:", "Sample v. Invented"], *(["", line] for line in spec.re_lines)])
    doc.add_paragraph()


def _body(doc: Any, spec: LetterSpec) -> None:
    for text in (
        "We write about the invented matter named above.",
        "Please let us know a convenient time to talk about it.",
    ):
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.font.name = spec.body_font
        r.font.size = Pt(12)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        fmt = p.paragraph_format
        fmt.first_line_indent = Inches(0.5)
        fmt.line_spacing = 1.0
        fmt.space_after = Pt(12)


def _foot(doc: Any, spec: LetterSpec) -> None:
    doc.add_paragraph(spec.closing)
    if spec.firm_line:
        doc.add_paragraph(FIRM)
    for _ in range(3):
        doc.add_paragraph()
    doc.add_paragraph(spec.signer)
    if spec.title:
        for line in spec.titles:
            doc.add_paragraph(line)
    if spec.tail:
        doc.add_paragraph()
        doc.add_paragraph(spec.initials)
        doc.add_paragraph("Enclosures")
        doc.add_paragraph("cc:\tTest Client (via email)")


def build(spec: LetterSpec | None = None) -> Any:
    """An invented letter as an open python-docx Document."""
    spec = spec or LetterSpec()
    doc = Document()
    lh_mod.set_margins(doc, lh_mod.Margins(1440, 1440, 1440, 1440))
    _letterhead(doc, spec)
    doc.add_paragraph(spec.date)
    doc.add_paragraph()
    if spec.delivery:
        doc.add_paragraph(spec.delivery_words)
    for line in spec.addressee:
        doc.add_paragraph(line)
    doc.add_paragraph()
    _re(doc, spec)
    doc.add_paragraph(spec.salutation)
    _body(doc, spec)
    _foot(doc, spec)
    return doc


def save(path: Path, spec: LetterSpec | None = None) -> Path:
    build(spec).save(str(path))
    return path
