"""The provider names a record prints at the head of its pages, read by code (2026-12-11).

An exhibit's title is chosen by code from the names the job saw (``provider_groups.titles``). Until this module
those were code's first-pass names, the providers and page labels code read, and the names the agent proposed:
a therapist whose name was printed at the head of every page of her three files, but named in no visit row and
no label, was titled only in a run whose agent happened to propose her name, and "Unattributed Records" in a
run where it did not. No title may need the agent: code reads the names itself, here.

``names(pages)``: from the head of each page (its first HEAD_LINES lines, where a letterhead or a running header
sits), every segment that reads as a provider:

* a person and a credential, "Name, LMFT" (the credentials of ``records_contract.providers.CRED``, in capitals),
  and the person alone;
* a facility: a few words carrying a facility word ("Center", "Clinic", "Therapy"...) and at least one proper
  word that is neither a facility word nor a word of a document's own title ("Progress Note", "Emergency
  Department Record" and "Physical Therapy Evaluation" name a page, not a provider).

A name read here is only a candidate: ``titles`` takes it only where it is printed on every member file of an
exhibit, a stamp or a name holding the client's never titles, and rules 1 and 2 still choose.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from records_contract import providers as PR

#: The lines at the head of a page where a letterhead or running header sits.
HEAD_LINES = 6
#: A facility name's length, in words.
MAX_WORDS = 8

#: Words of a document's or a page's own title: a header made only of these and facility words names the page.
DOC_WORDS = frozenset(
    "record records note notes report reports evaluation progress visit visits patient summary discharge history "
    "physical form forms page date encounter assessment plan order orders result results name dob information "
    "chart office admission consultation consult procedure operative daily initial final follow up treatment "
    "of and the for to at in on by with re".split()
)

#: A person and a credential, the credential set apart and written as credentials are, in capitals
#: (``providers.NAME_CRED`` reads case-blind, so "Emergency Department Record" ends in "RD" there).
_PERSON = re.compile(rf"^(?P<name>{PR.NAME}?),?\s+(?:{PR.CRED})\.?$")
_SPLIT = re.compile(r"\s{2,}|\t|\s[|•·]\s")
_PART = re.compile(r"\s*,\s*")


def _clean(text: str) -> str:
    return " ".join(text.split()).strip(" -:;,.|")


def _facility(part: str) -> str | None:
    """``part`` when it reads as a facility's name, else None."""
    words = part.split()
    if not 2 <= len(words) <= MAX_WORDS or re.search(r"\d", part) or not PR.FACILITY_WORD.search(part):
        return None
    proper = [w for w in re.findall(r"[A-Za-z][A-Za-z'&-]*", part)
              if w[0].isupper() and not PR.FACILITY_WORD.fullmatch(w) and w.casefold() not in DOC_WORDS]  # fmt: skip
    if not proper or any(w[0].islower() and w.casefold() not in DOC_WORDS for w in words):
        return None
    return part


def _from_segment(segment: str) -> set[str]:
    seg = _clean(segment)
    if not seg:
        return set()
    m = _PERSON.match(seg)
    if m:
        person = _clean(m["name"])
        words = re.findall(r"[A-Za-z]+", person)
        if 2 <= len(words) <= 4 and not any(PR.FACILITY_WORD.fullmatch(w) or w.casefold() in DOC_WORDS for w in words):
            return {seg, person}
    out = set()
    for part in _PART.split(seg):
        hit = _facility(_clean(part))
        if hit:
            out.add(hit)
    return out


def names(pages: Iterable[str]) -> set[str]:
    """The provider names printed at the head of ``pages`` (the module's rule)."""
    out: set[str] = set()
    for page in pages:
        lines = [ln for ln in (page or "").splitlines() if ln.strip()][:HEAD_LINES]
        for line in lines:
            for segment in _SPLIT.split(line):
                out |= _from_segment(segment)
    return out


__all__ = ["DOC_WORDS", "HEAD_LINES", "MAX_WORDS", "names"]
