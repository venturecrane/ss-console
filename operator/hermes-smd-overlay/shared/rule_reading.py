"""Whether a standing rule's words, read alone, say what the person asked: a model reads it before it is recorded.

A rule is recorded as pieces of the person's own email, joined (``shared.stated_rules``), and is applied later by
someone who never sees that email. A heading, a line after a list or the sentence "this" points to can turn it round,
and no list of words can tell. So one model call (``shared.reply_reader``'s, with its limits and cost breaker) reads
the joined words, and the documents or emails they were declared for, against everything the person wrote. Only ``same`` is
recorded; anything but a well-formed answer is ``unread``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from shared import reply_reader
from shared.wording_rules_store import READER_WORDS, kinds_said

logger = logging.getLogger(__name__)

PROMPT = Path(__file__).with_name("rule_reading_prompt.txt")

SAME = "same"
MISSING = "missing"
NOT_A_RULE = "not_a_rule"
UNREAD = "unread"

#: What a rule was declared to be about, as the model is shown it.
ABOUT = {
    "files": "what is made or saved with them, file names and folders",
    "something_else": "something else",
}


def message(own: list[str], text: str, declared: dict[str, Any]) -> str:
    """What the model is shown: their lines, numbered, the rule, and what it was declared to cover."""
    reader = declared.get("reader")
    covers = {
        "about": ABOUT.get(str(declared.get("about")), "how they are written"),
        "documents": kinds_said(declared.get("doc_kinds") or [])
        or "the kind of document this email thread is about",
        "whose": {"sender": "the sender's own"}.get(declared.get("whose"), declared.get("whose")),
        "written to": READER_WORDS.get(reader, reader) if reader else "anybody",
    }
    rows = "\n".join(f"{n}: {line}" for n, line in enumerate(own, 1))
    return f"EMAIL\n{rows}\n\nRULE\n{text}\n\nCOVERS\n{json.dumps(covers, ensure_ascii=False)}"


def checked(answer: str, lines: int) -> tuple[str, list[int]]:
    """The model's answer and the lines it names. Raises when it is not one."""
    found = json.loads(answer[answer.find("{") : answer.rfind("}") + 1])
    said, at = found["answer"], found.get("lines") or []
    if said not in (SAME, MISSING, NOT_A_RULE) or said == MISSING and not at:
        raise ValueError("not an answer")
    if any(type(n) is not int or not 1 <= n <= lines for n in at):
        raise ValueError("a line that is not theirs")
    return said, at


def read(own_text: str, text: str, declared: dict[str, Any]) -> tuple[str, list[str]]:
    """The answer, and for ``missing`` the person's lines that say the rest. Never raises."""
    own = [line.strip() for line in own_text.splitlines() if line.strip()]
    try:
        if len(own_text) > reply_reader.MAX_REPLY_CHARS:
            raise ValueError("too long to read")
        said, at = checked(reply_reader.call(message(own, text, declared), PROMPT), len(own))
    except Exception as exc:  # noqa: BLE001 - whatever stopped it, nothing was read
        logger.warning("rule_reading: unread (%s: %s)", type(exc).__name__, exc)
        return UNREAD, []
    return said, [own[n - 1] for n in at]


__all__ = ["MISSING", "NOT_A_RULE", "PROMPT", "SAME", "UNREAD", "checked", "message", "read"]
