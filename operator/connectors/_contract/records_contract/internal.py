"""Our own and the firm's internal papers: never a record sent out, unless the request names one (ADR 0102).

Lifted from the records lane's ``jobs/records/rank.py`` (``internal`` and what it reads), so the lane and
the work runner's ``matter_records`` kind hold the same files back. ``rank`` imports every name here.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

_WORD = re.compile(r"[a-z0-9]+")

#: Our own and the firm's internal papers: never a record sent out, unless the
#: request names one ("the attorney notes re the MRI"). The shared default every
#: firm keeps: a firm's ``records-firm.yaml`` ADDS words and folders
#: (:class:`Marks`), and can never remove one of these.
_SEP = r"[\s_-]+"
_INTERNAL = re.compile(
    rf"\b(?:attorney{_SEP}notes?|notes?\s+re(?=[\s.:,;)]|$)|privileged|work{_SEP}product"
    rf"|internal(?!{_SEP}med)|smd|memo{_SEP}to{_SEP}file|drafts?)\b"
)


@dataclass(frozen=True)
class Marks:
    """One firm's own internal-paper marks, beside :data:`_INTERNAL`: words a
    file's name carries (``internal_name_words``) and whole folder names
    (``internal_folder_names``), from ``records-firm.yaml`` (``firm.py``)."""

    words: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()


#: No firm marks: the shared default alone.
NO_MARKS = Marks()


#: A letter or digit run in any script (``_`` is a separator, not a letter).
_ALNUM = re.compile(r"[^\W_]+")


def phrase(text: Any) -> str:
    """A firm mark's matching form, and a file name's or folder's: accents
    folded ("Privilégié" is "privilegie"), casefolded, every run of letters or
    digits joined by one space, so any other character (an apostrophe, a dot,
    "&", "_", "-") separates words: "Attorney's Eyes Only" is "attorney s
    eyes only" and "case.memo" is "case memo". Empty when the text has no
    letter or digit (``firm.py`` refuses such an entry)."""
    folded = "".join(
        c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c)
    ).casefold()
    return " ".join(_ALNUM.findall(folded))


def _has(text: str, mark: str) -> bool:
    """Does the :func:`phrase` ``text`` carry the phrase ``mark`` as whole words?"""
    return bool(mark) and f" {mark} " in f" {text} "


def names_folder(rec: dict[str, Any], folder: Any) -> bool:
    """Do the record's words name ``folder`` as a folder: its name followed by
    the word "folder" ("from the Discovery folder")? Only then do the folder's
    words frame a file's name (re-review of #4210: "the Banner ER records" is
    the ER part of Banner.pdf, never Banner.pdf because it sits in a folder ER)."""
    name = " ".join(_WORD.findall(str(folder or "").casefold()))
    if not name:
        return False
    asked = " ".join(_WORD.findall(str(rec.get("asked") or "").casefold()))
    return re.search(rf"\b{re.escape(name)} folder\b", asked) is not None


def _internal_folder(rec: dict[str, Any], folder: Any, folders: tuple[str, ...]) -> bool:
    """Is any folder of the path ``folder`` ("Medical/Attorney Work") one of the
    firm's internal folder names, whole and case-insensitive, and not a folder
    the record itself names (:func:`names_folder`)?"""
    wanted = {phrase(f) for f in folders} - {""}
    return any(
        phrase(seg) in wanted and not names_folder(rec, seg) for seg in str(folder or "").split("/") if phrase(seg)
    )


def internal(name: Any, rec: dict[str, Any], marks: Marks = NO_MARKS, folder: Any = "") -> bool:
    """Does the file's name mark it internal (:data:`_INTERNAL`, and the firm's
    own ``marks.words``) in words the record does not itself ask with, or does
    it sit in one of the firm's internal folders (``marks.folders``, by its
    ``folder`` path)? Such a file is never a records candidate. Read on the
    name as written, so "Notes Re-Evaluation" (a hyphen) and "Internal Med"
    are a clinic's words, not ours. A firm's words are matched on the
    :func:`phrase` of the name, the request's words on its phrase too."""
    text = str(name or "").casefold()
    found = {" ".join(_WORD.findall(m.group(0))) for m in _INTERNAL.finditer(text)}
    asked = " ".join(_WORD.findall(str(rec.get("asked") or "").casefold()))
    if any(re.search(rf"\b{re.escape(m)}\b", asked) is None for m in found):
        return True
    named, asked_phrase = phrase(name), phrase(rec.get("asked"))
    if any(_has(named, w) and not _has(asked_phrase, w) for w in {phrase(w) for w in marks.words}):
        return True
    return bool(marks.folders) and _internal_folder(rec, folder, tuple(marks.folders))


__all__ = ["NO_MARKS", "Marks", "internal", "names_folder", "phrase"]
