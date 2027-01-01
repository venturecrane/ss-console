"""A client's file told by its bytes, and a Word file's words laid for a person: every value invented."""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pytest

from records_contract import case_words as cw

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"


def word(body: str, main: str = "word/document.xml", ns: str = W, **parts: str) -> bytes:
    """A Word file: its body, and each other part by its name (``footnotes``, ``header1``)."""
    out = io.BytesIO()
    folder = main.rpartition("/")[0]
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "_rels/.rels", f'<Relationships><Relationship Type="x/officeDocument" Target="/{main}"/></Relationships>'
        )
        z.writestr(main, f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
        for name, inner in parts.items():
            z.writestr(f"{folder}/{name}.xml", f'<w:part xmlns:w="{ns}">{inner}</w:part>')
    return out.getvalue()


def p(words: str) -> str:
    return f"<w:p><w:r><w:t>{words}</w:t></w:r></w:p>"


def zipped(**members: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in members.items():
            named = "[Content_Types].xml" if name == "_Content_Types_" else name.replace("__", "/").replace("_x", ".x")
            z.writestr(named, data)
    return out.getvalue()


def ole(*streams: str) -> bytes:
    return cw.OLE + b"\0" * 600 + b"\0\0".join(s.encode("utf-16-le") for s in streams)


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (word(p("Hi")), cw.WORD),
        (word(p("Hi"), ns=STRICT), cw.WORD),
        (word(p("Hi"), main="word/document2.xml"), cw.WORD),
        (word(p("Hi"))[:-40], cw.WORD),
        (ole("WordDocument"), cw.OLD_WORD),
        (ole("EncryptedPackage"), cw.LOCKED),
        (ole("__properties_version1.0", "WordDocument"), ""),
        (ole("PowerPoint Document"), ""),
        (zipped(xl__workbook_xml=b"<workbook/>"), ""),
        (zipped(photo=b"x")[:-20], ""),
        (b"%PDF-1.4", ""),
        (b"{\\rtf1 Hi}", ""),
        (b"PK", ""),
        (b"", ""),
    ],
    ids=lambda v: v or "other" if isinstance(v, str) else "",  # a zip holds the time it was made: no name for a test
)
def test_a_word_file_is_told_by_its_bytes(tmp_path: Path, data: bytes, kind: str) -> None:
    (tmp_path / "x").write_bytes(data)
    assert cw.kind(tmp_path / "x") == kind


def test_a_workbook_that_holds_an_old_word_file_is_a_workbook(tmp_path: Path) -> None:
    root = "Root Entry".encode("utf-16-le").ljust(80, b"\0")
    excel, word_ = bytes.fromhex("20080200"), bytes.fromhex("06090200")
    for made_by, kind in ((excel, ""), (word_, cw.OLD_WORD), (b"\0" * 4, cw.OLD_WORD)):
        (tmp_path / "x").write_bytes(
            cw.OLE + b"\0" * 504 + root + made_by + "Workbook WordDocument".encode("utf-16-le")
        )
        assert cw.kind(tmp_path / "x") == kind


def test_struck_and_hidden_words_never_read_as_live_ones() -> None:
    run = "<w:r><w:rPr>{}</w:rPr><w:t>{}</w:t></w:r>".format
    said = cw.text(
        word(
            f"<w:p>{run('<w:strike/>', '$5,')}{run('<w:b/><w:dstrike/>', '000')}{run('', '$7,500')}</w:p>"
            + f"<w:p>{run('<w:vanish/>', 'inner note')}{run('<w:strike w:val=%s0%s/>' % (chr(34), chr(34)), 'live')}</w:p>"
        )
    )
    assert said.splitlines() == ["[struck out: $5,000]$7,500", "[hidden: inner note]live"]


def test_a_table_and_its_nested_table_keep_their_rows() -> None:
    cell = "<w:tc>{}</w:tc>".format
    inner = f"<w:tbl><w:tr>{cell(p('in a'))}{cell(p('in b'))}</w:tr></w:tbl>"
    rows = (
        f"<w:tr>{cell(p('Date'))}{cell(p('Paid') + p('by check'))}</w:tr><w:tr>{cell(p('May 1'))}{cell(inner)}</w:tr>"
    )
    said = cw.text(word(p("Before") + f"<w:tbl>{rows}</w:tbl>" + p("After")))
    assert said.splitlines() == ["Before", "Date | Paid / by check", "May 1 | in a | in b", "After"]


def test_notes_headers_and_comments_are_said_once_and_by_what_they_are() -> None:
    ref = '<w:p><w:r><w:t>Paid</w:t><w:{0}Reference w:id="{1}"/></w:r></w:p>'.format
    said = cw.text(
        word(
            ref("footnote", 7) + ref("footnote", 3) + ref("comment", 0),
            footnotes=f'<w:footnote w:id="3">{p("Second note")}</w:footnote><w:footnote w:id="7">{p("First note")}</w:footnote>',
            header1=p("Draft"),
            header2=p("Draft"),
            comments=f'<w:comment w:id="0" w:author="Robin">{p("Check this")}</w:comment>',
        )
    )
    assert said.splitlines()[:3] == ["Paid[footnote 1]", "Paid[footnote 2]", "Paid[comment 1]"]
    assert "[footnote 1] First note" in said and "[footnote 2] Second note" in said
    assert said.count("Draft") == 1 and "[comment 1, by Robin] Check this" in said


def test_a_break_a_highlighted_blank_and_an_insertion_are_kept_and_what_was_struck_is_not() -> None:
    said = cw.text(
        word(
            "<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr><w:r><w:t>One</w:t><w:tab/><w:t>two</w:t><w:br/><w:t>three</w:t></w:r></w:p>"
            '<w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>[DATE]</w:t></w:r></w:p>'
            "<w:p><w:ins><w:r><w:t>added</w:t></w:r></w:ins><w:del><w:r><w:delText>struck</w:delText></w:r></w:del></w:p>"
        )
    )
    assert said.splitlines() == ["One\ttwo", "three", "[DATE]", "added"]


def test_a_text_box_is_said_once_and_a_picture_is_pointed_to() -> None:
    box = f"<w:txbxContent>{p('Boxed')}</w:txbxContent>"
    both = f'<mc:AlternateContent xmlns:mc="m"><mc:Choice><w:drawing>{box}</w:drawing></mc:Choice><mc:Fallback><w:pict>{box}</w:pict></mc:Fallback></mc:AlternateContent>'
    said = cw.text(word(f"<w:p><w:r>{both}</w:r></w:p><w:p><w:r><w:t>See </w:t><w:drawing/></w:r></w:p>"))
    assert said.count("Boxed") == 1 and "See [a picture or drawing]" in said


def test_a_file_of_pictures_alone_has_no_words() -> None:
    assert cw.text(word("<w:p><w:r><w:drawing/></w:r></w:p>")) == ""


@pytest.mark.parametrize(
    "body",
    [
        "<w:p/>" * 4_000_000,
        '<w:p w:a="" w:b="" w:c=""/>' * 900_000,
        p("word " * 8_000_000),
        "<w:sdt>" * 5000 + "</w:sdt>" * 5000,
    ],
    ids=["many tags", "many attributes", "much text", "deep"],
)
def test_a_small_file_that_unpacks_to_far_too_much_is_refused_and_soon(body: str) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}">{body}</w:document>')
    assert len(out.getvalue()) < 200_000
    began = time.process_time()
    with pytest.raises(cw.Unreadable, match="far more"):
        cw.text(out.getvalue())
    assert time.process_time() - began < 10


def test_a_damaged_body_is_unreadable_and_a_docx_is_known_under_any_name(tmp_path: Path) -> None:
    with pytest.raises(cw.Unreadable, match="damaged"):
        cw.text(word("<w:p>"))
    for kind, docx in (("document", True), ("template", False)):
        part = f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}.main+xml"
        (tmp_path / "Letter.doc").write_bytes(zipped(word__document_xml=b"<x/>", _Content_Types_=part.encode()))
        assert cw.is_docx(tmp_path / "Letter.doc") is docx
    (tmp_path / "Notes.docx").write_bytes(b"notes")
    assert not cw.is_docx(tmp_path / "Notes.docx")
