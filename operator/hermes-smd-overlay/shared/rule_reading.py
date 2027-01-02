"""The second reading of a standing rule, or of something learned from past work, before it is kept.

The Operator Agent, or the workspace, writes one line that says what a person wants (``rule``) beside the person's own
words for it (``proof``), and what it covers. Whoever follows it later never sees the email, and no list of words can
tell whether the line says what they meant. So one model call (``shared.reply_reader``'s, with its limits and cost
breaker) reads the line against everything the person wrote and the items that person already has here.

Its answer is one of :data:`RIGHT`, :data:`WRONG` (with why), :data:`NOT_A_RULE`, :data:`SAME_AS` or :data:`REPLACES`
one of the items it was shown. Code takes nothing else: anything but a well-formed answer is :data:`UNREAD`.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.knowledge_base.wording_rules_store import (
    LEARNED,
    STATED,
    kinds_said,
    learned,
    reader_words,
)

from shared import reply_reader

logger = logging.getLogger(__name__)

PROMPT = Path(__file__).with_name("rule_reading_prompt.txt")

RIGHT = "right"
WRONG = "wrong"
NOT_A_RULE = "not_a_rule"
SAME_AS = "same_as"
REPLACES = "replaces"
UNREAD = "unread"
#: What a reading may say why in: one line, for the Operator Agent.
WHY_MAX = 300

#: What a rule was declared to be about, as the model is shown it.
ABOUT = {
    "files": "what is made or saved with them, file names and folders",
    "something_else": "something else",
    "working_with_them": "how the assistant works with this person",
}
#: What a person's own way of working with the assistant covers, whatever kinds were named.
_FOR_THEM = "every reply and document made for this person"
_OF_THEIRS = re.compile(rf"({SAME_AS}|{REPLACES}) (\d{{1,3}})")


@dataclass(frozen=True)
class Reading:
    """``rule_id``: the item of theirs it is the same as, or replaces. ``why``: what is wrong, in one line."""

    answer: str
    rule_id: str = ""
    why: str = ""

    @property
    def said(self) -> str:
        """The answer as the broker is handed it."""
        return f"{self.answer} {self.rule_id}".strip()


def _covers(item: dict[str, Any]) -> dict[str, Any]:
    """What a rule covers, as the model is shown it: the one checked, and each of theirs."""
    reader = item.get("reader")
    kinds = _FOR_THEM if item.get("about") == "working_with_them" else ""
    return {
        "documents": kinds
        or kinds_said(item.get("kinds") or [])
        or "the kind of document this email thread is about",
        "whose": {"sender": "the sender's own"}.get(str(item.get("whose")), item.get("whose")),
        "written to": reader_words(reader) if reader else "anybody",
        "matters": "this one alone" if item.get("matter") else "every matter",
    }


def _of_theirs(item: dict[str, Any]) -> str:
    """One of their items: its mark, what it covers when the broker says, and its words."""
    mark, covers = LEARNED if learned(item) else STATED, item.get("covers")
    its = f"; covers {json.dumps(_covers(covers), ensure_ascii=False)}" if covers else ""
    return f"({mark}{its}) {' '.join(str(item.get('text')).split())}"


#: What a lesson came from when nobody corrected us in words, as the model is shown it.
ASKED = "something they asked for in this one request, which is kept only if they ask for it again"
CHANGED = "what was changed in a document the assistant had delivered:"


def _learned_from(item: dict[str, Any]) -> str:
    """What the lesson was drawn from, when EMAIL alone does not say; ``""`` for a correction in their own words."""
    kinds = {e.get("kind") for e in item.get("evidence") or [] if isinstance(e, dict)}
    if lines := str(item.get("changed") or "").strip():
        return f"{CHANGED}\n{lines}"
    return ASKED if "asked" in kinds else ""


def message(own: list[str], item: dict[str, Any], theirs: list[dict[str, Any]]) -> str:
    """What the model is shown: their lines, the rule and its proof, what a lesson came
    from, what it covers, and what they already have."""
    covers = {
        "about": ABOUT.get(str(item.get("about")), "how they are written"),
        **_covers(item),
    }
    came = _learned_from(item) if learned(item) else ""
    parts = {
        "EMAIL": "\n".join(own) or "(none: they changed the document and wrote nothing)",
        "HOW": LEARNED if learned(item) else STATED,
        "RULE": str(item.get("rule") or ""),
        "PROOF": "\n".join(f"- {p}" for p in item.get("proof") or []) or "(none)",
        **({"LEARNED FROM": came} if came else {}),
        "COVERS": json.dumps(covers, ensure_ascii=False),
        "THEIR ITEMS": "\n".join(f"{n}: {_of_theirs(t)}" for n, t in enumerate(theirs, 1))
        or "(none)",
    }
    return "\n\n".join(f"{name}\n{text}" for name, text in parts.items())


def checked(answer: str, theirs: list[dict[str, Any]], how: Any = None) -> Reading:
    """The model's answer. Raises when it is not one of those it may give, or names an item it was not shown."""
    found = json.loads(answer[answer.find("{") : answer.rfind("}") + 1])
    said, why = str(found["answer"]).strip(), " ".join(str(found.get("why") or "").split())
    if of_theirs := _OF_THEIRS.fullmatch(said):
        kind, n = of_theirs[1], int(of_theirs[2])
        if not 1 <= n <= len(theirs):
            raise ValueError("an item that is not theirs")
        its = theirs[n - 1]
        if kind == REPLACES and how == LEARNED and not learned(its):
            return Reading(NOT_A_RULE)  # nothing learned ends what somebody stated
        return Reading(kind, str(its["id"]))
    if said not in (RIGHT, WRONG, NOT_A_RULE) or said == WRONG and not why:
        raise ValueError("not an answer")
    return Reading(said, why=why[:WHY_MAX] if said == WRONG else "")


def read(own_text: str, item: dict[str, Any], theirs: list[dict[str, Any]]) -> Reading:
    """The reading of ``item`` against what its writer wrote. Never raises."""
    own = [line.strip() for line in own_text.splitlines() if line.strip()]
    try:
        if len(own_text) > reply_reader.MAX_REPLY_CHARS:
            raise ValueError("too long to read")
        answer = reply_reader.call(message(own, item, theirs), PROMPT)
        return checked(answer, theirs, item.get("how"))
    except Exception as exc:  # noqa: BLE001 - whatever stopped it, nothing was read
        logger.warning("rule_reading: unread (%s: %s)", type(exc).__name__, exc)
        return Reading(UNREAD)


__all__ = [
    "NOT_A_RULE",
    "PROMPT",
    "REPLACES",
    "RIGHT",
    "SAME_AS",
    "UNREAD",
    "WRONG",
    "Reading",
    "checked",
    "message",
    "read",
]
