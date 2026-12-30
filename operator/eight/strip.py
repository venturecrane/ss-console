"""What must never leave with a finished document: hidden data in an Office file, taken out, and a full Social Security
number in a Word file or a message, stopped. Settled on the bytes that will be saved, before anything is saved."""

from __future__ import annotations

import html
import io
import re
import zipfile

from records_contract import dashes, file_marks, hidden

SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
#: A word processor may write a number's hyphens as any of these, and it still reads as the number.
_HYPHENS = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2212"), "-")
#: Where the words before and after are not one run of text: a paragraph, a cell, a tab, a line break.
_BREAK = re.compile(r"</(?:\w+:)?(?:p|si|is|c|tc)>|<(?:\w+:)?(?:tab|br|cr)\b[^>]*>")
_HYPHEN_TAG, _TAG = re.compile(r"<w:noBreakHyphen\b[^>]*>"), re.compile(r"<[^>]*>")
SAY = {
    "ssn": "holds a full Social Security number: write its last four digits only.",
    "file_unreadable": "does not open: make it again.",
    file_marks.CODE: "holds a mark of our own tools in its words or its style names: take it out.",
}


def has_ssn(text: str) -> bool:
    return bool(SSN.search(text.translate(_HYPHENS)) or dashes.search(SSN, text))


def _words(data: bytes) -> str | None:
    """Every word in an Office file, headers, notes and comments too; None for one that cannot be opened. A number is
    often split over several runs of one paragraph, so the tags go and the runs join."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")]
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return None
    return html.unescape("\n".join(_TAG.sub("", _HYPHEN_TAG.sub("-", _BREAK.sub("\n", part))) for part in parts))


def clean(name: str, data: bytes, new: bool, matter: str = "") -> tuple[bytes, list[str]]:
    """The bytes to save and the codes (:data:`SAY`) that stop them being saved. Our own marks go from any Office file;
    what another matter's paper left hidden in it goes too (records_contract ``hidden.as_saved``)."""
    data = hidden.as_saved(data, matter, new)
    if not file_marks.is_office(name):
        return data, []
    if (words := _words(data)) is None:
        return data, ["file_unreadable"]
    data = file_marks.scrub(data)
    codes = [file_marks.CODE] if file_marks.left_after_scrub(data) else []
    return data, codes + (["ssn"] if file_marks.is_word(name) and has_ssn(words) else [])
