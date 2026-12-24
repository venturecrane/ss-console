"""What must never leave with a finished document: hidden data in an Office file, taken out, and a full Social Security
number, stopped. Both are settled on the bytes that will be saved, before anything is saved."""

from __future__ import annotations

import html
import io
import re
import zipfile
from pathlib import Path

from records_contract import file_marks

SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
#: A word processor may write a number's hyphens as any of these, and it still reads as the number.
_HYPHENS = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2212"), "-")
#: Where the words before and after are not one run of text: a paragraph, a cell, a tab, a line break.
_BREAK = re.compile(r"</(?:\w+:)?(?:p|si|is|c|tc)>|<(?:\w+:)?(?:tab|br|cr)\b[^>]*>")
_HYPHEN_TAG, _TAG = re.compile(r"<w:noBreakHyphen\b[^>]*>"), re.compile(r"<[^>]*>")
_PLAIN = frozenset({".txt", ".csv", ".md", ".html", ".htm", ".rtf", ".eml"})


def has_ssn(text: str) -> bool:
    return bool(SSN.search(text.translate(_HYPHENS)))


def _office_words(data: bytes) -> str | None:
    """Every word in an Office file, headers, notes and comments too; None for one that cannot be opened. A number is
    often split over several runs of one paragraph, so the tags go and the runs join."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")]
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return None
    joined = (_TAG.sub("", _HYPHEN_TAG.sub("-", _BREAK.sub("\n", part))) for part in parts)
    return html.unescape("\n".join(joined))


def clean(name: str, data: bytes) -> tuple[bytes, list[str]]:
    """The bytes to save, hidden data out of an Office file, and the codes that stop them being saved at all."""
    office = file_marks.is_office(name)
    if not office and not zipfile.is_zipfile(io.BytesIO(data)):
        text = data.decode("utf-8", "replace") if Path(name).suffix.lower() in _PLAIN else ""
        return data, ["ssn_in_file"] if has_ssn(text) else []
    words = _office_words(data)
    if words is None:
        return data, ["file_unreadable"]
    if office:
        data = file_marks.scrub(data)
    codes = [file_marks.CODE] if office and file_marks.left_after_scrub(data) else []
    return data, codes + (["ssn_in_file"] if has_ssn(words) else [])
