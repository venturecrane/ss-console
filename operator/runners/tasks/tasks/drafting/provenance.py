"""Which kind of discovery paper a file's own name says it is ("RFP1", "SROGs")."""

from __future__ import annotations

import re

from . import sets

_FORM_NAME = re.compile(r"(?i)\bf\s?rogs?\b|\bform\s+interrogator(?:y|ies)\b")


def words(name: str) -> str:
    """A file name as words: no extension, "_", "-" and "." as spaces, letters and digits apart ("RFP1")."""
    stem = re.sub(r"(?i)\.(?:docx?|pdf|rtf|txt|msg)$", "", name or "")
    spaced = re.sub(r"[_\-.]+", " ", stem)
    return " ".join(re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", spaced).split())


def name_kind(name: str) -> str | None:
    """The set type a file name names ("DIS RFP1", "Resp_RFP", "SROGs Set 2"), else None."""
    w = words(name)
    if _FORM_NAME.search(w):
        return "form_interrogatories"
    found = sets.variants(w)
    return found[0].key if found else None
