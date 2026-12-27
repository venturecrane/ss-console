"""Hidden data out, and a full Social Security number stopped, on the bytes that would be saved. Every value is invented."""

from __future__ import annotations

import io
import time
import zipfile

import pytest

from eight import strip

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
    return office(f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>", **more)


def test_the_same_words_are_the_same_bytes_at_any_hour(monkeypatch: pytest.MonkeyPatch) -> None:
    first = word("The work.")
    later = time.time() + 7200
    monkeypatch.setattr(time, "time", lambda: later)
    assert word("The work.") == first


def test_a_clean_file_keeps_its_words_and_our_name_in_its_properties_goes() -> None:
    core = "<cp:coreProperties><dc:creator>Claude</dc:creator></cp:coreProperties>"
    data, codes = strip.clean("Work.docx", word("The work.", docProps__core=core))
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
    ],
)
def test_a_full_number_in_a_word_file_stops_it(body: str) -> None:
    assert strip.clean("Work.docx", word(body))[1] == ["ssn"]
    header = f"<w:hdr><w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:hdr>"
    assert strip.clean("Work.docx", word("The work.", word__header1=header))[1] == ["ssn"]


@pytest.mark.parametrize("text", ["xxx-xx-6789", "123-456-7890", "2026-01-05", "9123-45-67890"])
def test_what_only_looks_like_one_passes(text: str) -> None:
    assert not strip.has_ssn(text) and strip.clean("Work.docx", word(text))[1] == []


def test_an_office_file_that_cannot_be_opened_is_never_passed_and_any_other_file_is_left_alone() -> None:
    assert strip.clean("Work.docx", b"not a zip")[1] == ["file_unreadable"]
    assert strip.clean("Work.pdf", b"%PDF-1.7 bytes") == (b"%PDF-1.7 bytes", [])
