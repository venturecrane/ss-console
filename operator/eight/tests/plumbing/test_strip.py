"""Hidden data out, and a full Social Security number stopped, on the bytes that would be saved."""

from __future__ import annotations

import io
import zipfile

import pytest

from eight.plumbing import strip

NUMBER = "123-45-6789"


def office(body: str, part: str = "word/document.xml", **more: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(part, body)
        for name, text in more.items():
            z.writestr(name.replace("__", "/") + ".xml", text)
    return out.getvalue()


def word(text: str, **more: str) -> bytes:
    return office(f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>", **more)


def test_a_clean_file_goes_through_with_its_words() -> None:
    data, codes = strip.clean("Work.docx", word("The work."))
    assert codes == [] and "The work." in zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


def test_our_own_name_in_the_properties_is_taken_out() -> None:
    core = "<cp:coreProperties><dc:creator>Claude</dc:creator></cp:coreProperties>"
    data, codes = strip.clean("Work.docx", word("The work.", docProps__core=core))
    assert codes == [] and b"Claude" not in zipfile.ZipFile(io.BytesIO(data)).read("docProps/core.xml")


@pytest.mark.parametrize(
    "body",
    [
        NUMBER,
        "123-</w:t></w:r><w:r><w:t>45-6789",  # one number over two runs
        "123<w:noBreakHyphen/>45<w:noBreakHyphen/>6789",
        "123\u201145\u20116789",
    ],
)
def test_a_full_number_in_a_word_file_stops_it(body: str) -> None:
    assert strip.clean("Work.docx", word(body))[1] == ["ssn_in_file"]


def test_a_number_in_a_header_or_a_spreadsheet_stops_it() -> None:
    header = f"<w:hdr><w:p><w:r><w:t>{NUMBER}</w:t></w:r></w:p></w:hdr>"
    assert strip.clean("Work.docx", word("The work.", word__header1=header))[1] == ["ssn_in_file"]
    cells = office(f"<sst><si><t>{NUMBER}</t></si></sst>", "xl/sharedStrings.xml")
    assert strip.clean("Work.xlsx", cells)[1] == ["ssn_in_file"]
    assert strip.clean("Work.csv", f"a,{NUMBER}\n".encode())[1] == ["ssn_in_file"]


@pytest.mark.parametrize("text", ["xxx-xx-6789", "123-456-7890", "2026-01-05", "9123-45-67890"])
def test_what_only_looks_like_one_passes(text: str) -> None:
    assert not strip.has_ssn(text) and strip.clean("Work.docx", word(text))[1] == []


def test_two_cells_are_never_read_as_one_number() -> None:
    cells = office("<sst><si><t>123-45-</t></si><si><t>6789</t></si></sst>", "xl/sharedStrings.xml")
    assert strip.clean("Work.xlsx", cells)[1] == []


def test_an_office_file_that_cannot_be_opened_is_never_passed() -> None:
    assert strip.clean("Work.docx", b"not a zip")[1] == ["file_unreadable"]


def test_a_file_with_no_text_to_read_is_left_as_it_is() -> None:
    assert strip.clean("Work.pdf", b"%PDF-1.7 bytes") == (b"%PDF-1.7 bytes", [])
