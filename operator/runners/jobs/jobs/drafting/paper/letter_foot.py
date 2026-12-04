"""A letter's foot, read from the blocks after its closing: the firm's
signature lines, each signer, the initials, enclosure and cc lines, and the
trailing lines that are none of these (a note, a second page).

``letter.read`` calls ``tail`` then ``signer``; a stop comes back as a
``Stop`` (code, block id) the reader turns into its ``Unread``. Pure code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import Block

_INITIALS = re.compile(r"^[A-Za-z]{2,4}\s*[/:]\s*[A-Za-z]{2,4}$")
CC_LABEL = re.compile(r"^(?:b?cc\s*[:.]?|c\s*:|cop(?:y|ies) to\s*:?)(?=\s|$)", re.I)
ENC_LABEL = re.compile(r"^(enclosures?|encl?\.|encls\.|attachments?)(?=\s|:|$|\()", re.I)
FIRM_WORDS = re.compile(r"\b(llp|llc|pllc|p\.?c\.?|apc|a\.?p\.?c\.?|law|firm|group|associates|attorneys)\b", re.I)
_ID = re.compile(r"^[pt](\d+)")
#: The most lines a firm's signature block (name and the words under it) runs to.
FIRM_LINES = 3
#: The most lines a signer's block runs to: the name and its title lines
#: (title, firm, direct line, email, bar number).
SIGNER_LINES = 6
_HONORIFIC_END = re.compile(r"\b(?:esq|jr|sr|ii|iii|iv)\.?$", re.I)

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
    if _INITIALS.match(text):
        return "initials"
    if CC_LABEL.match(text):
        return "cc"
    return "enc" if ENC_LABEL.match(text) else None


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


def _ends_free(t: str) -> bool:
    """Not a sentence: no closing stop, unless a name suffix ("Esq.")."""
    return t[-1] not in ".?!" or bool(_HONORIFIC_END.search(t))


def is_name(text: str) -> bool:
    """A line a signer's name could be: short, no label, number or address."""
    t = " ".join(text.split())
    if not t or len(t) > 60 or len(t.split()) > 7 or any(c in t for c in ":@") or any(c.isdigit() for c in t):
        return False
    return (t[0].isupper() or t.startswith("/s/")) and _ends_free(t)


def _is_title(text: str) -> bool:
    t = " ".join(text.split())
    return 0 < len(t) <= 60 and _ends_free(t)


def _block_len(run: list[Block]) -> int:
    """How many of a run's lines are the signer's: the name, then title lines
    (short, not a sentence), at most ``SIGNER_LINES``."""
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


def signer(closing: Block, sign: list[Block]) -> Signed | Stop:
    """The firm's signature lines (possibly none), each signer's ids (name,
    then title lines), and the trailing lines after the signers. A signer
    follows a signature space of empty paragraphs; the firm's lines sit
    straight under the closing, or alone in the first run when they name a
    firm ("LLP", "Law Group")."""
    if not sign:
        return Stop("no_signer", closing.id)
    under, *rest = _runs(closing, sign)
    if not rest:
        n = _block_len(under)
        return [], [[b.id for b in under[:n]]], [b.id for b in under[n:]]
    firm: list[Block] = under
    if under and not (under[0].caps or FIRM_WORDS.search(under[0].text)):
        return Stop("signature_unplaced", rest[0][0].id)
    if not under and len(rest) > 1 and FIRM_WORDS.search(rest[0][0].text):
        firm, rest = rest[0], rest[1:]
    if len(firm) > FIRM_LINES:
        return Stop("signature_unplaced", firm[FIRM_LINES].id)
    signers, trail = _signers(rest)
    return [b.id for b in firm], signers, trail


__all__ = ["CC_LABEL", "ENC_LABEL", "index_of", "is_name", "signer", "tail"]
