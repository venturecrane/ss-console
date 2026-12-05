"""A letter's foot, read from the blocks after its closing: the firm's
signature lines, each signer, the initials, enclosure and cc lines, and the
trailing lines that are none of these (a note, a second page).

A labelled line is its label's (a "cc:" line is cc whatever follows it). A
firm line is one with firm words ("LLP", "Law Group", "&", "P.A.", "Ltd."),
or one in capitals over a separate line that names a person; a capitals line
over a short title line ("Partner") is the signer, however often the firm's
letters repeat it.

``letter.read`` calls ``tail`` then ``signer``; a stop comes back as a
``Stop`` (code, block id) the reader turns into its ``Unread``. Pure code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ...court_words import GENERATIONAL
from .model import Block

_INITIALS = re.compile(r"^[A-Za-z]{2,4}\s*[/:]\s*[A-Za-z]{2,4}$")
CC_LABEL = re.compile(r"^(?:b?cc\s*[:.]?|c\s*:|cop(?:y|ies) to\s*:?)(?=\s|$)", re.I)
ENC_LABEL = re.compile(r"^(enclosures?|encl?\.|encls\.|attachments?)(?=\s|:|$|\()", re.I)
FIRM_WORDS = re.compile(
    r"\b(llp|llc|pllc|p\.?c\.?|p\.?a\.?|apc|a\.?p\.?c\.?|ltd|chartered|corporation|law|firm|group|associates|attorneys|lawyers)\b"
    r"|&",
    re.I,
)
#: A line under a signature that is a note about the letter, never the signer's.
_NOTE = re.compile(r"\b(dictated|transcribed|not read|in (?:his|her|their) absence|signed (?:for|on behalf))\b", re.I)
#: Words a title line carries and a person's name does not.
_TITLE_WORDS = re.compile(
    r"\b(attorneys?|lawyer|partner|associate|counsel|esq|esquire|paralegal|principal|shareholder|member|director|"
    r"president|manag\w*|senior|legal|assistant|secretary|clerk|founder|owner|officer|agent|adjuster|specialist|litigat\w*|chair\w*)\b",
    re.I,
)
_ID = re.compile(r"^[pt](\d+)")
#: The most lines a firm's signature block (name and the words under it) runs to.
FIRM_LINES = 3
#: The most lines a signer's block runs to: the name and its title lines
#: (title, firm, direct line, email, bar number).
SIGNER_LINES = 6
#: Words a line may end on with a stop and still be no sentence ("Esq.", "Ltd.").
_ABBREVIATIONS = GENERATIONAL | frozenset(
    {"esq", "inc", "ltd", "co", "corp", "llc", "llp", "pc", "pa", "apc", "no", "st"}
)

#: (firm ids, each signer's ids, trailing ids).
Signed = tuple[list[str], list[list[str]], list[str]]


@dataclass(frozen=True)
class Stop:
    """Why the foot could not be read, and the block it stopped at."""

    code: str
    block_id: str | None


def index_of(bid: str) -> int:
    """The body position of a body block id (``p7``, ``t3.r1``)."""
    m = _ID.match(bid)
    return -1 if m is None else int(m.group(1))


def _tail_kind(text: str) -> str | None:
    """A labelled line is its label's ("cc: Ann" is cc); only an unlabelled
    line is told by shape (typist's initials)."""
    if CC_LABEL.match(text):
        return "cc"
    if ENC_LABEL.match(text):
        return "enc"
    return "initials" if _INITIALS.match(text) else None


def tail(after: list[Block]) -> tuple[int, dict[str, list[str]]]:
    """Where the initials, cc and enclosure lines start, and their ids by part.
    A cc or enclosure line's continuation is a line straight under it; the
    first line that is neither, and every line after it, is ``trailer``."""
    start = next((k for k, b in enumerate(after) if _tail_kind(b.text)), len(after))
    parts: dict[str, list[str]] = {"initials": [], "cc": [], "enc": [], "trailer": []}
    last: str | None = None
    prev: Block | None = None
    for k, b in enumerate(after[start:]):
        joined = last in ("cc", "enc") and prev is not None and index_of(b.id) - index_of(prev.id) <= 1
        kind = _tail_kind(b.text) or (last if joined else None)
        if kind is None:
            parts["trailer"] = [x.id for x in after[start + k :]]
            break
        parts[kind].append(b.id)
        last, prev = kind, b
    return start, parts


def ends_sentence(text: str) -> bool:
    """The line ends a sentence: a closing stop, unless on an abbreviation
    ("Esq.", "P.C.", "Ltd.", an initial "J.")."""
    t = " ".join(text.split())
    if not t or t[-1] not in ".?!":
        return False
    if t[-1] != ".":
        return True
    word = t.rsplit(" ", 1)[-1].rstrip(".").lstrip("(,")
    abbreviated = "." in word or word.lower().replace(",", "") in _ABBREVIATIONS
    return not (abbreviated or (len(word) == 1 and word.isupper()))


def is_name(text: str) -> bool:
    """A line a signer's name could be: short, no label, number or address."""
    t = " ".join(text.split())
    if not t or len(t) > 60 or len(t.split()) > 7 or any(c in t for c in ":@") or any(c.isdigit() for c in t):
        return False
    return (t[0].isupper() or t.startswith("/s/")) and not ends_sentence(t)


def _caps(b: Block) -> bool:
    letters = [c for c in b.text if c.isalpha()]
    return b.caps or (bool(letters) and all(c.isupper() for c in letters))


def person_name(text: str) -> bool:
    """A line that names a person: a name's shape, two to five words, no
    firm word and no title word ("Partner", "Attorney"); a suffix after a
    comma ("Alex Sample, Esq.") is left off."""
    t = " ".join(text.split()).removeprefix("/s/").strip().split(",", 1)[0]
    words = t.split()
    return is_name(t) and 2 <= len(words) <= 5 and not FIRM_WORDS.search(t) and not _TITLE_WORDS.search(t)


def _title_under(run: list[Block], k: int) -> bool:
    """The line under the run's line ``k`` is a title line: a title word
    ("Partner", "Associate") and no firm word, read before any comma as
    ``person_name`` reads a name ("Alex Sample, Esq." names a person)."""
    if k + 1 >= len(run):
        return False
    below = run[k + 1].text.split(",", 1)[0]
    return bool(_TITLE_WORDS.search(below)) and not FIRM_WORDS.search(below)


def _firm_at(run: list[Block], k: int) -> bool:
    """The run's line ``k`` is a firm line: firm words, or capitals over a
    separate line naming a person (never over a title line: that is a signer)."""
    if FIRM_WORDS.search(run[k].text):
        return True
    return _caps(run[k]) and not _title_under(run, k) and k + 1 < len(run) and person_name(run[k + 1].text)


def _is_title(text: str) -> bool:
    t = " ".join(text.split())
    return 0 < len(t) <= 60 and not ends_sentence(t) and not _NOTE.search(t)


def _block_len(run: list[Block]) -> int:
    """How many of a run's lines are the signer's: the name, then title lines
    (short, not a sentence, no note about the letter), at most ``SIGNER_LINES``."""
    n = 1
    while n < min(len(run), SIGNER_LINES) and _is_title(run[n].text):
        n += 1
    return n


def _runs(closing: Block, sign: list[Block]) -> list[list[Block]]:
    """The lines under the closing in runs split by empty paragraphs; the
    first run is the lines straight under the closing (possibly none)."""
    runs: list[list[Block]] = [[]]
    prev = closing
    for b in sign:
        if index_of(b.id) - index_of(prev.id) > 1:
            runs.append([])
        runs[-1].append(b)
        prev = b
    return runs


def _signers(rest: list[list[Block]]) -> tuple[list[list[str]], list[str]]:
    """Each signer's ids and the trailing ids. A run after the first is a
    further signer only when it opens with a name and is no longer than a
    signer's block; the first run that is not, and all after it, trail."""
    signers: list[list[str]] = []
    for k, run in enumerate(rest):
        if k and (len(run) > SIGNER_LINES or not is_name(run[0].text)):
            return signers, [b.id for r in rest[k:] for b in r]
        n = _block_len(run)
        signers.append([b.id for b in run[:n]])
        if n < len(run):
            return signers, [b.id for b in run[n:]] + [b.id for r in rest[k + 1 :] for b in r]
    return signers, []


def _firm_lead(run: list[Block]) -> int:
    """How many of a run's opening lines are the firm's, when a line naming
    the signer follows them in the same run (an emailed letter with no
    signature space); none when no such line follows."""
    k = 0
    while k < min(FIRM_LINES, len(run) - 1) and _firm_at(run, k):
        k += 1
    return k if k and person_name(run[k].text) else 0


def _lone_firm(rest: list[list[Block]]) -> bool:
    """Whether the first run after the signature space is the firm's lines
    alone: firm words, or capitals over the next run's line naming a person.
    Capitals over a title line in their own run are a signer (two signers
    stacked: "ALEX SAMPLE" / "Partner", then the next)."""
    first, nxt = rest[0], rest[1]
    if len(first) > FIRM_LINES or not is_name(nxt[0].text):
        return False
    if FIRM_WORDS.search(first[0].text):
        return True
    return _caps(first[0]) and not _title_under(first, 0) and person_name(nxt[0].text)


def signer(closing: Block, sign: list[Block]) -> Signed | Stop:
    """The firm's signature lines (possibly none), each signer's ids (name,
    then title lines), and the trailing lines after the signers. A signer
    follows a signature space of empty paragraphs, or the firm's lines in the
    same run; the firm's lines sit straight under the closing, or alone in
    the first run after the space."""
    if not sign:
        return Stop("no_signer", closing.id)
    under, *rest = _runs(closing, sign)
    if not rest:
        lead = _firm_lead(under)
        n = lead + _block_len(under[lead:])
        return [b.id for b in under[:lead]], [[b.id for b in under[lead:n]]], [b.id for b in under[n:]]
    firm: list[Block] = under
    if under and not (_caps(under[0]) or FIRM_WORDS.search(under[0].text)):
        return Stop("signature_unplaced", rest[0][0].id)
    if not under and len(rest) > 1:
        if _lone_firm(rest):
            firm, rest = rest[0], rest[1:]
    if len(firm) > FIRM_LINES:
        return Stop("signature_unplaced", firm[FIRM_LINES].id)
    signers, trail = _signers(rest)
    return [b.id for b in firm], signers, trail


__all__ = ["CC_LABEL", "ENC_LABEL", "ends_sentence", "index_of", "is_name", "person_name", "signer", "tail"]
