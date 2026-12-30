"""The casework reply tools' shared rules: ledger rows, bounded state, wording.

Split from ``casework.py`` so each file stays readable. Everything here is pure or
file-local: the casework ledger rows as they are written, the per-session reply
state, and the small wording helpers the replies share. Nothing here reaches the
model. (The task review's and date-prep brief's envelope and rendering rules that
lived here were removed 2026-11-10 with those routines.)
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable
from typing import Any

from shared import casework_ledger, sent_lines
from shared.casework_acts import COMPLETED, CaseworkActs, Outcome
from shared.reply_reader import EMAIL_SECONDS, NOT_AN_ANSWER, UNREAD
from shared.tasks_client import TasksBrokerClient

logger = logging.getLogger(__name__)

DIGEST = "digest"
WRITES_QUEUED = "writes_queued"
CONFIRMED = "done"
AMBIGUOUS_THREAD = "ambiguous_thread"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class _Bounded:
    """A small per-session map; a long-lived gateway must not grow one forever."""

    def __init__(self, cap: int = 64) -> None:
        self._data: OrderedDict[str, Any] = OrderedDict()
        self._cap = cap
        self._lock = threading.Lock()

    def get(self, key: str) -> Any:
        with self._lock:
            return self._data.get(key)

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self._cap:
                self._data.popitem(last=False)

    def pop(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)


_REPLIES = _Bounded()


def _queued_note(count: int, tool: str) -> str:
    """What the turn is told while replayed task writes are waiting."""
    calls = "once" if count == 1 else f"{count} times"
    return (
        f"Call mcp_smokeball_update_task {calls}. Its arguments are filled in for you, "
        f"so pass the task_id you see and nothing else matters. Then call {tool} again."
    )


def _reply(status: str, text: str, **extra: Any) -> str:
    return json.dumps({"status": status, "confirmation_text": text, **extra}, ensure_ascii=False)


def not_for_a_list(status: str = NOT_AN_ANSWER) -> str:
    """The answer to an email that answers no list: nothing is said to the person about one."""
    note = "This email does not answer a list. Handle it as any other email from them."
    return _reply(status, "", note=note)


def _named_send(message_id: str) -> str:
    """The ``dispatch_ref`` of the send whose message this reply names, or ``""``."""
    try:
        return TasksBrokerClient(timeout=EMAIL_SECONDS).thread_answered_ref(message_id)
    except Exception as exc:  # noqa: BLE001 - it is read against each list instead
        logger.warning("casework: the answered send was not found (%s)", type(exc).__name__)
        return ""


def answered_list(
    refs: Iterable[Any],
    read_list: Callable[[Any], dict[str, list[int]] | None],
    message_id: str,
) -> tuple[Any, dict[str, list[int]]] | str:
    """The one list the reply answers and what it said to each line, or the answer that
    ends the turn. ``refs`` are the sends on the thread that carried a list. Of several, the
    one whose message the reply names is the one read; when it names none of them, the reply
    is read against each, and a list it says nothing to is not the one."""
    said, on_thread = [], sorted(refs, key=str)
    if len(on_thread) > 1:
        named = _named_send(message_id)
        on_thread = [named] if named in on_thread else on_thread
    for ref in on_thread:
        read = read_list(ref)
        if read is None:
            return _reply(
                UNREAD,
                "I couldn't read your answer, so nothing has changed and the list is still open.",
            )
        if any(numbers for answer, numbers in read.items() if answer != NOT_AN_ANSWER):
            said.append((ref, read))
    if not said:
        return not_for_a_list()
    if len(said) > 1:
        return _reply(
            AMBIGUOUS_THREAD,
            "I couldn't tell which list you're answering, so nothing has changed.",
        )
    return said[0]


def queue(session_id: str, state: dict, acts: CaseworkActs) -> str:
    """Load the approved writes for replay and keep the reply's state for the second call."""
    count = len(state["writes"])
    acts.load(session_id, [write for _, write in state["writes"]])
    _REPLIES.put(session_id, state)
    return _reply(WRITES_QUEUED, "", writes=count, note=_queued_note(count, "reply_verdicts"))


def resume(session_id: str, state: dict, acts: CaseworkActs) -> str | dict[str, Outcome]:
    """The turn's call after :func:`queue`: the outcome of each write by item key, or the
    answer that says writes still wait."""
    remaining = acts.pending(session_id)
    if remaining:
        note = _queued_note(remaining, "reply_verdicts")
        return _reply(WRITES_QUEUED, "", writes=remaining, note=note)
    acts.flush(session_id)
    _REPLIES.pop(session_id)
    outcomes = {o.write.item_key: o for o in acts.outcomes(session_id)}
    acts.clear(session_id)
    return outcomes


_NOT_MADE = "I couldn't update {lines} in Smokeball just now, so {they} {are} unchanged."
_CLOSE_UNKNOWN = "Smokeball did not confirm the change to {lines}, so {they} may still be open."
_REASSIGN_UNKNOWN = (
    "Smokeball did not confirm the change to {lines}, so {they} may not have been reassigned."
)


def landed(
    state: dict, outcomes: dict[str, Outcome]
) -> tuple[list[tuple[int, Any]], dict[str, list[int]]]:
    """The ``(number, write)`` pairs that went through, and the other numbers under the
    sentence each gets: unchanged only when the write is known not to have been made."""
    done: list[tuple[int, Any]] = []
    failed: dict[str, list[int]] = {}
    for number, write in [*state["writes"], *state["unconfirmed"]]:
        outcome = outcomes.get(write.item_key)
        if outcome is not None and outcome.status == COMPLETED:
            done.append((number, write))
            continue
        sentence = _CLOSE_UNKNOWN if write.is_completed else _REASSIGN_UNKNOWN
        if outcome is not None and outcome.not_made:
            sentence = _NOT_MADE
        failed.setdefault(sentence, []).append(number)
    return done, failed


def confirm(state: dict, parts: list[str], failed: dict[str, list[int]], unsure: str) -> str:
    """The whole sentence sent back: what was done (``parts``), then what was left, what
    could not be written, and what was not understood. ``unsure`` words the last, with
    ``{lines}`` and ``{are}``. Each number carries the label its line had in the message
    the reply answers (:mod:`shared.sent_lines`); one with no label renders bare."""
    said = list(parts)
    for numbers, sentence in (
        (state["left"], "Leaving {lines} as {they} {are}."),
        (state["answered"], "I already had your answer on {lines}."),
        *((numbers, sentence) for sentence, numbers in failed.items()),
        (
            state["not_recorded"],
            "I couldn't record your answer on {lines} just now, so {they} {are} unchanged.",
        ),
        (state["unclear"], unsure + ", so {they} {are} unchanged."),
    ):
        if not numbers:
            continue
        one = len(numbers) == 1
        said.append(
            sentence.format(
                lines=sent_lines.name_numbers(sorted(numbers), state["names"]),
                they="it" if one else "they",
                are="is" if one else "are",
            )
        )
    if len(said) > bool(state["unclear"]):  # something besides "I couldn't tell"
        said.insert(0, "Got it.")
    return " ".join(said)


def ledger_path() -> str:
    """The casework ledger twin the agent uid reads (the broker is its only writer)."""
    return os.environ.get("SMD_CASEWORK_LEDGER_PATH") or casework_ledger.DEFAULT_LEDGER_PATH


def _event(
    name: str,
    *,
    skill: str,
    matter_id: str,
    kind: str,
    source_id: str,
    item_key: str,
    session_id: str,
    **fields: Any,
) -> dict[str, Any]:
    """One row bound for the broker's ``casework_event_append`` verb, in the
    ledger's shape (``shared/casework_ledger.py``). The broker stamps ts and id;
    nobody here can backdate. Absent optional fields are left off, because the
    broker refuses a field an event kind does not carry."""
    event: dict[str, Any] = {
        "ts": None,
        "skill": skill,
        "matter_id": matter_id,
        "kind": kind,
        "source_id": source_id,
        "item_key": item_key,
        "event": name,
        "session_id": session_id,
    }
    event.update({k: v for k, v in fields.items() if v is not None})
    return event


def _ok(response: object) -> bool:
    return isinstance(response, dict) and bool(response.get("ok"))


def _append(append: Callable[[dict], Any], event: dict[str, Any]) -> bool:
    try:
        response = append(event)
    except Exception as exc:  # noqa: BLE001 — one lost row must not lose the rest
        logger.warning("casework: %s row not written (%s)", event.get("event"), exc)
        return False
    if not _ok(response):
        logger.warning("casework: %s row refused (%s)", event.get("event"), response)
        return False
    return True
