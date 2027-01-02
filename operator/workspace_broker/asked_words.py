"""Whether a person wrote the words a value was read from (2026-12-28). Stdlib only.

The agent that read an email passes what the person asked for as values, each with the person's exact words. What the
words MEAN is the agent's reading. This checks only that the words are there, in what the sender wrote."""

from __future__ import annotations

import re
from typing import Any

from core.knowledge_base.rule_record_words import fold

MAX_WORDS = 400
_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"})


class NotTheirWords(ValueError):
    """A value whose words are not in the email. The message is the sentence the turn relays."""


def one_line(raw: Any) -> str:
    return " ".join(raw.split()) if isinstance(raw, str) else ""


def said(own: str, words: str) -> bool:
    """``words``, whole, in ``own``: case, spacing, curly quotes and dashes aside."""
    text, part = (fold(t.translate(_DASHES)) for t in (own, words))
    return bool(part) and re.search(rf"(?<!\w){re.escape(part)}(?!\w)", text) is not None


def require(own: str, raw: Any, what: str) -> str:
    """The words, on one line, or ``NotTheirWords`` naming the value they were given for."""
    words = one_line(raw)
    if not words or len(words) > MAX_WORDS:
        raise NotTheirWords(f"{what} needs the person's own words, copied from their email; nothing was queued")
    if not said(own, words):
        raise NotTheirWords(
            f'the words given for {what} ("{words[:120]}") are not in what the person wrote; copy them from the '
            "email exactly. Nothing was queued"
        )
    return words


__all__ = ["MAX_WORDS", "NotTheirWords", "one_line", "require", "said"]
