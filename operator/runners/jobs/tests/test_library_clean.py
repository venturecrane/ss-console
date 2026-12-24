"""A file accepted into the firm's Document Library keeps no hidden data from the matter it came from.

``firmbase.adopt.library_clean`` is the one clean every library write path runs (bases, marked forms, prototypes
references, examples, a firm's own save of its library file), and it is the filing check's own reset
(``records_contract.borrowed``): one definition of hidden data, read the same at acceptance and at filing. Every
Word file here is built in the test, with invented words; none is a firm's or a matter's.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile

import docx
import pytest
from lxml import etree
from records_contract import borrowed

from jobs.firmbase import library_clean, library_hidden
from jobs.library_setup import stock

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
DATE = 'w:date="2020-03-04T05:06:07Z"'
NS = f'xmlns:w="{W_NS}" xmlns:r="{R_NS}"'
#: Invented words standing for what another matter's file would carry.
HIDDEN = "Quillon Varrow 4417"
STRUCK, KEPT, MOVED_FROM, MOVED_TO = "struck words", "kept words", "moved away", "moved here"


def _base(header: str = "Header line", footer: str = "Footer line") -> bytes:
    d = docx.Document()
    d.add_paragraph("Opening paragraph of the paper.")
    d.add_paragraph("Second paragraph.", style="List Number")
    s = d.sections[0]
    s.header.paragraphs[0].text = header
    s.footer.paragraphs[0].text = footer
    d.core_properties.title, d.core_properties.author = HIDDEN, "Ivy Author"
    d.core_properties.comments, d.core_properties.keywords = HIDDEN, HIDDEN
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _parts(blob: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return {n: z.read(n) for n in z.namelist()}


def _pack(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in parts.items():
            out.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _before_sect(xml: bytes, add: bytes) -> bytes:
    at = xml.rfind(b"<w:sectPr")
    return xml[:at] + add + xml[at:]


def _add_rel(parts: dict[str, bytes], rels: str, rid: str, kind: str, target: str) -> None:
    rel = f'<Relationship Id="{rid}" Type="{R_NS}/{kind}" Target="{target}"/>'.encode()
    parts[rels] = parts[rels].replace(b"</Relationships>", rel + b"</Relationships>")


def _add_type(parts: dict[str, bytes], name: str, ctype: str) -> None:
    entry = f'<Override PartName="/{name}" ContentType="{ctype}"/>'.encode()
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(b"</Types>", entry + b"</Types>")


def _part_of(name: str, root: str, body: str) -> bytes:
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{root} {NS}>{body}</w:{root}>'.encode()


def _comments(parts: dict[str, bytes], prefix: str = "word/") -> None:
    """Comments with their extended, ids and people parts, each related and typed as Word writes them."""
    body = f'<w:comment w:id="0" w:author="Ivy Author" w:initials="IA" {DATE}><w:p><w:r><w:t>{HIDDEN}</w:t></w:r></w:p></w:comment>'
    parts[f"{prefix}comments.xml"] = _part_of("comments", "comments", body)
    w15 = "http://schemas.microsoft.com/office/word/2012/wordml"
    parts[f"{prefix}commentsExtended.xml"] = (
        f'<?xml version="1.0"?><w15:commentsEx xmlns:w15="{w15}"><w15:commentEx w15:paraId="0A0B0C0D" '
        'w15:done="0"/></w15:commentsEx>'
    ).encode()
    w16 = "http://schemas.microsoft.com/office/word/2016/wordml/cid"
    parts[f"{prefix}commentsIds.xml"] = (
        f'<?xml version="1.0"?><w16cid:commentsIds xmlns:w16cid="{w16}"><w16cid:commentId '
        'w16cid:paraId="0A0B0C0D" w16cid:durableId="1A2B3C4D"/></w16cid:commentsIds>'
    ).encode()
    parts[f"{prefix}people.xml"] = (
        f'<?xml version="1.0"?><w15:people xmlns:w15="{w15}"><w15:person w15:author="Ivy Author">'
        f'<w15:presenceInfo w15:providerId="None" w15:userId="{HIDDEN}"/></w15:person></w15:people>'
    ).encode()
    rels = f"{prefix}_rels/document.xml.rels"
    for rid, kind, name, ctype in (
        ("rIdC1", "comments", "comments.xml", "wordprocessingml.comments+xml"),
        ("rIdC2", "commentsExtended", "commentsExtended.xml", "wordprocessingml.commentsExtended+xml"),
        ("rIdC3", "commentsIds", "commentsIds.xml", "wordprocessingml.commentsIds+xml"),
        ("rIdC4", "people", "people.xml", "wordprocessingml.people+xml"),
    ):
        _add_rel(parts, rels, rid, kind, name)
        _add_type(parts, prefix + name, f"application/vnd.openxmlformats-officedocument.{ctype}")


def dirty(variant: str = "body") -> bytes:
    """A Word file carrying every kind of hidden data a library file must not keep, in the body (``body``) or
    only outside it (``header``: in a header and a footer; ``notes``: in a footnote)."""
    parts = _parts(_base())
    tracked = (
        f'<w:p><w:ins w:id="11" w:author="Ivy Author" {DATE}><w:r><w:t>{KEPT}</w:t></w:r></w:ins>'
        f'<w:del w:id="12" w:author="Ivy Author" {DATE}><w:r><w:delText>{STRUCK}</w:delText></w:r></w:del></w:p>'
    ).encode()
    marks = (
        b'<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>Commented text.</w:t></w:r><w:commentRangeEnd w:id="0"/>'
        b'<w:r><w:commentReference w:id="0"/></w:r></w:p>'
    )
    if variant == "body":
        moved = (
            f'<w:p><w:moveFrom w:id="13" w:author="Ivy Author" {DATE}><w:r><w:t>{MOVED_FROM}</w:t></w:r></w:moveFrom></w:p>'
            f'<w:p><w:moveTo w:id="14" w:author="Ivy Author" {DATE}><w:r><w:t>{MOVED_TO}</w:t></w:r></w:moveTo></w:p>'
            f'<w:p><w:r><w:rPr><w:b/><w:rPrChange w:id="15" w:author="Ivy Author" {DATE}><w:rPr/></w:rPrChange>'
            "</w:rPr><w:t>Bold now.</w:t></w:r></w:p>"
        ).encode()
        parts["word/document.xml"] = _before_sect(parts["word/document.xml"], tracked + moved + marks)
    elif variant == "header":
        for name in [n for n in parts if re.fullmatch(r"word/header\d*\.xml", n)]:
            parts[name] = parts[name].replace(b"</w:hdr>", tracked + b"</w:hdr>")
        for name in [n for n in parts if re.fullmatch(r"word/footer\d*\.xml", n)]:
            parts[name] = parts[name].replace(b"</w:ftr>", marks + b"</w:ftr>")
    elif variant == "notes":
        notes = (
            '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
            f'<w:footnote w:id="1">{tracked.decode()}</w:footnote>'
        )
        parts["word/footnotes.xml"] = _part_of("footnotes", "footnotes", notes)
        _add_rel(parts, "word/_rels/document.xml.rels", "rIdF1", "footnotes", "footnotes.xml")
        _add_type(parts, "word/footnotes.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml")  # fmt: skip
        ref = b'<w:p><w:r><w:t>Noted.</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
        parts["word/document.xml"] = _before_sect(parts["word/document.xml"], ref + marks)
    elif variant == "glossary":
        gloss = f"<w:docParts><w:docPart><w:docPartBody>{tracked.decode()}</w:docPartBody></w:docPart></w:docParts>"
        parts["word/glossary/document.xml"] = _part_of("glossary", "glossaryDocument", gloss)
        _add_rel(parts, "word/_rels/document.xml.rels", "rIdG1", "glossaryDocument", "glossary/document.xml")
        _add_type(parts, "word/glossary/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.glossary+xml")  # fmt: skip
    _comments(parts)
    vars_ = f'<w:docVars><w:docVar w:name="Q1" w:val="{HIDDEN}"/></w:docVars>'.encode()
    parts["word/settings.xml"] = parts["word/settings.xml"].replace(b"</w:settings>", vars_ + b"</w:settings>")
    parts["customXml/item1.xml"] = f"<matter><id>{HIDDEN}</id></matter>".encode()
    parts["customXml/itemProps1.xml"] = (
        '<?xml version="1.0"?><ds:datastoreItem ds:itemID="{11111111-2222-3333-4444-555555555555}" '
        'xmlns:ds="http://schemas.openxmlformats.org/officeDocument/2006/customXml"/>'
    ).encode()
    parts["customXml/_rels/item1.xml.rels"] = (
        f'<?xml version="1.0"?><Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" '
        f'Type="{R_NS}/customXmlProps" Target="itemProps1.xml"/></Relationships>'
    ).encode()
    _add_rel(parts, "word/_rels/document.xml.rels", "rIdX1", "customXml", "../customXml/item1.xml")
    _add_type(parts, "customXml/itemProps1.xml", "application/vnd.openxmlformats-officedocument.customXmlProperties+xml")  # fmt: skip
    ops = "http://schemas.openxmlformats.org/officeDocument/2006"
    parts["docProps/custom.xml"] = (
        f'<?xml version="1.0"?><Properties xmlns="{ops}/custom-properties" xmlns:vt="{ops}/docPropsVTypes">'
        f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="MatterRef">'
        f"<vt:lpwstr>{HIDDEN}</vt:lpwstr></property></Properties>"
    ).encode()
    _add_rel(parts, "_rels/.rels", "rIdP9", "custom-properties", "docProps/custom.xml")
    _add_type(parts, "docProps/custom.xml", "application/vnd.openxmlformats-officedocument.custom-properties+xml")
    return _pack(parts)


def _texts(blob: bytes, pattern: str = r"word/(document|header\d*|footer\d*|footnotes)\.xml") -> list[str]:
    """Every run of visible text in the story parts, in order."""
    out: list[str] = []
    for name, data in sorted(_parts(blob).items()):
        if re.fullmatch(pattern, name):
            out += [t.text or "" for t in etree.fromstring(data).iter(f"{W}t")]
    return out


def _words(blob: bytes) -> bytes:
    """Every part's bytes, as one, to look for a word anywhere in the package."""
    return b"".join(_parts(blob).values())


@pytest.mark.parametrize("variant", ["body", "header", "notes"])
def test_every_kind_of_hidden_data_goes_and_the_visible_words_stay(variant: str) -> None:
    src = dirty(variant)
    assert library_hidden(src), "the built file carries hidden data"
    made = library_clean(src)
    assert library_hidden(made) == []
    assert HIDDEN.encode() not in _words(made) and b"Ivy Author" not in _words(made)
    parts, before = _parts(made), _parts(src)
    assert not [n for n in parts if n.startswith("customXml/") or "comments" in n or n.endswith("people.xml")]
    assert "docProps/custom.xml" not in parts
    assert b"docVar" not in parts["word/settings.xml"]
    for rels in (n for n in parts if n.endswith(".rels")):  # no relationship names a part that went
        assert not re.search(rb"customXml|comments|people|custom-properties", parts[rels]), rels
    assert not re.search(rb"customXml|comments|people|custom\.xml", parts["[Content_Types].xml"])
    # The look stays byte for byte: styles, numbering, the page setup.
    for name in ("word/styles.xml", "word/numbering.xml"):
        assert parts[name] == before[name]
    sect = re.compile(rb"<w:sectPr\b.*?</w:sectPr>", re.S)
    assert sect.findall(parts["word/document.xml"]) == sect.findall(before["word/document.xml"])
    # The words a reader sees stay; a tracked insertion's words are kept, a deletion's and a move's source go.
    seen = _texts(made)
    assert seen == [t for t in _texts(src) if t != MOVED_FROM]
    assert KEPT in seen and STRUCK.encode() not in _words(made) and MOVED_FROM not in seen


def test_a_tracked_insertion_is_kept_and_a_deletion_is_gone() -> None:
    made = _parts(library_clean(dirty()))["word/document.xml"]
    assert KEPT.encode() in made and MOVED_TO.encode() in made
    assert STRUCK.encode() not in made and MOVED_FROM.encode() not in made
    assert not re.search(rb"<w:(ins|del|moveFrom|moveTo|rPrChange|commentRange\w*|commentReference)\b", made)


def test_a_second_clean_changes_nothing_and_the_clean_is_deterministic() -> None:
    src = dirty()
    once = library_clean(src)
    assert library_clean(once) == once  # a file holding none comes back byte for byte
    assert hashlib.sha256(library_clean(src)).hexdigest() == hashlib.sha256(once).hexdigest()
    plain = library_clean(_base())
    assert library_clean(plain) == plain


def test_a_file_the_clean_passes_is_never_refused_at_filing_for_hidden_data() -> None:
    """The cross-check that fails if acceptance and filing ever read hidden data two ways."""
    for variant in ("body", "header", "notes"):
        made = library_clean(dirty(variant))
        found = borrowed.findings(made, matter="00000000-0000-4000-8000-000000000001")
        assert [f for f in found if f["code"] == borrowed.LEFT] == [], variant
        assert borrowed.left(made, own_file=False) == []
        assert borrowed.notes(made, matter="00000000-0000-4000-8000-000000000001") == []


def test_hidden_data_in_the_glossary_goes_too() -> None:
    """A variation the clean was not built from: the saved Quick Parts (the glossary part) are a document of
    their own and can hold a tracked deletion of another matter's words."""
    made = library_clean(dirty("glossary"))
    assert STRUCK.encode() not in _words(made)
    assert library_hidden(made) == []


def test_a_stocked_example_is_kept_whole_without_hidden_data() -> None:
    src = dirty()
    made, answer = stock.example_made("memo", src, None, ours=False)
    assert made is not None and answer["status"] == "made"
    assert library_hidden(made.data) == [] and made.data == library_clean(src)
    assert _texts(made.data) == _texts(library_clean(src))


def _footer_showing(blob: bytes, shown: str, reads: str = "MatterRef") -> bytes:
    parts = _parts(blob)
    (footer,) = [n for n in parts if re.fullmatch(r"word/footer\d*\.xml", n)]
    field = f'<w:fldSimple w:instr=" DOCPROPERTY {reads} "><w:r><w:t>{shown}</w:t></w:r></w:fldSimple>'
    parts[footer] = parts[footer].replace(b"</w:p>", field.encode() + b"</w:p>", 1)
    return _pack(parts)


def test_a_paper_whose_footer_field_shows_a_matter_value_never_becomes_a_base() -> None:
    """The clean locks what fields show, so a base made from a paper whose footer shows a value its custom properties
    hold would keep that matter's words: every base maker refuses it (``shows_removed_data``), and the same paper with
    the field showing other words is made."""
    from jobs.library_setup.chronology_make import make_chronology_base
    from jobs.library_setup.make import Unusable
    from jobs.library_setup.styles_make import make_styles

    bad = _footer_showing(dirty(), HIDDEN)
    for maker in (lambda b: make_styles("discovery_response", b, ()), lambda b: make_chronology_base(b, ())):
        try:
            maker(bad)
        except Unusable as exc:
            assert exc.code == "shows_removed_data" and HIDDEN not in str(exc)
        else:
            raise AssertionError("a base was made from a paper showing a matter's value")
    try:
        make_styles("discovery_response", _footer_showing(dirty(), "Page"), ())
    except Unusable as exc:
        assert exc.code != "shows_removed_data"
