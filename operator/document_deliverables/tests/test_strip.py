"""Hidden data out, and a full Social Security number stopped, on the bytes that would be saved. Every value is invented."""

from __future__ import annotations

import io
import time
import zipfile

import pytest

from document_deliverables.matter_file import strip

NUMBER = "123-45-6789"


def office(body: str, part: str = "word/document.xml", **more: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        # A named entry carries no clock time, so the same words are the same bytes whenever they are made.
        z.writestr(zipfile.ZipInfo("[Content_Types].xml"), "<Types/>")
        z.writestr(zipfile.ZipInfo(part), body)
        for name, text in more.items():
            z.writestr(zipfile.ZipInfo(name.replace("__", "/") + ".xml"), text)
    return out.getvalue()


def word(text: str, **more: str) -> bytes:
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return office(f"<w:document {ns}><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>", **more)


def test_the_same_words_are_the_same_bytes_at_any_hour(monkeypatch: pytest.MonkeyPatch) -> None:
    first = word("The work.")
    later = time.time() + 7200
    monkeypatch.setattr(time, "time", lambda: later)
    assert word("The work.") == first


def test_a_clean_file_keeps_its_words_and_our_name_in_its_properties_goes() -> None:
    core = "<cp:coreProperties><dc:creator>Claude</dc:creator></cp:coreProperties>"
    data, codes = strip.clean("Work.docx", word("The work.", docProps__core=core), new=False)
    held = zipfile.ZipFile(io.BytesIO(data))
    assert codes == [] and "The work." in held.read("word/document.xml").decode()
    assert b"Claude" not in held.read("docProps/core.xml")


@pytest.mark.parametrize(
    "body",
    [
        NUMBER,
        "123-</w:t></w:r><w:r><w:t>45-6789",  # one number over two runs
        "123<w:noBreakHyphen/>45<w:noBreakHyphen/>6789",
        "123\u201145\u20116789",
        "123\u201445\u20146789",
    ],
)
def test_a_full_number_in_a_word_file_stops_it(body: str) -> None:
    assert strip.clean("Work.docx", word(body), new=False)[1] == ["ssn"]
    header = f"<w:hdr><w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:hdr>"
    assert strip.clean("Work.docx", word("The work.", word__header1=header), new=False)[1] == ["ssn"]


@pytest.mark.parametrize("text", ["xxx-xx-6789", "123-456-7890", "2026-01-05", "9123-45-67890"])
def test_what_only_looks_like_one_passes(text: str) -> None:
    assert not strip.has_ssn(text) and strip.clean("Work.docx", word(text), new=False)[1] == []


def test_an_office_file_that_cannot_be_opened_is_never_passed_and_any_other_file_is_left_alone() -> None:
    assert strip.clean("Work.docx", b"not a zip", new=True)[1] == ["file_unreadable"]
    assert strip.clean("Work.pdf", b"%PDF-1.7 bytes", new=True) == (b"%PDF-1.7 bytes", [])


# -- a new document leaves with nothing hidden in it ------------------------------------------------------------------

OTHER = "0F1E2D3C-4B5A-6978-8796-A5B4C3D2E1F0"
ADDIN = "http://schemas.microsoft.com/office/2011/relationships"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def started_from_another(prefix: str = "") -> bytes:
    """A paper of another matter, its words rewritten and all it hides left as it was."""
    p = prefix
    held = {
        "[Content_Types].xml": '<Types><Override PartName="/docProps/custom.xml" ContentType="c"/>'
        '<Override PartName="/customXml/itemProps1.xml" ContentType="x"/>'
        '<Override PartName="/word/recipientData.xml" ContentType="r"/>'
        '<Override PartName="/word/document.xml" ContentType="d"/></Types>',
        "_rels/.rels": f'<Relationships><Relationship Id="r1" Type="{RELS}/custom-properties" Target="docProps/custom.xml"/>'
        f'<Relationship Id="r2" Type="{RELS}/metadata/thumbnail" Target="docProps/thumbnail.jpeg"/>'
        f'<Relationship Id="r4" Type="{ADDIN}/webextensiontaskpanes" Target="/word/webextensions/taskpanes.xml"/>'
        f'<Relationship Id="r3" Type="{RELS}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'<Relationships><Relationship Id="r1" Type="{RELS}/customXml" Target="../customXml/item1.xml"/>'
        f'<Relationship Id="r2" Type="{RELS}/styles" Target="styles.xml"/>'
        f'<Relationship Id="r3" Type="{RELS}/settings" Target="settings.xml"/></Relationships>',
        "word/_rels/settings.xml.rels": f'<Relationships><Relationship Id="r1" Type="{RELS}/attachedTemplate" '
        'Target="file:///C:/Other%20Client.dotx" TargetMode="External"/>'
        f'<Relationship Id="r2" Type="{RELS}/recipientData" Target="recipientData.xml"/></Relationships>',
        "word/recipientData.xml": "<w:recipients>Other Client</w:recipients>",
        "word/webextensions/taskpanes.xml": "<wetp:taskpanes/>",
        "word/webextensions/_rels/taskpanes.xml.rels": f'<Relationships><Relationship Id="r1" Type="{ADDIN}/webextension" '
        'Target="webextension1.xml"/></Relationships>',
        "word/webextensions/webextension1.xml": f'<we:webextension id="{{{OTHER}}}"/>',
        "word/document.xml": "<w:document><w:body><w:p><w:r><w:t>Motion</w:t></w:r>"
        '<w:sdt><w:sdtPr><w:dataBinding w:xpath="/a" w:storeItemID="{x}"/></w:sdtPr><w:sdtContent><w:r><w:t>Kept words</w:t></w:r>'
        "</w:sdtContent></w:sdt></w:p></w:body></w:document>",
        "word/styles.xml": '<w:styles><w:style w:styleId="Body"/></w:styles>',
        "word/settings.xml": f'<w:settings><w:zoom w:percent="100"/><w:docVars><w:docVar w:name="Client" w:val="Other Client"/>'
        f'</w:docVars><w:attachedTemplate r:id="r1"/><w:mailMerge><w:query w:val="{OTHER}"/></w:mailMerge></w:settings>',
        "docProps/core.xml": f"<{p}coreProperties><{p}title>Other Client v. Roe</{p}title><{p}creator>A. Other</{p}creator>"
        f"<{p}lastModifiedBy>B. Other</{p}lastModifiedBy><{p}revision>4</{p}revision></{p}coreProperties>",
        "docProps/app.xml": "<Properties><Pages>3</Pages><Company>Other Client</Company><TitlesOfParts><vt:vector><vt:lpstr>"
        "Other Client v. Roe</vt:lpstr></vt:vector></TitlesOfParts></Properties>",
        "docProps/custom.xml": f'<Properties><property name="MatterId"><vt:lpwstr>{OTHER}</vt:lpwstr></property></Properties>',
        "docProps/thumbnail.jpeg": "a picture of Other Client",
        "customXml/item1.xml": f"<answers>{OTHER}</answers>",
        "customXml/itemProps1.xml": "<props/>",
        "customXml/_rels/item1.xml.rels": f'<Relationships><Relationship Id="r1" Type="{RELS}/customXmlProps" '
        'Target="itemProps1.xml"/></Relationships>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in held.items():
            z.writestr(zipfile.ZipInfo(name), text)
    return out.getvalue()


@pytest.mark.parametrize("prefix", ["", "cp:"])
def test_a_new_document_carries_nothing_of_the_paper_it_was_started_from(prefix: str) -> None:
    data, codes = strip.clean("Motion.docx", started_from_another(prefix), new=True)
    z = zipfile.ZipFile(io.BytesIO(data))
    everything = b"".join(z.read(n) for n in z.namelist())
    assert codes == [] and not [
        x for x in (b"Other", OTHER.encode(), b"customXml", b"thumbnail", b"recipient", b"webext") if x in everything
    ]
    body = z.read("word/document.xml")
    assert all(words in body for words in (b"Motion", b"Kept words"))  # not a word is lost
    assert b"styles.xml" in z.read("word/_rels/document.xml.rels") and b"w:zoom" in z.read("word/settings.xml")
    assert strip.clean("Motion.docx", data, new=True)[0] == data


def test_a_new_version_of_the_clients_own_document_keeps_what_it_holds() -> None:
    theirs = started_from_another()
    for own in (OTHER, OTHER.lower(), ""):  # its own matter, however the id is written; or none known
        assert strip.clean("Motion.docx", theirs, new=False, matter=own)[0] == theirs


HERE = "a1b2c3d4-0000-4000-8000-000000000001"


@pytest.mark.parametrize(
    "custom",
    [
        f'<property name="MatterId"><vt:lpwstr>{OTHER.lower()}</vt:lpwstr></property>',
        f"<op:property fmtid='{{x}}' pid='7' name='MatterId'>\n <vt:lpwstr>{OTHER}</vt:lpwstr></op:property>",
    ],
)
def test_a_new_version_that_says_it_is_another_matters_is_emptied_like_a_new_document(custom: str) -> None:
    """107 of 530 of our own saved Word files said so (counted 2026-12-29): each new version of one carried it on."""
    ours = _with(started_from_another(), "docProps/custom.xml", f"<Properties>{custom}</Properties>")
    data, codes = strip.clean("Motion.docx", ours, new=False, matter=HERE)
    assert codes == [] and data == strip.clean("Motion.docx", ours, new=True)[0] != ours


@pytest.mark.parametrize(
    "custom",
    [
        f'<property name="MatterId"><vt:lpwstr>{HERE}</vt:lpwstr></property>',
        f'<property name="MatterTypeId"><vt:lpwstr>{OTHER}_CA</vt:lpwstr></property>',
        '<property name="MatterId"><vt:lpwstr></vt:lpwstr></property>',
        "",
    ],
)
def test_a_new_version_that_names_this_matter_or_none_keeps_what_it_holds(custom: str) -> None:
    theirs = _with(started_from_another(), "docProps/custom.xml", f"<Properties>{custom}</Properties>")
    assert strip.clean("Motion.docx", theirs, new=False, matter=HERE)[0] == theirs


def _with(data: bytes, part: str, text: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as was, zipfile.ZipFile(out, "w") as now:
        for info in was.infolist():
            now.writestr(info, text if info.filename == part else was.read(info))
    return out.getvalue()


def test_a_real_word_file_still_opens_with_every_word_and_style() -> None:
    docx = pytest.importorskip("docx")
    made, out = docx.Document(), io.BytesIO()  # its own starter file holds stored XML data and a picture
    made.add_heading("Points", 1)
    made.add_table(1, 2).cell(0, 1).text = "$400"
    made.core_properties.author = "A. Other"
    made.save(out)
    data = strip.clean("Points.docx", out.getvalue(), new=True)[0]
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    again = docx.Document(io.BytesIO(data))
    assert not [n for n in names if n.startswith(("customXml", "docProps/thumb"))]
    assert again.paragraphs[0].style.name == "Heading 1" and again.tables[0].cell(0, 1).text == "$400"
    assert again.core_properties.author == ""


@pytest.mark.parametrize(
    ("name", "part", "xml"),
    [
        (
            "A.docx",
            "word/glossary/settings.xml",
            "<w:settings><w:docVars><w:docVar w:val='Other'/></w:docVars></w:settings>",
        ),
        (
            "A.docx",
            "word/footer1.xml",
            "<w:ftr><w:sdtPr><w:alias w:val='Other'/><w:tag w:val='Other'/></w:sdtPr></w:ftr>",
        ),
        ("A.docx", "package/services/metadata/core-properties/1.psmdcp", "<c><dc:creator>Other</dc:creator></c>"),
        ("A.xlsx", "xl/workbook.xml", "<workbook><x15ac:absPath url='C:\\Other\\'/><sheets/></workbook>"),
        ("A.pptx", "docProps/core.xml", "<c><dc:title>Other</dc:title></c>"),
    ],
)
def test_every_place_an_office_file_hides_it_is_emptied(name: str, part: str, xml: str) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(part, xml)
    assert b"Other" not in zipfile.ZipFile(io.BytesIO(strip.clean(name, out.getvalue(), new=True)[0])).read(part)
