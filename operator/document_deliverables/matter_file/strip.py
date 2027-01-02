"""What must never leave with a finished document: hidden data in an Office file, taken out, and a full Social Security
number in a Word file or a message, stopped. Settled on the bytes that will be saved, before anything is saved."""

from __future__ import annotations

from records_contract import file_marks, hidden
from records_contract.office_words import has_ssn as has_ssn
from records_contract.office_words import words as _words

SAY = {
    "ssn": "holds a full Social Security number: write its last four digits only.",
    "file_unreadable": "does not open: make it again.",
    file_marks.CODE: "holds a mark of our own tools in its words or its style names: take it out.",
}


def clean(name: str, data: bytes, new: bool, matter: str = "") -> tuple[bytes, list[str]]:
    """The bytes to save and the codes (:data:`SAY`) that stop them being saved. Our own marks go from any Office file;
    what another matter's paper left hidden in it goes too (records_contract ``hidden.as_saved``)."""
    data = hidden.as_saved(data, matter, new)
    if not file_marks.is_office(name):
        return data, []
    if (words := _words(data)) is None:
        return data, ["file_unreadable"]
    data = file_marks.scrub(data)
    stops = {file_marks.CODE: file_marks.left_after_scrub(data), "ssn": file_marks.is_word(name) and has_ssn(words)}
    return data, [code for code, found in stops.items() if found]
