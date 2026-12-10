"""Pleading paper: the rendered Word file laid onto the firm's pleading paper.

Used only when the attorney's request asks for it ("on pleading paper", "into
the caption"): the firm's house style drafts discovery on plain paper by
default (house style D1), and an explicit request overrides that default
(``drafting-firm.yaml`` ``format.pleading`` records the precedence and the
paper's geometry). Without a ``format.pleading`` block a pleading request
cannot be honored and the pre-delivery review holds the job for SMD.

The paper is built the way Word's own pleading template builds it, which is
how the firm's signed papers are laid out (read from the structure of the
firm's specimen, never its text):

* a text box anchored in the page header at the top margin, left of the
  text, holding the line numbers 1 to N, one paragraph each at the exact
  line pitch;
* two vertical rules left of the text and one right of it, the full page
  height;
* every paragraph of the body, tables included, at exactly the same pitch
  with no space before or after, so each line of text sits on a number
  (California Rules of Court, rule 2.108: lines numbered consecutively on the
  left margin, one and a half or double spaced);
* a footer with the page number, a rule, and the document's title in 10-point
  type (rule 2.110).

``check`` reads a file back against the same spec; ``format_check`` runs it
instead of the plain-paper rule when the job's paper is pleading.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EMU_PER_INCH = 914400
EMU_PER_PT = 12700
#: The names our line-number box and margin rules carry inside the file. Plain names: a shape's name travels
#: in every document built on it, so it names no one (records_contract.file_marks; a real brief carried
#: "SMD Pleading Line Numbers", 2026-12-09).
BOX_NAME = "Pleading Line Numbers"
RULE_NAMES = ("Pleading Rule Left 1", "Pleading Rule Left 2", "Pleading Rule Right")
#: The names the box and rules carried before, in the same order (box first): a document delivered then and
#: revised now is our paper, laid afresh under the new names, never read as the firm's own numbering.
LEGACY_NAMES = (
    "SMD Pleading Line Numbers",
    "SMD Pleading Left Rule 1",
    "SMD Pleading Left Rule 2",
    "SMD Pleading Right Rule",
)
_OUR_BOX = re.compile('name="(?:' + "|".join(re.escape(n) for n in (BOX_NAME, LEGACY_NAMES[0])) + ')"')
PAGE_HEIGHT_IN = 11.0
TITLE_PT = 10
#: The words that make a request a request for pleading paper. An attorney's own
#: phrasing on 2026-10-12 ("into the caption so that they are on pleading
#: paper") and the plain forms.
ASKS = re.compile(
    r"(?i)\bpleading\s+(?:paper|format|template|caption|form)\b|\bon\s+(?:our\s+|the\s+|a\s+)?pleading\b|"
    r"\binto\s+(?:the\s+|our\s+|a\s+)?(?:pleading|caption)\b|\bline[-\s]numbered\b"
)
NOT_PLEADING = re.compile(r"(?i)\bnot\s+(?:on\s+)?(?:line[-\s]numbered\s+)?pleading\b|\bplain\s+paper\b")


def wants_pleading(request: str) -> bool:
    """True when the request asks for pleading paper; a request that says
    "not pleading" or "plain paper" does not."""
    return bool(ASKS.search(request or "")) and not NOT_PLEADING.search(request or "")


@dataclass(frozen=True)
class Spec:
    lines: int = 28
    pitch_pt: float = 24.0
    #: top, right, bottom, left, in inches.
    margins_in: tuple[float, float, float, float] = (0.5, 0.5, 0.69, 1.5)
    font: str = "Times New Roman"
    size_pt: float = 12.0

    @property
    def box_height_emu(self) -> int:
        return int(round(self.lines * self.pitch_pt * EMU_PER_PT))


def spec_for(fmt: dict[str, Any]) -> Spec | None:
    """The firm's authored pleading paper, or None when the firm has none."""
    p = fmt.get("pleading")
    if not isinstance(p, dict):
        return None
    return Spec(
        lines=int(p["lines"]),
        pitch_pt=float(p["line_pitch_pt"]),
        margins_in=tuple(float(x) for x in p["margins_in"]),  # type: ignore[arg-type]
        font=str(fmt["font"]),
        size_pt=float(fmt["size_pt"]),
    )


_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)


def _anchor(shape_id: int, name: str, x_emu: int, y_emu: int, cx: int, cy: int, rel_v: str, body: str) -> str:
    return (
        f'<mc:AlternateContent {_NS}><mc:Choice Requires="wps"><w:drawing>'
        f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{251659264 + shape_id}" '
        'behindDoc="1" locked="1" layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="margin"><wp:posOffset>{x_emu}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="{rel_v}"><wp:posOffset>{y_emu}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
        f'<wp:docPr id="{shape_id}" name="{name}"/><wp:cNvGraphicFramePr/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f"{body}</a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice></mc:AlternateContent>"
    )


def _rule(shape_id: int, name: str, x_emu: int) -> str:
    h = int(PAGE_HEIGHT_IN * EMU_PER_INCH)
    body = (
        "<wps:wsp><wps:cNvCnPr/><wps:spPr>"
        f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="{h}"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom>'
        '<a:ln w="9525"><a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:ln></wps:spPr><wps:bodyPr/></wps:wsp>'
    )
    return _anchor(shape_id, name, x_emu, 0, 0, h, "page", body)


def _numbers(spec: Spec) -> str:
    twips = int(round(spec.pitch_pt * 20))
    half = int(round(spec.size_pt * 2))
    paras = "".join(
        f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{twips}" w:lineRule="exact"/><w:jc w:val="right"/></w:pPr>'
        f'<w:r><w:rPr><w:rFonts w:ascii="{spec.font}" w:hAnsi="{spec.font}" w:cs="{spec.font}"/>'
        f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/></w:rPr><w:t>{n}</w:t></w:r></w:p>'
        for n in range(1, spec.lines + 1)
    )
    width = int(0.4 * EMU_PER_INCH)
    body = (
        '<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr>'
        f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{width}" cy="{spec.box_height_emu}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>'
        f"<wps:txbx><w:txbxContent>{paras}</w:txbxContent></wps:txbx>"
        '<wps:bodyPr rot="0" vert="horz" wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t"><a:noAutofit/></wps:bodyPr>'
        "</wps:wsp>"
    )
    return _anchor(1, BOX_NAME, -int(0.55 * EMU_PER_INCH), 0, width, spec.box_height_emu, "margin", body)


def _exact(pf: Any, pitch_pt: float) -> None:
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    pf.line_spacing = Pt(pitch_pt)
    pf.space_before, pf.space_after = Pt(0), Pt(0)


def single_spaced(paras: list[Any]) -> None:
    """Plain paper's head and closing: single spaced, no space between lines
    (``response_page.apply``)."""
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    for p in paras:
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(0), Pt(0)
        pf.line_spacing, pf.line_spacing_rule = 1.0, WD_LINE_SPACING.SINGLE


def body_at_pitch(paras: list[Any], pitch_pt: float) -> None:
    """Plain paper's body: every line at exactly ``pitch_pt`` points, no space
    between lines (``response_page.apply``)."""
    from docx.shared import Pt

    for p in paras:
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(0), Pt(0)
        pf.line_spacing = Pt(pitch_pt)


def _all_paragraphs(doc: Any) -> list[Any]:
    out = list(doc.paragraphs)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                out += list(cell.paragraphs)
    return out


def title_of(doc: Any) -> str:
    """The paper's title as its caption prints it: the first bold line naming
    a discovery set, in the caption table or alone above it. Never body prose:
    on 2026-11-04 a brief's first paragraph that mentioned a request for
    admission was printed in its footer as the brief's title.

    Never an item's label ("RESPONSE TO FORM INTERROGATORY NO. 2.1:"), the
    responses' section heading ("RESPONSES TO ...") or an unfilled slot, and,
    when the paper has a caption table, never a line below it: on 2026-12-02 a
    caption whose title cell was still a slot put the first item's label in
    3 of 3 footers."""
    pat = re.compile(r"(?i)interrogatories|requests?\s+for\s+(admission|production)|responses?\s+to")

    def titled(p: Any) -> bool:
        runs = [r for r in p.runs if r.text.strip()]
        text = p.text.strip()
        return (
            bool(runs)
            and pat.search(text) is not None
            and all(r.bold for r in runs)
            and len(text) <= 200
            and not NOT_A_TITLE.search(text)
        )

    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    if titled(p):
                        return " ".join(p.text.split())
    from docx.text.paragraph import Paragraph

    above: list[Any] = []
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}tbl"):
            break  # a caption table: only a title alone above it is the paper's
        if el.tag.endswith("}p"):
            above.append(Paragraph(el, doc))
    return next((" ".join(p.text.split()) for p in above if titled(p) and not SECTION_HEAD.match(p.text)), "")


#: What reads like a title and is not one: an item's label, a request word and
#: its number ("SPECIAL INTERROGATORY NO. 3:", "RESPONSE TO FORM INTERROGATORY
#: NO. 2.1:"), or an unfilled slot. A title's "SET NO. 1" is not a label.
NOT_A_TITLE = re.compile(
    r"(?i)\b(?:INTERROGATOR(?:Y|IES)|ADMISSIONS?|PRODUCTION|REQUESTS?)\s+NO\.?\s*\d+(?:\.\d+)?\s*[:.]?\s*$|\{\{"
)
#: The responses' own section heading ("RESPONSES TO SPECIAL INTERROGATORIES"),
#: never a title outside the caption table (a title there names its party first).
SECTION_HEAD = re.compile(r"(?i)^[\W_]*RESPONSES?\s+TO\b")


def paper_for(fmt: dict[str, Any], cls: str, request_text: str) -> str:
    """``pleading`` when the request asks for it, or the firm files this class
    on pleading paper by default (``format.pleading_classes``), and the firm
    authored its pleading paper; otherwise ``plain``."""
    asked = wants_pleading(request_text) or cls in (fmt.get("pleading_classes") or ())
    return "pleading" if asked and spec_for(fmt) is not None else "plain"


def apply_for(path: Path, fmt: dict[str, Any], cls: str) -> list[str]:
    """``apply`` with the firm's paper and the class's authored footer title."""
    spec = spec_for(fmt)
    if spec is None:
        raise ValueError("pleading paper: the firm has none authored")
    from . import briefpage

    notes = apply(path, spec, authored_title(fmt, cls))
    briefpage.apply(path, fmt, cls, spec.pitch_pt, move=False)  # the first page and signature, single spaced again
    return notes


def authored_title(fmt: dict[str, Any], cls: str) -> str | None:
    """The footer title the firm wrote for the class (``layout.<class>.footer_title``)."""
    return ((fmt.get("layout") or {}).get(cls) or {}).get("footer_title") or None


#: A footer line that names a document's kind (its running title): "Special
#: Interrogatories, Set One", "Responses to Requests for Admission", "Deposition
#: Outline", "Mediation Brief". A confidentiality legend or the firm's name is not one.
RUNNING_TITLE = re.compile(
    r"(?i)\binterrogator(y|ies)\b|\brequests?\s+for\s+(admissions?|production)\b|\bresponses?\s+to\b|"
    r"\bdeposition\b|\bmemorandum\b|\bmediation\s+brief\b|\bsettlement\s+conference\s+(brief|statement)\b|"
    r"\bset\s+(no\.\s*)?(one|two|three|four|five|\d+)\b"
)


def running_title_lines(blob: bytes) -> int:
    """How many footer lines of the file name a document's kind (``RUNNING_TITLE``): counts only."""
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(blob))
    n = 0
    for name in z.namelist():
        if re.fullmatch(r"word/footer\d*\.xml", name):
            for p in re.findall(r"<w:p\b.*?</w:p>", z.read(name).decode("utf-8", "replace"), re.S):
                n += bool(RUNNING_TITLE.search("".join(_T.findall(p))))
    return n


def retitle_footer(path: Path, fmt: dict[str, Any], cls: str) -> list[str]:
    """On a document rendered on a firm's styles base: every footer line that
    names a document's kind (the base's source document's own running title,
    "Special Interrogatories, Set One") is replaced by THIS draft's title, the
    one the pleading-paper footer writes (``authored_title``, else
    ``title_of``), in the line's own first run, so the firm's footer layout,
    fonts and page number stay. With no title found the stale one is cleared,
    never kept: a wrong title is worse than none. In place; returns notes.

    A footer with no title line at all, whose page number is followed by two
    or more empty lines (the firm's base as stocked: its source's title
    cleared), gets the title on the first of them, in the line's own font (2026-12-02: 5 of 5
    renders on such a base printed no title)."""
    import docx

    doc = docx.Document(str(path))
    title = authored_title(fmt, cls) or title_of(doc)
    changed = 0
    for sec in doc.sections:
        parts = [sec.footer, sec.first_page_footer, sec.even_page_footer]
        for part in parts:
            if part.is_linked_to_previous:
                continue
            titled = False
            for p in part.paragraphs:
                runs = [r for r in p.runs if r.text]
                if runs and p.text.strip() == title:
                    titled = True
                if not runs or not RUNNING_TITLE.search(p.text) or p.text.strip() == title:
                    continue
                runs[0].text = title
                for r in runs[1:]:
                    r.text = ""
                changed += 1
                titled = True
            if title and not titled and _title_below_page_number(part.paragraphs, title):
                changed += 1
    if not changed:
        return []
    buf = io.BytesIO()
    doc.save(buf)
    part_path = path.with_name(f".{path.name}.retitle.tmp")
    part_path.write_bytes(buf.getvalue())
    part_path.replace(path)
    what = "this draft's title" if title else "nothing (no title found for this draft)"
    return [f"the firm's footer: {changed} running-title line(s) from its example replaced with {what}"]


_PAGE_FIELD = re.compile(r"(?i)<w:instrText\b[^>]*>\s*PAGE\b|<w:fldSimple\b[^>]*w:instr=\"\s*PAGE\b")


def _title_below_page_number(paras: list[Any], title: str) -> bool:
    """``title`` written on the empty line just below the footer's page number,
    in that line's own font (its paragraph mark's); False when there is none.
    Only where two or more empty lines follow the page number (the stocked
    base's cleared title line and its spacer): one trailing empty paragraph is
    Word's ordinary end of a footer that has no title by design."""
    import copy

    from docx.oxml.ns import qn

    def empty(p: Any) -> bool:
        return not p.text.strip() and not _PAGE_FIELD.search(p._p.xml)

    for k, p in enumerate(paras[:-2]):
        nxt = paras[k + 1]
        if not _PAGE_FIELD.search(p._p.xml) or not (empty(nxt) and empty(paras[k + 2])):
            continue
        run = nxt.add_run(title)
        ppr = nxt._p.pPr
        mark = ppr.find(qn("w:rPr")) if ppr is not None else None
        if mark is not None:
            run._r.insert(0, copy.deepcopy(mark))
        return True
    return False


_ATTACHMENT_TITLE = re.compile(r"(?i)^\s*(proof of service|declaration for additional discovery)\b")


def _court_and_attachments(doc: Any) -> None:
    """The court's name centered above the caption table (bold lines before
    it), and each attachment (a declaration, the proof of service) on a new
    page, as the firm's papers set them."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}tbl"):
            break
        if el.tag.endswith("}p"):
            from docx.text.paragraph import Paragraph

            p = Paragraph(el, doc)
            runs = [r for r in p.runs if r.text.strip()]
            if runs and all(r.bold for r in runs) and re.search(r"(?i)\bcourt\b|\bcounty\b", p.text):
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for p in doc.paragraphs:
        if _ATTACHMENT_TITLE.match(p.text) and len(p.text) < 120:
            p.paragraph_format.page_break_before = True


#: The fewest consecutive numbers a header text box must hold to be a firm's
#: own line numbering (California pleading paper numbers 26 or 28).
MIN_DRAWN_LINES = 10
BOX_DRAWN, SETTING_DRAWN = "text_box", "line_numbering"
_TXBX = re.compile(r"<w:txbxContent\b[^>]*>(.*?)</w:txbxContent>", re.S)
_T = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")


def drawn_numbers(blob: bytes) -> tuple[str, int] | None:
    """How the file's own paper already numbers its lines, read from its XML:
    (``text_box``, N) when a header part holds a text box whose only words are
    the numbers 1 to N in order (N >= ``MIN_DRAWN_LINES``; Word's pleading
    template and a firm's pleading paper both draw it so, ours included), or
    (``line_numbering``, 0) when the section turns on Word's line numbering
    (``w:lnNumType``). None when it draws none: then ``apply`` lays ours."""
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(blob))
    for name in z.namelist():
        if not re.fullmatch(r"word/header\d*\.xml", name):
            continue
        for box in _TXBX.findall(z.read(name).decode("utf-8", "replace")):
            words = " ".join(_T.findall(box)).split()
            if len(words) >= MIN_DRAWN_LINES and words == [str(n) for n in range(1, len(words) + 1)]:
                return BOX_DRAWN, len(words)
    if "word/document.xml" in z.namelist() and b"<w:lnNumType" in z.read("word/document.xml"):
        return SETTING_DRAWN, 0
    return None


def _header_xml(blob: bytes) -> bytes:
    import zipfile

    z = zipfile.ZipFile(io.BytesIO(blob))
    return b"".join(z.read(n) for n in z.namelist() if re.fullmatch(r"word/header\d*\.xml", n))


def _lay_numbers(sec: Any, spec: Spec) -> None:
    """Our line-number box and margin rules, anchored in the section's header
    (its first paragraph's runs replaced)."""
    from docx.oxml import parse_xml
    from docx.shared import Pt

    _top, right, _bottom, left = spec.margins_in
    header = sec.header
    header.is_linked_to_previous = False
    hp = header.paragraphs[0] if header.paragraphs else header.add_paragraph()
    for r in list(hp.runs):
        r._r.getparent().remove(r._r)
    hp.paragraph_format.line_spacing = Pt(1)
    hp.paragraph_format.space_before, hp.paragraph_format.space_after = Pt(0), Pt(0)
    text_w = int((8.5 - left - right) * EMU_PER_INCH)
    shapes = [
        _numbers(spec),
        _rule(2, RULE_NAMES[0], -int(0.08 * EMU_PER_INCH)),
        _rule(3, RULE_NAMES[1], -int(0.12 * EMU_PER_INCH)),
        _rule(4, RULE_NAMES[2], text_w + int(0.06 * EMU_PER_INCH)),
    ]
    for xml in shapes:
        run = hp.add_run()
        run._r.append(parse_xml(xml))


def apply(path: Path, spec: Spec, title: str | None = None) -> list[str]:
    """Lay the rendered file at ``path`` onto pleading paper, in place. The
    footer carries ``title`` (the firm's authored one) when given, else the
    title the paper's caption prints (``title_of``).

    A file rendered on a firm's styles base whose paper already numbers its
    lines (``drawn_numbers``) keeps the firm's header and its numbering, and
    gets no second set: only the margins, the line pitch, the court line and
    the footer are laid."""
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn
    from docx.shared import Inches

    from smokeball_connector.docx_base import add_page_field, set_run_font

    blob = Path(path).read_bytes()
    # Our own paper laid before is laid afresh, as it always was; only the firm's is kept.
    ours = _OUR_BOX.search(_header_xml(blob).decode("utf-8", "replace"))
    drawn = None if ours else drawn_numbers(blob)
    doc = docx.Document(str(path))
    if len(doc.sections) != 1:
        raise ValueError("pleading paper: the rendered file has more than one section")
    sec = doc.sections[0]
    top, right, bottom, left = spec.margins_in
    sec.top_margin, sec.right_margin, sec.bottom_margin, sec.left_margin = (
        Inches(top),
        Inches(right),
        Inches(bottom),
        Inches(left),
    )
    sec.header_distance, sec.footer_distance = Inches(min(0.5, top / 2)), Inches(min(0.3, bottom / 2))
    if drawn is None:
        for ln in sec._sectPr.findall(qn("w:lnNumType")):
            sec._sectPr.remove(ln)
    for p in _all_paragraphs(doc):
        _exact(p.paragraph_format, spec.pitch_pt)
    _court_and_attachments(doc)
    if drawn is None:
        _lay_numbers(sec, spec)
    footer = sec.footer
    footer.is_linked_to_previous = False
    for p in list(footer.paragraphs):
        p._p.getparent().remove(p._p)
    page = footer.add_paragraph()
    page.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run_font(add_page_field(page), spec.font, spec.size_pt)
    title = title or title_of(doc)
    tp = footer.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    ppr = tp._p.get_or_add_pPr()
    ppr.append(
        parse_xml(
            '<w:pBdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:top w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr>'
        )
    )
    set_run_font(tp.add_run(title or " "), spec.font, TITLE_PT)
    buf = io.BytesIO()
    doc.save(buf)
    part = path.with_name(f".{path.name}.pleading.tmp")
    part.write_bytes(buf.getvalue())
    part.replace(path)
    notes = [
        f"laid on the firm's pleading paper ({spec.lines} numbered lines at {spec.pitch_pt:g} point), as requested"
    ]
    if drawn is not None:
        notes.append(f"pleading paper: the firm's own file numbers the lines ({drawn[0]}); no second set was added")
    if not title:
        notes.append("pleading paper: no title was found for the footer; the footer carries the page number only")
    return notes


def check(doc: Any, blob: bytes, spec: Spec, off_pitch: list[Any] | None = None) -> list[str]:
    """What is wrong with ``doc`` as pleading paper under ``spec``; empty is a
    pass. ``off_pitch``: the lines the firm sets single spaced (``briefpage``,
    which checks them: the first page, the signature lines), which this pitch
    rule skips."""
    import zipfile

    from docx.shared import Inches

    fails: list[str] = []
    sec = doc.sections[0]
    want = tuple(Inches(x) for x in spec.margins_in)
    got = (sec.top_margin, sec.right_margin, sec.bottom_margin, sec.left_margin)
    if any(abs(int(a) - int(b)) > 635 for a, b in zip(got, want)):
        fails.append("pleading: margins are not the firm's pleading paper")
    z = zipfile.ZipFile(io.BytesIO(blob))
    headers = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.startswith("word/header"))
    theirs = drawn_numbers(blob) if not _OUR_BOX.search(headers) else None
    if theirs is not None:
        # The firm's own paper numbers the lines (a styles base): its count is
        # checked, and its box and rules are its own, so ours are not required.
        if theirs[0] == BOX_DRAWN and theirs[1] != spec.lines:
            fails.append(f"pleading: the firm's paper numbers {theirs[1]} lines, the authored paper {spec.lines}")
        return fails + _pitch_and_page(doc, z, spec, off_pitch)
    box = re.search(r"<w:txbxContent>(.*?)</w:txbxContent>", headers, re.S)
    nums = re.findall(r"<w:t>(\d+)</w:t>", box.group(1)) if box else []
    if nums != [str(n) for n in range(1, spec.lines + 1)]:
        fails.append(f"pleading: the header does not number lines 1 to {spec.lines}")
    elif (
        box
        and len(re.findall(rf'w:line="{int(round(spec.pitch_pt * 20))}" w:lineRule="exact"', box.group(1)))
        != spec.lines
    ):
        fails.append(f"pleading: the line numbers are not at exactly {spec.pitch_pt:g} point")
    rules = max(sum(headers.count(f'name="{n}"') for n in names) for names in (RULE_NAMES, LEGACY_NAMES[1:]))
    if rules != len(RULE_NAMES):
        fails.append("pleading: the margin rules are missing")
    if not _OUR_BOX.search(headers):
        fails.append("pleading: no line-number box")
    return fails + _pitch_and_page(doc, z, spec, off_pitch)


def _pitch_and_page(doc: Any, z: Any, spec: Spec, off_pitch: list[Any] | None) -> list[str]:
    """Every line of the body at the paper's pitch, and a page number in the footer."""
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    fails: list[str] = []
    held = list(off_pitch or [])
    skip = {id(p._p) for p in held}
    off = [
        p
        for p in _all_paragraphs(doc)
        if p.text.strip()
        and id(p._p) not in skip
        and (
            p.paragraph_format.line_spacing != Pt(spec.pitch_pt)
            or p.paragraph_format.line_spacing_rule != WD_LINE_SPACING.EXACTLY
            or (p.paragraph_format.space_before or Pt(0)) != Pt(0)
            or (p.paragraph_format.space_after or Pt(0)) != Pt(0)
        )
    ]
    if off:
        fails.append(
            f"pleading: {len(off)} paragraph(s) off the {spec.pitch_pt:g}-point line pitch: {off[0].text[:40]}"
        )
    footers = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.startswith("word/footer"))
    if not re.search(r"<w:instrText[^>]*>\s*PAGE\b", footers) and 'w:instr=" PAGE' not in footers:
        fails.append("pleading: no page number in the footer")
    return fails
