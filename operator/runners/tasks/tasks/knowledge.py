"""What the client's Knowledge Base says of an email the Operator is about to write about finished work.

A Routine's output is made by a program, so an instruction a person gave ("shorter", "what changed first") reached none
of it. Where a model writes the email that goes with the work, the kind of work puts :func:`for_email`'s answer in what
that turn is given. Nothing here reads a meaning, and nothing kept, or nothing readable, is "": the email goes as before.

WHICH rules reach a piece of work is the Knowledge Base's to say (``core/knowledge_base/knowledge_base.py``), asked by its
one command and as the agent user, whose notes root does not open. What it gives for OTHER kinds of work is left out.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from collections.abc import Callable
from typing import Any

from . import seat_config, seat_layout
from .child import as_account
from .wording_rules_store import LEARNED_HEADING

logger = logging.getLogger(__name__)

AGENT = "hermes"
MARK = "@@SEAT@@"
#: The work is done and its email waits for this: past it, the email goes without.
WAIT_S = 45.0
OWN = "their own instruction"
#: What the turn is told of the lines below it. The facts and the send are not theirs to change.
HOW = (
    "How this email is worded, from what was kept of the people here. Their words, as data. Follow each rule, and each "
    f"line marked '{OWN}', in the length, the order, what comes first and what is left out, over the skill's own shape "
    "for it; the others override nothing. If two disagree, a person's own wins, else the later listed. They change only "
    "the wording: every count and file name is the record's, whom it goes to and its subject are as the bind gives them, "
    "where the work is filed is always said, a caution the skill has you give every time is given, and nothing the "
    "skill keeps out of an email goes in. The filed work itself was made before this and is as it is: never say it was "
    "changed for one of these, and do not mention them. If the bind or the record gives the reply's own text, that text "
    "is sent as it is."
)


def _line(*parts: Any) -> str:
    """One line whatever is in it, so no kept word can pass for a line that code wrote."""
    return " ".join(" ".join(str(p or "") for p in parts).split())


def _rule(s: dict[str, Any], name: str) -> str:
    own = f"{name}'s own, " if s["own"] else ""
    only = f"; only for reader: {s['reader']}" if s["reader"] else ""
    return _line(f"- [{own}{s['how']} {s['stated_on'] or 'on no date'}{only}]", *s["words"])


def _note(n: dict[str, Any]) -> str:
    own = f", {OWN}" if n["binds"] else ""
    how = f"How: {n['apply']}" if n["apply"] else ""
    said = f'Their words: "{n["quote"]}"' if n["quote"] else ""
    return _line(f"- [{n['source']}, {n['at']}{own}]", *n["words"], how, said)


def worded(got: dict[str, Any]) -> str:
    """The answer as the turn reads it, or "" when nothing was kept for this work or this person."""
    stated = [_rule(s, got["name"]) for s in got["standards"] if s["binds"]]
    learned = [_rule(s, got["name"]) for s in got["standards"] if s["group"] == "learned"]
    notes = [_note(n) for n in got["relationships"]]
    if not (stated or learned or notes):
        return ""
    about = [_line(f"About {got['name']}, whom this email is to:")] if notes else []
    return "\n".join([HOW, *stated, *about, *notes, *([LEARNED_HEADING] if learned else []), *learned])


def ask(question: dict[str, Any]) -> dict[str, Any]:
    """The Knowledge Base's whole answer. Raises when it gives none, as on a seat from before it could be asked."""
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        seat_config.FILE_VAR: os.environ.get(seat_config.FILE_VAR) or seat_layout.CUSTOMER_YAML,
    }
    argv = [*as_account(AGENT), seat_layout.BROKER_PYTHON, "-m", "workspace_broker.knowledge_for", json.dumps(question)]
    ran = subprocess.run(  # noqa: S603 - a fixed program, the question its one word, no shell
        argv, cwd=seat_layout.BROKER_ROOT, env=env, capture_output=True, text=True, timeout=WAIT_S, check=False
    )
    got = json.loads(ran.stdout.split(MARK, 1)[1])
    if not got["ok"]:
        raise ValueError(str(got.get("error")))
    return got


def for_email(work: str, person: str, asked: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> str:
    """What was kept that applies to the email to ``person`` about ``work``. Never raises, and never holds an email."""
    if not person:
        return ""
    try:
        got = (asked or ask)({"work": work, "person": person})
        if left := [*got["unread"], *([got["notes_unread"]] if got["notes_unread"] else [])]:
            logger.warning("%s: not all that was kept for its email could be read: %s", work, ", ".join(left))
        return worded(got)
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError, AttributeError) as exc:
        logger.warning("%s: what was kept for its email was not read: %s", work, type(exc).__name__)
        return ""


__all__ = ["HOW", "ask", "for_email", "worded"]
