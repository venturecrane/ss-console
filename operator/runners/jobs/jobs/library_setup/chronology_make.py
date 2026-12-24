"""A firm's medical chronology base: one of its finished chronologies, emptied of
the case and kept as the firm's format. Pure: bytes in, bytes out. No model call.

HOW THE CHRONOLOGY JOB READS ITS BASE (``packs/law_ca/chronology``). The form
run lays the firm's base in ``inputs/base/`` and makes ``chronology.docx`` from
it: the firm's styles, page setup, margins, headers and footers, its title and
section headings, and its chronology table, whose header row names the columns
the rows are written under (``visit_write.form_shape``; code finds the table by
that header, ``table.find``). So unlike a styles base the body is not cleared
outright: what lays the document out stays, and every word of the case goes.

KEPT: every part outside the body as a styles base keeps it (styles, numbering,
settings, theme, fonts, page setup in each section's properties, headers and
footers and their pictures); in the body, each heading (a title, subtitle or
heading style, an outline level, or a short line all in bold) and each table's
properties, column grid and header rows (rows marked to repeat as a header, else
the first). REMOVED: every other paragraph, every other table row, every
content control and anything else in the body; inside what is kept, everything
but the paragraph and run formatting and the plain text (no field, link,
comment mark, note mark, picture, tracked change or nested table survives).

EVERY KEPT LINE IS JUDGED, ANY CASE: each of its words is a word of the
chronology and drafting vocabulary (:data:`CHRONOLOGY_WORDS`, ``frame_facts.
VOCAB``, the running-title and label words) or of the firm's own identity, and
it holds no digit, date, e-mail address or telephone number outside that
identity. A heading that fails is cut at its first separator ("Medical
Chronology - <client name>" keeps "Medical Chronology") when what is left passes,
else removed; a header cell that fails is left empty. A header or footer line
that fails refuses the file (``case_words_remain``), as a styles base is refused.
When in doubt a line goes: a name the firm wants back is typed once in the base;
a client's name kept is in every chronology the seat makes.

The kept lines are the acceptance's fixed strings, so the root writer's own
no-client-text check (``establish_intake/blank_form.py``) passes them and only
them. Only counts and reason codes come back, never a word of the document.
"""

from __future__ import annotations

import copy
import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Iterable

from lxml import etree

from ..firmbase.base import DOCUMENT, W
from . import frame_facts as K, make as make_mod
from .fonts import drop_embedded_fonts
from .make import Unusable

#: The document kind this base is for (``operator/contracts/document-kinds.yaml``).
KIND = "medical_chronology"
STYLES_PART = "word/styles.xml"
_HEAD_FOOT = re.compile(r"^word/(header|footer)\d*\.xml$")
_HEADING_NAME = re.compile(r"(?i)^(title|subtitle|heading\s*\d|toc\s*heading)$")
#: Where a title is cut: "Medical Chronology - Jane Roe", "... of Jane Roe", "... re: Jane Roe".
_CUT = re.compile(r"(?i)\s*(?:[-–—:|/(]|\bof\b|\bfor\b|\bre\b|\bregarding\b|\bconcerning\b)\s*")
#: The longest line taken as a heading by its look (bold, no sentence end).
HEADING_WORDS = 12
#: The words a chronology's headings, table header cells and running titles say,
#: never a case's: "Date of Service", "Provider / Facility", "Bates Page".
CHRONOLOGY_WORDS = frozenset(
    """
    chronology chronologies chronological medical treatment treatments summary summaries synopsis overview
    date dates provider providers facility facilities physician physicians doctor doctors practitioner
    visit visits service services description descriptions notes note bates source sources reference
    references ref citation citations cite cites page pages pg pgs record records billing bills bill billed
    charges charge amount amounts total totals subtotal grand balance paid payment payments adjustment
    adjustments outstanding cost costs diagnosis diagnoses procedure procedures findings finding complaint
    complaints comments comment type types imaging radiology therapy therapies prescription prescriptions
    medication medications history event events timeline patient name category specialty location
    hospital clinic emergency room urgent care chiropractic orthopedic orthopedics pain management
    physical surgical surgery surgeries consultation consult assessment plan treating dos icd cpt code
    codes no doc exhibit index table contents prepared past future special damages lien liens
    """.split()
)
#: The chronology kind's short-form section headings, in order: a copy of
#: ``packs/law_ca/chronology/short_form.SECTIONS`` (the jobs runner does not import
#: the pack; ``test_chronology_library_stock`` pins the two equal). A base that
#: loses one fails ``short_form.problems`` and stops every job at ``base_not_short_form``.
SHORT_FORM_SECTIONS = (
    "Records Reviewed and Limitations",
    "Treatment Timeline",
    "Past Treatment History",
    "Diagnostic Highlights",
    "Medical Summary",
    "Exhibit List",
)


def section_key(text: str) -> str:
    """A heading as the short-form check compares it (``short_form._key``): case, marks
    and spacing folded, and a leading section number ("1. ") taken off."""
    return re.sub(r"^\d+\s+", "", " ".join(re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split()))


_SECTION_KEYS = frozenset(section_key(h) for h in SHORT_FORM_SECTIONS)
_SECTION_WORDS = frozenset(w.lower() for h in SHORT_FORM_SECTIONS for w in K.WORD.findall(h))
_ALLOWED_BASE = frozenset(
    CHRONOLOGY_WORDS | _SECTION_WORDS | K.VOCAB | set(make_mod.TITLE_WORDS) | set(make_mod.LABEL_WORDS)
)
#: What :func:`blank_body` counts, by reason code.
COUNTS = (
    "headings_kept",
    "headings_cut",
    "paragraphs_removed",
    "tables",
    "table_rows_removed",
    "header_cells_emptied",
    "body_elements_removed",
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_KEEP_IN_RUN = frozenset({f"{W}t", f"{W}tab", f"{W}br", f"{W}cr"})
#: Formatting children that carry a tracked change or alt text, never kept.
_NOT_KEPT = frozenset(
    f"{W}{n}"
    for n in ("rPrChange", "pPrChange", "tcPrChange", "trPrChange", "tblPrChange", "tblGridChange", "ins", "del")
) | {f"{W}tblCaption", f"{W}tblDescription"}


@dataclass(frozen=True)
class ChronologyMade:
    """The base, in the shape ``stock.write`` reads."""

    data: bytes
    fixed_strings: tuple[str, ...]
    counts: dict[str, int] = field(default_factory=dict)
    set_type: str | None = None


class Judge:
    """Whether a line is the firm's fixed wording (the module docstring)."""

    def __init__(self, identity: Iterable[str]) -> None:
        pieces = [p for p in identity if p.strip()]
        self.patterns = [K.spaced(p) for p in sorted(pieces, key=len, reverse=True)]
        self.allowed = _ALLOWED_BASE | {w.lower() for p in pieces for w in K.WORD.findall(p)}

    def neutral(self, text: str) -> bool:
        left = text
        for pat in self.patterns:
            left = pat.sub(" ", left)
        if re.search(r"\d", left) or _EMAIL.search(left) or K.DATE.search(left):
            return False
        for word in K.WORD.findall(left):
            low = re.sub(r"(?:['’]s?|s['’])$", "", word.lower())
            if low not in self.allowed and low.rstrip("s") not in self.allowed:
                return False
        return True

    def kept(self, text: str) -> str | None:
        """The line as kept: whole, cut at its first separator, or None (removed)."""
        line = " ".join(text.split())
        if self.neutral(line) or section_key(line) in _SECTION_KEYS:  # a short-form section, numbered or not
            return line
        head = _CUT.split(line, maxsplit=1)[0].strip()
        if head and section_key(head) in _SECTION_KEYS:
            return head
        return head if head and re.search(r"[A-Za-z]", head) and self.neutral(head) else None


def _clean_copy(el: etree._Element | None) -> etree._Element | None:
    if el is None:
        return None
    out = copy.deepcopy(el)
    for bad in [x for x in out.iter() if x.tag in _NOT_KEPT]:
        bad.getparent().remove(bad)
    return out


def _runs(p: etree._Element) -> list[etree._Element]:
    """The paragraph's runs that show text: none inside a deletion or a field's code."""
    out = []
    for r in p.iter(f"{W}r"):
        if any(a.tag in (f"{W}del", f"{W}moveFrom") for a in r.iterancestors()):
            continue
        out.append(r)
    return out


def _text(p: etree._Element) -> str:
    parts = []
    for r in _runs(p):
        for c in r:
            parts.append(c.text or "" if c.tag == f"{W}t" else " " if c.tag in _KEEP_IN_RUN else "")
    return "".join(parts)


def _paragraph(p: etree._Element, text: str | None) -> etree._Element:
    """A new paragraph with ``p``'s formatting and ``text`` (None: empty). Whole text
    keeps each run's formatting; a cut title is one run in the first run's."""
    new = etree.Element(f"{W}p")
    ppr = _clean_copy(p.find(f"{W}pPr"))
    if ppr is not None:
        new.append(ppr)
    if not text:
        return new
    runs = _runs(p)
    whole = " ".join(_text(p).split()) == text
    for r in runs if whole else runs[:1]:
        nr = etree.SubElement(new, f"{W}r")
        rpr = _clean_copy(r.find(f"{W}rPr"))
        if rpr is not None:
            nr.append(rpr)
        for c in r if whole else ():
            if c.tag in _KEEP_IN_RUN:
                nc = etree.SubElement(nr, c.tag)
                nc.text = c.text if c.tag == f"{W}t" else None
                if c.tag == f"{W}t":
                    nc.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        if not whole:
            t = etree.SubElement(nr, f"{W}t")
            t.text = text
    return new


def heading_styles(styles_xml: bytes | None) -> frozenset[str]:
    """The style ids that are headings: named title, subtitle or heading N, or outlined."""
    if not styles_xml:
        return frozenset()
    out = set()
    for st in etree.fromstring(styles_xml).iter(f"{W}style"):
        name = st.find(f"{W}name")
        outlined = st.find(f"{W}pPr/{W}outlineLvl")
        named = name is not None and _HEADING_NAME.match(name.get(f"{W}val") or "")
        level = outlined is not None and (outlined.get(f"{W}val") or "9").isdigit() and int(outlined.get(f"{W}val")) < 9
        if named or level:
            out.add(st.get(f"{W}styleId") or "")
    return frozenset(out)


def _bold(r: etree._Element) -> bool:
    b = r.find(f"{W}rPr/{W}b")
    return b is not None and (b.get(f"{W}val") or "true").lower() not in ("0", "false", "off")


def is_heading(p: etree._Element, styles: frozenset[str]) -> bool:
    """A heading by its style or outline level, or by its look: a short line all in bold, no sentence end."""
    style = p.find(f"{W}pPr/{W}pStyle")
    if (style is not None and style.get(f"{W}val") in styles) or p.find(f"{W}pPr/{W}outlineLvl") is not None:
        return True
    text = " ".join(_text(p).split())
    shown = [r for r in _runs(p) if "".join(t.text or "" for t in r.iter(f"{W}t")).strip()]
    return (
        bool(shown)
        and all(_bold(r) for r in shown)
        and len(text.split()) <= HEADING_WORDS
        and not re.search(r"[.;,]$", text)
    )


def _header_rows(tbl: etree._Element) -> list[etree._Element]:
    rows = tbl.findall(f"{W}tr")
    marked = [r for r in rows if r.find(f"{W}trPr/{W}tblHeader") is not None]
    return marked or rows[:1]


def _cell(tc: etree._Element, judge: Judge, fixed: list[str], counts: dict[str, int]) -> etree._Element:
    new = etree.Element(f"{W}tc")
    tcpr = _clean_copy(tc.find(f"{W}tcPr"))
    if tcpr is not None:
        new.append(tcpr)
    for p in tc.findall(f"{W}p") or [etree.Element(f"{W}p")]:
        text = " ".join(_text(p).split())
        kept = judge.kept(text) if text else None
        if text and kept != text:
            counts["header_cells_emptied"] += 1
            kept = None
        if kept:
            fixed.append(kept)
        new.append(_paragraph(p, kept))
    return new


def _table(tbl: etree._Element, judge: Judge, fixed: list[str], counts: dict[str, int]) -> etree._Element:
    new = etree.Element(f"{W}tbl")
    for part in (f"{W}tblPr", f"{W}tblGrid"):
        kept = _clean_copy(tbl.find(part))
        if kept is not None:
            new.append(kept)
    header = _header_rows(tbl)
    counts["table_rows_removed"] += len(tbl.findall(f"{W}tr")) - len(header)
    for tr in header:
        row = etree.SubElement(new, f"{W}tr")
        for part in (f"{W}tblPrEx", f"{W}trPr"):
            kept = _clean_copy(tr.find(part))
            if kept is not None:
                row.append(kept)
        for tc in tr.xpath("./w:tc | ./w:sdt/w:sdtContent/w:tc", namespaces={"w": W[1:-1]}):
            row.append(_cell(tc, judge, fixed, counts))
    counts["tables"] += 1
    return new


def _body_element(
    el: etree._Element, styles: frozenset[str], judge: Judge, fixed: list[str], counts: dict[str, int]
) -> list[etree._Element]:
    """What the base keeps of one body element (none, one, or a table and the paragraph after it)."""
    if el.tag == f"{W}tbl":
        return [_table(el, judge, fixed, counts), etree.Element(f"{W}p")]  # Word keeps tables apart by a paragraph
    if el.tag != f"{W}p":
        counts["body_elements_removed"] += 1
        return []
    section = el.find(f"{W}pPr/{W}sectPr") is not None
    text = " ".join(_text(el).split())
    kept = judge.kept(text) if text and is_heading(el, styles) else None
    if kept:
        fixed.append(kept)
        counts["headings_kept" if kept == text else "headings_cut"] += 1
    elif text:
        counts["paragraphs_removed"] += 1
    return [_paragraph(el, kept)] if kept or section else []


def blank_body(blob: bytes, judge: Judge) -> tuple[bytes, list[str], dict[str, int]]:
    """(the package with its body reduced to the firm's format, the body lines kept, counts)."""
    counts: dict[str, int] = dict.fromkeys(COUNTS, 0)
    fixed: list[str] = []
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
        root = etree.fromstring(z.read(DOCUMENT))
        styles = heading_styles(z.read(STYLES_PART) if STYLES_PART in z.namelist() else None)
    except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise Unusable("not_a_word_file", type(exc).__name__) from exc
    body = root.find(f"{W}body")
    if body is None:
        raise Unusable("not_a_word_file", "no body")
    for el in list(body):
        if el.tag == f"{W}sectPr":
            continue
        for kept in _body_element(el, styles, judge, fixed, counts):
            el.addprevious(kept)
        body.remove(el)
    if not counts["tables"]:
        raise Unusable("no_chronology_table", "a chronology base keeps the firm's table; this file has none")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as w:
        for info in z.infolist():
            raw = z.read(info.filename)
            if info.filename == DOCUMENT:
                raw = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            w.writestr(info, raw)
    return out.getvalue(), fixed, counts


def judge_stories(blob: bytes, judge: Judge) -> tuple[str, ...]:
    """The header and footer lines kept as the firm's fixed wording. Raises
    ``Unusable`` (``case_words_remain``) when any line is not."""
    fixed: list[str] = []
    refused = 0
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        for name in z.namelist():
            if not _HEAD_FOOT.match(name):
                continue
            for p in etree.fromstring(z.read(name)).iter(f"{W}p"):
                line = " ".join("".join(t.text or "" for t in p.iter(f"{W}t")).split())
                if not line or make_mod._PAGE_LINE.fullmatch(line) or make_mod._LEFT_OK.match(line):
                    continue
                if judge.neutral(line):
                    fixed.append(line)
                else:
                    refused += 1
    if refused:
        raise Unusable("case_words_remain", f"{refused} header or footer line(s)")
    return tuple(fixed)


def make_chronology_base(blob: bytes, identity: Iterable[str]) -> ChronologyMade:
    """The chronology base made from the firm's finished chronology ``blob`` (the
    module docstring). Raises ``Unusable`` with a code; never returns a file that
    kept a line the judge did not pass."""
    from ..firmbase.adopt import clean_package, library_clean
    from .frame_make import _with_body
    from .styles_make import _blank_notes_and_people

    make_mod.refuse_shown(blob)
    judge = Judge(identity)
    body, kept, counts = blank_body(blob, judge)
    made, counts["body_pictures"] = make_mod.drop_body_pictures(body)
    made = make_mod.drop_foreign_fields(make_mod.drop_document_links(make_mod.drop_custom_xml(made)))
    made = _with_body(_blank_notes_and_people(clean_package(made)), [])  # also drops the paper's dates and counts
    made = library_clean(made)  # no hidden data of its matter (firmbase.adopt.library_clean)
    made, counts["embedded_fonts"] = drop_embedded_fonts(made)  # the 4 MB package limit (fonts.py)
    _gone, lost = make_mod.picture_parts(blob, made)
    if lost:
        raise Unusable("header_picture_lost", f"{lost} picture(s) of a header or footer")
    fixed = tuple(dict.fromkeys((*judge_stories(made, judge), *kept)))
    counts["fixed_strings"] = len(fixed)
    return ChronologyMade(made, fixed, counts)


__all__ = [
    "CHRONOLOGY_WORDS",
    "COUNTS",
    "KIND",
    "SHORT_FORM_SECTIONS",
    "ChronologyMade",
    "Judge",
    "blank_body",
    "heading_styles",
    "is_heading",
    "judge_stories",
    "make_chronology_base",
]
