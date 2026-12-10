"""Every paragraph's own formatting is one the firm writes for that kind of paragraph (format_signature.py).

WHY (2026-12-10). The $0 proof on the firm's propounded sets: eight drafted sets were delivered, yet every
one failed a per-paragraph test (each paragraph's pPr and rPr combination must occur in the firm's example)
that the firm's own hand-corrected sets pass. The offenders sat mostly in the closing block, where the
spacing-and-underline check stops reading, and the format writer had added a direct underline where the
firm's comes from its heading style. The set below is invented and reproduces each offender by its codes.
"""

from __future__ import annotations

import io
import re
import zipfile

# The test parses only Word files it built itself from invented parts; the code under test reads drafts
# through format_check.part(), which refuses DOCTYPE and ENTITY declarations.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_apply, format_check, format_signature
from packs.law_ca.tests.test_format_check import _docx

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: The firm's heading style underlines; its paragraphs set nothing of their own but the style.
STYLES = (
    '<w:style w:type="paragraph" w:styleId="ReqHead"><w:name w:val="Request Heading"/>'
    '<w:pPr><w:keepNext/><w:spacing w:line="480" w:lineRule="auto"/></w:pPr><w:rPr><w:u w:val="single"/></w:rPr>'
    "</w:style>"
)
NONE = ""
HEAD = '<w:pPr><w:pStyle w:val="ReqHead"/></w:pPr>'
BODY = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/></w:pPr>'
CAPTION = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'
BARE = "<w:rPr/>"


def run(text: str, r_pr: str = NONE) -> str:
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def para(*runs: str, p_pr: str = NONE) -> str:
    return f"<w:p>{p_pr}{''.join(runs)}</w:p>"


def _set(n: int, **odd: str) -> bytes:
    """A propounded set: caption lines, title, requests, the closing block. ``odd`` replaces a place's own
    formatting with what the drafts carried."""
    g = odd.get
    body = para(run("Lee Park, Esq. (SBN 000001)"), p_pr=g("caption", CAPTION))
    body += para(run("Park Law, 1 Main Street, Phoenix"), p_pr=g("caption", CAPTION))
    body += para(p_pr=g("blank", NONE))
    body += para(run("PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE"), p_pr=g("title", NONE))
    for i in range(1, n + 1):
        body += para(
            run("SPECIAL INTERROGATORY ", g("head_run", NONE)),
            run(f"NO. {i}:", g("head_run", NONE)),
            p_pr=g("head", HEAD),
        )
        body += para(run(f"State every fact about item {i} of the incident."), p_pr=BODY)
    body += para(run("DATED: December 1, 2026"), p_pr=g("closing", NONE))
    body += para(p_pr=g("blank", NONE))
    body += para(run("By: "), run("Lee Park", g("signed", NONE)), p_pr=g("closing", NONE))
    body += para(run("Attorneys for Plaintiff "), run("in pro per", g("italic", NONE)), p_pr=g("closing", NONE))
    body += para(run("PARK LAW", g("caps_run", NONE)), p_pr=g("caps", NONE))
    return _docx(body, STYLES)


EXAMPLE = _set(3)
#: A hand-corrected set of the firm's own: other requests, every paragraph formatted as the firm writes it.
CHRIS = _set(5)
#: What the drafts carried, by the proof's codes.
EXACT = '<w:spacing w:line="480" w:lineRule="exact"/>'
DRAFT = _set(
    5,
    caption="<w:pPr/>",  # the caption lines' spacing missing
    blank=f'<w:pPr>{EXACT}<w:rPr><w:sz w:val="22"/></w:rPr></w:pPr>',
    head_run='<w:rPr><w:b/><w:u w:val="single"/></w:rPr>',  # direct where the firm's comes from its style
    head="<w:pPr/>",
    closing=f'<w:pPr><w:keepNext/>{EXACT}<w:ind w:left="4320"/><w:jc w:val="both"/></w:pPr>',
    signed='<w:rPr><w:highlight w:val="yellow"/><w:sz w:val="22"/></w:rPr>',
    italic="<w:rPr><w:i/></w:rPr>",
    caps=f'<w:pPr><w:keepNext/>{EXACT}<w:ind w:left="4680"/><w:jc w:val="center"/></w:pPr>',
    caps_run='<w:rPr><w:highlight w:val="yellow"/></w:rPr>',
)


def _texts(data: bytes) -> list[str]:
    doc = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")
    return [t.text or "" for t in ElementTree.fromstring(doc).iter(f"{W}t")]


def _offenders(data: bytes) -> dict[str, list[str]]:
    read = format_signature.walk(data)
    assert read is not None
    return format_signature.offenders(read[2], format_signature.shapes([EXAMPLE]))


def test_the_drafts_offenders_each_fail_the_signature_check() -> None:
    off = _offenders(DRAFT)
    assert set(off) == {
        format_check.BODY,  # the caption lines
        format_check.BLANK,
        format_check.REQUEST_HEADING,
        "closing text",
        "closing blank paragraphs",
        "closing headings in capitals",
    }
    found = format_signature.findings("SROG.docx", DRAFT, format_signature.shapes([EXAMPLE]))
    assert found and {f["code"] for f in found} == {format_check.CODE}
    assert chr(0x2014) not in " ".join(f["say"] for f in found)


def test_code_writes_every_paragraph_as_the_firm_does_and_both_checks_pass() -> None:
    out = format_apply.written(DRAFT, [EXAMPLE])
    assert _offenders(out) == {}
    assert format_check.findings("SROG.docx", out, format_check.firm_uses([EXAMPLE])) == []
    doc = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml")
    for banned in (b"highlight", b"keepNext", b"w:jc", b"4320", b"4680", b"w:sz", b"exact"):
        assert banned not in doc, banned
    assert not re.search(rb"<w:(i|b|u)[ />]", doc)  # no italics, no bold, and the heading underline left to its style


def test_every_word_is_the_same_in_the_same_order() -> None:
    out = format_apply.written(DRAFT, [EXAMPLE])
    assert out != DRAFT and _texts(out) == _texts(DRAFT)


def test_a_set_of_the_firms_own_passes_both_checks_and_comes_out_unchanged() -> None:
    assert _offenders(CHRIS) == {}
    assert format_check.findings("SROG.docx", CHRIS, format_check.firm_uses([EXAMPLE])) == []
    assert format_apply.written(CHRIS, [EXAMPLE]) == CHRIS


def test_no_example_or_an_unreadable_draft_finds_nothing() -> None:
    assert format_signature.findings("X.docx", b"not a word file", format_signature.shapes([EXAMPLE])) == []
    assert format_signature.document_findings([{"name": "X.docx"}], lambda _d: DRAFT, []) == []
