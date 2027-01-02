"""What the Gatekeeper and the Broker both go by for invite codes: which seats allow them, what a code and a name look
like, which kind was asked for, and which refusals are guesses. Standard library only, because the Broker imports it."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, TypeGuard

BLOCK = "sender_enrollment"
ROLE = "guide"
#: SMD's demo seat, by ``seat.kind``.
KIND = "demo"

CODE_PATTERN = r"\bSMD-[A-HJKMNP-TV-Z2-9]{4}-[A-HJKMNP-TV-Z2-9]{4}-[A-HJKMNP-TV-Z2-9]{4}\b"
CODE_RE = re.compile(CODE_PATTERN, re.IGNORECASE)

#: The refusals that count as a guess, toward the Broker's lockouts and in the health report.
FAILURE_OUTCOMES = frozenset(
    {
        "unauthenticated",
        "wrong_code",
        "expired",
        "used_up",
        "revoked",
        "code_not_in_message",
        "sender_mismatch",
        "removed",
    }
)

#: A person's name as an administrator gives it: letters of any script, spaces, apostrophes, hyphens, periods. Code
#: writes it into the welcome and into what the agent reads about who is writing, so anything else is refused.
NAME_MAX = 60
NAME_PATTERN = r"^[^\W\d_](?:[^\W\d_]|[ '.\-])*$"
_NAME_RE = re.compile(NAME_PATTERN)
#: The label of a client champion's code: someone at a client business who makes the case there. What a champion may
#: not see is held back by code (``shared/champion.py``).
CHAMPION_LABEL = "champion"
#: The two kinds of code an administrator can ask for.
KIND_CHAMPION = "champion"
KIND_REPRESENTATIVE = "representative"


def seat_allows(seat: Any) -> bool:
    """Whether this seat descriptor may switch enrollment on at all: a guide
    seat, or SMD's demo seat. Every other seat's roster is its client's call."""
    return isinstance(seat, dict) and (seat.get("role") == ROLE or seat.get("kind") == KIND)


def is_demo(data: Any) -> bool:
    """True on SMD's demo seat (``seat.kind: demo``); selects the demo wording."""
    seat = data.get("seat") if isinstance(data, dict) else None
    return isinstance(seat, dict) and seat.get("kind") == KIND and seat.get("role") != ROLE


def enabled_in(data: Any) -> bool:
    """True only on a guide or demo seat whose config says ``enabled: true``."""
    if not isinstance(data, dict):
        return False
    seat, block = data.get("seat"), data.get(BLOCK)
    return seat_allows(seat) and isinstance(block, dict) and block.get("enabled") is True


def find_code(*texts: Any) -> str | None:
    for text in texts:
        if isinstance(text, str):
            found = CODE_RE.search(text)
            if found:
                return found.group(0).upper()
    return None


def valid_name(value: Any) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and 0 < len(value) <= NAME_MAX
        and value == value.strip()
        and "  " not in value
        and _NAME_RE.match(value) is not None
    )


def _fold(value: Any) -> str:
    """Case-folded, NFC, whitespace collapsed to single spaces."""
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def kind_for(own_words: Any, name: Any) -> str:
    """Which kind an administrator's own words ask for: a champion's only for "champion code for <this person>". Code
    decides, here and again in the Broker, and never from a model's argument."""
    words, wanted = _fold(own_words), _fold(name)
    if not words or not wanted:
        return KIND_REPRESENTATIVE
    phrase = re.compile(r"(?<![\w])champion code for " + re.escape(wanted) + r"(?![\w'-])")
    return KIND_CHAMPION if phrase.search(words) else KIND_REPRESENTATIVE
