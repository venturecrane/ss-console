"""The rule recorders' check that a rule is the sender's own words (2026-12-02). Stdlib only.

A rule is given as pieces of the email: its own sentence and, when it leans on them, the heading above it, the line
after its list, the sentence "this" points to. Code checks each stands in what the sender wrote, in the order given,
and joins them. Whether they say the whole rule is meaning, which is read before (the overlay's
``shared/rule_reading.py``) or by SMD in the dry run. Also here: the email's received time as the store's stamp.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from .establishment_validation import EstablishmentValidationError, normalize_rule_text

_CURLY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " "})
NOT_IN_EMAIL = (
    "the rule's text does not appear in what the sender wrote; copy each piece from the email exactly, in order"
)
_GRAPH_TIME = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)")


class RecordRefused(ValueError):
    """The rule cannot be recorded. The message is the sentence for SMD."""


class NotTheirRule(RecordRefused):
    """Refused because of what the person wrote or who they are, not because anything failed: the words
    are not in their own email, say nothing of their own, or the email is not theirs to state a rule in
    (``rule_record_stated`` tells this from a failure that SMD must hear of)."""


def fold(text: str) -> str:
    """Whitespace, case and curly quotes folded: how a rule is found in the
    email, and how two rules' words are compared."""
    return " ".join(text.translate(_CURLY).split()).casefold()


def _find(own: str, quote: str, at: int = 0) -> re.Match[str] | None:
    """Where the quote stands in the folded ``own`` as whole words, from ``at`` on."""
    return re.compile(rf"(?<!\w){re.escape(fold(quote))}(?!\w)").search(own, at)


def stands_in(own: str, quotes: list[str]) -> bool:
    """Whether each quote stands in ``own``, each after the one before it."""
    words, at = fold(own), 0
    for quote in quotes:
        found = _find(words, quote, at)
        if found is None:
            return False
        at = found.end()
    return True


def pieces_of(own: str, raw: Any) -> list[str]:
    """The rule's pieces, each one line, checked against what the sender wrote. Raises ``NotTheirRule``."""
    try:
        pieces = [normalize_rule_text(piece) for piece in (raw if isinstance(raw, list) else [raw])]
    except EstablishmentValidationError as exc:
        raise NotTheirRule(str(exc)) from exc
    if not pieces or not stands_in(own, pieces):
        raise NotTheirRule(NOT_IN_EMAIL)
    return pieces


def _places(own: str, text: str) -> list[tuple[int, int]]:
    """Where the pieces ``text`` was joined from stand in ``own``, in order; none when they do not all stand there."""
    own, words, at = fold(own), fold(text).split(), 0
    places: list[tuple[int, int]] = []
    while words:
        ends = range(len(words), 0, -1)
        found, end = next(((f, n) for n in ends if (f := _find(own, " ".join(words[:n]), at))), (None, 0))
        if found is None:
            return []
        places.append(found.span())
        words, at = words[end:], found.end()
    return places


def same_rule(own: str, quote: str, recorded: str) -> bool:
    """Whether ``quote`` and ``recorded``, each the joined pieces of a rule in the email ``own``, are one rule: every
    piece of the one stands within the other's, where it stands in the email."""
    return within(own, quote, recorded) or _inside(own, recorded, quote)


def within(own: str, quote: str, recorded: str) -> bool:
    """Whether ``recorded`` says all that ``quote`` does: never when ``quote`` is the longer."""
    return stands_in(_bare(recorded), [_bare(quote)]) or _inside(own, quote, recorded)


def _bare(text: str) -> str:
    return text.strip().rstrip(".!")


def _inside(own: str, inner: str, outer: str) -> bool:
    ours, theirs = _places(own, _bare(inner)), _places(own, _bare(outer))
    return bool(ours) and all(any(a <= start and end <= b for a, b in theirs) for start, end in ours)


def stated_at(received: str) -> str:
    """The email's received time as the store's UTC stamp, ``""`` when it cannot
    be read (the commit then stamps now: an empty ``at`` refuses the spec)."""
    m = _GRAPH_TIME.fullmatch(received.strip())
    if m is None:
        return ""
    zone = "+00:00" if m[3] == "Z" else m[3]
    try:
        when = datetime.fromisoformat(f"{m[1]}.{(m[2] or '0')[:6].ljust(6, '0')}{zone}")
    except ValueError:
        return ""
    utc = when.astimezone(UTC)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


__all__ = [
    "NOT_IN_EMAIL",
    "NotTheirRule",
    "RecordRefused",
    "fold",
    "pieces_of",
    "same_rule",
    "stands_in",
    "stated_at",
    "within",
]
