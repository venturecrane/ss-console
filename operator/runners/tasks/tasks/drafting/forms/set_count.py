"""The set number of a new set of form interrogatories, counted by code from the
matter's own files (2026-12-13).

Every earlier set of form interrogatories (a DISC-001, by its printed text)
from our client to this answering party counts: a caption line names a party
only when its name is exactly that party's, once the caption's grammar is set
aside ("Plaintiff ...", ", an individual", "et al.", a possessive: ``bare_name``);
a line that shares a name word but is not exact (a middle initial) holds; a line
that shares none is another party's (``party_match``). Each one is read through its
own layout (``firm_blank``): who asks, who answers, its set number. None found:
Set One. Found sets numbered one to N: N + 1. A DISC-001 in the matter that
cannot be read (a scan, a flattened print, an uncatalogued revision), a set
whose parties or number cannot be read, or numbers with a gap holds as
``form_set_number_unsure``: a set may already have been served that the count
cannot see. A set served but not in the matter's files is not seen at all
(named risk).

The number is written in the firm's own style, the one most of its stocked
sets use: a word in capitals ("ONE"), a word with a capital ("One"), or a digit
("1"); no strict majority holds.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from document_deliverables.matter_file.papers import pdf as matter_pdf
from . import firm_blank
from .caption import joined, same_name
from .stocked import Hold, Stocked, catalogue_of, read
from .stocked import LEDGER_REVISION

UNSURE = "form_set_number_unsure"
WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
FORM_ID = "DISC-001"


@dataclass(frozen=True)
class SetNumber:
    number: int
    text: str  # as the firm writes it
    earlier: int  # earlier sets found


def number_of(text: str) -> int | None:
    t = " ".join(text.split()).casefold()
    if t.isdigit():
        return int(t) or None
    return WORDS.index(t) + 1 if t in WORDS else None


def style_of(text: str) -> str | None:
    t = " ".join(text.split())
    if t.isdigit():
        return "digit"
    if t.casefold() not in WORDS:
        return None
    return "upper" if t.isupper() else "title" if t[:1].isupper() and t[1:].islower() else "lower"


def written(n: int, style: str) -> str:
    if style == "digit" or n > len(WORDS):
        return str(n)
    w = WORDS[n - 1]
    return {"upper": w.upper(), "title": w.capitalize()}.get(style, w)


def firm_style(stocked: Sequence[Stocked]) -> str | None:
    styles = [s for s in (style_of(r.values.get("set_number", "")) for r in map(read, stocked) if r) if s]
    ranked = Counter(styles).most_common()
    if not ranked or (len(ranked) > 1 and ranked[0][1] == ranked[1][1]):
        return None
    return ranked[0][0]


def _is_form(pdf: bytes) -> bool | None:
    """True when a page prints the form id, False when none does, None when unreadable."""
    if not pdf.startswith(b"%PDF-"):
        return False
    try:
        return any(FORM_ID in t for t in matter_pdf.page_texts(pdf))
    except Exception:  # noqa: BLE001 - an unreadable PDF is a doubt, never "no set"
        return None


#: A name word: three letters or more (initials and "an" are not names to tell parties apart by).
_WORD = re.compile(r"[^\W\d_]{3,}")
SAME, OTHER, UNCLEAR = "same", "other", "unclear"


def _words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(text or "")}


#: A party's role in a caption, as courts print it before a name: "Plaintiff",
#: "Defendants", "Cross-Complainant", "Plaintiff and Cross-Defendant",
#: "Petitioner/Respondent". The caption's grammar, never a party's name.
_ROLE = r"(?:cross[- ]?)?(?:plaintiff|defendant|complainant|petitioner|respondent|claimant)s?"
_LEAD_ROLE = re.compile(rf"(?i)^\s*{_ROLE}(?:\s*(?:and|/|&|,)\s*{_ROLE})*\s*[,:]?\s+")
_TRAIL = re.compile(r"(?i)\s*,?\s*(?:an individual|et\.?\s*al\.?)\s*$")
_POSSESSIVE = re.compile(r"(?i)(?<=\w)['\u2019]s?\b")


def bare_name(text: str) -> str:
    """A caption line's party name without the caption's grammar around it: a
    leading role ("Plaintiff ...", "Defendant and Cross-Complainant ..."), a
    trailing ", an individual" or "et al.", a possessive ("CLIENT'S")."""
    t = " ".join((text or "").split())
    while True:
        cut = _TRAIL.sub("", _LEAD_ROLE.sub("", t))
        if cut == t:
            return _POSSESSIVE.sub("", t).strip(" ,")
        t = cut


def party_match(field: str, names: Sequence[str]) -> str:
    """Whether a caption line is one of ``names``, each read as its ``bare_name``:
    ``same`` only when the bare names are exactly equal (case, spacing and full
    stops aside); ``other`` only when they share no name word (plainly another
    party's); else ``unclear``: a middle initial, a different spelling, a name
    run on to another, which may be the same party and may not."""
    line = bare_name(field)
    bare = [bare_name(n) for n in names if n.strip()]
    if any(n and same_name(line, n) for n in bare):
        return SAME
    mine = set().union(*(_words(n) for n in bare)) if bare else set()
    return UNCLEAR if _words(line) & mine else OTHER


def earlier_set(pdf: bytes, clients: Sequence[str], answering: str) -> int | None | Hold:
    """This file's set number when it is our client's set to this party; None
    when it is not such a set; a hold when that cannot be told."""
    form = _is_form(pdf)
    if form is None:
        return Hold(UNSURE)
    if not form:
        return None
    rev = firm_blank.revision(pdf)
    cat = catalogue_of(LEDGER_REVISION.get(rev or "", ""))
    if cat is None:
        return Hold(UNSURE)
    try:
        values = firm_blank.read_copy(pdf, cat).values
    except firm_blank.FirmBlankError:
        return Hold(UNSURE)
    asking, answered, num = (values.get(r, "") for r in ("asking_party", "answering_party", "set_number"))
    if not any(v.strip() for v in (asking, answered, num)):
        return None  # a blank copy kept in the file, not a served set
    if not asking.strip() or not answered.strip():
        return Hold(UNSURE, roles=("asking_party", "answering_party"))
    ours = party_match(asking, [*clients, joined(clients)])
    them = party_match(answered, [answering])
    if OTHER in (ours, them):
        return None  # plainly another party's set
    if UNCLEAR in (ours, them):
        return Hold(
            UNSURE, roles=tuple(r for r, m in (("asking_party", ours), ("answering_party", them)) if m == UNCLEAR)
        )
    n = number_of(num)
    return n if n is not None else Hold(UNSURE, roles=("set_number",))


def count(
    matter_files: Sequence[bytes], clients: Sequence[str], answering: str, stocked: Sequence[Stocked]
) -> SetNumber | Hold:
    """The new set's number, as the firm writes it, or ``form_set_number_unsure``."""
    found: list[int] = []
    for pdf in matter_files:
        got = earlier_set(pdf, clients, answering)
        if isinstance(got, Hold):
            return got
        if got is not None:
            found.append(got)
    numbers = sorted(set(found))
    if numbers != list(range(1, len(numbers) + 1)):
        return Hold(UNSURE, roles=("set_number",))
    style = firm_style(stocked)
    if style is None:
        return Hold(UNSURE, roles=("set_number",))
    n = len(numbers) + 1
    return SetNumber(n, written(n, style), len(numbers))


__all__ = [
    "UNSURE",
    "bare_name",
    "party_match",
    "SetNumber",
    "count",
    "earlier_set",
    "firm_style",
    "number_of",
    "style_of",
    "written",
]
