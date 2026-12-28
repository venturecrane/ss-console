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


#: Where a sentence surely ends: at its own mark, or at a blank line. A single line break may be a mail program's wrap.
_BREAK = re.compile(r"(?<=[.!?])\s+|\s*\n\s*\n\s*")
#: What ``rule_record_verbs._plain`` puts where a list item starts: white space to every other reader.
ITEM = "\x1f"
#: A line that may be governed by one before it: a list item, marked by the mail program or typed.
_LISTED = re.compile(
    rf"[^\S\n]*(?:{ITEM}|(?:[-*\u2022\u00b7\u00a7\u2013\u2014o]|\(?(?:\d{{1,3}}|[a-z])[.)])\s)", re.IGNORECASE
)
_POINTS = re.compile(r"\b(?:this|these|those|same)\b", re.IGNORECASE)


def _bare(text: str) -> str:
    return fold(text).rstrip(".!")


def _wholes(own: str, part: str) -> list[tuple[int, int]]:
    """Where the whole sentence (or sentences) around each place that holds ``part`` starts and ends in ``own``; only
    the places where ``part`` is whole by itself when there are any."""
    words = r"\s+".join(re.escape(w) for w in part.translate(_CURLY).split())
    if not words:
        return []
    starts = [0, *(m.end() for m in _BREAK.finditer(own))]
    ends = [*(m.start() for m in _BREAK.finditer(own)), len(own)]
    found = [
        (max(a for a in starts if a <= m.start()), min(b for b in ends if b >= m.end()))
        for m in re.finditer(words, own.translate(_CURLY), re.IGNORECASE)
    ]
    return [(a, b) for a, b in found if _bare(own[a:b]) == _bare(part)] or found


def clear_sentence(own: str, part: str) -> str:
    """The whole sentence of the email that holds ``part``, as they wrote it: a quote that leaves words out ("open with
    the total" of "Never open with the total") cannot turn a rule round. ``""`` when that is not certain: the email does
    not hold it, a line break inside it may be the person's or their mail program's, an earlier line may govern it (it
    is in a list, or a line before it ends in a colon: "Please never do these:"), or two different sentences hold it."""
    found = _wholes(own, part)
    if not found:
        return ""
    a, b = found[0]
    whole, line = own[a:b].strip(), own.rfind("\n", 0, a) + 1
    item = ITEM in own[len(own[:line].rstrip()) : line] or _LISTED.match(own, line)
    governed = item or re.search(r":\s*\n", own[:a]) or whole.endswith(":")
    return whole if "\n" not in whole and not governed and len({_bare(own[x:y]) for x, y in found}) == 1 else ""


def same_sentence(own: str, a: str, b: str) -> bool:
    """Whether ``a`` and ``b``, two quotes from the email ``own``, are one sentence of it: the same words, or parts of
    the one whole sentence that holds either."""
    if _bare(a) == _bare(b):
        return True
    of_a, of_b = ([_bare(own[x:y]) for x, y in _wholes(own, quote)] for quote in (a, b))
    return len(of_a) == 1 and of_a == of_b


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


def points_elsewhere(quote: str, whole: str) -> bool:
    """Whether the rule ``quote``, in its whole sentence, may point at something its own words do not hold: either
    opens with such a word, or "this", "these", "those" or "same" stands anywhere in it."""
    return may_not_stand_alone(quote) or may_not_stand_alone(whole) or bool(_POINTS.search(whole))


__all__ = [
    "NotTheirRule",
    "CONNECTIVES",
    "ITEM",
    "NOT_IN_EMAIL",
    "POINTING_WORDS",
    "RecordRefused",
    "clear_sentence",
    "fold",
    "may_not_stand_alone",
    "points_elsewhere",
    "said",
    "same_sentence",
    "stated_at",
]
