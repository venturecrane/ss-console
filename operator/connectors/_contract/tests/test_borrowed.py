"""records_contract.borrowed: a filed Word file carries nothing of the document it was built from.

Every file here is a Word package written by the test (the contract is stdlib only), every value invented: a
draft built from another matter's filed document, its words rewritten and its hidden data left as it came.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from records_contract import borrowed, file_marks, filing_check

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
OWN = "11111111-2222-4333-8444-555555555555"  # this row's matter
OTHER = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"  # the matter the source document was made for
CORE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    "<dc:title>Doe v. Roe Mediation Brief</dc:title><dc:subject>Doe v. Roe</dc:subject>"
    "<dc:creator>Example Paralegal</dc:creator><cp:keywords>Doe; 2024-000123</cp:keywords>"
    "<dc:description>for the Doe matter</dc:description><cp:lastModifiedBy>Example Attorney</cp:lastModifiedBy>"
    "<cp:category>Matter 2024-000123</cp:category><cp:revision>7</cp:revision>"
    '<dcterms:created xsi:type="dcterms:W3CDTF">2024-01-02T03:04:00Z</dcterms:created>'
    '<dcterms:modified xsi:type="dcterms:W3CDTF">2024-02-03T04:05:00Z</dcterms:modified>'
    "{extra}</cp:coreProperties>"
)
APP = (
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
    'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    "<Template>\\\\files\\matters\\2024-000123\\brief.dotx</Template><TotalTime>12</TotalTime><Pages>3</Pages>"
    "<Application>Microsoft Office Word</Application><Company>Example Firm LLP</Company>"
    "<Manager>Example Partner</Manager>{extra}</Properties>"
)
CUSTOM = (
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
    'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
    '<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="CaseRef"><vt:lpwstr>{matter}</vt:lpwstr></property>'
    '<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="3" name="ClientName"><vt:lpwstr>Jane Doe</vt:lpwstr></property>'
    "</Properties>"
)
SETTINGS = (
    f'<w:settings {W} {R}><w:attachedTemplate r:id="rId1"/><w:docVars>'
    '<w:docVar w:name="PartyName" w:val="Jane Doe"/><w:docVar w:name="CaseKey" w:val="{matter}"/>'
    '</w:docVars><w:defaultTabStop w:val="720"/></w:settings>'
)
SETTINGS_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate" '
    'Target="file:///\\\\files\\matters\\2024-000123\\brief.dotx" TargetMode="External"/></Relationships>'
)
DOC_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" '
    'Target="../customXml/item1.xml"/></Relationships>'
)
TYPES = (
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/customXml/itemProps1.xml" ContentType="application/vnd.openxmlformats-officedocument.customXmlProperties+xml"/>'
    "</Types>"
)
STYLES = f'<w:styles {W}><w:style w:type="paragraph" w:styleId="Body"><w:name w:val="Body"/></w:style></w:styles>'


def _field(shows: str) -> str:
    """A complex DOCPROPERTY field showing ``shows``, as Word saves it."""
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> DOCPROPERTY  ClientName '
        '\\* MERGEFORMAT </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f'<w:r><w:t>{shows}</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def _docx(
    matter: str = OTHER,
    shows: str = "Jane Doe",
    core_extra: str = "",
    app_extra: str = "",
    hidden: bool = True,
    simple: str = "",
) -> bytes:
    body = (
        f'<w:document {W}><w:body><w:p><w:pPr><w:pStyle w:val="Body"/></w:pPr><w:r><w:t xml:space="preserve">'
        f'Plaintiff </w:t></w:r>{_field(shows) if hidden else f"<w:r><w:t>{shows}</w:t></w:r>"}<w:r><w:t xml:space="preserve"> asks for relief.</w:t></w:r></w:p>'
        f"{simple}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml", TYPES if hidden else TYPES.split('<Override PartName="/customXml')[0] + "</Types>"
        )
        z.writestr("word/document.xml", body)
        z.writestr("word/styles.xml", STYLES)
        z.writestr(
            "word/_rels/document.xml.rels",
            DOC_RELS if hidden else DOC_RELS.split('<Relationship Id="rId9')[0] + "</Relationships>",
        )
        if hidden:
            z.writestr("word/settings.xml", SETTINGS.format(matter=matter))
            z.writestr("word/_rels/settings.xml.rels", SETTINGS_RELS)
            z.writestr("docProps/core.xml", CORE.format(extra=core_extra))
            z.writestr("docProps/app.xml", APP.format(extra=app_extra))
            z.writestr("docProps/custom.xml", CUSTOM.format(matter=matter))
            z.writestr("customXml/item1.xml", f"<case><id>{matter}</id><client>Jane Doe</client></case>")
            z.writestr("customXml/itemProps1.xml", '<ds:datastoreItem xmlns:ds="x" ds:itemID="{0}"/>')
            z.writestr("customXml/_rels/item1.xml.rels", "<Relationships/>")
        else:
            z.writestr("word/settings.xml", f'<w:settings {W}><w:defaultTabStop w:val="720"/></w:settings>')
    return buf.getvalue()


def _parts(data: bytes) -> dict[str, bytes]:
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n) for n in z.namelist()}


def _words(xml: bytes) -> list[bytes]:
    return list(re.findall(rb"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", xml))


def test_custom_properties_are_removed():
    after = _parts(borrowed.reset(_docx()))
    assert b"<property" not in after["docProps/custom.xml"]
    assert OTHER.encode() not in after["docProps/custom.xml"] and b"Jane Doe" not in after["docProps/custom.xml"]


def test_document_variables_the_template_link_and_its_relationship_are_removed():
    after = _parts(borrowed.reset(_docx()))
    assert b"docVar" not in after["word/settings.xml"] and b"attachedTemplate" not in after["word/settings.xml"]
    assert b"defaultTabStop" in after["word/settings.xml"]  # a setting of the page, not a link, stays
    assert b"<Relationship " not in after["word/_rels/settings.xml.rels"]


def test_custom_xml_parts_go_with_every_relationship_and_content_type_naming_them():
    after = _parts(borrowed.reset(_docx()))
    assert not [n for n in after if n.startswith("customXml/")]
    assert (
        b"customXml" not in after["word/_rels/document.xml.rels"]
        and b"styles.xml" in after["word/_rels/document.xml.rels"]
    )
    assert b"customXml" not in after["[Content_Types].xml"] and b"/word/document.xml" in after["[Content_Types].xml"]


def test_core_and_app_describing_words_are_emptied_and_stamps_and_counts_kept():
    after = _parts(borrowed.reset(_docx()))
    core, app = after["docProps/core.xml"].decode(), after["docProps/app.xml"].decode()
    for gone in ("Doe", "2024-000123", "Example Paralegal", "Example Attorney"):
        assert gone not in core, gone
    assert "<dc:title></dc:title>" in core and "<cp:revision>7</cp:revision>" in core
    assert "2024-01-02T03:04:00Z" in core and "2024-02-03T04:05:00Z" in core
    for gone in ("Example Firm LLP", "Example Partner", "brief.dotx"):
        assert gone not in app, gone
    assert "<Application>Microsoft Office Word</Application>" in app and "<Pages>3</Pages>" in app
    assert core.startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n')


def test_unseen_a_property_the_reset_names_nowhere_is_emptied_too():
    """Variations the first version was not built from: the app's hyperlink base and its titles of parts, and
    a core element no list in the code names (a vendor's identifier). What goes is everything not kept."""
    data = _docx(
        core_extra="<dc:identifier>2024-000123</dc:identifier>",
        app_extra=(
            '<HyperlinkBase>\\\\files\\matters\\2024-000123\\</HyperlinkBase><TitlesOfParts><vt:vector size="1" '
            'baseType="lpstr"><vt:lpstr>Doe v. Roe Mediation Brief</vt:lpstr></vt:vector></TitlesOfParts>'
        ),
    )
    after = _parts(borrowed.reset(data))
    assert b"2024-000123" not in after["docProps/core.xml"] + after["docProps/app.xml"]
    assert b"Doe v. Roe" not in after["docProps/app.xml"] and b"<vt:lpstr></vt:lpstr>" in after["docProps/app.xml"]


def test_visible_words_and_styles_are_untouched_and_a_reading_field_is_locked():
    before, after = _parts(_docx()), _parts(borrowed.reset(_docx()))
    assert _words(after["word/document.xml"]) == _words(before["word/document.xml"])
    assert after["word/styles.xml"] == before["word/styles.xml"]
    assert after["word/document.xml"].replace(b' w:fldLock="1"', b"") == before["word/document.xml"]
    assert after["word/document.xml"].count(b'w:fldLock="1"') == 1


def test_a_simple_field_reading_a_variable_is_locked_too():
    simple = '<w:p><w:fldSimple w:instr=" DOCVARIABLE PartyName "><w:r><w:t>Jane Doe</w:t></w:r></w:fldSimple></w:p>'
    after = _parts(borrowed.reset(_docx(simple=simple)))["word/document.xml"]
    assert b'<w:fldSimple w:instr=" DOCVARIABLE PartyName " w:fldLock="1">' in after


def test_a_clean_document_comes_back_byte_for_byte_and_the_reset_holds_twice():
    clean = _docx(hidden=False)
    assert borrowed.reset(clean) == clean
    once = borrowed.reset(_docx())
    assert borrowed.reset(once) == once
    assert file_marks.scrub(once) == once  # the filing scrub is idempotent: the bytes hashed are the bytes filed


def test_the_filing_scrub_resets_a_word_file_but_not_a_workbook():
    assert b"<property" not in _parts(file_marks.scrub(_docx()))["docProps/custom.xml"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr(
            "docProps/core.xml",
            '<cp:coreProperties xmlns:cp="c" xmlns:dc="d"><dc:creator>Prepared Workbook</dc:creator></cp:coreProperties>',
        )
    assert file_marks.scrub(buf.getvalue()) == buf.getvalue()


def test_a_field_showing_another_matters_value_refuses():
    found = borrowed.another_matter(_docx(), OWN)
    assert found and "DOCPROPERTY field shows ClientName" in found[0]


def test_this_matters_own_document_and_rewritten_words_do_not_refuse():
    assert borrowed.another_matter(_docx(matter=OWN), OWN) == []  # a revision of this matter's own file
    assert borrowed.another_matter(_docx(shows="John Example"), OWN) == []  # the lead wrote this case's words
    assert borrowed.another_matter(_docx(), "") == []  # no row matter: nothing to compare with


def test_an_id_the_reset_leaves_refuses(monkeypatch):
    """The net under the reset: an id that is not this matter's left in a property part (a part the reset did
    not know) refuses after it."""
    monkeypatch.setattr(borrowed, "reset", lambda data: data)
    assert any("left in the file's properties" in line for line in borrowed.another_matter(_docx(shows="x"), OWN))


def test_the_shared_check_refuses_before_the_scrub_and_holds_the_reset_bytes():
    checks = filing_check.Checks(format=lambda *_a: [], marks=file_marks.left_after_scrub, ready=file_marks.scrub)
    doc = filing_check.Document("Brief.docx", _docx(), OWN)
    found = filing_check.check([doc], matter=OWN, handed_files=None, checks=checks)
    assert [f["code"] for f in found] == [borrowed.CODE]
    clean = filing_check.Document("Brief.docx", _docx(shows="John Example"), OWN)
    assert filing_check.check([clean], matter=OWN, handed_files=None, checks=checks) == []
    held = filing_check.ready(clean, checks).data
    assert OTHER.encode() not in b"".join(_parts(held).values())


# ---- every firm example the repo keeps: the reset changes no word and no style -----------------------------
_OPERATOR = Path(__file__).resolve().parents[3]


def test_every_firm_example_fixture_keeps_its_words_and_styles_through_the_filing_scrub():
    examples = sorted(
        p
        for p in _OPERATOR.rglob("*.docx")
        if "fixtures" in p.relative_to(_OPERATOR).parts
        and not any(x.startswith(".") for x in p.relative_to(_OPERATOR).parts)
    )
    assert examples, "no firm example fixtures found: the sweep measured nothing"
    for p in examples:
        before, after = _parts(p.read_bytes()), _parts(file_marks.scrub(p.read_bytes()))
        for name, xml in before.items():
            if name.startswith("word/") and name.endswith(".xml") and name != "word/settings.xml":
                assert after[name].replace(b' w:fldLock="1"', b"") == xml, (p.name, name)
        assert not [n for n in after if n.startswith("customXml/")], p.name
