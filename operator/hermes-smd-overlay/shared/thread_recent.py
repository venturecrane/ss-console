"""The turn's context: what this mailbox already said in the thread it answers.

WHY (A&P, 2026-11-23). SMD trimmed an attorney's special interrogatories and
SMD's note told him so in his thread. His next email opened a turn that saw
only that email, and its reply said nothing had been changed and asked him to
choose again: a contradiction of a delivery already in his thread, and a
question he should never have been asked.

Before an email-opened turn on a Graph seat, the reply plugin's ``pre_llm_call``
asks the broker (``thread_recent``, gateway only; ss-console
``operator/workspace_broker/thread_recent.py``) for the messages this mailbox
sent in that email's conversation (in-turn replies, SMD notes, job deliveries,
SMD's own replies), newest :data:`MAX_SHOWN`, each its time, the start of its
text and its attachment names, the jobs whose work is filed for a request in
that thread (by the lane or by SMD's hand), and the jobs asked for there whose work is not filed yet.
:func:`render` turns them into a short block the model reads with
the rule: never contradict them; if the thing asked is already done, say so in
one line.

Code builds the block; the model only reads it. A broker that cannot answer
adds no block: the turn goes on exactly as before, and the relay's question
check (``relay_checks.question_held``) still stands.
"""

from __future__ import annotations

import logging
from typing import Any

from shared import inbound
from shared.jobs_client import JobsBrokerClient
from shared.reply_could_not import LOOK_INTO

logger = logging.getLogger(__name__)

MAX_SHOWN = 5
_TEXT_MAX = 240

HEADER = (
    "[thread-so-far] What this mailbox already sent in the thread of the email you are answering, "
    "oldest first, read from the mailbox by code. Never contradict it. If what the email asks is already "
    "done, say so in one line; never ask the person to choose or confirm it again."
)


#: Under a delivered job: the email this turn answers, in that job's thread, is
#: about that job (A&P 2026-12-03: a follow-up to a filed litigation status
#: list was answered with a question asking whose cases were wanted).
FOLLOW_UP = (
    "The email you are answering follows that delivery in its own thread. When it asks for a change to the "
    "delivered document, or a narrower or wider version of it, it is about that document, for the same people "
    "and matters unless it names others: do that, or say in one line that it is done, and never ask whose cases, "
    "which matter or which document is meant. A request for a different document or another matter is a new "
    "request, routed on its own."
)

#: More than one deliverable (document, matter, scope) filed in the thread: a
#: follow-up that names none of them could mean any, so it is not guessed.
MANY_FILED = (
    "More than one deliverable was filed in this thread. A request for a different document or another matter "
    "is a new request, routed on its own. When the email asks for a change to one of these and does not say "
    "which, the whole reply is exactly: " + LOOK_INTO
)

#: Jobs asked for in the thread whose work the filed record does not show
#: filed yet (broker ``filed_record``): the only work a reply may call not
#: filed. Everything listed above it IS filed, by the lane or by SMD's hand.
NOT_FILED = (
    "Asked for in this thread and not filed yet (only these may be called not filed; never say a job failed or "
    "did not complete):"
)

#: A delivery that recorded no file names (a records job sends the documents
#: in its own message, which the lines above show).
NO_FILE_NAMES = "the documents went out in the message listed above"
#: A filing whose names the record does not carry (SMD's hand filing is read
#: from the case system's write record, which names no file).
FILED_NO_NAMES = "filed in the matter"
#: The records lane's deliverable: it sends documents, it files none.
_SENT_DOCUMENTS = "documents from the matter's file"


def _when(at: str) -> str:
    text = str(at or "")
    return f"{text[:10]} {text[11:16]} UTC" if len(text) >= 16 else text


def _target(f: dict[str, Any]) -> tuple[str, ...]:
    """What a delivery was: its document, its matter and its scope. Two
    versions of one brief are one target; a brief and a list are two."""
    doc = str(f.get("document") or "document").replace("_", " ")
    where = [f"matter {f['matter']}"] if f.get("matter") else []
    where += [str(f["scope"])] if f.get("scope") else []
    return (doc, *where)


def render(answer: dict[str, Any] | None) -> str:
    """The block for one broker answer, or ``""`` when there is nothing to show."""
    if not isinstance(answer, dict) or answer.get("accepted") is not True:
        return ""
    lines: list[str] = []
    for sent in list(answer.get("sent") or [])[-MAX_SHOWN:]:
        if not isinstance(sent, dict):
            continue
        text = " ".join(str(sent.get("text") or "").split())[:_TEXT_MAX].replace('"', "'")
        files = [str(f) for f in sent.get("files") or [] if f]
        to = ", ".join(str(a) for a in sent.get("to") or [] if a)
        line = f'- {_when(sent.get("at", ""))}{f" to {to}" if to else ""}: "{text}"'
        if files:
            line += " Attached: " + ", ".join(files) + "."
        lines.append(line)
    filed = [f for f in answer.get("filed") or [] if isinstance(f, dict)]
    if filed:
        lines.append("Delivered for a request in this thread:")
        for f in filed[-MAX_SHOWN:]:
            names = ", ".join(str(n) for n in f.get("files") or [] if n) or (
                NO_FILE_NAMES if f.get("document") == _SENT_DOCUMENTS else FILED_NO_NAMES
            )
            lines.append(f"- {_when(f.get('at', ''))}: {', '.join(_target(f))}: {names}")
        lines.append(FOLLOW_UP if len({_target(f) for f in filed}) == 1 else MANY_FILED)
    unfiled = [u for u in answer.get("unfiled") or [] if isinstance(u, dict)]
    if unfiled:
        lines.append(NOT_FILED)
        for u in unfiled[-MAX_SHOWN:]:
            lines.append(f"- asked {_when(u.get('at', ''))}: {', '.join(_target(u))}")
    if not lines:
        return ""
    return HEADER + "\n" + "\n".join(lines)


def context_for(session_id: str, user_message: Any, client: Any = None) -> str:
    """The block for this turn, or ``""``: only a turn an email on a Graph seat
    opened has a thread to read. Never raises."""
    try:
        # Only an email turn's prompt carries the delimiter. The bind is the
        # inbound plugin's own idempotent one, in case that hook runs after this
        # one; it is skipped for any other prompt, so this never re-marks a turn.
        if not session_id or not isinstance(user_message, str):
            return ""
        if inbound.UNTRUSTED_EMAIL_DELIMITER not in user_message:
            return ""
        inbound.bind_origin_from_prompt(session_id, user_message)
        origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(session_id)
        if origin is None or not origin.conversation_id or not origin.message_id:
            return ""
        broker = client if client is not None else JobsBrokerClient()
        return render(broker.thread_recent(origin.message_id))
    except Exception as exc:  # noqa: BLE001 - no block is the old behaviour, never a failed turn
        logger.warning("thread_recent: no thread context this turn (%s)", type(exc).__name__)
        return ""


__all__ = [
    "FILED_NO_NAMES",
    "FOLLOW_UP",
    "HEADER",
    "MANY_FILED",
    "MAX_SHOWN",
    "NO_FILE_NAMES",
    "NOT_FILED",
    "context_for",
    "render",
]
