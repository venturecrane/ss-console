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
    assert "docProps/custom.xml" not in after and OTHER.encode() not in b"".join(after.values())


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
    assert "docProps/custom.xml" not in _parts(file_marks.scrub(_docx()))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr(
            "docProps/core.xml",
            '<cp:coreProperties xmlns:cp="c" xmlns:dc="d"><dc:creator>Prepared Workbook</dc:creator></cp:coreProperties>',
        )
    assert file_marks.scrub(buf.getvalue()) == buf.getvalue()


def _codes(found):
    return [f["code"] for f in found]


def test_a_field_showing_another_matters_id_refuses_the_lead_naming_the_place():
    found = borrowed.findings(_docx(shows=f"Case {OTHER}"), OWN)
    assert found == [{"code": borrowed.FIELD, "what": "word/document.xml (ClientName)"}]
    assert borrowed.findings(_docx(), OWN) == [{"code": borrowed.FIELD, "what": "word/document.xml (ClientName)"}]


def test_unseen_this_matters_own_id_shown_files_and_another_written_in_capitals_refuses():
    assert borrowed.findings(_docx(shows=f"Case {OWN}"), OWN) == []
    assert borrowed.findings(_docx(shows=f"Case {OTHER.upper()}"), OTHER) == []  # its own id, written in capitals
    assert _codes(borrowed.findings(_docx(shows=OTHER.upper()), OWN)) == [borrowed.FIELD]


def test_this_matters_own_document_and_rewritten_words_do_not_refuse():
    assert borrowed.findings(_docx(matter=OWN), OWN) == []  # its own data names this matter: its own
    assert borrowed.findings(_docx(), OWN, revises=True) == []  # a new version of a file of this matter
    assert borrowed.findings(_docx(shows="John Example"), OWN) == []  # the lead wrote this case's words


def test_unseen_an_unknown_id_is_never_taken_for_another_matter():
    """Review of #4869: a document id (a GUID that is not this matter's) refused a firm's own document. An id the
    reset removes refuses nothing; only words a field shows of the removed data do."""
    doc_id = "cccccccc-0000-4000-8000-000000000001"
    assert borrowed.findings(_docx(matter=doc_id, shows="John Example"), OWN) == []
    assert borrowed.findings(_docx(matter=doc_id, shows="John Example"), "") == []


def test_what_the_reset_should_have_removed_goes_to_smd_never_the_lead(monkeypatch):
    monkeypatch.setattr(borrowed, "reset", lambda data, own=False, since="": data)
    found = borrowed.findings(_docx(shows="x"), OWN)
    assert _codes(found) == [borrowed.LEFT] and found[0]["fixable"] is False
    assert "custom properties" in str(found[0]["what"]) and "document variables" in str(found[0]["what"])


def test_unseen_a_prefixed_custom_part_is_removed_and_read_the_same():
    """Review of #4869: ``<op:property>`` survived a reset that matched the unprefixed tag."""
    pre = (
        '<op:Properties xmlns:op="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        f'<op:property fmtid="x" pid="2" name="CaseRef"><vt:lpwstr>{OTHER}</vt:lpwstr></op:property></op:Properties>'
    )
    data = _edit(_docx(shows="x"), {"docProps/custom.xml": pre.encode()})
    after = _parts(borrowed.reset(data))
    assert "docProps/custom.xml" not in after and OTHER.encode() not in b"".join(after.values())
    assert borrowed.findings(data, OWN) == []
    assert borrowed.left(data) and borrowed.left(borrowed.reset(data)) == []


THUMB_RELS = (
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail" Target="docProps/thumbnail.jpeg"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>'
    "</Relationships>"
)


def test_the_thumbnail_goes_from_every_file_its_own_included():
    data = _edit(_docx(), {"_rels/.rels": THUMB_RELS.encode(), "docProps/thumbnail.jpeg": b"\xff\xd8picture"})
    for own in (False, True):
        after = _parts(borrowed.reset(data, own=own))
        assert "docProps/thumbnail.jpeg" not in after and b"thumbnail" not in after["_rels/.rels"]
        assert b"word/document.xml" in after["_rels/.rels"]
    assert b"custom-properties" not in _parts(borrowed.reset(data))["_rels/.rels"]  # its part went too
    assert b"custom-properties" in _parts(borrowed.reset(data, own=True))["_rels/.rels"]  # its own stays


REVISED = (
    f'<w:document {W}><w:body><w:p><w:r><w:t xml:space="preserve">Kept </w:t></w:r>'
    '<w:ins w:id="1" w:author="Other Author" w:date="2024-01-01T00:00:00Z"><w:r><w:t>added</w:t></w:r></w:ins>'
    '<w:del w:id="2" w:author="Other Author" w:date="2024-01-01T00:00:00Z"><w:r><w:delText>struck words</w:delText></w:r></w:del>'
    '<w:commentRangeStart w:id="0"/><w:r><w:t>noted</w:t></w:r><w:commentRangeEnd w:id="0"/>'
    '<w:r><w:rPr><w:b/><w:rPrChange w:id="3" w:author="Other Author"><w:rPr/></w:rPrChange></w:rPr>'
    '<w:commentReference w:id="0"/></w:r></w:p>'
    '<w:tbl><w:tr><w:trPr><w:del w:id="4" w:author="Other Author"/></w:trPr><w:tc><w:p><w:r><w:t>gone row</w:t></w:r></w:p></w:tc></w:tr>'
    "<w:tr><w:tc><w:p><w:r><w:t>kept row</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>"
)
COMMENTS = f'<w:comments {W}><w:comment w:id="0" w:author="Other Author"><w:p><w:r><w:t>see the other file</w:t></w:r></w:p></w:comment></w:comments>'


def _revised() -> bytes:
    rels = DOC_RELS.replace(
        "</Relationships>",
        '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" '
        'Target="comments.xml"/></Relationships>',
    )
    types = TYPES.replace("</Types>", '<Override PartName="/word/comments.xml" ContentType="c"/></Types>')
    return _edit(
        _docx(shows="x"),
        {"word/document.xml": REVISED.encode(), "word/comments.xml": COMMENTS.encode(),
         "word/_rels/document.xml.rels": rels.encode(), "[Content_Types].xml": types.encode()},
    )  # fmt: skip


def test_a_borrowed_files_tracked_changes_are_resolved_and_its_comments_removed():
    after = _parts(borrowed.reset(_revised()))
    doc = after["word/document.xml"]
    assert _words(doc) == [b"Kept ", b"added", b"noted", b"kept row"]
    for gone in (b"Other Author", b"struck words", b"delText", b"comment", b"gone row", b"rPrChange", b"<w:ins"):
        assert gone not in doc, gone
    assert b"<w:b/>" in doc  # the formatting as it now is stays; only the old one goes
    assert "word/comments.xml" not in after
    assert b"comments" not in after["word/_rels/document.xml.rels"] and b"comments" not in after["[Content_Types].xml"]
    assert borrowed.left(borrowed.reset(_revised())) == []


def test_this_matters_own_revision_keeps_its_redline_its_comments_and_its_own_properties():
    after = _parts(borrowed.reset(_revised(), own=True))
    assert after["word/document.xml"] == REVISED.encode() and "word/comments.xml" in after
    assert b"CaseRef" in after["docProps/custom.xml"] and b"docVar" in after["word/settings.xml"]
    assert b"attachedTemplate" in after["word/settings.xml"]


def test_hyperlinks_the_document_does_not_show_are_emptied_and_shown_ones_kept():
    hl = (
        '<HLinks><vt:vector size="2" baseType="variant"><vt:variant><vt:lpwstr>{url}</vt:lpwstr></vt:variant>'
        "<vt:variant><vt:i4>5</vt:i4></vt:variant></vt:vector></HLinks>"
    )
    shown = DOC_RELS.replace(
        "</Relationships>",
        '<Relationship Id="rId7" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        'Target="https://example.test/shown" TargetMode="External"/></Relationships>',
    )
    other = _docx(shows="x", app_extra=hl.format(url="https://example.test/other-file"))
    assert b"other-file" not in _parts(borrowed.reset(other))["docProps/app.xml"]
    kept = _docx(shows="x", app_extra=hl.format(url="https://example.test/shown"))
    body = _parts(kept)["word/document.xml"].replace(
        b"</w:body>",
        f'<w:p><w:hyperlink {R} r:id="rId7"><w:r><w:t>see</w:t></w:r></w:hyperlink></w:p></w:body>'.encode(),
    )  # the document names the link, so it shows it
    kept = _edit(kept, {"word/_rels/document.xml.rels": shown.encode(), "word/document.xml": body})
    assert b"https://example.test/shown" in _parts(borrowed.reset(kept))["docProps/app.xml"]


def test_unseen_fields_reading_any_emptied_property_are_locked_by_rule():
    """Review of #4869: AUTHOR, TITLE and SUBJECT would go blank when Word updated them. A field that reads what
    the reset empties is locked; one computed from the document (PAGE) is not."""
    simple = "".join(
        f'<w:p><w:fldSimple w:instr=" {k} "><w:r><w:t>v</w:t></w:r></w:fldSimple></w:p>'
        for k in ("AUTHOR", "TITLE", "SUBJECT", "LASTSAVEDBY", "PAGE")
    )
    doc = _parts(borrowed.reset(_docx(shows="x", simple=simple)))["word/document.xml"]
    for k in ("AUTHOR", "TITLE", "SUBJECT", "LASTSAVEDBY"):
        assert f'w:instr=" {k} " w:fldLock="1"'.encode() in doc, k
    assert b'w:instr=" PAGE ">' in doc


def test_unseen_a_title_field_showing_the_source_title_refuses():
    simple = '<w:p><w:fldSimple w:instr=" TITLE "><w:r><w:t>Doe v. Roe Mediation Brief</w:t></w:r></w:fldSimple></w:p>'
    assert _codes(borrowed.findings(_docx(shows="x", simple=simple), OWN)) == [borrowed.FIELD]


def test_a_content_control_bound_to_removed_data_refuses_and_loses_its_binding():
    bound = (
        '<w:sdt><w:sdtPr><w:dataBinding w:xpath="/case/client" w:storeItemID="{0}"/></w:sdtPr>'
        "<w:sdtContent><w:p><w:r><w:t>Jane Doe</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    )
    data = _docx(shows="x", simple=bound)
    assert borrowed.findings(data, OWN) == [{"code": borrowed.FIELD, "what": "word/document.xml (custom XML)"}]
    assert b"dataBinding" not in _parts(borrowed.reset(data))["word/document.xml"]
    with_id = _docx(shows="x", simple=bound.replace("Jane Doe", OTHER))
    assert borrowed.findings(with_id, OWN) == [{"code": borrowed.FIELD, "what": "word/document.xml (custom XML)"}]


def test_the_shared_check_refuses_before_the_scrub_and_holds_the_reset_bytes():
    checks = filing_check.Checks(format=lambda *_a: [], marks=file_marks.left_after_scrub, ready=file_marks.scrub_ours)
    doc = filing_check.Document("Brief.docx", _docx(shows=OTHER), OWN)
    found = filing_check.check([doc], matter=OWN, handed_files=None, checks=checks)
    assert _codes(found) == [borrowed.FIELD] and found[0]["part"] == "borrowed"
    clean = filing_check.Document("Brief.docx", _docx(shows="John Example"), OWN)
    assert filing_check.check([clean], matter=OWN, handed_files=None, checks=checks) == []
    held = filing_check.ready(clean, checks).data
    assert OTHER.encode() not in b"".join(_parts(held).values())
    mine = filing_check.Document("Brief.docx", _docx(), OWN, revises="file-1")
    assert b"CaseRef" in _parts(filing_check.ready(mine, checks).data)["docProps/custom.xml"]


def _edit(data: bytes, parts: dict[str, bytes]) -> bytes:
    src = _parts(data)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in {**src, **parts}.items():
            z.writestr(n, b)
    return buf.getvalue()


# ---- every firm example the repo keeps: the reset changes no word and no style -----------------------------
_OPERATOR = Path(__file__).resolve().parents[3]


def test_every_firm_example_fixture_keeps_its_words_and_styles_through_the_filing_scrub():
    """A part with no tracked change, comment mark or binding keeps every byte but a field's lock; one with them
    keeps every word but a deletion's (the sweep counts both kinds, so it measured something)."""
    examples = sorted(
        p
        for p in _OPERATOR.rglob("*.docx")
        if "fixtures" in p.relative_to(_OPERATOR).parts
        and not any(x.startswith(".") for x in p.relative_to(_OPERATOR).parts)
    )
    assert examples, "no firm example fixtures found: the sweep measured nothing"
    marked = re.compile(rb"<w:(?:ins|del|moveFrom|moveTo|\w+Change|commentR\w+|dataBinding)\b")
    for p in examples:
        before, after = _parts(p.read_bytes()), _parts(file_marks.scrub(p.read_bytes()))
        for name, xml in before.items():
            if not (name.startswith("word/") and name.endswith(".xml")) or name == "word/settings.xml":
                continue
            if name not in after:
                assert re.match(r"word/(?:comments\w*|people)\.xml$", name), (p.name, name)
            elif marked.search(xml):
                assert set(_words(after[name])) <= set(_words(xml)), (p.name, name)
            else:
                assert after[name].replace(b' w:fldLock="1"', b"") == xml, (p.name, name)
        assert not [n for n in after if n.startswith("customXml/")], p.name


# -- the firm's own library base (review of #4869, item 1) ---------------------------------------------------------

BASE_ID = "99999999-8888-4777-8666-555555555555"  # the id the firm's case system wrote into its accepted base


def _company_footer(base: bytes) -> bytes:
    """``base`` whose footer shows the firm's name through ``DOCPROPERTY Company``, as Word saves it."""
    footer = _field("Example Firm LLP").replace("DOCPROPERTY  ClientName", "DOCPROPERTY  Company")
    return _edit(base, {"word/footer1.xml": f"<w:ftr {W}><w:p>{footer}</w:p></w:ftr>".encode()})


def _client_footer(doc: bytes, shows: str) -> bytes:
    """``doc`` whose footer shows ``shows`` through ``DOCPROPERTY ClientName``, the case system's custom property."""
    return _edit(doc, {"word/footer1.xml": f"<w:ftr {W}><w:p>{_field(shows)}</w:p></w:ftr>".encode()})


def _footer_codes(found) -> list[str]:
    return [f["code"] for f in found if "footer1" in str(f["what"])]


#: The rule (design owner, 2026-12-24): a field showing removed data refuses; its one excuse is the same field of a
#: file accepted into the firm's Document Library as a base, showing the same words, read from what it SHOWS.
def _draft_naming(client: str) -> bytes:
    """Another matter's finished document: its footer shows that matter's client through its custom property."""
    return _client_footer(_docx(shows="x"), client)


def test_a_footer_field_showing_another_matters_client_name_is_refused_with_no_base():
    draft = _draft_naming("Jane Doe")
    assert not borrowed.own(draft, OWN)
    assert _footer_codes(borrowed.findings(draft, OWN)) == [borrowed.FIELD]


def test_the_same_field_over_a_raw_library_base_showing_the_same_words_files():
    base = _client_footer(_docx(matter=BASE_ID, shows="x"), "Jane Doe")  # the firm's blanked form, as accepted
    assert _footer_codes(borrowed.findings(_draft_naming("Jane Doe"), OWN, bases=(base,))) == []


def test_the_same_field_over_a_reset_cleaned_library_base_files_alike():
    """The base's hidden data is gone; its field is locked to the words it shows, and those are what is compared."""
    base = borrowed.reset(_client_footer(_docx(matter=BASE_ID, shows="x"), "Jane Doe"))
    assert "docProps/custom.xml" not in _parts(base) and b"Jane Doe" in _parts(base)["word/footer1.xml"]
    assert _footer_codes(borrowed.findings(_draft_naming("Jane Doe"), OWN, bases=(base,))) == []


def test_unseen_a_base_whose_field_shows_other_words_or_reads_another_name_does_not_excuse():
    draft = _draft_naming("Jane Doe")
    other_words = _client_footer(_docx(matter=BASE_ID, shows="x"), "Client Name")
    assert _footer_codes(borrowed.findings(draft, OWN, bases=(other_words,))) == [borrowed.FIELD]
    company = _company_footer(_docx(matter=BASE_ID, shows="x"))
    company = _edit(company, {"word/footer1.xml": _parts(company)["word/footer1.xml"].replace(
        b"Example Firm LLP", b"Jane Doe")})  # fmt: skip
    assert _footer_codes(borrowed.findings(draft, OWN, bases=(company,))) == [borrowed.FIELD]  # same words, Company


def test_unseen_a_bases_raw_property_holding_the_words_never_excuses_when_its_field_shows_other_words():
    """A base is read for what it shows, never for its hidden data: one whose custom property holds the client's
    name, with no field showing it, excuses nothing."""
    base = _client_footer(_docx(matter=BASE_ID, shows="x"), "Client Name")
    assert b"Jane Doe" in _parts(base)["docProps/custom.xml"]
    assert _footer_codes(borrowed.findings(_draft_naming("Jane Doe"), OWN, bases=(base,))) == [borrowed.FIELD]


def test_another_matters_finished_document_is_never_a_base_so_it_starts_nothing_excused():
    """The starting paper here is another matter's finished document, so no route passes it as a base (the base
    folders hold only files accepted as bases: workrunner_adapters/tests/test_result_format.py); its fields excuse
    nothing, and an id it shows refuses even when a base shows it too."""
    finished = _draft_naming("Jane Doe")
    assert _footer_codes(borrowed.findings(finished, OWN)) == [borrowed.FIELD]
    shows_id = _client_footer(_docx(shows="x"), OTHER)
    assert _footer_codes(borrowed.findings(shows_id, OWN, bases=(shows_id,))) == [borrowed.FIELD]


def test_this_matters_own_file_is_not_judged_for_its_shown_data():
    own = _client_footer(_docx(matter=OWN, shows="x"), "Jane Doe")
    assert borrowed.own(own, OWN) and borrowed.findings(own, OWN) == []


def test_a_library_base_whose_footer_shows_its_company_files_locked_to_the_words_it_shows():
    base = draft = _company_footer(_docx(matter=BASE_ID, shows="Plaintiff", hidden=True))
    draft = _edit(draft, {"word/document.xml": _parts(_docx(shows="Lee Sample", hidden=False))["word/document.xml"]})
    assert not borrowed.own(draft, OWN)
    assert borrowed.findings(draft, OWN, bases=(base,)) == []
    assert _codes(borrowed.findings(draft, OWN)) == [borrowed.FIELD]  # no base: refused as any borrowed file
    checks = filing_check.Checks(ready=file_marks.scrub_ours, bases=(base,))
    doc = filing_check.Document("Brief.docx", draft, OWN)
    assert [
        f for f in filing_check.check([doc], matter=OWN, handed_files=None, checks=checks) if f["part"] == "borrowed"
    ] == []
    filed = _parts(filing_check.ready(doc, checks).data)
    assert b"Example Firm LLP" in filed["word/footer1.xml"] and b'w:fldLock="1"' in filed["word/footer1.xml"]
    assert "docProps/custom.xml" not in filed and BASE_ID.encode() not in b"".join(filed.values())


def test_unseen_an_id_shown_from_any_store_refuses_a_variable_a_footer_and_a_base_alike():
    """Another matter's id in a footer field reading Company, in a document variable's field, or in a draft that is
    its base byte for byte, refuses whatever base shows it."""
    shows_id = _company_footer(_docx(matter=BASE_ID, app_extra=f"<Company>{OTHER}</Company>"))
    shows_id = _edit(
        shows_id,
        {"word/footer1.xml": _parts(shows_id)["word/footer1.xml"].replace(b"Example Firm LLP", OTHER.encode())},
    )
    assert [f["what"] for f in borrowed.findings(shows_id, OWN, bases=(shows_id,))] == ["word/footer1.xml (Company)"]
    variable = _docx(
        shows="x",
        simple=f'<w:p><w:fldSimple w:instr=" DOCVARIABLE CaseKey "><w:r><w:t>{OTHER}</w:t></w:r></w:fldSimple></w:p>',
    )
    assert _codes(borrowed.findings(variable, OWN, bases=(variable,))) == [borrowed.FIELD]
    source = _edit(_revised(), {"docProps/custom.xml": CUSTOM.format(matter=OTHER).encode()})
    assert not borrowed.own(source, OWN)
    whole = b"".join(_parts(borrowed.reset(source)).values())
    assert OTHER.encode() not in whole and b"struck words" not in whole


# -- the markup the job made itself (review of #4869, item 2) ------------------------------------------------------

SINCE = "2026-03-04T05:06:00Z"  # the row's start


def _marked(ours: str) -> bytes:
    """A borrowed file whose source markup is old, with one tracked change and one comment dated ``ours``."""
    doc = REVISED.replace(
        "</w:p><w:tbl>",
        f'<w:ins w:id="7" w:author="Operator" w:date="{ours}"><w:r><w:t>the job added</w:t></w:r></w:ins>'
        '<w:commentRangeStart w:id="5"/><w:r><w:t>asked</w:t></w:r><w:commentRangeEnd w:id="5"/>'
        '<w:r><w:commentReference w:id="5"/></w:r></w:p><w:tbl>',
    )
    comments = COMMENTS.replace(
        "</w:comments>",
        f'<w:comment w:id="5" w:author="Operator" w:date="{ours}"><w:p><w:r><w:t>our note</w:t></w:r></w:p>'
        "</w:comment></w:comments>",
    )
    return _edit(_revised(), {"word/document.xml": doc.encode(), "word/comments.xml": comments.encode()})


def test_a_tracked_change_and_comment_made_in_this_job_are_kept_and_the_sources_counted():
    data = _marked("2026-03-04T07:00:00Z")
    after = _parts(borrowed.reset(data, since=SINCE))
    doc = after["word/document.xml"]
    assert b'w:id="7"' in doc and b"the job added" in doc and b'commentReference w:id="5"' in doc
    assert b"Other Author" not in doc and b"struck words" not in doc and b'commentReference w:id="0"' not in doc
    assert b"our note" in after["word/comments.xml"] and b"see the other file" not in after["word/comments.xml"]
    assert borrowed.left(borrowed.reset(data, since=SINCE), since=SINCE) == []
    assert borrowed.removed(data, since=SINCE) == (4, 1)
    assert [(n["code"], n["what"]) for n in borrowed.notes(data, OWN, since=SINCE)] == [
        (borrowed.NOTE, "4 tracked changes and 1 comments")
    ]


def test_unseen_markup_older_than_the_row_is_the_sources_and_removed_never_silently():
    data = _marked("2026-03-04T05:05:59Z")  # a minute before the row began: it came with the source
    after = _parts(borrowed.reset(data, since=SINCE))
    assert b"the job added" in after["word/document.xml"] and b"<w:ins" not in after["word/document.xml"]
    assert "word/comments.xml" not in after
    assert borrowed.removed(data, since=SINCE) == (5, 2) == borrowed.removed(data)
    checks = filing_check.Checks(ready=file_marks.scrub_ours, since=SINCE)
    found = filing_check.notes([filing_check.Document("Brief.docx", data, OWN)], checks)
    assert [(n["code"], n["what"], n["file"]) for n in found] == [
        (borrowed.NOTE, "5 tracked changes and 2 comments", "Brief.docx")
    ]
    assert "5 tracked changes and 2 comments" in found[0]["say"]
    assert borrowed.notes(data, OWN, revises=True) == []  # this matter's own keeps its redline, nothing to note


# -- every part that can hold them, read from the package (review of #4869) ----------------------------------------

MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml"
GLOSSARY_DOC = (
    f'<w:glossaryDocument {W}><w:docParts><w:docPart><w:docPartBody><w:p><w:r><w:t xml:space="preserve">Block </w:t>'
    '</w:r><w:del w:id="8" w:author="Other Author" w:date="2024-01-01T00:00:00Z"><w:r><w:delText>struck in glossary'
    '</w:delText></w:r></w:del><w:commentRangeStart w:id="3"/><w:r><w:t>part</w:t></w:r><w:commentRangeEnd w:id="3"/>'
    '<w:r><w:commentReference w:id="3"/></w:r></w:p></w:docPartBody></w:docPart></w:docParts></w:glossaryDocument>'
)


def _glossary(data: bytes) -> bytes:
    """``data`` with a glossary (Quick Parts) carrying another matter's id as a document variable, a tracked
    deletion and a comment, each reached as Word reaches it: by relationship and content type."""
    parts = _parts(data)
    types = (
        parts["[Content_Types].xml"]
        .decode()
        .replace(
            "</Types>",
            f'<Override PartName="/word/glossary/document.xml" ContentType="{MAIN}.document.glossary+xml"/>'
            f'<Override PartName="/word/glossary/settings.xml" ContentType="{MAIN}.settings+xml"/>'
            f'<Override PartName="/word/glossary/comments.xml" ContentType="{MAIN}.comments+xml"/></Types>',
        )
    )
    rels = (
        parts["word/_rels/document.xml.rels"]
        .decode()
        .replace(
            "</Relationships>",
            '<Relationship Id="rId20" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/glossaryDocument" '
            'Target="glossary/document.xml"/></Relationships>',
        )
    )
    glossary_rels = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
        "</Relationships>"
    )
    return _edit(data, {
        "[Content_Types].xml": types.encode(), "word/_rels/document.xml.rels": rels.encode(),
        "word/glossary/document.xml": GLOSSARY_DOC.encode(), "word/glossary/_rels/document.xml.rels": glossary_rels.encode(),
        "word/glossary/settings.xml": f'<w:settings {W}><w:docVars><w:docVar w:name="Key" w:val="{OTHER}"/></w:docVars></w:settings>'.encode(),
        "word/glossary/comments.xml": COMMENTS.replace('w:id="0"', 'w:id="3"').encode(),
    })  # fmt: skip


def test_the_glossarys_variable_tracked_deletion_and_comment_are_seen_before_and_removed_by_the_reset():
    data = _glossary(_docx(matter=OWN.replace("1", "7"), shows="Lee Sample", hidden=False))
    before = borrowed.left(data)
    assert "document variables, template or mail merge" in before and "comments" in before
    assert "tracked changes or comment marks" in before
    after = borrowed.reset(data)
    assert borrowed.left(after) == []
    filed = _parts(after)
    assert (
        OTHER.encode() not in b"".join(filed.values())
        and b"struck in glossary" not in filed["word/glossary/document.xml"]
    )
    assert "word/glossary/comments.xml" not in filed and b"commentReference" not in filed["word/glossary/document.xml"]
    assert b"comments" not in filed["word/glossary/_rels/document.xml.rels"]
    assert borrowed.removed(data) == (1, 1)


def test_unseen_a_header_at_a_path_no_list_names_and_a_word_file_embedded_inside_are_reset_too():
    """Two parts the reset was not written against: a header Word stored at ``word/parts/top.xml`` (known only by its
    content type) with a tracked deletion, and a Word file embedded inside the draft carrying another matter's id."""
    inner = _docx(matter=OTHER)
    data = _docx(shows="Lee Sample", hidden=False)
    types = (
        _parts(data)["[Content_Types].xml"]
        .decode()
        .replace(
            "</Types>",
            f'<Default Extension="docx" ContentType="{MAIN}.document"/>'
            f'<Override PartName="/word/parts/top.xml" ContentType="{MAIN}.header+xml"/></Types>',
        )
    )
    header = f'<w:hdr {W}><w:p><w:del w:id="9" w:author="Other Author"><w:r><w:delText>old header</w:delText></w:r></w:del></w:p></w:hdr>'
    data = _edit(data, {"[Content_Types].xml": types.encode(), "word/parts/top.xml": header.encode(),
                        "word/embeddings/Document1.docx": inner})  # fmt: skip
    before = borrowed.left(data)
    assert "tracked changes or comment marks" in before
    assert any(w.startswith("word/embeddings/Document1.docx: ") for w in before)
    after = _parts(borrowed.reset(data))
    assert b"old header" not in after["word/parts/top.xml"]
    assert OTHER.encode() not in b"".join(_parts(after["word/embeddings/Document1.docx"]).values())
    assert borrowed.left(borrowed.reset(data)) == []
