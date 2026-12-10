"""Code writes the firm's formatting onto a drafted Word file before the format check reads it (format_apply.py).

WHY (2026-12-10). The $0 proof of the format check on real firm requests held every draft: the drafter, an
agent writing python-docx, is asked to copy the examples' paragraph spacing, underline and line spacing by
role, and does not. Formatting is deterministic, so code writes it (Law 18) from the same roles and the same
settled values the check compares against, and the check then passes by construction. Every Word file here
is invented and built from its parts with the standard library.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

# The test parses only Word files it built itself from invented parts; the code under test reads drafts
# through format_check.part(), which refuses DOCTYPE and ENTITY declarations.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_apply, format_check, job
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests import test_format_check as fc

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
UNDER = '<w:rPr><w:u w:val="single"/></w:rPr>'
#: The firm's finished examples: body text double spaced, indented and justified; headings kept with the
#: next paragraph, double spaced and underlined.
FIRM_BODY = (
    '<w:pPr><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/>'
    '<w:ind w:firstLine="720"/><w:jc w:val="both"/></w:pPr>'
)
FIRM_HEAD = '<w:pPr><w:keepNext/><w:spacing w:before="0" w:after="0" w:line="480" w:lineRule="auto"/></w:pPr>'
SINGLE = "<w:pPr/>"
#: The frame base's look, as a drafter writing python-docx leaves it: a style id, space after, no underline,
#: a bold heading run, a paragraph with no properties at all.
BASE_HEAD = '<w:pPr><w:pStyle w:val="Normal"/><w:spacing w:after="200"/></w:pPr>'
BOLD = "<w:rPr><w:b/></w:rPr>"
CAPTION = rs.table([rs.cell(rs.para(rs.run("JANE ROE, Plaintiff,"), p_pr=SINGLE))])


def _items(*, head: str, body: str, heading: str, n: int = 3, request_text: str | None = None) -> str:
    out = CAPTION + rs.para(rs.run("Plaintiff responds to the requests as follows."), p_pr=SINGLE)
    for i in range(1, n + 1):
        out += rs.para(rs.run("REQUEST FOR PRODUCTION ", heading), rs.run(f"NO. {i}:", heading), p_pr=head)
        out += rs.para(rs.run(f"All documents about event {i}."), p_pr=body if request_text is None else request_text)
        out += rs.para(rs.run(f"RESPONSE TO REQUEST FOR PRODUCTION NO. {i}:", heading), p_pr=head)
        out += rs.para(rs.run("Responding Party objects to this request as overbroad."), p_pr=body)
        out += f"<w:p>{rs.run('Without waiving the objection, Responding Party will produce them.')}</w:p>"
    return out + rs.para(rs.run("DATED: December 1, 2026"), p_pr=SINGLE)


def _example(**kw: Any) -> bytes:
    body = _items(head=FIRM_HEAD, body=FIRM_BODY, heading=UNDER, **kw).replace("<w:p><w:r>", f"<w:p>{FIRM_BODY}<w:r>")
    return rs.docx(body)


EXAMPLE = _example()
#: The firm's other example, whose request text is single spaced: with EXAMPLE, an even split on that role.
SPLIT = _example(request_text=SINGLE)
DRAFT = rs.docx(_items(head=BASE_HEAD, body=SINGLE, heading=BOLD, n=4))


def _parts(data: bytes) -> dict[str, bytes]:
    z = zipfile.ZipFile(io.BytesIO(data))
    return {name: z.read(name) for name in z.namelist()}


def _texts(data: bytes) -> list[str]:
    root = ElementTree.fromstring(_parts(data)["word/document.xml"])
    return [t.text or "" for t in root.iter(f"{W}t")]


def _walk(data: bytes) -> list[tuple[ElementTree.Element, format_check.Para]]:
    parts = _parts(data)
    styles = format_check.styles_of(ElementTree.fromstring(parts["word/styles.xml"]))
    return format_check.roles(ElementTree.fromstring(parts["word/document.xml"]), styles)


def test_a_draft_in_the_frame_bases_formatting_comes_out_as_the_firms_and_passes_the_check() -> None:
    firm = format_check.firm_uses([EXAMPLE])
    assert format_check.findings("R.docx", DRAFT, firm)  # as drafted, it is held
    out = format_apply.apply(DRAFT, firm)
    assert format_check.findings("R.docx", out, firm) == []
    styles = format_check.styles_of(ElementTree.fromstring(_parts(out)["word/styles.xml"]))
    for p, para in _walk(out):
        shape = format_check.layout_of(p, styles)
        if para.role in (format_check.REQUEST_TEXT, format_check.RESPONSE_TEXT):
            assert (shape["line"], shape["after"], shape["first"], shape["jc"]) == ("480", "0", "720", "both")
        if para.role in format_check.HEADINGS:  # the base's space after is the firm's none
            assert (shape["line"], shape["after"], shape["first"], shape["jc"]) == ("480", "0", "0", "left")
        if para.role in format_check.HEADINGS:
            runs = list(p.iter(f"{W}r"))
            assert len(runs) == (2 if para.role == format_check.REQUEST_HEADING else 1)
            assert all(r.find(f"{W}rPr/{W}u").get(f"{W}val") == "single" for r in runs)
            assert runs[0].find(f"{W}rPr/{W}b") is not None  # the run's own bold is kept
            # Word's order inside the properties: the style first, then spacing; underline after bold.
            tags = [c.tag for c in p.find(f"{W}pPr")]
            assert tags.index(f"{W}pStyle") < tags.index(f"{W}spacing")
            assert [c.tag for c in runs[0].find(f"{W}rPr")] == [f"{W}b", f"{W}u"]


def test_every_word_is_the_same_in_the_same_order() -> None:
    out = format_apply.apply(DRAFT, format_check.firm_uses([EXAMPLE]))
    assert out != DRAFT and _texts(out) == _texts(DRAFT)


def test_a_role_the_examples_split_on_is_left_as_drafted_and_holds_the_job(tmp_path: Path) -> None:
    firm = format_check.firm_uses([EXAMPLE, SPLIT])
    assert (format_check.REQUEST_TEXT, format_check.SPACING) in firm.unsettled
    out = format_apply.apply(DRAFT, firm)
    before, after = _walk(DRAFT), _walk(out)
    assert [para.role for _p, para in before] == [para.role for _p, para in after]
    for (p0, para), (p1, _same) in zip(before, after, strict=True):
        same = ElementTree.tostring(p0) == ElementTree.tostring(p1)
        if para.role == format_check.REQUEST_TEXT:
            assert same  # single spaced as drafted, against the firm's split
        elif para.role != format_check.BODY:
            assert not same, para.role  # every settled role is written
    # and the job is held for SMD before any paid run, the role named
    ctx = fc._Library(runs={}, tmp=tmp_path)
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "a.docx").write_bytes(EXAMPLE)
    (tmp_path / "examples" / "b.docx").write_bytes(SPLIT)
    held = fc._job().run_step("library", ctx)
    assert isinstance(held, job.NeedHelp) and held.stop_code == format_check.UNSETTLED
    assert "request text" in held.tried


def test_every_other_part_is_byte_identical_and_the_roots_declarations_are_kept() -> None:
    before = _parts(DRAFT)
    after = _parts(format_apply.apply(DRAFT, format_check.firm_uses([EXAMPLE])))
    assert list(after) == list(before) and after["word/document.xml"] != before["word/document.xml"]
    assert {k: v for k, v in after.items() if k != "word/document.xml"} == {
        k: v for k, v in before.items() if k != "word/document.xml"
    }
    doc = after["word/document.xml"]
    assert doc.startswith(b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
    assert b'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"' in doc  # declared, never used
    # the caption's table and the closing are never touched
    old, new = (ElementTree.fromstring(x["word/document.xml"]) for x in (before, after))
    assert ElementTree.tostring(old.find(f".//{W}tbl")) == ElementTree.tostring(new.find(f".//{W}tbl"))
    assert ElementTree.tostring(old.findall(f".//{W}p")[-1]) == ElementTree.tostring(new.findall(f".//{W}p")[-1])


def test_a_file_already_the_firms_or_unreadable_or_with_no_examples_is_returned_as_it_was() -> None:
    firm = format_check.firm_uses([EXAMPLE])
    assert format_apply.apply(EXAMPLE, firm) == EXAMPLE
    assert format_apply.apply(b"not a word file", firm) == b"not a word file"
    assert format_apply.apply(DRAFT, format_check.firm_uses([])) == DRAFT


def test_a_part_code_cannot_write_back_exactly_is_left_for_the_check_to_hold() -> None:
    """A prefix the standard library would rename on writing (its own are ns0, ns1, ...) is never rewritten."""
    odd = DRAFT.replace(b"", b"")
    src = zipfile.ZipFile(io.BytesIO(odd))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info.filename)
            if info.filename == "word/document.xml":
                part = part.replace(b"<w:document ", b'<w:document xmlns:ns5="urn:x" ns5:k="1" ', 1)
            z.writestr(info, part)
    assert format_apply.apply(out.getvalue(), format_check.firm_uses([EXAMPLE])) == out.getvalue()


# -- in the job: written by code after every draft run, so the check finds nothing to send back ----------


def test_the_job_writes_the_firms_formatting_after_the_draft_and_files_without_a_revision(tmp_path: Path) -> None:
    ctx = fc._ctx(tmp_path, DRAFT, DRAFT, examples=(EXAMPLE,))
    checked = fc._through(ctx)
    assert isinstance(checked, job.Done) and "redraft" not in ctx.brief_of and "holdfix" not in ctx.brief_of
    filed = next(d for d in checked.result["documents"] if d["name"] == "R.docx")
    data = ctx.kept(filed)
    assert _texts(data) == _texts(DRAFT)
    assert format_check.findings("R.docx", data, format_check.firm_uses([EXAMPLE])) == []
