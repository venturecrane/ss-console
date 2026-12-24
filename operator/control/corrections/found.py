"""The candidates of one request, gathered for decide.py: what the lead proposed, and every message its quotes may be
from. The thread's messages come first, so words that are in both the thread and a saved email are taken from the
thread and are not held to the one matter.

The signer's words in the matter's saved emails arrive already parsed (:class:`SaidLine`). They reach that matter
only, unless the seat pulled the one file and confirmed its sender (``confirmed``). Lines nobody could be named for
are passed on marked so: decide.py lists one that is quoted, and one that is not is nobody's correction.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from control.corrections.decide import SAVED_EMAIL, Message


@dataclass(frozen=True)
class SaidLine:
    file_id: str
    sender: str
    sent_at: datetime
    text: str
    attributed: bool
    confirmed: bool = False


@dataclass(frozen=True)
class Found:
    corrections: Any  # as the lead gave them; decide.py judges their form
    withdraws: Any
    messages: tuple[Message, ...]


def saved(lines: Iterable[SaidLine], matter: str) -> tuple[Message, ...]:
    """The lines as messages, in the order given. One file may hold several messages, each its own."""
    grouped: dict[tuple[str, str, datetime], list[SaidLine]] = {}
    for line in lines:
        grouped.setdefault((line.file_id, line.sender, line.sent_at), []).append(line)
    return tuple(
        Message(
            message_id=file_id,
            sender=sender,
            text="\n".join(line.text for line in said),
            sent_at=sent_at,
            door=SAVED_EMAIL,
            attributed=all(line.attributed for line in said),
            matter=matter,
            confirmed=all(line.confirmed for line in said),
        )
        for (file_id, sender, sent_at), said in grouped.items()
    )


def _listed(value: Any) -> Any:
    """One object given bare is a list of one."""
    return [value] if isinstance(value, Mapping) else value


def gather(answer: Mapping[str, Any], thread: Iterable[Message], said: Iterable[SaidLine], matter: str) -> Found:
    return Found(
        corrections=_listed(answer.get("corrections")),
        withdraws=_listed(answer.get("withdraws")),
        messages=(*thread, *saved(said, matter)),
    )


__all__ = ["Found", "SaidLine", "gather", "saved"]
