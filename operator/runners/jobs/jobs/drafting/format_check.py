"""`format_check`: the rendered Word file against the firm's authored format.

The rules come from ``drafting-firm.yaml``'s ``format`` block and nowhere
else: the effective class rules are the renderer's product defaults with the
firm's house style laid over them (``house.rules_for``), the same override the
render used, so the check reads the document back against what the firm wrote.
The specimen briefs are exemplars and review aids, never measured. Each
assertion reads the rendered .docx:

* every run with text is the authored font at the authored size (a chart's at
  the authored chart size); charts boxed and shaded as authored;
* plain US Letter paper with no line numbering, when the firm says so;
* headings at each level: alignment, bold, underline and indent per the rules;
* body paragraphs: line spacing (exact points or a multiple), justification and
  first-line indent per the rules; front matter (the attorney block and the
  court lines) and bold-italic provider headings per the rules;
* footer: the PAGE field and the title line, when the rules carry them;
* mediation brief: the authored sections in order; settlement authority,
  target and bracket only as ``{{ATTORNEY}}`` markers;
* discovery: item labels in the authored label style, labels and requests at
  the rules' spacing; a set's Definitions section; the proof of service last;
  the section 2030.050 declaration iff the cumulative rule (``render``) says so,
  and on a set of requests for admission the section 2033.050 declaration by
  the same rule: required where the firm authored that form (``attachments``),
  allowed only where the count needs it.

Two kinds of finding, because they are fixed in different places: CONTENT
(the model's document lacks a section, the court lines, the item labels, the
Definitions: one bounded repair pass can fix them) and everything else, OUR
render (code), which fails the job at once.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import briefpage, citations, frontpage, response_page
from .house import rules_for
from .render import DECL_LINE, FIGURE, RESERVED, _outside_markers, decl_decision

LETTER = (12240, 15840)
_ROMAN = re.compile(r"^\s*[IVXLC]+\.\s*", re.I)
_NUMBERED = re.compile(r"^\s*\S{1,6}\t")
_ALIGN = {"center": "CENTER", "left": "LEFT"}


@dataclass
class Result:
    fails: list[str] = field(default_factory=list)
    #: The fails the MODEL's content causes (a repair pass can fix them).
    content: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.fails

    @property
    def ours(self) -> list[str]:
        return [f for f in self.fails if f not in self.content]

    def model(self, finding: str) -> None:
        self.fails.append(finding)
        self.content.append(finding)


_COUNT = re.compile(r"\d+(?:\.\d+)?")


def kind(finding: str) -> str:
    """Which check a finding is, without how many items it failed on: the
    finding with its counts removed ("font: 249 run(s) are not ..." and "font:
    214 run(s) are not ..." are one kind). The message the attorney reads is
    unchanged; this is only how two runs of the check are compared."""
    return _COUNT.sub("#", finding)


def brought_in(filed: list[str], revised: list[str]) -> list[str]:
    """The findings of ``revised`` of a kind ``filed`` did not have.

    A revision is made in the attorney's filed file, so a fault the filed file
    already has is his document as he has it, not the revision's to fix. The
    edit copies a rewritten paragraph's formatting from the filed one, so the
    same fault can fail on fewer runs, or on more when words are added to a
    paragraph that already fails it; either way it is the filed fault, and
    neither stops the filing. Only a check the filed file passed and the
    revision fails is brought in."""
    had = {kind(f) for f in filed}
    return [f for f in revised if kind(f) not in had]


def _style_flag(run: Any, para: Any, attr: str) -> bool:
    v = getattr(run, attr)
    if v is not None:
        return bool(v)
    style = para.style
    while style is not None:
        if getattr(style.font, attr) is not None:
            return bool(getattr(style.font, attr))
        style = style.base_style
    return False


def _underlined(run: Any, para: Any) -> bool:
    return _style_flag(run, para, "underline")


def _bold(run: Any, para: Any) -> bool:
    return _style_flag(run, para, "bold")


def _eff(p: Any, attr: str) -> Any:
    """A paragraph-format value as Word resolves it: the paragraph's own, else
    its style chain's."""
    v = getattr(p.paragraph_format, attr)
    style = p.style
    while v is None and style is not None:
        v = getattr(style.paragraph_format, attr)
        style = style.base_style
    return v


def _text_runs(p: Any) -> list[Any]:
    return [r for r in p.runs if r.text.strip()]


def _prose_runs(p: Any) -> list[Any]:
    """The runs that are words, not a marker (a marker renders unstyled)."""
    return [r for r in _text_runs(p) if "{{" not in r.text and "}}" not in r.text]


def _paras(doc: Any) -> list[Any]:
    return [p for p in doc.paragraphs if p.text.strip()]


def _level(p: Any) -> int:
    name = p.style.name if p.style is not None else ""
    m = re.search(r"Heading (\d)$", name)
    return int(m.group(1)) if m else 0


def _front_count(doc: Any) -> int:
    """How many of ``doc.paragraphs`` (top-level, in body order) come before
    the caption table and the first heading."""
    n = 0
    for el in doc.element.body.iterchildren():
        if el.tag.endswith("}tbl"):
            break
        if el.tag.endswith("}p"):
            if "Heading" in (el.style or ""):
                break
            n += 1
    return n


def _charts(doc: Any, rules: Any) -> list[Any]:
    """Every table but the caption (the first, on a class whose first table is one)."""
    return list(doc.tables[1:] if rules.caption_table_first else doc.tables)


def check_font(doc: Any, fmt: dict[str, Any], res: Result, rules: Any = None) -> None:
    """Every run is the authored font at the authored size; a chart's runs at
    the firm's authored chart size when it wrote one (``table_font_pt``)."""
    from docx.oxml.ns import qn
    from docx.shared import Pt

    first_chart = 1 if rules is not None and rules.caption_table_first else 0
    chart_pt = getattr(rules, "table_font_pt", None)
    sized: list[tuple[Any, float]] = [(r, float(fmt["size_pt"])) for p in doc.paragraphs for r in _text_runs(p)]
    for i, t in enumerate(doc.tables):
        size = float(chart_pt) if chart_pt and i >= first_chart else float(fmt["size_pt"])
        sized += [(r, size) for c in t._cells for p in c.paragraphs for r in _text_runs(p)]
    bad = 0
    for r, size in sized:
        rpr = r._r.rPr
        fonts = rpr.find(qn("w:rFonts")) if rpr is not None else None
        if fonts is None or fonts.get(qn("w:ascii")) != fmt["font"] or r.font.size != Pt(size):
            bad += 1
    if bad:
        sizes = f"{fmt['size_pt']}" + (f" ({chart_pt} in charts)" if chart_pt else "")
        res.fails.append(f"font: {bad} run(s) are not {fmt['font']} {sizes}")


def _fill(cell: Any) -> str:
    from docx.oxml.ns import qn

    tc_pr = cell._tc.tcPr
    shd = tc_pr.find(qn("w:shd")) if tc_pr is not None else None
    return (shd.get(qn("w:fill")) or "").upper() if shd is not None else ""


_EDGES = ("top", "left", "bottom", "right", "insideH", "insideV")


def check_tables(doc: Any, rules: Any, res: Result) -> None:
    """The firm's authored chart look: a box and grid of the authored width,
    the header row and the total row shaded in the authored colours."""
    from docx.oxml.ns import qn
    from smokeball_connector.docx_base import border_eighths
    from smokeball_connector.docx_classes import is_total_row

    for n, t in enumerate(_charts(doc, rules), start=1):
        if rules.table_border_pt:
            want = str(border_eighths(rules.table_border_pt))
            b = t._tbl.tblPr.find(qn("w:tblBorders"))
            els = [b.find(qn(f"w:{e}")) if b is not None else None for e in _EDGES]
            if any(el is None or el.get(qn("w:val")) != "single" or el.get(qn("w:sz")) != want for el in els):
                res.fails.append(f"chart {n}: not boxed and ruled at {rules.table_border_pt} point")
        rows = list(t.rows)
        if rules.table_header_fill and rows:
            if any(_fill(c) != rules.table_header_fill.upper() for c in rows[0].cells):
                res.fails.append(f"chart {n}: the header row is not shaded {rules.table_header_fill}")
        if rules.table_total_fill:
            for row in rows[1:]:
                cells = row.cells
                if is_total_row([cells[0].text]) and any(_fill(c) != rules.table_total_fill.upper() for c in cells):
                    res.fails.append(f"chart {n}: the total row is not shaded {rules.table_total_fill}")


def check_paper(doc: Any, res: Result) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Twips

    for s in doc.sections:
        if (s.page_width, s.page_height) != (Twips(LETTER[0]), Twips(LETTER[1])):
            res.fails.append("paper: not US Letter")
        if s._sectPr.find(qn("w:lnNumType")) is not None:
            res.fails.append("paper: line numbering present (pleading paper)")


def check_headings(doc: Any, rules: Any, res: Result, pitch: bool = False) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Inches, Pt

    for p in _paras(doc):
        lv = _level(p)
        if not lv:
            continue
        i, runs = lv - 1, _text_runs(p)
        want_align = getattr(WD_ALIGN_PARAGRAPH, _ALIGN[rules.heading_align[i]])
        if (p.alignment or WD_ALIGN_PARAGRAPH.LEFT) != want_align:
            res.fails.append(f"heading: level {lv} not {rules.heading_align[i]}: {p.text[:40]}")
        if any(_bold(r, p) != rules.heading_bold[i] for r in runs):
            res.fails.append(f"heading: level {lv} bold should be {rules.heading_bold[i]}: {p.text[:40]}")
        if any(_underlined(r, p) != rules.heading_underline[i] for r in runs):
            word = "underlined" if rules.heading_underline[i] else "not underlined"
            res.fails.append(f"heading: level {lv} should be {word}: {p.text[:40]}")
        if (_eff(p, "left_indent") or 0) != Inches(rules.heading_indent_in[i]):
            res.fails.append(f"heading: level {lv} not indented {rules.heading_indent_in[i]} inch: {p.text[:40]}")
        if pitch:
            continue  # pleading paper: every line at the paper's pitch (pleading.check)
        if rules.heading_line_spacing_pt is not None:
            if (
                _eff(p, "line_spacing") != Pt(rules.heading_line_spacing_pt)
                or _eff(p, "line_spacing_rule") != WD_LINE_SPACING.EXACTLY
            ):
                res.fails.append(
                    f"heading: level {lv} not exactly {rules.heading_line_spacing_pt} point: {p.text[:40]}"
                )
        elif rules.heading_line_spacing is not None and _eff(p, "line_spacing") != rules.heading_line_spacing:
            res.fails.append(f"heading: level {lv} not at {rules.heading_line_spacing} line spacing: {p.text[:40]}")
        for attr, want in (
            ("space_before", rules.heading_space_before_pt),
            ("space_after", rules.heading_space_after_pt),
        ):
            if want is not None and (_eff(p, attr) or Pt(0)) != Pt(want):
                res.fails.append(f"heading: level {lv} {attr.replace('_', ' ')} not {want} point: {p.text[:40]}")


def check_body(
    doc: Any, rules: Any, res: Result, pitch: bool = False, front_single: bool = False, held: list[Any] | None = None
) -> None:
    """``held``: lines briefpage sets single spaced (the signature lines), which
    the body's spacing rules skip; briefpage checks them."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Inches, Pt

    n = _front_count(doc)
    everything = list(doc.paragraphs)
    if front_single:  # everything above the first heading is the single-spaced front (briefpage)
        n = next((i for i, p in enumerate(everything) if _level(p)), len(everything))
    front_paras = [p for p in everything[:n] if p.text.strip()]
    paras = [p for p in everything[n:] if p.text.strip()]
    if rules.front_matter_plain:
        court = [p for p in front_paras if re.search(r"(?i)\b(court|county)\b", p.text)]
        if len(court) < 2:
            res.model("caption: the court is not two lines above the caption table")
        elif not all(
            p.alignment == WD_ALIGN_PARAGRAPH.CENTER and all(_bold(r, p) for r in _prose_runs(p)) for p in court
        ):
            res.fails.append("caption: the court lines are not centered and bold")
    body = [p for p in paras if p.style is not None and p.style.name == "SMD Body"]
    providers: list[Any] = []
    if rules.bold_italic_heading_indent_in is not None:
        at = Inches(rules.bold_italic_heading_indent_in)
        providers = [p for p in body if _eff(p, "left_indent") == at]
        providers += [
            p
            for p in body
            if p not in providers
            and _prose_runs(p)
            and all(_bold(r, p) and r.italic for r in _prose_runs(p))
            and len(_prose_runs(p)) == len(_text_runs(p))
        ]
        for p in providers:
            if _eff(p, "left_indent") != at or not all(_bold(r, p) and r.italic for r in _prose_runs(p)):
                res.fails.append(
                    f"heading: a provider line not bold italic at {rules.bold_italic_heading_indent_in} inch"
                )
    skip = {id(p._p) for p in held or []}
    prose = [p for p in body if p not in providers and id(p._p) not in skip]
    if pitch:
        pass  # pleading paper: every line at the paper's pitch (pleading.check)
    elif rules.body_exact_pt:
        bad = [
            p
            for p in prose
            if _eff(p, "line_spacing") != Pt(rules.body_exact_pt)
            or _eff(p, "line_spacing_rule") != WD_LINE_SPACING.EXACTLY
        ]
        if bad:
            res.fails.append(f"spacing: {len(bad)} body paragraph(s) not exactly {rules.body_exact_pt} point")
    elif rules.body_line_spacing != 1.0 and [p for p in prose if _eff(p, "line_spacing") != rules.body_line_spacing]:
        res.fails.append(f"spacing: body paragraph(s) not at {rules.body_line_spacing} line spacing")
    # A numbered item hangs instead; a signature line set by briefpage sits in its column.
    sig = Inches(briefpage.SIGNATURE_INDENT_IN)
    flowing = [
        p for p in prose if not _NUMBERED.match(p.text) and _eff(p, "left_indent") != sig and "\tBy:" not in p.text
    ]
    if rules.body_justify and [p for p in flowing if p.alignment != WD_ALIGN_PARAGRAPH.JUSTIFY]:
        res.fails.append("alignment: body paragraph(s) not justified")
    if rules.body_first_line_indent_in is not None:
        want = Inches(rules.body_first_line_indent_in)
        if [p for p in flowing if _eff(p, "first_line_indent") != want]:
            res.fails.append(
                f"indent: body paragraph(s) without the {rules.body_first_line_indent_in} inch first-line indent"
            )


def check_mediation(doc: Any, fmt: dict[str, Any], res: Result) -> None:
    paras = _paras(doc)
    heads = [_ROMAN.sub("", p.text).strip().casefold() for p in paras if _level(p) == 1]
    pos = -1
    for title in fmt["mediation_brief_sections"]:
        want = _ROMAN.sub("", title).strip().casefold()
        hit = next((i for i, h in enumerate(heads) if i > pos and want in h), None)
        if hit is None:
            res.model(f"sections: {title!r} missing or out of the authored order")
        else:
            pos = hit
    for p in paras:
        t = _outside_markers(p.text)
        if _level(p) or not RESERVED.search(t):
            continue
        if FIGURE.search(t):
            res.fails.append(f"reserved: a settlement figure outside an {{{{ATTORNEY}}}} marker: {p.text[:60]}")
        elif "{{ATTORNEY" not in p.text:
            res.fails.append(
                f"reserved: settlement authority/target/bracket without an {{{{ATTORNEY}}}} marker: {p.text[:60]}"
            )


def headings(path: Path) -> list[str]:
    """The rendered document's level-1 headings, in order (the sections a page limit spans)."""
    import docx

    return [p.text.strip() for p in _paras(docx.Document(str(path))) if _level(p) == 1]


def doc_text(doc: Any) -> str:
    """The rendered document as text the shared rules read: paragraphs, and
    table rows as ``| a | b |`` (the identification block is a table)."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    out: list[str] = []
    # In body order: a caption table read after every paragraph looked, to the
    # review, like a caption printed after the proof of service (2026-10-13).
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out.append(Paragraph(child, doc).text)
        elif tag == "tbl":
            out += ["| " + " | ".join(c.text for c in row.cells) + " |" for row in Table(child, doc).rows]
    return "\n".join(out)


def check_discovery(
    doc: Any,
    cls: str,
    fmt: dict[str, Any],
    rules: Any,
    res: Result,
    digest: str,
    corpus: Any = None,
    pitch: bool = False,
    attachments: Any = None,
) -> None:
    from docx.shared import Inches, Pt

    paras = _paras(doc)
    labels = [p for p in paras if p.style is not None and p.style.name == "SMD Item Label"]
    items = [p for p in paras if p.style is not None and p.style.name == "SMD Item Text"]
    if not labels:
        res.model("discovery: no item labels (each request led by its own label line)")
    for p in labels:
        if not all(
            _bold(r, p) and _underlined(r, p) and (r.font.all_caps or r.text == r.text.upper()) for r in _text_runs(p)
        ):
            res.fails.append(f"label: not all-caps bold underlined: {p.text[:40]}")
    for p in [] if pitch else labels + items:
        extra = [a for a in ("space_before",) if (_eff(p, a) or Pt(0)) != Pt(0)]
        if _eff(p, "line_spacing") != rules.item_line_spacing or extra:
            res.fails.append(f"spacing: not at {rules.item_line_spacing} with no space before: {p.text[:40]}")
    for p in items:
        if not pitch and (_eff(p, "space_after") or Pt(0)) != Pt(rules.item_space_after_pt):
            res.fails.append(f"spacing: {p.text[:40]} carries space after other than {rules.item_space_after_pt} pt")
        if p.paragraph_format.first_line_indent != Inches(rules.first_line_indent_in):
            res.fails.append(f"request: not first-line indented: {p.text[:40]}")
    texts = [p.text for p in paras]
    pos_at = next((i for i, t in enumerate(texts) if "PROOF OF SERVICE" in t.upper()), None)
    decl_at = next((i for i, t in enumerate(texts) if DECL_LINE.search(t)), None)
    if pos_at is None:
        res.fails.append("attachments: proof of service missing")
    if pos_at is not None and decl_at is not None and decl_at > pos_at:
        res.fails.append("attachments: the declaration must precede the proof of service")
    if cls == "discovery_set":
        if not any(t.strip().strip(":").upper() == "DEFINITIONS" for t in texts):
            res.model("definitions: no Definitions section")
        d = decl_decision(doc_text(doc), digest, corpus)
        has = None if decl_at is None else ("2033.050" if "2033.050" in texts[decl_at] else "2030.050")
        # Required where the firm authored the form (2030.050 always is); allowed only where the count needs it.
        authored = d.key == "decl_2030_050" or (d.key is not None and d.key in set(attachments or ()))
        want = d.section if authored else None
        if has != want and not (has == d.section and d.attach):
            sec = has or d.section
            verdict = "required" if has is None else "not allowed"
            res.fails.append(
                f"attachments: section {sec} declaration {verdict} ({d.total} {d.words} to this "
                f"party, {d.this_set} in this set; {len(d.unreadable)} prior count(s) not readable)"
            )
    elif decl_at is not None:
        res.fails.append("attachments: a response carries no section 2030.050 declaration")


def check_footer(doc: Any, blob: bytes, rules: Any, res: Result) -> None:
    z = zipfile.ZipFile(io.BytesIO(blob))
    xml = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.startswith("word/footer"))
    if rules.page_numbers_always and not (re.search(r"<w:instrText[^>]*>\s*PAGE\b", xml) or 'w:instr=" PAGE' in xml):
        res.fails.append("footer: no PAGE field (page numbers at the bottom)")
    if rules.footer_title:
        lines = [p.text.strip() for p in doc.sections[0].footer.paragraphs if p.text.strip()]
        if rules.footer_title not in lines:
            res.fails.append(f"footer: the title {rules.footer_title!r} is not under the page number")


def check(
    path: Path,
    cls: str,
    fmt: dict[str, Any],
    digest: str = "",
    corpus: Any = None,
    paper: str = "plain",
    cites: Any = None,
    attachments: Any = None,
    requests: bool = True,
) -> Result:
    """``digest`` carries the DISCOVERY-SETS index and ``corpus`` the document
    texts the cumulative section 2030.050 rule reads (``render.decl_decision``,
    the rule the attach used). ``paper`` is ``pleading`` when the request asked
    for pleading paper (``pleading.py``): the paper's own geometry and line
    pitch are checked in place of the plain-paper spacing rules.
    ``attachments`` is the firm's authored attachment keys; without them a
    section 2033.050 declaration is never required. ``requests`` False checks a
    document of the class that carries no requests (the firm's stand-alone Index
    of Exhibits, ``exhibit_index.alone``): every page, type and wording check,
    without the per-request structure it cannot have."""
    from . import pleading
    import docx

    blob = Path(path).read_bytes()
    doc = docx.Document(io.BytesIO(blob))
    rules = rules_for(fmt, cls)
    res = Result()
    if "font_from_base" in fmt:  # a firm's memo owns its larger headings (memo_base.py)
        res.fails += fmt["font_from_base"](doc)
    else:
        check_font(doc, fmt, res, rules)
    check_tables(doc, rules, res)
    if fmt.get("plain_letter_paper"):
        check_paper(doc, res)
    pitch = paper == "pleading"
    check_headings(doc, rules, res, pitch)
    if pitch:
        spec = pleading.spec_for(fmt)
        if spec is None:
            res.fails.append("pleading: the request asks for pleading paper and the firm has none authored")
        else:
            res.fails += pleading.check(doc, blob, spec, briefpage.off_pitch(doc, fmt, cls))
    o = briefpage.opts(fmt, cls)
    held = briefpage.signature_lines(doc) if o["signature_single_spaced"] else []
    # A response laid as the firm's filed form (response_page.py): its spacing is read there.
    by_code = bool(fmt.get(response_page.KEY))
    if by_code:
        res.fails += response_page.check(doc)
    check_body(doc, rules, res, pitch or by_code, bool(o["front_single_spaced"]), held)
    check_footer(doc, blob, rules, res)
    res.fails += frontpage.check(doc, fmt, cls)
    spec_pt = pleading.spec_for(fmt).pitch_pt if pitch and pleading.spec_for(fmt) else None  # type: ignore[union-attr]
    res.fails += briefpage.check(doc, fmt, cls, spec_pt)
    res.fails += citations.check(doc_text(doc), cites, corpus if isinstance(corpus, dict) else {})
    if cls == "mediation_brief":
        check_mediation(doc, fmt, res)
    if requests and cls in ("discovery_set", "discovery_response"):
        check_discovery(doc, cls, fmt, rules, res, digest, corpus, pitch or by_code, attachments)
    if cls in wording_served():
        check_wording(doc, cls, res)
    return res


def wording_served() -> tuple[str, ...]:
    from .wording import SERVED_PAPERS

    return SERVED_PAPERS


def check_wording(doc: Any, cls: str, res: Result) -> None:
    """No unfilled slot and none of the system's words in what the attorney
    receives (``wording.py``): content findings, so one repair pass, then the
    job fails rather than delivering them."""
    from . import wording

    text = doc_text(doc)
    for f in wording.slots(cls, text):
        res.model(f)
    for g in wording.grammar(text):
        res.model(g)
    for w in wording.document_vocabulary(text):
        res.model(f"wording: the system's own word {w!r} in the document")
