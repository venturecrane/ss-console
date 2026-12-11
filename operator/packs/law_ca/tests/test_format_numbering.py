"""A list's number read by its definition, and a tracked change left out: strict.py's two named departures, and
the writer that maps a copied list paragraph to the draft's own list (format_numbering.py).

WHY (2026-12-10, the proof of #4523). Each Word file numbers its own lists, and a tracked change carries its
own id, author and date, so under strict.py's letter two files formatted alike differ; and the writer copied
an example's list number verbatim into a draft whose numbering.xml did not define it, which breaks the list
(main's sets path, #4515). Every Word file here is invented.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from packs.law_ca.documents import format_apply, format_check, format_numbering, format_strict
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_format_strict import _strict_py

# The test parses only Word files it built itself from invented parts; the code under test reads drafts
# through format_check.part(), which refuses DOCTYPE and ENTITY declarations.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
DECIMAL = (
    '<w:lvl w:ilvl="0" w:tplc="{tplc}"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/>'
    '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>'
)
BULLET = (
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="o"/>'
    '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>'
)


def _numbering(*lists: tuple[str, str, str]) -> str:
    """A numbering part: each (numId, abstractNumId, its level) with its own nsid."""
    abstracts = "".join(
        f'<w:abstractNum w:abstractNumId="{a}"><w:nsid w:val="0000AB{n}{a}"/>{lvl}</w:abstractNum>'
        for n, a, lvl in lists
    )
    nums = "".join(f'<w:num w:numId="{n}"><w:abstractNumId w:val="{a}"/></w:num>' for n, a, _lvl in lists)
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {NS}>{abstracts}{nums}</w:numbering>'


def _with(data: bytes, numbering: str | None) -> bytes:
    """``data`` with a numbering part, declared as Word declares it; None leaves the file without one."""
    if numbering is None:
        return data
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            part = src.read(info.filename)
            if info.filename == "[Content_Types].xml":
                part = part.replace(
                    b"</Types>",
                    f'<Override PartName="/{format_numbering.PART}" ContentType="{format_numbering.CONTENT_TYPE}"/></Types>'.encode(),
                )
            z.writestr(info, part)
        z.writestr(format_numbering.PART, numbering)
    return out.getvalue()


def _item(num: str, text: str, ind: str = '<w:ind w:left="720" w:hanging="360"/>', r_pr: str = "") -> str:
    p_pr = f'<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num}"/></w:numPr>{ind}</w:pPr>'
    return f'<w:p>{p_pr}<w:r>{r_pr}<w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def _memo(num: str, numbering: str | None, *, ind: str | None = None, r_pr: str = "") -> bytes:
    body = '<w:p><w:pPr/><w:r><w:t xml:space="preserve">MEMORANDUM</w:t></w:r></w:p>'
    for k in range(3):
        body += _item(num, f"Point {k} of the memo.", *([ind] if ind else []), r_pr=r_pr)
    return _with(rs.docx(body), numbering)


EXAMPLE = _memo("5", _numbering(("5", "2", DECIMAL.format(tplc="0409000F"))))
SAME_LIST_OTHER_NUMBER = _memo("1", _numbering(("1", "0", DECIMAL.format(tplc="04090019"))))


def _part(data: bytes, name: str) -> bytes | None:
    try:
        return zipfile.ZipFile(io.BytesIO(data)).read(name)
    except KeyError:
        return None


def _lists_hold(data: bytes) -> list[str]:
    """Every list number the document uses, each checked to be defined in its own numbering part as a decimal
    list; returns the numbers."""
    doc = ElementTree.fromstring(_part(data, "word/document.xml") or b"")
    used = sorted({n.get(f"{W}val") or "" for n in doc.iter(f"{W}numId")} - {"0"})
    numbering = format_numbering.Numbering.of(zipfile.ZipFile(io.BytesIO(data)))
    for n in used:
        assert n in numbering.by_id, f"list number {n} is not defined in the file's numbering"
        fmt = numbering.by_id[n].abstract.find(f"{W}lvl/{W}numFmt")
        assert fmt is not None and fmt.get(f"{W}val") == "decimal"
    return used


# -- the two departures, each against strict.py's letter ------------------------------------------------------


def test_the_same_list_under_another_number_differs_by_strict_py_and_not_by_definition(tmp_path: Path) -> None:
    letter = format_strict.offenders(SAME_LIST_OTHER_NUMBER, format_strict.reference([EXAMPLE], ()), ())[0]
    assert dict(letter) == {"text": 3}
    assert _strict_py(tmp_path, SAME_LIST_OTHER_NUMBER, EXAMPLE)[0] == {"text": 3}
    assert format_strict.offenders(SAME_LIST_OTHER_NUMBER, format_strict.reference([EXAMPLE]))[0] == {}


def test_another_list_under_the_same_number_is_still_an_offender() -> None:
    bullets = _memo("5", _numbering(("5", "2", BULLET)))
    assert dict(format_strict.offenders(bullets, format_strict.reference([EXAMPLE]))[0]) == {"text": 3}


def test_a_tracked_change_differs_by_strict_py_and_is_left_out_by_the_departure(tmp_path: Path) -> None:
    def changed(n: str) -> bytes:
        r_pr = f'<w:rPr><w:b/><w:rPrChange w:id="{n}" w:author="Staff" w:date="2026-11-0{n}T00:00:00Z"><w:rPr/></w:rPrChange></w:rPr>'
        return _memo("5", _numbering(("5", "2", DECIMAL.format(tplc="0409000F"))), r_pr=r_pr)

    one, two = changed("1"), changed("2")
    assert dict(format_strict.offenders(two, format_strict.reference([one], ()), ())[0]) == {"text": 3}
    assert _strict_py(tmp_path, two, one)[0] == {"text": 3}
    assert format_strict.offenders(two, format_strict.reference([one]))[0] == {}
    plain = _memo("5", _numbering(("5", "2", DECIMAL.format(tplc="0409000F"))), r_pr="<w:rPr><w:b/></w:rPr>")
    assert format_strict.offenders(plain, format_strict.reference([one]))[0] == {}


# -- the writer: a copied list paragraph points at the draft's own list ---------------------------------------

WRONG_INDENT = '<w:ind w:left="1440" w:hanging="360"/>'


def _written(draft: bytes) -> bytes:
    lib = format_strict.library([EXAMPLE])
    return format_apply.apply(draft, format_check.firm_uses([EXAMPLE]), lib)


@pytest.mark.parametrize(
    "numbering",
    [
        _numbering(("1", "0", BULLET)),  # the draft's own numbering has only another list
        None,  # the draft has no numbering part at all
    ],
    ids=["other list only", "no numbering part"],
)
def test_a_draft_without_the_examples_list_keeps_working_lists(numbering: str | None) -> None:
    draft = _memo("1", numbering, ind=WRONG_INDENT)
    assert format_strict.offenders(draft, format_strict.reference([EXAMPLE]))[0]
    out = _written(draft)
    assert format_strict.offenders(out, format_strict.reference([EXAMPLE]))[0] == {}
    used = _lists_hold(out)
    assert used and "5" not in used  # never the example's own number
    if numbering is None:
        assert b"/word/numbering.xml" in (_part(out, "[Content_Types].xml") or b"")
        assert format_numbering.REL_TYPE.encode() in (_part(out, format_numbering.RELS) or b"")
    else:  # the bullet list is still the draft's own
        assert "1" in format_numbering.Numbering.of(zipfile.ZipFile(io.BytesIO(out))).by_id


def test_a_draft_that_defines_the_list_under_its_own_number_uses_that_number_and_adds_nothing() -> None:
    draft = _memo("3", _numbering(("3", "7", DECIMAL.format(tplc="04090019"))), ind=WRONG_INDENT)
    out = _written(draft)
    assert _lists_hold(out) == ["3"]
    assert _part(out, format_numbering.PART) == _part(draft, format_numbering.PART)
    assert format_strict.offenders(out, format_strict.reference([EXAMPLE]))[0] == {}


def test_a_copy_carries_none_of_the_examples_tracked_changes() -> None:
    r_pr = '<w:rPr><w:b/><w:rPrChange w:id="1" w:author="Staff" w:date="2026-11-01T00:00:00Z"><w:rPr/></w:rPrChange></w:rPr>'
    example = _memo("5", _numbering(("5", "2", DECIMAL.format(tplc="0409000F"))), r_pr=r_pr)
    draft = _memo("1", _numbering(("1", "0", BULLET)), ind=WRONG_INDENT)
    out = format_apply.apply(draft, format_check.firm_uses([example]), format_strict.library([example]))
    doc = _part(out, "word/document.xml") or b""
    assert re.search(rb"<w:b ?/>", doc) and not re.search(rb"PrChange|Staff", doc)


# -- two more departures (proof 2 of #4523): table cells apart, run formats as a set ---------------------------

SMALL = '<w:rPr><w:sz w:val="20"/></w:rPr>'
ITALIC = "<w:rPr><w:i/></w:rPr>"
BODY_P = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'


def _run(text: str, r_pr: str = "") -> str:
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def _cell(*paras: str) -> str:
    return f"<w:tbl><w:tr><w:tc>{''.join(paras)}</w:tc></w:tr></w:tbl>"


def _doc(body: str) -> bytes:
    return rs.docx(body)


def test_a_table_cell_is_compared_only_with_table_cells(tmp_path: Path) -> None:
    example = _doc(f"<w:p>{_run('MEMORANDUM')}</w:p>" + _cell(f"<w:p>{_run('Date', SMALL)}</w:p>"))
    # A cell formatted as the example's body paragraph: strict.py's letter passes it, the departure does not.
    body_look = _doc(_cell(f"<w:p>{_run('Date')}</w:p>"))
    assert format_strict.offenders(body_look, format_strict.reference([example], ()), ())[0] == {}
    assert _strict_py(tmp_path, body_look, example)[0] == {}
    assert dict(format_strict.offenders(body_look, format_strict.reference([example]))[0]) == {"text": 1}
    # A cell formatted as the example's cells passes both; a body paragraph in the cells' look is held.
    cell_look = _doc(_cell(f"<w:p>{_run('Client', SMALL)}</w:p>"))
    assert format_strict.offenders(cell_look, format_strict.reference([example]))[0] == {}
    assert dict(
        format_strict.offenders(_doc(f"<w:p>{_run('Body', SMALL)}</w:p>"), format_strict.reference([example]))[0]
    ) == {"text": 1}


def test_run_formats_are_compared_as_the_set_a_paragraph_uses(tmp_path: Path) -> None:
    example = _doc(f"<w:p>{BODY_P}{_run('Plain words and ')}{_run('a case name', ITALIC)}</w:p>")
    # The same formats split another way: one plain run alone, or italic and plain in three runs.
    other_split = _doc(
        f"<w:p>{BODY_P}{_run('Only plain words.')}</w:p>"
        f"<w:p>{BODY_P}{_run('See ')}{_run('Roe', ITALIC)}{_run(' and ')}{_run('Doe', ITALIC)}</w:p>"
    )
    assert dict(format_strict.offenders(other_split, format_strict.reference([example], ()), ())[0]) == {"text": 1}
    assert _strict_py(tmp_path, other_split, example)[0] == {"text": 1}
    assert format_strict.offenders(other_split, format_strict.reference([example]))[0] == {}
    # A run format the example never uses with that paragraph formatting is still an offender.
    bold = _doc(f"<w:p>{BODY_P}{_run('Plain ')}{_run('bold', '<w:rPr><w:b/></w:rPr>')}</w:p>")
    assert dict(format_strict.offenders(bold, format_strict.reference([example]))[0]) == {"text": 1}


def test_the_firms_own_document_numbering_its_list_its_own_way_comes_out_byte_identical() -> None:
    """An accepted file whose list is the example's under another number is the firm's own: unchanged."""
    assert _written(SAME_LIST_OTHER_NUMBER) == SAME_LIST_OTHER_NUMBER
    assert _written(EXAMPLE) == EXAMPLE


MARKED_ITALIC = '<w:rPr><w:i/><w:highlight w:val="yellow"/></w:rPr>'
MARKED_BOLD = '<w:rPr><w:b/><w:highlight w:val="yellow"/></w:rPr>'


def test_a_highlighted_blank_differs_by_strict_py_and_is_left_out_by_the_departure(tmp_path: Path) -> None:
    """``attorney_marker_highlight``: a run highlighted as a blank for the attorney is compared without the
    highlight; strict.py's letter holds it. Any other formatting on that run still counts."""
    example = _doc(f"<w:p>{BODY_P}{_run('Claim number ')}{_run('CLM-0001', ITALIC)}</w:p>")
    marked = _doc(f"<w:p>{BODY_P}{_run('Claim number ')}{_run('[CLAIM NUMBER]', MARKED_ITALIC)}</w:p>")
    assert dict(format_strict.offenders(marked, format_strict.reference([example], ()), ())[0]) == {"text": 1}
    assert _strict_py(tmp_path, marked, example)[0] == {"text": 1}
    assert format_strict.offenders(marked, format_strict.reference([example]))[0] == {}
    bold = _doc(f"<w:p>{BODY_P}{_run('Claim number ')}{_run('[CLAIM NUMBER]', MARKED_BOLD)}</w:p>")
    assert dict(format_strict.offenders(bold, format_strict.reference([example]))[0]) == {"text": 1}
