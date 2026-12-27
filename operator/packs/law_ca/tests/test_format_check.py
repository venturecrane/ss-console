"""Code's check that a drafted response keeps the firm's line spacing and heading underline (format_check.py).

The fault (2026-12-09): the first live responses on the workspace route came back from the attorney, some
paragraphs not double spaced where required and the headings not underlined. Every Word file here is
invented and built from its parts with the standard library (CI has no python-docx); one more test, run
where python-docx is installed, builds the draft the way the drafter did.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import format_check, format_tie, reference
from packs.law_ca.tests import revise_support as rs

UNDER = '<w:rPr><w:u w:val="single"/></w:rPr>'
DOUBLE = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'
SINGLE = "<w:pPr/>"
#: A style that double spaces and underlines, for a firm whose base sets both by style rather than directly.
STYLED = (
    '<w:style w:type="paragraph" w:styleId="Body"><w:pPr><w:spacing w:line="480"/></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Head"><w:basedOn w:val="Body"/><w:rPr><w:u w:val="single"/></w:rPr>'
    "</w:style>"
)


def _docx(body: str, styles: str = "") -> bytes:
    """An invented Word file; ``styles`` are added to its styles part."""
    data = rs.docx(body)
    if not styles:
        return data
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info.filename)
            if info.filename == "word/styles.xml":
                part = part.replace(b"</w:styles>", styles.encode() + b"</w:styles>")
            z.writestr(info, part)
    return out.getvalue()


def _items(*, spaced: str, heading: str, n: int = 3, style: str = "") -> str:
    p_head = f'<w:pPr><w:pStyle w:val="Head"/></w:pPr>' if style else spaced
    p_body = f'<w:pPr><w:pStyle w:val="Body"/></w:pPr>' if style else spaced
    out = rs.para(rs.run("Plaintiff responds to the requests as follows."), p_pr=SINGLE)
    for i in range(1, n + 1):
        out += rs.para(rs.run(f"REQUEST FOR PRODUCTION NO. {i}:", heading), p_pr=p_head)
        out += rs.para(rs.run(f"All documents about event {i}."), p_pr=p_body)
        out += rs.para(rs.run(f"RESPONSE TO REQUEST FOR PRODUCTION NO. {i}:", heading), p_pr=p_head)
        out += rs.para(rs.run("Responding Party objects to this request as overbroad."), p_pr=p_body)
        out += rs.para(rs.run("Without waiving the objection, Responding Party will produce them."), p_pr=p_body)
    return out + rs.para(rs.run("DATED: December 1, 2026"), p_pr=SINGLE)


#: The firm's base for responses as measured on its workspace: a frame, the caption and a title, no items, its
#: headings not underlined.
FRAME = _docx(
    rs.para(rs.run("PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE"), p_pr=SINGLE)
    + rs.para(rs.run("Plaintiff responds as follows."), p_pr=SINGLE)
    + rs.para(rs.run("DATED:"), p_pr=SINGLE)
)
EXAMPLE = _docx(_items(spaced=DOUBLE, heading=UNDER))  # the firm's finished responses
KEPT = _docx(_items(spaced=DOUBLE, heading=UNDER, n=5))
COPIED_BASE = _docx(_items(spaced=SINGLE, heading="", n=5))  # the base's look, or add_paragraph's Normal style
SINGLE_EXAMPLE = _docx(_items(spaced=SINGLE, heading=UNDER))
SINGLE_DRAFT = _docx(_items(spaced=SINGLE, heading=UNDER, n=4))


def _codes(found: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return sorted((f["code"], f["say"].split(" at " if " at " in f["say"] else " under ")[0]) for f in found)


def test_a_draft_formatted_as_the_frame_base_fails_against_the_firms_example_by_role() -> None:
    firm = format_check.firm_uses([EXAMPLE])
    found = format_check.findings("Responses.docx", COPIED_BASE, firm)
    assert _codes(found) == [
        ("format_differs", "The request headings"),
        ("format_differs", "The request headings"),
        ("format_differs", "The request text"),
        ("format_differs", "The response headings"),
        ("format_differs", "The response headings"),
        ("format_differs", "The response paragraphs"),
    ]
    say = " ".join(f["say"] for f in found)
    assert "REQUEST FOR PRODUCTION NO. 1; REQUEST FOR PRODUCTION NO. 2" in say and "and 1 more" in say
    assert "double spacing" in say and "underline them" in say and "examples/" in say and "\u2014" not in say


def test_the_frame_base_holds_no_items_to_check_them_by() -> None:
    assert not [k for k in format_check.firm_uses([FRAME]).settled if k[0] in format_check.STRICT]


def test_a_draft_that_matches_the_example_passes() -> None:
    assert format_check.findings("Responses.docx", KEPT, format_check.firm_uses([EXAMPLE])) == []


def test_a_firm_whose_examples_are_single_spaced_passes_a_single_spaced_draft() -> None:
    assert format_check.findings("Responses.docx", SINGLE_DRAFT, format_check.firm_uses([SINGLE_EXAMPLE])) == []
    # and a double spaced draft of that firm is the one sent back
    found = format_check.findings("Responses.docx", KEPT, format_check.firm_uses([SINGLE_EXAMPLE]))
    assert found and all("single spacing" in f["say"] for f in found)


def test_spacing_and_underline_set_by_the_style_chain_count_as_the_firms() -> None:
    styled = _docx(_items(spaced=SINGLE, heading="", style="yes"), STYLED)
    assert format_check.findings("Responses.docx", styled, format_check.firm_uses([EXAMPLE])) == []
    assert format_check.findings("Responses.docx", COPIED_BASE, format_check.firm_uses([styled])) != []


def test_examples_that_disagree_go_by_the_majority_and_an_even_split_is_settled_by_the_rule() -> None:
    most = format_check.firm_uses([EXAMPLE, KEPT, SINGLE_EXAMPLE])
    assert most.settled[(format_check.REQUEST_TEXT, format_check.SPACING)] == 2.0 and not most.unsettled
    assert not most.decided  # a majority needs no rule
    split = format_check.firm_uses([EXAMPLE, SINGLE_EXAMPLE])
    assert not split.unsettled  # never a hold (format_tie.py)
    assert (format_check.REQUEST_TEXT, format_check.SPACING, format_tie.NEWEST) in split.decided
    assert split.settled[(format_check.REQUEST_TEXT, format_check.SPACING)] == 1.0  # the later given, undated


def test_no_example_checks_nothing_and_an_unreadable_draft_finds_nothing() -> None:
    assert reference.findings([{"name": "R.docx"}], lambda _d: COPIED_BASE, reference.References([], held=False)) == []
    assert format_check.findings("R.docx", b"not a word file", format_check.firm_uses([EXAMPLE])) == []


def test_a_word_file_declaring_an_entity_is_not_parsed() -> None:
    """A model-written file is untrusted: a DOCTYPE or entity declaration is refused before expat reads it."""
    bomb = KEPT.replace(b"", b"")  # a copy
    src = zipfile.ZipFile(io.BytesIO(bomb))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info.filename)
            if info.filename == "word/document.xml":
                decl = b'<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
                part = part.replace(b"?>", b"?>" + decl, 1)
            z.writestr(info, part)
    assert format_check.paragraphs(out.getvalue()) is None


def test_python_docx_add_paragraph_on_the_base_loses_both_and_is_found(tmp_path: Path) -> None:
    """The drafter's own way: python-docx on the firm's frame base, item paragraphs added in the default style."""
    docx = pytest.importorskip("docx", reason="python-docx is the walled agent's, not CI's")
    (tmp_path / "base.docx").write_bytes(FRAME)
    doc = docx.Document(str(tmp_path / "base.docx"))
    closing = doc.paragraphs[-1]._element  # the dated line, added again after the items as a drafter would
    closing.getparent().remove(closing)
    for i in (1, 2):
        doc.add_paragraph(f"REQUEST FOR PRODUCTION NO. {i}:")
        doc.add_paragraph("All documents about the event.")
    doc.add_paragraph("DATED: December 1, 2026")
    out = io.BytesIO()
    doc.save(out)
    found = format_check.findings("Responses.docx", out.getvalue(), format_check.firm_uses([EXAMPLE]))
    say = " ".join(f["say"] for f in found)
    assert "REQUEST FOR PRODUCTION NO. 1" in say and "underline them" in say and "double spacing" in say
