"""Pleading paper's line grid comes from the firm's own finished papers, and every line of text sits on a number
(pleading_grid.py).

WHY (2026-12-14). A served discovery set on pleading paper ran Word's "double" auto spacing (27.6 point at 12
point type) beside margin numbers at an exact 24 point: about 25 lines of text a page, the last numbers under the
footer. The firm's own finished pleadings lay every line at an exact 24 point, 1 inch top and half inch bottom.
Every Word file here is invented and built from its parts with the standard library; no name, value or document
of any firm's.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from packs.law_ca.documents import format_apply, job, pleading_grid, reference
from packs.law_ca.documents import format_check as fc

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
EXACT_24 = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="exact"/></w:pPr>'
EXACT_12 = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="exact"/></w:pPr>'
DOUBLE_AUTO = '<w:pPr><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/></w:pPr>'
SINGLE_AUTO = '<w:pPr><w:spacing w:after="200" w:line="240" w:lineRule="auto"/></w:pPr>'
#: The firm's finished paper: 1 inch top, half inch bottom (twentieths of a point).
FIRM_MARGINS = dict(top=1440, bottom=720, left=1440, right=720, header=720, footer=360)
#: An old fixed frame: half inch top, 0.69 inch bottom.
OLD_MARGINS = dict(top=720, bottom=994, left=2160, right=720, header=360, footer=360)


def _para(text: str, p_pr: str) -> str:
    return f'<w:p>{p_pr}<w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def _box(
    count: int, pitch_twips: int, rel: str = "margin", off_emu: int = 0, rule: str = "exact", first: int = 0
) -> str:
    """A header text box of the numbers 1 to ``count``, one a paragraph, each at ``pitch_twips`` by ``rule``
    (the first at ``first`` exact, when given)."""

    def spacing(n: int) -> str:
        line, how = (first, "exact") if n == 1 and first else (pitch_twips, rule)
        return f'<w:spacing w:before="0" w:after="0" w:line="{line}" w:lineRule="{how}"/>'

    numbers = "".join(
        f'<w:p><w:pPr>{spacing(n)}<w:jc w:val="right"/></w:pPr><w:r><w:t>{n}</w:t></w:r></w:p>'
        for n in range(1, count + 1)
    )
    return (
        '<w:p><w:r><w:drawing><wp:anchor behindDoc="1" locked="1" layoutInCell="1" allowOverlap="1" '
        'relativeHeight="1" simplePos="0" distT="0" distB="0" distL="0" distR="0"><wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>-500000</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="{rel}"><wp:posOffset>{off_emu}</wp:posOffset></wp:positionV>'
        '<wp:extent cx="365760" cy="8534400"/><wp:wrapNone/><wp:docPr id="1" name="Numbers"/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f"<wps:wsp><wps:txbx><w:txbxContent>{numbers}</w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp>"
        "</a:graphicData></a:graphic></wp:anchor></w:drawing></w:r></w:p>"
    )


def _sect(margins: dict[str, int], line_numbers: bool = False) -> str:
    mar = " ".join(f'w:{k}="{v}"' for k, v in margins.items())
    ln = '<w:lnNumType w:countBy="1" w:restart="newPage"/>' if line_numbers else ""
    return f'<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar {mar}/>{ln}</w:sectPr>'


def _styles(defaults: str = "", normal: str = "") -> str:
    """A styles part: the document defaults' and the Normal style's paragraph spacing, when given."""
    out = f"<w:docDefaults><w:pPrDefault><w:pPr>{defaults}</w:pPr></w:pPrDefault></w:docDefaults>" if defaults else ""
    if normal:
        out += (
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
            f"<w:pPr>{normal}</w:pPr></w:style>"
        )
    return out


def _docx(
    body_ppr: str,
    margins: dict[str, int],
    header: str | None,
    line_numbers: bool = False,
    styles: str = "",
    first_ppr: str | None = None,
) -> bytes:
    body = _para("SPECIAL INTERROGATORY NO. 1:", body_ppr if first_ppr is None else first_ppr) + "".join(
        _para(f"State each fact about event {i}.", body_ppr) for i in range(1, 9)
    )
    body += _para("An indented quotation set single spaced.", SINGLE_AUTO if body_ppr == DOUBLE_AUTO else EXACT_12)
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{body}'
        f"{_sect(margins, line_numbers)}</w:body></w:document>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="x"/>')
        z.writestr("word/document.xml", xml)
        z.writestr("word/styles.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:styles {NS}>{styles}</w:styles>')
        if header is not None:
            z.writestr("word/header1.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:hdr {NS}>{header}</w:hdr>')
    return out.getvalue()


#: The firm's finished paper: exact 24 point, 1 inch top, half inch bottom, 28 numbers in a header box.
FIRM = _docx(EXACT_24, FIRM_MARGINS, _box(28, 480))
#: The old frame as served: double auto body beside 28 numbers at exact 24 point, the old fixed margins.
OLD = _docx(DOUBLE_AUTO, OLD_MARGINS, _box(28, 480))


def _spacing(line: int, rule: str) -> str:
    return f'<w:spacing w:line="{line}" w:lineRule="{rule}"/>'


#: The two papers as measured on 2026-12-14, in numbers only. The frame: body inheriting Normal at 480 auto,
#: document defaults 276 auto, the header's numbers 455 exact then 480 auto, margins top 720, bottom 994, header
#: 720, footer 432. The firm's finished pleadings: body 480 exact, defaults 240 exact, numbers 480 exact, margins
#: top 1440, bottom 720, header 720, footer 180, the first body paragraph 200 before (its box offset with it).
MEASURED_FRAME = _docx(
    "",
    dict(top=720, bottom=994, left=1440, right=720, header=720, footer=432),
    _box(28, 480, rule="auto", first=455),
    styles=_styles(_spacing(276, "auto"), _spacing(480, "auto")),
)
MEASURED_FIRM = _docx(
    EXACT_24,
    dict(top=1440, bottom=720, left=1440, right=720, header=720, footer=180),
    _box(28, 480, off_emu=200 * 635),
    styles=_styles(_spacing(240, "exact")),
    first_ppr='<w:pPr><w:spacing w:before="200" w:after="0" w:line="480" w:lineRule="exact"/></w:pPr>',
)


def _numbers(data: bytes) -> set[tuple[str, str]]:
    f = pleading_grid._open(data)
    assert f is not None
    return {
        (fc.layout_of(p, f.styles)["line"], fc.layout_of(p, f.styles)["lineRule"])
        for name, root in f.roots.items()
        if name != pleading_grid.DOC
        for box in pleading_grid._boxes(root)
        for p in box.paras
    }


def test_the_measured_frame_is_laid_on_the_measured_firm_grid() -> None:
    """The case as measured: the frame's numbers at 455 exact then 480 auto, its body inheriting 480 auto, its
    margins not the firm's. Laid on the grid of the firm's own pleadings, every line and number is 480 exact."""
    grid = pleading_grid.grid_of(MEASURED_FIRM)
    assert grid is not None and (grid.pitch, grid.lines) == (480, 28)
    assert dict(grid.margins) == dict(top=1440, bottom=720, left=1440, right=720, header=720, footer=180)
    assert pleading_grid.check(MEASURED_FIRM, grid) == []  # the firm's own paper passes its own check
    fails = pleading_grid.check(MEASURED_FRAME, grid)
    assert any("margin numbers are not at exactly 24 point" in f for f in fails), fails
    assert any("line pitch" in f for f in fails) and any("margins" in f for f in fails), fails
    laid = pleading_grid.lay(MEASURED_FRAME, grid)
    assert pleading_grid.check(laid, grid) == []
    # The inherited 480 auto body is now 480 exact; the frame's single spaced quotation stays at half the pitch.
    assert _numbers(laid) == {("480", "exact")} and _body_spacing(laid) == {("480", "exact"), ("240", "exact")}


def test_the_law_pack_writer_with_the_firms_styles_still_lays_the_frames_numbers_and_margins() -> None:
    """The law pack's writer brings the firm's styles across, so the body follows the firm's; before this fix it
    left the frame's numbers and margins as they were. Through the one writer every first draft passes, the
    measured frame comes out on the firm's grid, and the check before filing finds nothing of it."""
    refs = reference.References([MEASURED_FIRM], held=True)
    kept: dict[str, bytes] = {}

    def keep(name: str, data: bytes) -> dict[str, str]:
        kept[name] = data
        return {"kept": name}

    format_apply.documents([{"name": "set.docx"}], lambda d: MEASURED_FRAME, keep, refs, 10**8)
    laid = kept["set.docx"]
    assert pleading_grid.check(laid, pleading_grid.grid_of(MEASURED_FIRM)) == []
    assert _numbers(laid) == {("480", "exact")}
    found = reference.findings([{"name": "set.docx"}], lambda d: laid, refs)
    assert not [f for f in found if "Pleading paper" in str(f.get("say"))]


def _body_spacing(data: bytes) -> set[tuple[str, str]]:
    f = pleading_grid._open(data)
    assert f is not None
    return {
        (fc.layout_of(p, f.styles)["line"], fc.layout_of(p, f.styles)["lineRule"])
        for p in pleading_grid._body(f.roots[pleading_grid.DOC])
    }


def test_the_firms_example_gives_its_grid_28_lines_at_24_point_with_its_own_margins() -> None:
    grid = pleading_grid.grid_of(FIRM)
    assert grid is not None
    assert (grid.pitch, grid.lines, grid.numbering) == (480, 28, "box")
    assert dict(grid.margins) == FIRM_MARGINS
    # 28 lines at 24 point fit between a 1 inch top and a half inch bottom: the last number above the footer.
    assert grid.margin("top") + grid.lines * grid.pitch <= grid.page_h - grid.margin("bottom")
    assert pleading_grid.check(FIRM, grid) == []


def test_the_pitch_check_fails_on_the_old_frame() -> None:
    grid = pleading_grid.firm_grid([FIRM])
    fails = pleading_grid.check(OLD, grid)
    assert any("line pitch (24 point)" in f for f in fails), fails
    assert any("margins" in f for f in fails), fails
    # The format check of old read both as two lines: it could not see this (format_check.lines_of).
    assert fc.lines_of("480") == 2.0


def test_a_double_auto_document_is_laid_on_the_firms_grid_and_then_passes() -> None:
    grid = pleading_grid.firm_grid([FIRM])
    assert grid is not None
    laid = pleading_grid.lay(OLD, grid)
    assert laid != OLD
    assert pleading_grid.check(laid, grid) == []
    # A double line becomes the pitch, a single line half of it: two lines a number.
    assert _body_spacing(laid) == {("480", "exact"), ("240", "exact")}
    f = pleading_grid._open(laid)
    assert f is not None and pleading_grid._margins_of(f.roots[pleading_grid.DOC], grid) == grid.margins
    # Only spacing and margins moved: every word as it was.
    assert _words(laid) == _words(OLD)


def _words(data: bytes) -> list[str]:
    root = fc.parse(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    assert root is not None
    return [t.text or "" for t in root.iter(f"{fc.W}t")]


def test_a_variation_26_line_paper_at_26_point_page_anchored_box() -> None:
    """Not the case the fix was built from: 26 numbers at an exact 26 point, the box anchored to the page."""
    margins = dict(top=1080, bottom=900, left=1440, right=720)
    example = _docx(
        EXACT_24.replace('w:line="480"', 'w:line="520"'), margins, _box(26, 520, rel="page", off_emu=1080 * 635)
    )
    grid = pleading_grid.grid_of(example)
    assert grid is not None and (grid.pitch, grid.lines) == (520, 26)
    draft = _docx(DOUBLE_AUTO, OLD_MARGINS, _box(26, 520, rel="page", off_emu=1080 * 635))
    assert pleading_grid.check(draft, grid)
    laid = pleading_grid.lay(draft, grid)
    assert pleading_grid.check(laid, grid) == []
    assert ("520", "exact") in _body_spacing(laid) and ("260", "exact") in _body_spacing(laid)


def test_numbers_that_cannot_fit_above_the_footer_give_no_grid() -> None:
    """30 numbers at 24 point do not fit between a 1 inch top and a half inch bottom: no grid, never a guess."""
    assert pleading_grid.grid_of(_docx(EXACT_24, FIRM_MARGINS, _box(30, 480))) is None


def test_an_example_whose_own_text_is_off_its_numbers_gives_no_grid_and_a_drawn_draft_is_held() -> None:
    off_grid = _docx(DOUBLE_AUTO, FIRM_MARGINS, _box(28, 480))
    assert pleading_grid.grid_of(off_grid) is None
    assert pleading_grid.unknown(OLD, [off_grid])
    found = pleading_grid.finding("set.docx", OLD, [off_grid])
    assert found is not None and pleading_grid.UNKNOWN in str(found["say"]) and found["code"] == fc.CODE
    # With no stocked example the drawn frame is held too; a stocked good example clears it.
    assert pleading_grid.unknown(OLD, [])
    assert not pleading_grid.unknown(OLD, [off_grid, FIRM])


def test_word_line_numbering_takes_its_pitch_from_the_text_and_is_never_held_without_a_grid() -> None:
    example = _docx(EXACT_24, FIRM_MARGINS, None, line_numbers=True)
    grid = pleading_grid.grid_of(example)
    assert grid is not None and (grid.pitch, grid.numbering) == (480, "lnNumType")
    assert grid.lines == (15840 - 1440 - 720) // 480
    draft = _docx(DOUBLE_AUTO, OLD_MARGINS, None, line_numbers=True)
    assert pleading_grid.check(pleading_grid.lay(draft, grid), grid) == []
    # Word numbers each line where it falls: no grid known is no hold.
    assert not pleading_grid.unknown(draft, []) and pleading_grid.check(draft, None) == []


def test_plain_paper_is_left_alone() -> None:
    plain = _docx(DOUBLE_AUTO, OLD_MARGINS, None)
    grid = pleading_grid.firm_grid([FIRM])
    assert grid is not None
    assert pleading_grid.lay(plain, grid) == plain and pleading_grid.check(plain, grid) == []
    assert not pleading_grid.unknown(plain, [])


def test_the_writer_lays_the_grid_and_both_checks_pass() -> None:
    """format_apply.documents, the one writer every first draft passes through, lays the grid of the document's
    own reference, and reference.findings, the check before filing, finds nothing of it."""
    refs = reference.References([FIRM], held=False)
    kept: dict[str, bytes] = {}

    def keep(name: str, data: bytes) -> dict[str, str]:
        kept[name] = data
        return {"kept": name}

    docs = format_apply.documents([{"name": "set.docx"}], lambda d: OLD, keep, refs, 10**8)
    assert docs[0].get("kept") == "set.docx"
    laid = kept["set.docx"]
    assert pleading_grid.check(laid, pleading_grid.firm_grid([FIRM])) == []
    found = reference.findings([{"name": "set.docx"}], lambda d: laid, refs)
    assert not [f for f in found if "Pleading paper" in str(f.get("say"))]
    before = reference.findings([{"name": "set.docx"}], lambda d: OLD, refs)
    assert [f for f in before if "Pleading paper" in str(f.get("say"))]


KINDS = Path(__file__).resolve().parents[1] / "kinds"


@pytest.mark.parametrize("name", sorted(p.parent.name for p in KINDS.glob("*/kind.toml")))
def test_every_document_kind_declares_the_grid_hold(name: str) -> None:
    """documents/job.py holds on UNKNOWN in its library and draft steps: every kind that runs it declares it."""
    import tomllib

    toml = tomllib.loads((KINDS / name / "kind.toml").read_text(encoding="utf-8"))
    if "format_differs" in (toml.get("stops") or {}):
        assert pleading_grid.UNKNOWN in toml["stops"], name
    assert job.SHARED_STOPS  # the job module imports the grid: one home for the code


def test_the_library_step_holds_drawn_examples_that_give_no_grid_before_any_paid_run() -> None:
    off_grid = _docx(DOUBLE_AUTO, FIRM_MARGINS, _box(28, 480))
    assert pleading_grid.library_holds([off_grid]) == [
        (pleading_grid.UNKNOWN, "no stocked example gives its pleading paper's exact line pitch, margins and numbers")
    ]
    assert pleading_grid.library_holds([off_grid, MEASURED_FIRM]) == []
    assert pleading_grid.library_holds([_docx(DOUBLE_AUTO, OLD_MARGINS, None)]) == []  # plain paper: nothing to hold
