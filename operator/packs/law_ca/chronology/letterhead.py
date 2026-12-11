"""The provider names a record prints as its source at the head of its pages, read by code (2026-12-11).

An exhibit's title is chosen by code from the names the job saw (``provider_titles.titles``). No title may need
the agent's proposal: a therapist whose name was printed at the head of every page of her three files, in no
visit row and no label, was titled only in runs whose agent proposed her. Code reads such names itself, here.

``names(pages, lower)`` reads, from the head of each page (its first HEAD_LINES lines), only text a page prints
as its source, never a section heading or a form's field:

* **a provider field**: ``Label: value`` whose label names who gave the care (``PROVIDER_LABEL``: provider,
  therapist, clinician, rendering, attending...); its value is the name. Any other ``Label: value``
  ("Department: ...", "Class: ...") is a form's field and gives nothing;
* **a letterhead**: a line with an address or a phone on it or on the line after it (``provider_merge.contacts``),
  the name being the part of the line before them; never a fax transmission header (a time or a page count on
  the line), and never a fax service's own name;
* **a bare full name**: a line that is only a person's name, two to four capitalised words, or that name and a
  credential.

Every name read must be a NAME by a test of the job's own text, not a list of words: it carries a proper word,
one the job's pages never print in lowercase (``lower``: every word they do). "Past Medical History", "ED Care
Timeline", "Fax Services" and "Hospital INFO" are made of words the pages also print in lowercase prose; "Mercy",
"Marshall" and a person's surname are not. A bare name passes only if every one of its words is proper.

A name read here is only a candidate: ``titles`` takes it only where it is printed on every member file of an
exhibit, a shut name (a stamp, the client's, a form's title) never titles, and rules 1 and 2 still choose.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from packs.law_ca.chronology import provider_merge as PM
from records_contract import providers as PR

#: The lines at the head of a page where a letterhead, a running header or a provider field sits.
HEAD_LINES = 6
#: A name's length, in words.
MAX_WORDS = 8
#: A field label naming who gave the care: its value is a provider's name.
PROVIDER_LABEL = re.compile(
    r"(?i)^(?:(?:treating|rendering|attending|referring|primary|performing|supervising)\s+)?"
    r"(?:provider|therapist|clinician|counsel(?:or|lor)|physician|practitioner|doctor|rendering|attending|"
    r"seen\s+by|treated\s+by|signed\s+by)(?:\s+name)?$"
)
_FIELD = re.compile(r"^(?P<label>[A-Za-z][A-Za-z .'/&-]{0,40}?)\s*:\s*(?P<value>\S.*)$")
_PERSON = re.compile(rf"^(?P<name>{PR.NAME}?)(?:,?\s+(?:{PR.CRED})\.?)?$")
_SPLIT = re.compile(r"\s{2,}|\t|\s[|•·]\s")
_WORD = re.compile(r"[A-Za-z][A-Za-z'&-]*")


def lowercase_words(pages: Iterable[str]) -> set[str]:
    """Every word ``pages`` print in lowercase: the job's ordinary vocabulary, against which a name is proper."""
    return {w for p in pages for w in _WORD.findall(p or "") if w.islower()}


def _clean(text: str) -> str:
    return " ".join(text.split()).strip(" -:;,.|()")


def _proper(word: str, lower: set[str]) -> bool:
    return len(word) >= 2 and word[0].isupper() and word.casefold() not in lower


def _name(text: str, lower: set[str], person_only: bool = False) -> str | None:
    """``text`` as a name when it is one by the module's test, else None."""
    name = _clean(text)
    words = _WORD.findall(name)
    if not 2 <= len(words) <= MAX_WORDS or re.search(r"\d", name) or _SENDER.search(name):
        return None
    if person_only:
        m = _PERSON.match(name)
        person = _WORD.findall(m["name"]) if m else []
        ok = 2 <= len(person) <= 4 and all(w[0].isupper() and not w.isupper() and _proper(w, lower) for w in person)
        return name if ok else None
    return name if any(_proper(w, lower) for w in words) else None


#: A transmission header, the line a sending fax machine stamps: a time of day or a page count on it.
_TRANSMISSION = re.compile(r"(?i)\b\d{1,2}:\d{2}\b|\bpage\s+\d+\s+(?:of|/)\s*\d+\b")
#: The word a transmission service names itself by: a name carrying it is the sender's service, never a provider.
_SENDER = re.compile(r"(?i)\b(?:e-?)?fax\b")


def _contact(text: str) -> bool:
    """An address or a phone on ``text``, never on a fax transmission header (its sender's number is no
    letterhead, 2026-12-11)."""
    return not _TRANSMISSION.search(text) and any(c.startswith(("phone:", "address:")) for c in PM.contacts(text))


def _before_contact(line: str) -> str:
    """The part of a letterhead line before its address or phone."""
    m = re.search(r"\(?\b\d", line)
    return line[: m.start()] if m else line


def _from_line(line: str, after: str, lower: set[str]) -> set[str]:
    out: set[str] = set()
    for segment in _SPLIT.split(line):
        seg = _clean(segment)
        field = _FIELD.match(seg)
        if field:
            if PROVIDER_LABEL.match(_clean(field["label"])):
                got = _name(field["value"], lower)
                out |= {got} if got else set()
            continue  # any other "Label: value" is a form's field, never a name
        bare = _name(seg, lower, person_only=True)
        if bare and _clean(segment) == _clean(line):
            out.add(bare)
    if not _FIELD.match(_clean(line)) and (_contact(line) or _contact(after)):
        for part in re.split(r"\s*,\s*", _before_contact(line)):
            got = _name(part, lower)
            out |= {got} if got else set()
    return out


def names(pages: Iterable[str], lower: set[str]) -> set[str]:
    """The provider names ``pages`` print at their heads as their source (the module's rule)."""
    out: set[str] = set()
    for page in pages:
        lines = [ln for ln in (page or "").splitlines() if ln.strip()][: HEAD_LINES + 1]
        for i, line in enumerate(lines[:HEAD_LINES]):
            out |= _from_line(line, lines[i + 1] if i + 1 < len(lines) else "", lower)
    return out


__all__ = ["HEAD_LINES", "MAX_WORDS", "PROVIDER_LABEL", "lowercase_words", "names"]
