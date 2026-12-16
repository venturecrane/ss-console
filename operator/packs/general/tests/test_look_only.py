"""A look-only revision may change any part of the look and nothing a reader is told (handover/conform.py, kept.py).
One invented letter holding one of everything; each test changes one thing about it."""

from __future__ import annotations

import io
import zipfile

import pytest

from packs.general.handover import conform

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS = f'xmlns:w="{W}" xmlns:r="{REL}" xmlns:a="{A}"'
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _run(text: str, look: str = "") -> str:
    return f'<w:r><w:rPr>{look}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'


def _p(*runs: str, look: str = "") -> str:
    return f"<w:p><w:pPr>{look}</w:pPr>{''.join(runs)}</w:p>"


def _picture(rid: str) -> str:
    return f'<w:r><w:drawing><a:blip r:embed="{rid}"/></w:drawing></w:r>'


ITEM = '<w:pStyle w:val="Item"/>'
TABLE = (
    '<w:tbl><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4"/></w:tblBorders></w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/></w:tblGrid><w:tr>'
    '<w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>Lamps lit</w:t></w:r></w:p></w:tc>'
    '<w:tc><w:tcPr><w:tcW w:w="4000" w:type="dxa"/></w:tcPr><w:p><w:r><w:t>14</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
)
FIELD = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> REF wall </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>the wall</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
)
BODY = (
    _p(_run("The lantern keeper"), _run(" wrote twice."), '<w:r><w:footnoteReference w:id="2"/></w:r>')
    + _p('<w:hyperlink r:id="rLink">' + _run("the ledger") + "</w:hyperlink>", _run(" names "), FIELD)
    + _p(_picture("rPic"), '<w:bookmarkStart w:id="1" w:name="wall"/>', _run("A picture of it."))
    + _p(_run("First ground"), look='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>')
    + _p(_run("Second ground"), look='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>')
    + _p(_run("An item by its style"), look=ITEM)
    + TABLE
    + _p(
        '<w:commentRangeStart w:id="5"/>', _run("Signed"), '<w:commentRangeEnd w:id="5"/>',
        '<w:r><w:commentReference w:id="5"/></w:r>',
        '<w:ins w:id="7" w:author="Orla Fenwick" w:date="2031-03-03T00:00:00Z">' + _run(" gladly") + "</w:ins>",
        '<w:del w:id="8" w:author="Orla Fenwick" w:date="2031-03-03T00:00:00Z"><w:r><w:delText> sadly</w:delText></w:r></w:del>',
    )
)  # fmt: skip
SECT = (
    '<w:sectPr><w:headerReference w:type="default" r:id="rHead"/><w:footerReference w:type="default" r:id="rFoot"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
)


def _level(text: str, start: int = 1, style: str = "") -> str:
    named = f'<w:pStyle w:val="{style}"/>' if style else ""
    return (
        f'<w:lvl w:ilvl="0"><w:start w:val="{start}"/><w:numFmt w:val="decimal"/>{named}<w:lvlText w:val="{text}"/>'
        '<w:pPr><w:ind w:left="720"/></w:pPr></w:lvl>'
    )


def _rel(rid: str, kind: str, target: str, outside: str = "") -> str:
    return f'<Relationship Id="{rid}" Type="{REL}/{kind}" Target="{target}"{outside}/>'


def _rels(*said: str) -> str:
    return f'<Relationships xmlns="{RELS}">{"".join(said)}</Relationships>'


PARTS = {
    "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="xml" ContentType="application/xml"/></Types>',
    "_rels/.rels": _rels(_rel("rId1", "officeDocument", "word/document.xml")),
    "word/document.xml": f"<w:document {NS}><w:body>{BODY}{SECT}</w:body></w:document>",
    "word/_rels/document.xml.rels": _rels(
        _rel("rLink", "hyperlink", "https://ledger.example/one", ' TargetMode="External"'),
        _rel("rPic", "image", "media/wall.png"), _rel("rHead", "header", "header1.xml"),
        _rel("rFoot", "footer", "footer1.xml"),
    ),
    "word/header1.xml": f"<w:hdr {NS}>{_p(_picture('rLogo'), _run('Fenwick and Reeve'))}</w:hdr>",
    "word/_rels/header1.xml.rels": _rels(_rel("rLogo", "image", "media/logo.png")),
    "word/footer1.xml": f"<w:ftr {NS}>{_p(_run('Harbor Road'))}</w:ftr>",
    "word/footnotes.xml": f'<w:footnotes {NS}><w:footnote w:id="2">{_p(_run("Kept at the gate."))}</w:footnote></w:footnotes>',
    "word/comments.xml": f'<w:comments {NS}><w:comment w:id="5" w:author="Tamsin Reeve">{_p(_run("Check this."))}'
    "</w:comment></w:comments>",
    "word/numbering.xml": f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0">{_level("%1.")}</w:abstractNum>'
    f'<w:abstractNum w:abstractNumId="1">{_level("(%1)", style="Item")}</w:abstractNum>'
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>',
    "word/styles.xml": f'<w:styles {NS}><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:rPr><w:sz w:val="24"/></w:rPr>'
    '</w:style><w:style w:type="paragraph" w:styleId="Item"><w:pPr><w:numPr><w:numId w:val="2"/></w:numPr></w:pPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Nowhere"><w:rPr><w:sz w:val="40"/></w:rPr></w:style></w:styles>',
    "word/settings.xml": f'<w:settings {NS}><w:zoom w:percent="100"/></w:settings>',
    "word/media/wall.png": "the wall, drawn",
    "word/media/logo.png": "a lantern, drawn",
    "customXml/item1.xml": "<kept>as it was</kept>",
}  # fmt: skip


def _file(parts: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


LIVE = _file(PARTS)
DOC, HEAD, RELS_OF = "word/document.xml", "word/header1.xml", "word/_rels/document.xml.rels"


def _with(*changes: tuple[str, str, str]) -> bytes:
    """The letter with each (part, what it says, what it says now) made, every place of it."""
    parts = dict(PARTS)
    for name, was, now in changes:
        assert was in parts[name], (name, was)
        parts[name] = parts[name].replace(was, now)
    return _file(parts)


def _refusal(new: bytes) -> str | None:
    try:
        conform.prove_conform(LIVE, new, lambda _d: [])
    except conform.Unconformed as exc:
        return exc.code
    return None


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param([(DOC, 'w:left="1440"', 'w:left="1080"')], id="narrower margins"),
        pytest.param([(DOC, 'w:val="single" w:sz="4"', 'w:val="double" w:sz="8"')], id="table borders"),
        pytest.param([(DOC, 'w:w="4000"', 'w:w="3000"')], id="column widths"),
        pytest.param([("word/styles.xml", '<w:sz w:val="24"/>', '<w:sz w:val="22"/>')], id="the style sheet"),
        pytest.param([(HEAD, "<w:rPr></w:rPr>", "<w:rPr><w:b/></w:rPr>")], id="a header's styling"),
        pytest.param([("word/footer1.xml", "<w:pPr></w:pPr>", '<w:pPr><w:jc w:val="center"/></w:pPr>')], id="a footer's"),
        pytest.param([("word/footnotes.xml", "<w:rPr></w:rPr>", '<w:rPr><w:sz w:val="16"/></w:rPr>')], id="a footnote's"),
        pytest.param([("word/numbering.xml", 'w:left="720"', 'w:left="360"')], id="a list's indent"),
        pytest.param([(DOC, _run("The lantern keeper"), _run("The ") + _run("lantern", "<w:b/>") + _run(" keeper"))],
                     id="unseen: one word of a run made bold"),
        pytest.param([(DOC, TABLE, _p() + TABLE)], id="unseen: a blank line for space"),
        pytest.param([(DOC, TABLE, f"<w:p><w:pPr>{SECT}</w:pPr></w:p>" + TABLE)], id="unseen: a section break for the layout"),
    ],
)  # fmt: skip
def test_any_part_of_the_look_may_change(changes: list[tuple[str, str, str]]) -> None:
    """FALSIFIER: name the formatting that may change and each kind nobody named is refused every time."""
    assert _refusal(_with(*changes)) is None


SEEN = (DOC, 'w:left="1440"', 'w:left="1080"')  # each refusal below stands beside a change of look that is fine


@pytest.mark.parametrize(
    ("change", "code"),
    [
        pytest.param(("word/media/wall.png", "wall", "gate"), "image_changed", id="a swapped picture"),
        pytest.param((RELS_OF, "media/wall.png", "media/logo.png"), "image_changed", id="a picture pointed elsewhere"),
        pytest.param(("word/media/logo.png", "lantern", "bell"), "image_changed", id="unseen: the header's logo"),
        pytest.param((RELS_OF, "ledger.example/one", "ledger.example/two"), "link_changed", id="a link's target"),
        pytest.param(("word/footnotes.xml", "Kept at the gate", "Kept at the wall"), "words_moved", id="a footnote's word"),
        pytest.param((HEAD, "Fenwick and Reeve", "Reeve and Fenwick"), "words_moved", id="a header's words"),
        pytest.param((DOC, ">Lamps lit<", ">Lamps out<"), "words_moved", id="a table's word"),
        pytest.param((DOC, " REF wall ", " REF gate "), "words_moved", id="a field's instruction"),
        pytest.param(("word/numbering.xml", '<w:start w:val="1"/>', '<w:start w:val="3"/>'), "words_moved", id="a list renumbered"),
        pytest.param(("word/numbering.xml", 'w:val="(%1)"', 'w:val="%1)"'), "words_moved", id="unseen: a list a style numbers"),
        pytest.param(("word/styles.xml", '<w:numPr><w:numId w:val="2"/></w:numPr>', ""), "words_moved",
                     id="unseen: a style that stops numbering"),
        pytest.param((DOC, '<w:ilvl w:val="0"/><w:numId w:val="1"/>', '<w:ilvl w:val="0"/><w:numId w:val="0"/>'), "words_moved",
                     id="a list taken away"),
        pytest.param((DOC, "<w:delText> sadly</w:delText>", "<w:delText></w:delText>"), "tracked_or_comment_changed",
                     id="a tracked deletion's words"),
        pytest.param((DOC, '<w:commentReference w:id="5"/>', ""), "tracked_or_comment_changed", id="a comment taken away"),
        pytest.param(("word/comments.xml", "Check this.", "Fine."), "tracked_or_comment_changed", id="a comment's words"),
        pytest.param((DOC, _run("Second ground"), _run("Second ground", "<w:vanish/>")), "words_moved",
                     id="unseen: a word made hidden"),
        pytest.param(("word/styles.xml", '<w:rPr><w:sz w:val="24"/></w:rPr>', "<w:rPr><w:vanish/></w:rPr>"), "words_moved",
                     id="unseen: every word hidden by its style"),
        pytest.param((DOC, "<w:pgMar", "<w:titlePg/><w:pgMar"), "words_moved", id="unseen: a first page with no header"),
        pytest.param(("customXml/item1.xml", "as it was", "another way"), "part_changed", id="unseen: data behind the page"),
    ],
)  # fmt: skip
def test_nothing_a_reader_is_told_may_change_beside_the_look(change: tuple[str, str, str], code: str) -> None:
    assert _refusal(_with(SEEN, change)) == code


def test_an_accepted_or_an_added_tracked_change_is_refused() -> None:
    parts = dict(PARTS)
    start, end = parts[DOC].index("<w:ins "), parts[DOC].index("</w:ins>")
    inside = parts[DOC][parts[DOC].index(">", start) + 1 : end]
    parts[DOC] = parts[DOC][:start] + inside + parts[DOC][end + len("</w:ins>") :]
    assert _refusal(_file(parts)) == "tracked_or_comment_changed"
    mark = '<w:pPrChange w:id="9" w:author="Someone" w:date="2031-04-01T00:00:00Z"><w:pPr/></w:pPrChange>'
    assert _refusal(_with((DOC, ITEM, ITEM + mark))) == "tracked_or_comment_changed"


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param([], id="the live file"),
        pytest.param([("word/styles.xml", '<w:sz w:val="40"/>', '<w:sz w:val="50"/>')], id="a style nothing uses"),
        pytest.param([("word/settings.xml", 'w:percent="100"', 'w:percent="80"')], id="the zoom"),
        pytest.param([(DOC, _run("The lantern keeper"), _run("The lantern") + _run(" keeper"))], id="a run split"),
    ],
)
def test_a_file_in_which_a_reader_sees_no_change_is_refused(changes: list[tuple[str, str, str]]) -> None:
    assert _refusal(_with(*changes)) == "nothing_restyled"
