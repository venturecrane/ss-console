"""Every word an Office file holds, and whether words hold a full Social Security number. Standard library only."""

from __future__ import annotations

import html
import io
import re
import zipfile

from . import dashes

SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
#: A word processor may write a number's hyphens as any of these, and it still reads as the number.
_HYPHENS = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2212"), "-")
#: Where the words before and after are not one run of text: a paragraph, a cell, a tab, a line break.
_BREAK = re.compile(r"</(?:\w+:)?(?:p|si|is|c|tc)>|<(?:\w+:)?(?:tab|br|cr)\b[^>]*>")
_HYPHEN_TAG, _TAG = re.compile(r"<w:noBreakHyphen\b[^>]*>"), re.compile(r"<[^>]*>")


def has_ssn(text: str) -> bool:
    return bool(SSN.search(text.translate(_HYPHENS)) or dashes.search(SSN, text))


def words(data: bytes) -> str | None:
    """Every word in an Office file, headers, notes and comments too; None for one that cannot be opened. A number is
    often split over several runs of one paragraph, so the tags go and the runs join."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")]
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
        return None
    return html.unescape("\n".join(_TAG.sub("", _HYPHEN_TAG.sub("-", _BREAK.sub("\n", part))) for part in parts))


__all__ = ["SSN", "has_ssn", "words"]
