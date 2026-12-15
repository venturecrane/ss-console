"""Pleading paper's frame comes from the firm's own finished papers, so every line of text sits on its number
(pleading_grid.py).

WHY (2026-12-14). A served discovery set on pleading paper ran Word's "double" auto spacing (27.6 point at 12 point
type) beside margin numbers at an exact 24 point: about 25 lines of text a page, the last numbers under the footer.
The review of the first fix found it rewrote paragraphs by rule (a firm's quotation, a picture, a title, 1.5
spacing); the frame is now copied from the firm's example and no paragraph is touched. Every Word file here is
invented and built from its parts with the standard library; no name, value or document of any firm's.
"""

from __future__ import annotations

import io
import re
import tomllib
import zipfile
from pathlib import Path

import pytest

# The test parses only Word files it built itself from invented parts.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_apply, pleading_grid, reference
from packs.law_ca.documents import format_check as fc

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
EXACT_24 = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="exact"/></w:pPr>'
DOUBLE_AUTO = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/></w:pPr>'
QUOTE_AUTO = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/><w:ind w:left="1440"/></w:pPr>'
INHERIT = ""
#: The papers as measured on 2026-12-14, numbers only (twentieths of a point).
FIRM_MARGINS = dict(top=1440, bottom=720, left=1440, right=720, header=720, footer=180)
FRAME_MARGINS = dict(top=720, bottom=994, left=1440, right=720, header=720, footer=432)
#: Names the review's probes use (scratchpad probes/p1-p3).
OLD_MARGINS = FRAME_MARGINS
EXACT_12 = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="exact"/></w:pPr>'


def _para(text: str, p_pr: str = INHERIT) -> str:
    return f'<w:p>{p_pr}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def _box(
    count: int, pitch: int, rel: str = "margin", off: int = 0, rule: str = "exact", first: int = 0, off_emu: int = 0
) -> str:
    """A header text box of the numbers 1 to ``count`` at ``pitch`` by ``rule`` (the first at ``first`` exact,
    when given), anchored ``off`` twips from ``rel``."""

    def spacing(n: int) -> str:
        line, how = (first, "exact") if n == 1 and first else (pitch, rule)
        return f'<w:spacing w:before="0" w:after="0" w:line="{line}" w:lineRule="{how}"/>'

    numbers = "".join(
        f'<w:p><w:pPr>{spacing(n)}<w:jc w:val="right"/></w:pPr><w:r><w:t>{n}</w:t></w:r></w:p>'
        for n in range(1, count + 1)
    )
    return (
        '<w:p><w:r><w:drawing><wp:anchor behindDoc="1" locked="1" layoutInCell="1" allowOverlap="1" '
        'relativeHeight="1" simplePos="0" distT="0" distB="0" distL="0" distR="0"><wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>-500000</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="{rel}"><wp:posOffset>{off * 635 + off_emu}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="365760" cy="{count * pitch * 635}"/><wp:wrapNone/><wp:docPr id="1" name="Numbers"/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f"<wps:wsp><wps:txbx><w:txbxContent>{numbers}</w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp>"
        "</a:graphicData></a:graphic></wp:anchor></w:drawing></w:r></w:p>"
    )


def _sect(margins: dict[str, int], line_numbers: bool = False) -> str:
    mar = " ".join(f'w:{k}="{v}"' for k, v in margins.items())
    ln = '<w:lnNumType w:countBy="1" w:restart="newPage"/>' if line_numbers else ""
    return f'<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar {mar}/>{ln}</w:sectPr>'


def _spacing(line: int, rule: str) -> str:
    return f'<w:spacing w:line="{line}" w:lineRule="{rule}"/>'


def _styles(defaults: str = "", normal: str = "") -> str:
    out = f"<w:docDefaults><w:pPrDefault><w:pPr>{defaults}</w:pPr></w:pPrDefault></w:docDefaults>" if defaults else ""
    out += '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    return out + (f"<w:pPr>{normal}</w:pPr></w:style>" if normal else "</w:style>")


def _docx(body: str, margins: dict[str, int] | None, header: str | None, styles: str = "", ln: bool = False) -> bytes:
    """A Word file of ``body`` paragraphs; ``margins`` its last section (None: ``body`` carries its sections)."""
    last = _sect(margins, ln) if margins is not None else ""
    xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{body}{last}</w:body></w:document>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="x"/>')
        z.writestr("word/document.xml", xml)
        z.writestr("word/styles.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:styles {NS}>{styles}</w:styles>')
        if header is not None:
            z.writestr("word/header1.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:hdr {NS}>{header}</w:hdr>')
    return out.getvalue()


def _items(p_pr: str, first: str | None = None, n: int = 8) -> str:
    head = _para("SPECIAL INTERROGATORY NO. 1:", p_pr if first is None else first)
    return head + "".join(_para(f"State each fact about event {i}.", p_pr) for i in range(1, n + 1))


FIRST_200 = '<w:pPr><w:spacing w:before="200" w:after="0" w:line="480" w:lineRule="exact"/></w:pPr>'
#: The firm's finished pleadings: body 480 exact, defaults 240 exact, 28 numbers at 480 exact, 1"/0.5", the first
#: paragraph 200 before and the box offset 200 with it.
FIRM = _docx(_items(EXACT_24, FIRST_200), FIRM_MARGINS, _box(28, 480, off=200), _styles(_spacing(240, "exact")))
#: The frame as measured: numbers 455 exact then 480 auto, body inheriting Normal at 480 auto, defaults 276 auto,
#: its own margins. Its first paragraph carries the firm's 200 before, as the writer copies it.
FRAME = _docx(
    _items(INHERIT, '<w:pPr><w:spacing w:before="200"/></w:pPr>'),
    FRAME_MARGINS,
    _box(28, 480, rule="auto", first=455),
    _styles(_spacing(276, "auto"), _spacing(480, "auto")),
)


def _body(data: bytes) -> list[bytes]:
    """The body's paragraphs as the standard library writes them back: a rewrite changes none of their bytes."""
    root = fc.parse(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    assert root is not None
    return [ElementTree.tostring(p) for p in root.iter(f"{fc.W}p")]


def _margins(data: bytes) -> list[dict[str, str]]:
    root = fc.parse(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    assert root is not None
    return [dict(m.attrib) for m in root.iter(f"{fc.W}pgMar")]


def _part(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode()


def _numbers(data: bytes) -> set[str]:
    return set(re.findall(r'w:line="(\d+)" w:lineRule="(\w+)"', _part(data, "word/header1.xml")).__iter__()) and {
        f"{a} {b}" for a, b in re.findall(r'w:line="(\d+)" w:lineRule="(\w+)"', _part(data, "word/header1.xml"))
    }


def test_the_firms_measured_paper_gives_its_grid_and_passes_its_own_check() -> None:
    grid = pleading_grid.grid_of(FIRM)
    assert grid is not None and (grid.pitch, grid.lines, grid.numbering) == (480, 28, "box")
    assert dict(grid.margins) == FIRM_MARGINS
    assert pleading_grid.check(FIRM, pleading_grid.firm_grid([FIRM])) == []


def test_the_measured_frame_fails_and_once_the_firms_frame_is_copied_passes() -> None:
    grid = pleading_grid.firm_grid([FIRM])
    fails = " | ".join(pleading_grid.check(FRAME, grid))
    for said in ("numbers are not at exactly 24 point", "body style's line", "off the margin numbers", "margins"):
        assert said in fails, fails
    laid = pleading_grid.lay(FRAME, grid)
    assert pleading_grid.check(laid, grid) == []
    assert _numbers(laid) == {"480 exact"}
    # The firm's page, defaults and body style came across; the paragraphs' own properties did not move.
    assert _margins(laid) == _margins(FIRM)
    assert _body(laid) == _body(FRAME)


def test_the_pitch_check_fails_on_a_body_laid_double_auto_beside_exact_numbers() -> None:
    old = _docx(_items(DOUBLE_AUTO), FRAME_MARGINS, _box(28, 480), _styles())
    assert any(
        "off the margin numbers' line pitch (24 point)" in f
        for f in pleading_grid.check(old, pleading_grid.firm_grid([FIRM]))
    )
    assert fc.lines_of("480") == 2.0  # the format check of old read 480 auto and 480 exact both as 2


def test_a_firms_own_quotation_off_the_grid_is_never_rewritten_or_held() -> None:
    """F1: the firm sets a quotation at single auto. Copying the frame leaves it so, the check allows it as the
    firm's own formatting, and neither the check before filing nor a revision holds it."""
    firm = _docx(_items(EXACT_24) + _para("A quotation.", QUOTE_AUTO), FIRM_MARGINS, _box(28, 480), _styles())
    grid = pleading_grid.firm_grid([firm])
    assert grid is not None and pleading_grid.check(firm, grid) == []
    draft = _docx(_items(EXACT_24) + _para("Another.", QUOTE_AUTO), FRAME_MARGINS, _box(28, 480), _styles())
    laid = pleading_grid.lay(draft, grid)
    assert _body(laid) == _body(draft) and pleading_grid.check(laid, grid) == []
    for held in (True, False):
        refs = reference.References([firm], held=held)
        found = reference.findings([{"name": "a.docx"}], lambda d: laid, refs)
        assert not [f for f in found if "Pleading" in str(f["say"])], found
        assert not isinstance(format_apply.revised(firm, refs.of(firm)), str)


def test_pictures_titles_and_one_and_a_half_spacing_are_left_as_drafted() -> None:
    """F4: no paragraph's spacing is converted: a picture, a 16 point title, a 1.5 line keep their own."""
    picture = (
        '<w:p><w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:drawing><wp:inline>'
        '<wp:extent cx="1828800" cy="457200"/><wp:docPr id="9" name="sig"/></wp:inline></w:drawing></w:r></w:p>'
    )
    title = '<w:p><w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:rPr><w:sz w:val="32"/></w:rPr><w:t>COURT</w:t></w:r></w:p>'
    half = _para("one and a half", '<w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr>')
    draft = _docx(_items(EXACT_24) + picture + title + half, FRAME_MARGINS, _box(28, 480), _styles())
    laid = pleading_grid.lay(draft, pleading_grid.firm_grid([FIRM]))
    assert _body(laid) == _body(draft)  # every paragraph as drafted
    fails = " ".join(pleading_grid.check(laid, pleading_grid.firm_grid([FIRM])))
    assert "2 paragraph(s)" in fails  # the title and the 1.5 line are not the firm's: held; the picture is not


def test_every_section_is_laid_and_checked() -> None:
    """F2: a two-section document: both get the firm's page, and a section off it is named."""
    first = f"<w:p><w:pPr>{_sect(FRAME_MARGINS)}</w:pPr></w:p>"
    draft = _docx(
        _items(EXACT_24, FIRST_200) + first + _items(EXACT_24, FIRST_200),
        FRAME_MARGINS,
        _box(28, 480, off=200),
        _styles(_spacing(240, "exact")),
    )
    grid = pleading_grid.firm_grid([FIRM])
    fails = pleading_grid.check(draft, grid)
    assert any(f.startswith("section 1:") for f in fails) and any(f.startswith("section 2:") for f in fails), fails
    laid = pleading_grid.lay(draft, grid)
    assert len(re.findall(r'<w:pgMar w:top="1440"', _part(laid, "word/document.xml"))) == 2
    assert pleading_grid.check(laid, grid) == []


def test_a_page_anchored_box_is_placed_from_the_example_and_checked_against_the_text() -> None:
    """F3, and a variation the fix was not built from: 26 numbers at an exact 26 point, the box anchored to the
    page. The draft's box sits where its own old top margin was; the firm's frame moves both together."""
    margins = dict(top=1080, bottom=900, left=1440, right=720)
    firm = _docx(_items(EXACT_24.replace('"480"', '"520"')), margins, _box(26, 520, rel="page", off=1080), _styles())
    grid = pleading_grid.firm_grid([firm])
    assert grid is not None and (grid.pitch, grid.lines) == (520, 26)
    draft = _docx(
        _items(EXACT_24.replace('"480"', '"520"')),
        dict(top=720, bottom=900, left=1440, right=720),
        _box(26, 520, rel="page", off=720),
        _styles(),
    )
    moved = _docx(_items(EXACT_24.replace('"480"', '"520"')), margins, _box(26, 520, rel="page", off=720), _styles())
    assert any("first margin number" in f for f in pleading_grid.check(moved, grid))  # margin moved, box did not
    laid = pleading_grid.lay(draft, grid)
    assert f"<wp:posOffset>{1080 * 635}</wp:posOffset>" in _part(laid, "word/header1.xml")
    assert pleading_grid.check(laid, grid) == []


def test_word_line_numbering_takes_its_pitch_from_the_text_and_is_never_held_without_a_grid() -> None:
    example = _docx(_items(EXACT_24), FIRM_MARGINS, None, _styles(), ln=True)
    grid = pleading_grid.grid_of(example)
    assert grid is not None and (grid.pitch, grid.numbering) == (480, "lnNumType")
    draft = _docx(_items(INHERIT), FRAME_MARGINS, None, _styles(_spacing(276, "auto"), _spacing(480, "auto")), ln=True)
    firm = _docx(_items(EXACT_24), FIRM_MARGINS, None, _styles(_spacing(480, "exact")), ln=True)
    assert (
        pleading_grid.check(pleading_grid.lay(draft, pleading_grid.firm_grid([firm])), pleading_grid.firm_grid([firm]))
        == []
    )
    assert not pleading_grid.unknown(draft, []) and pleading_grid.check(draft, None) == []


def test_numbers_that_cannot_fit_above_the_footer_give_no_grid() -> None:
    assert pleading_grid.grid_of(_docx(_items(EXACT_24), FIRM_MARGINS, _box(30, 480), _styles())) is None


def test_an_example_off_its_own_numbers_gives_no_grid_and_a_drawn_draft_is_held() -> None:
    off_grid = _docx(_items(DOUBLE_AUTO), FIRM_MARGINS, _box(28, 480), _styles())
    assert pleading_grid.grid_of(off_grid) is None
    assert pleading_grid.unknown(FRAME, [off_grid]) and pleading_grid.unknown(FRAME, [])
    found = pleading_grid.finding("set.docx", FRAME, [off_grid])
    assert found is not None and pleading_grid.UNKNOWN in str(found["say"]) and found["code"] == fc.CODE
    assert not pleading_grid.unknown(FRAME, [off_grid, FIRM])
    assert pleading_grid.library_holds([off_grid])[0][0] == pleading_grid.UNKNOWN
    assert pleading_grid.library_holds([off_grid, FIRM]) == []


def test_plain_paper_is_left_alone() -> None:
    plain = _docx(_items(DOUBLE_AUTO), FRAME_MARGINS, None, _styles())
    grid = pleading_grid.firm_grid([FIRM])
    assert grid is not None
    assert pleading_grid.lay(plain, grid) == plain and pleading_grid.check(plain, grid) == []
    assert pleading_grid.library_holds([plain]) == []


@pytest.mark.parametrize("held", [True, False])
def test_the_writer_copies_the_frame_and_the_check_before_filing_passes(held: bool) -> None:
    """Through the one writer every first draft passes (format_apply.documents), the measured frame comes out
    on the firm's frame, and the check before filing (reference.findings) finds nothing of it."""
    refs = reference.References([FIRM], held=held)
    kept: dict[str, bytes] = {}
    format_apply.documents(
        [{"name": "set.docx"}], lambda d: FRAME, lambda n, b: kept.setdefault(n, b) and {}, refs, 10**8
    )
    laid = kept["set.docx"]
    assert _numbers(laid) == {"480 exact"}
    found = reference.findings([{"name": "set.docx"}], lambda d: laid, refs)
    assert not [f for f in found if "Pleading paper" in str(f.get("say"))], found
    before = reference.findings([{"name": "set.docx"}], lambda d: FRAME, refs)
    assert [f for f in before if "Pleading paper" in str(f.get("say"))]


KINDS = Path(__file__).resolve().parents[1] / "kinds"


@pytest.mark.parametrize("name", sorted(p.parent.name for p in KINDS.glob("*/kind.toml")))
def test_every_document_kind_declares_the_grid_hold(name: str) -> None:
    """documents/job.py holds on UNKNOWN at its library step: every kind that runs it declares it."""
    toml = tomllib.loads((KINDS / name / "kind.toml").read_text(encoding="utf-8"))
    if "format_differs" in (toml.get("stops") or {}):
        assert pleading_grid.UNKNOWN in toml["stops"], name
