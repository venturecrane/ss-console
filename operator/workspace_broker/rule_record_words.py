"""SMD's rule recorder, on the sender's own words (2026-12-02). Stdlib only.

What ``rule_record_verbs`` checks a rule against once it holds the email: the
rule's own sentence is in what the sender wrote; a pointing rule's earlier
sentence (``refers_to``) is too, BEFORE the rule and a different sentence; and
every set type the rule is limited to is named there (``rule_reach``'s phrase
table). A set type his words do not name refuses the record: it is never
dropped to a rule for every set. Also here: whether a rule may not stand alone,
and the email's received time as the store's stamp.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from .rule_reach import SET_TYPE_SAID, set_types_named

_CURLY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " "})
NOT_IN_EMAIL = "the rule's text does not appear in what the sender wrote; copy it from the email exactly"
#: First words that may point at an earlier sentence ("this", "same" ...).
POINTING_WORDS = frozenset({"this", "that", "these", "it", "same"})
#: Words before them that do not change that ("Also that goes for ...").
CONNECTIVES = frozenset({"and", "also", "so", "but", "again"})
_WORD = re.compile(r"[A-Za-z]+")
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


def _refers_to_before(words: str, mine: str, refers_to: str) -> None:
    before = fold(refers_to)
    if before == mine or before in mine or mine in before:
        raise RecordRefused(
            "refers_to and the rule must be two different sentences, not the same words or one inside the "
            "other; nothing was recorded"
        )
    start = words.find(before)
    if start < 0:
        raise RecordRefused(
            "the sentence the rule refers to (refers_to) does not appear in what the sender wrote; "
            "copy it from the email exactly"
        )
    if words.find(mine, start + len(before)) < 0:
        if mine in words:
            raise RecordRefused("refers_to must come before the rule in the email: the sentence it points back at")
        raise RecordRefused(NOT_IN_EMAIL)


def said(own: str, part: str, refers_to: str, set_types: list[str] | None) -> None:
    """The rule's own sentence, the one it refers to (before it), and every set
    type it is limited to, each in what the sender wrote. Raises ``RecordRefused``."""
    words, mine = fold(own), fold(part)
    if refers_to:
        _refers_to_before(words, mine, refers_to)
    elif mine not in words:
        raise NotTheirRule(NOT_IN_EMAIL)
    missing = [SET_TYPE_SAID[t] for t in set_types or () if t not in set_types_named(own)]
    if missing:
        raise NotTheirRule(
            f"the sender's own words do not name {' or '.join(missing)}, so the rule cannot be limited to "
            "them (set_types); leave set_types out or record it from the email that names them. "
            "Nothing was recorded"
        )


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


def may_not_stand_alone(text: str) -> bool:
    """True when the rule's first word, past any quote, bracket or other mark
    and any leading connective, may point elsewhere (review 2026-12-02: a
    quoted "This applies" slipped by)."""
    for word in _WORD.finditer(text):
        first = word.group(0).casefold()
        if first not in CONNECTIVES:
            return first in POINTING_WORDS
    return False


__all__ = [
    "NotTheirRule",
    "CONNECTIVES",
    "NOT_IN_EMAIL",
    "POINTING_WORDS",
    "RecordRefused",
    "fold",
    "may_not_stand_alone",
    "said",
    "stated_at",
]
